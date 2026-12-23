from pydantic import BaseModel, ConfigDict, Field

from app.bot_settings import BotSettings
from app.instruction_contracts import PromptInput


class CustomAgentRequest(BaseModel):
    display_name: str = Field(alias="displayName", max_length=80)
    mention_alias: str = Field(alias="mentionAlias", max_length=64)
    role: str
    provider_id: str = Field(alias="providerId")
    tool_policy: str = Field(alias="toolPolicy")
    supported_targets: list[str] = Field(alias="supportedTargets")
    capability_tags: list[str] = Field(alias="capabilityTags")
    system_prompt: PromptInput = Field(default="", alias="systemPrompt")
    description: str = Field(default="", max_length=1000)
    avatar_initials: str = Field(default="", alias="avatarInitials", max_length=3)
    enabled: bool = True

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class BotSaveRequest(CustomAgentRequest):
    # The old role field is an optional compatibility hint for existing clients.
    role: str = "auto"
    bot_settings: BotSettings | None = Field(default=None, alias="botSettings")
