"""Shared input contract. Keep transport limits separate from domain errors."""

from typing import Annotated, Literal

from pydantic import AfterValidator, StringConstraints, TypeAdapter, ValidationError

PROMPT_LIMIT = 8000
RiskLevel = Literal["low", "medium", "high"]
PromptInput = Annotated[str, StringConstraints(strict=True, max_length=PROMPT_LIMIT)]


def _reject_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("systemPrompt cannot contain NUL.")
    return value


SystemPrompt = Annotated[PromptInput, AfterValidator(_reject_nul)]
_prompt = TypeAdapter(SystemPrompt)


def valid_system_prompt(value: object) -> bool:
    try:
        _prompt.validate_python(value)
    except ValidationError:
        return False
    return True
