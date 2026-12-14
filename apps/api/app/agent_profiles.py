from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.agent_capabilities import validate_capability_tags, validate_supported_modes
from app.agent_profile_drafts import (
    capability_tags_for_draft,
    supported_modes_for_draft,
    supported_targets_for_draft,
)
from app.models import Agent, AgentProfileDraft
from app.provider_assignments import resolve_profile_provider_assignment


@dataclass(frozen=True)
class AgentProfile:
    id: str
    display_name: str
    avatar_initials: str
    role: str
    adapter_type: str
    provider_id: str
    capability_tags: list[str]
    supported_roles: list[str]
    supported_targets: list[str]
    supported_modes: list[str]
    safe_for_write: bool
    safe_for_review: bool
    description: str
    status: str
    origin: str = "built_in"
    system_prompt: str = ""
    mention_alias: str | None = None
    tool_policy: str | None = None


BUILT_IN_AGENT_PROFILE_METADATA: dict[str, dict[str, Any]] = {
    "orchestrator": {
        "displayName": "任务协调员",
        "avatarInitials": "MO",
        "capabilityTags": ["diff_analysis", "code_review"],
        "supportedRoles": ["orchestrator", "manager"],
        "supportedTargets": ["demo-frontend", "demo-backend", "external"],
        "supportedModes": ["read_only", "debug"],
        "safeForWrite": False,
        "safeForReview": True,
        "description": "拆解需求、安排任务，协调多个助手一起完成工作。",
    },
    "frontend": {
        "displayName": "前端开发",
        "avatarInitials": "FE",
        "capabilityTags": ["code_write", "diff_analysis", "preview"],
        "supportedRoles": ["frontend"],
        "supportedTargets": ["demo-frontend", "external-frontend"],
        "supportedModes": ["frontend"],
        "safeForWrite": True,
        "safeForReview": False,
        "description": "负责页面布局、样式和交互，在指定的前端项目中修改代码。",
    },
    "backend": {
        "displayName": "后端开发",
        "avatarInitials": "BE",
        "capabilityTags": ["code_write", "test_run", "diff_analysis", "platform_change"],
        "supportedRoles": ["backend"],
        "supportedTargets": ["demo-backend", "external-backend", "agenthub-platform"],
        "supportedModes": ["backend", "platform_maintenance"],
        "safeForWrite": True,
        "safeForReview": False,
        "description": "负责应用接口、数据处理和业务逻辑，默认不修改 AgentHub 平台后端。",
    },
    "qa": {
        "displayName": "测试验收",
        "avatarInitials": "QA",
        "capabilityTags": ["code_review", "test_run", "diff_analysis", "preview"],
        "supportedRoles": ["qa", "review"],
        "supportedTargets": ["demo-frontend", "demo-backend", "external"],
        "supportedModes": ["qa", "review", "read_only"],
        "safeForWrite": False,
        "safeForReview": True,
        "description": "根据需求核对改动和测试结果，指出未通过的项目。",
    },
    "review": {
        "displayName": "代码审查",
        "avatarInitials": "RV",
        "capabilityTags": ["code_review", "diff_analysis"],
        "supportedRoles": ["review", "qa"],
        "supportedTargets": ["demo-frontend", "demo-backend", "external"],
        "supportedModes": ["review", "read_only"],
        "safeForWrite": False,
        "safeForReview": True,
        "description": "检查代码改动中的问题和风险，提供审查建议。",
        "status": "planned",
    },
    "fallback": {
        "displayName": "备用演示脚本",
        "avatarInitials": "FB",
        "capabilityTags": ["code_write", "diff_analysis"],
        "supportedRoles": ["fallback"],
        "supportedTargets": ["demo-frontend"],
        "supportedModes": ["frontend"],
        "safeForWrite": True,
        "safeForReview": False,
        "description": "演示任务需要备用方案时，系统按预设脚本修改演示文件。脚本不会调用模型。",
        "status": "available",
    },
}

VIRTUAL_AGENT_PROFILE_AGENTS: tuple[Agent, ...] = (
    Agent(
        id="virtual-review-agent",
        name=BUILT_IN_AGENT_PROFILE_METADATA["review"]["displayName"],
        role="review",
        adapter_type="scripted_mock",
        provider="local-scripted-review",
        enabled=True,
    ),
    Agent(
        id="virtual-fallback-agent",
        name=BUILT_IN_AGENT_PROFILE_METADATA["fallback"]["displayName"],
        role="fallback",
        adapter_type="scripted_mock",
        provider="local-scripted-mock",
        enabled=True,
    ),
)


def list_agent_profile_registry(
    agents: list[Agent],
    *,
    drafts: list[AgentProfileDraft] | None = None,
    include_virtual: bool = True,
) -> list[AgentProfile]:
    profiles = [profile_for_agent(agent) for agent in agents]
    if include_virtual:
        profiles.extend(profile_for_agent(agent) for agent in VIRTUAL_AGENT_PROFILE_AGENTS)
    profiles.extend(profile_for_draft(draft) for draft in (drafts or []))
    return profiles


def profile_for_agent(agent: Agent) -> AgentProfile:
    metadata = BUILT_IN_AGENT_PROFILE_METADATA.get(agent.role, {})
    assignment = resolve_profile_provider_assignment(agent.role, agent)
    capability_tags = validate_capability_tags(
        list(metadata.get("capabilityTags") or []),
        source=f"AgentProfile:{agent.role}",
    )
    supported_modes = validate_supported_modes(
        list(metadata.get("supportedModes") or []),
        source=f"AgentProfile:{agent.role}",
    )
    return AgentProfile(
        id=agent.id,
        display_name=str(metadata.get("displayName") or agent.name),
        avatar_initials=str(metadata.get("avatarInitials") or agent.role[:2].upper()),
        role=agent.role,
        adapter_type=assignment.adapter_type,
        provider_id=assignment.provider_id,
        capability_tags=capability_tags,
        supported_roles=list(metadata.get("supportedRoles") or [agent.role]),
        supported_targets=list(metadata.get("supportedTargets") or []),
        supported_modes=supported_modes,
        safe_for_write=bool(metadata.get("safeForWrite", False)),
        safe_for_review=bool(metadata.get("safeForReview", False)),
        description=str(metadata.get("description") or agent.system_prompt),
        status=_status_for_agent(agent, metadata),
        system_prompt=agent.system_prompt,
    )


def profile_for_draft(draft: AgentProfileDraft) -> AgentProfile:
    return AgentProfile(
        id=draft.id,
        display_name=draft.display_name,
        avatar_initials=draft.avatar_initials,
        role=draft.role,
        adapter_type=draft.adapter_type,
        provider_id=draft.provider_id,
        capability_tags=capability_tags_for_draft(draft),
        supported_roles=supported_modes_for_draft(draft) if draft.tool_policy and draft.safe_for_write else [draft.role],
        supported_targets=supported_targets_for_draft(draft),
        supported_modes=supported_modes_for_draft(draft),
        safe_for_write=draft.safe_for_write if draft.tool_policy else False,
        safe_for_review=draft.safe_for_review,
        description=draft.description,
        status=draft.status,
        origin="custom" if draft.tool_policy else "draft",
        system_prompt=draft.system_prompt,
        mention_alias=draft.mention_alias,
        tool_policy=draft.tool_policy or None,
    )


def _status_for_agent(agent: Agent, metadata: dict[str, Any]) -> str:
    metadata_status = metadata.get("status")
    if isinstance(metadata_status, str) and metadata_status:
        return metadata_status
    return "available" if agent.enabled else "disabled"
