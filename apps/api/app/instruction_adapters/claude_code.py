from app.instruction_adapters.base import ProviderInstructionAdapter


class ClaudeCodeInstructionAdapter(ProviderInstructionAdapter):
    provider_id = "claude_code"
    prefix = (
        "Claude Code Provider Instruction\n"
        "Use the canonical context below as the source of truth. "
        "Favor a concise implementation plan before editing, and preserve "
        "all target, contract, handoff, validation, and guardrail facts.\n\n"
    )
