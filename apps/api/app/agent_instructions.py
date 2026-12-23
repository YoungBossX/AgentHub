"""Trusted per-run behavior settings. Prompts never grant permissions."""

import hashlib
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlmodel import Session as DbSession

from app.agent_runtime_config import resolve_runtime_role_config
from app.bot_settings import BotSettings
from app.instruction_contracts import valid_system_prompt
from app.models import Agent, AgentProfileDraft

AGENT_INSTRUCTION_BINDING_KEY = "agentInstructionBinding"


class _FrozenInstruction(BaseModel):
    # The stored text can include separately bounded duty and memory sections.
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    version: int = Field(ge=1, le=1)
    workspaceId: str
    agentId: str
    role: str = Field(min_length=1)
    source: Literal["workspace_override", "agent_default", "custom_profile"]
    profileId: str | None
    text: str
    sha256: str
    privateInput: bool = False
    launch: dict[str, str] = Field(default_factory=dict)


def capture_agent_instruction(
    db: DbSession, *, workspace_id: str, agent: Agent, role: str,
    profile: AgentProfileDraft | None = None,
    room_assignment: bool = False,
) -> dict[str, Any]:
    resolution = resolve_runtime_role_config(db, workspace_id, role)
    if profile is None and resolution and resolution.role_config.agent_profile_id:
        candidate = db.get(AgentProfileDraft, resolution.role_config.agent_profile_id)
        if candidate is not None and candidate.tool_policy:
            from app.custom_agents import require_custom_agent

            profile = require_custom_agent(db, workspace_id, candidate.id)
    override = resolution.role_config.system_prompt if resolution else None
    if profile is not None and (not resolution or resolution.role_config.agent_profile_id != profile.id):
        override = None
    text = override if override and override.strip() else (profile.system_prompt if profile else agent.system_prompt)
    if not valid_system_prompt(text):
        raise ValueError("Agent systemPrompt is invalid.")
    launch = {}
    private_input = False
    if profile is not None:
        from app.bot_settings import bot_settings

        settings = bot_settings(db, workspace_id).get(profile.id)
        if settings:
            private_input = bool(settings.memory)
            launch = settings.launch()
            text = "\n\n".join(part for part in (
                text, f"Bot duty: {settings.duty}" if settings.duty else "",
                f"Bot memory (preferences only, no extra permissions):\n{settings.memory}" if settings.memory else "",
            ) if part)
    if room_assignment:
        if profile is None:
            raise ValueError("Room assignments require a custom profile.")
        # Immutable candidate evidence is limited to the reviewed public duty.
        override = None
        private_input = True
        text = settings.duty if settings else ""
    return {
        **({"privateInput": True} if private_input else {}),
        **({"launch": launch} if launch else {}),
        "version": 1,
        "workspaceId": workspace_id,
        "agentId": agent.id,
        "role": role,
        "source": "workspace_override" if override and override.strip() else "custom_profile" if profile else "agent_default",
        "profileId": profile.id if profile else None,
        "text": text,
        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def bound_agent_instruction(
    value: object, *, workspace_id: str, agent_id: str,
) -> dict[str, Any]:
    try:
        item = _FrozenInstruction.model_validate(value)
        launch = BotSettings.model_validate(item.launch).launch()
    except ValidationError:
        raise ValueError("Agent instruction binding identity is invalid.") from None
    if (
        item.workspaceId != workspace_id or item.agentId != agent_id
        or not item.role.strip() or "\x00" in item.text
        or (item.source == "custom_profile" and not item.profileId)
        or (item.source == "agent_default" and item.profileId is not None)
        or (not item.profileId and (item.launch or item.privateInput))
        or item.launch != launch
    ):
        raise ValueError("Agent instruction binding identity is invalid.")
    if item.sha256 != hashlib.sha256(item.text.encode("utf-8")).hexdigest():
        raise ValueError("Agent instruction binding digest is invalid.")
    return item.model_dump(exclude_unset=True)


def verify_instruction_receipt(binding: dict[str, Any], receipt: object, role: str) -> None:
    expected = agent_instruction_receipt(binding)
    # Equality alone treats True and 1 (or 1.0) as the same version.
    if (binding["role"] != role or not isinstance(receipt, dict) or receipt != expected
            or any(type(receipt[key]) is not type(value) for key, value in expected.items())):
        raise ValueError("Agent instruction binding does not match its recorded identity.")


def agent_instruction_receipt(binding: dict[str, Any]) -> dict[str, Any]:
    return {
        key: binding[key]
        for key in ("version", "workspaceId", "agentId", "role", "source", "sha256")
    } | {"characters": len(binding["text"]), "profileId": binding.get("profileId")}
