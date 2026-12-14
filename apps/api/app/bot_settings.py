"""Per-profile preferences in the workspace runtime document, separate from role defaults."""
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, update
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session as DbSession, select

from app.models import AgentRuntimeConfig, utc_now

BOT_KEY = "_botSettingsV1"


class BotSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    duty: str = Field(default="", max_length=80, pattern=r"^[^\x00\r\n]*$")
    memory: str = Field(default="", max_length=2000, pattern=r"^[^\x00]*$")
    model: str = Field(default="", max_length=80, pattern=r"^(?:[a-zA-Z0-9][a-zA-Z0-9._-]*)?$")
    effort: Literal["", "low", "medium", "high"] = ""

    def launch(self) -> dict[str, str]:
        return {k: v for k, v in {"model": self.model, "effort": self.effort}.items() if v}


def bot_settings(db: DbSession, workspace_id: str) -> dict[str, BotSettings]:
    raw = db.exec(select(AgentRuntimeConfig.roles_json).where(
        AgentRuntimeConfig.workspace_id == workspace_id)).first()
    values = json.loads(raw or "{}").get(BOT_KEY, {})
    return {key: BotSettings.model_validate(item) for key, item in values.items()}


def save_settings(db: DbSession, workspace_id: str, profile_id: str, settings: BotSettings) -> None:
    # One SQLite update preserves concurrent edits to other profiles and defaults.
    db.execute(insert(AgentRuntimeConfig).values(workspace_id=workspace_id, roles_json="{}")
               .on_conflict_do_nothing(index_elements=["workspace_id"]))
    db.execute(update(AgentRuntimeConfig).where(AgentRuntimeConfig.workspace_id == workspace_id)
               .values(roles_json=func.json_set(AgentRuntimeConfig.roles_json,
                       f'$.{BOT_KEY}."{profile_id}"', func.json(settings.model_dump_json())),
                       updated_at=utc_now()).execution_options(synchronize_session=False))


def launch_args(adapter: str, options: dict) -> list[str]:
    if not options:
        return []
    if adapter not in ("codex", "claude_code") or set(options) - {"model", "effort"}:
        raise ValueError("Unsupported Bot launch settings.")
    settings = BotSettings.model_validate(options)
    args = ["--model", settings.model] if settings.model else []
    if settings.effort:
        args += (["--effort", settings.effort] if adapter == "claude_code"
                 else ["-c", f'model_reasoning_effort="{settings.effort}"'])
    return args
