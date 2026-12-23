class ProviderInstructionAdapter:
    """Only the assembled instruction crosses the provider formatting boundary."""

    provider_id = "base"
    prefix = ""

    def render(self, core_instruction: str) -> str:
        return self.prefix + core_instruction
