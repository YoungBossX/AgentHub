import pytest
from dataclasses import replace

from app.memory_instructions import (
    AGENTS_CUSTOM_BEGIN,
    AGENTS_CUSTOM_END,
    AGENTS_MANAGED_BEGIN,
    AGENTS_MANAGED_END,
    CanonicalInstructionMemory,
    compile_agents_md,
    compile_claude_md,
    compile_instruction_artifacts,
    default_instruction_memory,
    extract_custom_block,
)


def test_compile_agents_md_uses_deterministic_managed_markers_and_targets():
    memory = CanonicalInstructionMemory(
        project_summary="Project summary",
        workflow_rules=("Rule B", "Rule A"),
        runtime_boundaries=("Boundary",),
        guardrail_references=("Guardrail",),
        user_preferences=("Chinese replies",),
    )

    first = compile_agents_md(memory, targets=())
    second = compile_agents_md(memory, targets=())

    assert first == second
    assert AGENTS_MANAGED_BEGIN in first
    assert AGENTS_MANAGED_END in first
    assert AGENTS_CUSTOM_BEGIN in first
    assert AGENTS_CUSTOM_END in first
    assert "Project summary" in first
    assert "Rule B" in first
    assert "No targets available in this snapshot." in first


def test_compile_agents_md_preserves_user_custom_block():
    existing = "\n".join(
        [
            "# Existing",
            AGENTS_MANAGED_BEGIN,
            "old managed",
            AGENTS_MANAGED_END,
            AGENTS_CUSTOM_BEGIN,
            "Keep this human note.",
            AGENTS_CUSTOM_END,
        ]
    )
    memory = CanonicalInstructionMemory(
        project_summary="New managed summary",
        workflow_rules=("Rule",),
        runtime_boundaries=("Boundary",),
        guardrail_references=("Guardrail",),
    )

    compiled = compile_agents_md(memory, existing_agents_md=existing, targets=())

    assert "New managed summary" in compiled
    assert "old managed" not in compiled
    assert "Keep this human note." in compiled
    assert extract_custom_block(compiled) == "Keep this human note."
    assert compiled.startswith("# Existing\n")
    assert compiled.endswith(existing[existing.index(AGENTS_MANAGED_END):])


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_recompile_replaces_only_the_managed_body(eol):
    before = f"\ufeff# My rules  {eol}{AGENTS_MANAGED_BEGIN}"
    after = eol.join([
        AGENTS_MANAGED_END, "Extra instructions", AGENTS_CUSTOM_BEGIN,
        "    Keep indentation and spaces.  ", AGENTS_CUSTOM_END, "Tail without a final newline",
    ])
    current = before + eol + "old text" + eol + after
    updated = compile_agents_md(default_instruction_memory(), existing_agents_md=current)
    assert updated.startswith(before + eol) and updated.endswith(eol + after)
    assert "old text" not in updated and "\n" not in updated.replace(eol, "")
    assert compile_agents_md(default_instruction_memory(), existing_agents_md=updated) == updated


@pytest.mark.parametrize("existing", [
    "Ordinary human rules without a managed region.",
    AGENTS_MANAGED_BEGIN + "incomplete", "incomplete" + AGENTS_MANAGED_END,
    AGENTS_MANAGED_END + AGENTS_MANAGED_BEGIN,
    (AGENTS_MANAGED_BEGIN + AGENTS_MANAGED_END) * 2,
    AGENTS_MANAGED_BEGIN + AGENTS_CUSTOM_BEGIN + "keep" + AGENTS_CUSTOM_END + AGENTS_MANAGED_END,
])
def test_refuse_to_guess_which_part_of_existing_instructions_is_managed(existing):
    with pytest.raises(ValueError, match="marker"):
        compile_agents_md(default_instruction_memory(), existing_agents_md=existing)


@pytest.mark.parametrize("broken", [
    AGENTS_CUSTOM_BEGIN + "keep this", "lost" + AGENTS_CUSTOM_END,
    AGENTS_CUSTOM_END + AGENTS_CUSTOM_BEGIN, (AGENTS_CUSTOM_BEGIN + AGENTS_CUSTOM_END) * 2,
    AGENTS_CUSTOM_BEGIN + AGENTS_MANAGED_END + AGENTS_CUSTOM_END,
])
def test_ambiguous_custom_notes_are_never_silently_replaced(broken):
    with pytest.raises(ValueError, match="marker"):
        compile_agents_md(default_instruction_memory(), existing_agents_md=broken)


def test_managed_data_cannot_inject_a_custom_block():
    memory = replace(default_instruction_memory(), project_summary=AGENTS_CUSTOM_BEGIN)
    with pytest.raises(ValueError, match="marker"):
        compile_agents_md(memory)


def test_custom_block_omission_affects_user_notes_but_not_the_managed_rules():
    notes = "    indented example\n\nlast line  "
    existing = f"{AGENTS_CUSTOM_BEGIN}\n{notes}\n{AGENTS_CUSTOM_END}"
    retained = compile_instruction_artifacts(existing_agents_md=existing, targets=())
    omitted = compile_instruction_artifacts(targets=())
    assert extract_custom_block(retained.agents_md) == notes
    assert notes not in omitted.agents_md and retained.agents_md_hash != omitted.agents_md_hash
    assert retained.agents_md.split(AGENTS_CUSTOM_BEGIN)[0] == omitted.agents_md.split(AGENTS_CUSTOM_BEGIN)[0]
    assert retained.claude_md == omitted.claude_md
    assert compile_instruction_artifacts(existing_agents_md=retained.agents_md, targets=()) == retained


def test_compile_claude_md_is_short_bridge_to_agents_md():
    bridge = compile_claude_md()

    assert len(bridge) < 3000
    assert "AGENTS.md" in bridge
    assert "large project rules belong in `AGENTS.md`" in bridge
    assert "Target Registry" in bridge


def test_instruction_artifact_hashes_are_idempotent():
    first = compile_instruction_artifacts(targets=())
    second = compile_instruction_artifacts(
        existing_agents_md=first.agents_md,
        targets=(),
    )

    assert first.agents_md == second.agents_md
    assert first.agents_md_hash == second.agents_md_hash
    assert first.claude_md == second.claude_md
    assert first.claude_md_hash == second.claude_md_hash
