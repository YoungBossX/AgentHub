"""Exercise the production rule checker using isolated trees and an actual index."""

import json
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]
TEST_MARKER = "private-marker"


@pytest.fixture
def rules(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import check_ai_rules

    return check_ai_rules


@pytest.fixture
def files():
    return {
        "AGENTS.md": "[State](docs/project-state.md) [Changes](docs/change-log.md)\n`pnpm check`",
        "apps/web/AGENTS.md": "Read the installed guide.",
        "apps/web/CLAUDE.md": "@AGENTS.md\n",
        "package.json": json.dumps({"scripts": {"check": "check"}}),
        "docs/project-state.md": "Scope", "docs/change-log.md": "History",
        ".env.example": "API_KEY=\nNETWORK=off\n",
    }


@pytest.mark.parametrize("name", [
    "apps/AGENTS.override.md", ".github/copilot-instructions.md", ".github/instructions/x.instructions.md",
    ".cursor/rules/local.mdc", ".agents/skills/x/SKILL.md", ".claude/commands/test.md", "docs/GEMINI.md",
    ".github/agents/example.agent.md", ".clinerules", ".windsurf/rules/review.md",
    ".github/agents/reviewer.md", ".github/prompts/plan.md", "docs/.claude/rules/validation.md",
    "nested/CLAUDE.local.md", ".github/instructions/review.md",
])
def test_new_instruction_entry_points_receive_full_ci(rules, name):
    import ci_delivery
    assert rules.is_instruction(name)
    assert ci_delivery.classify([name], "push", "V1") == ("full", False)
    assert not rules.is_instruction("docs/history/how-to-use-agents.md")


@pytest.mark.parametrize("name", [
    "docs/superpowers/plans/task.md", "openspec/changes/one/plan.md",
    "openspec/changes/two/implementation-plan.md",
])
def test_scoped_plans_are_not_default_instructions_or_ordinary_documentation(rules, files, name):
    import ci_delivery
    assert rules.is_task_plan(name) and not rules.is_instruction(name)
    assert ci_delivery.classify([name], "push", "V1") == ("full", False)
    files[name] = "Historical command: pnpm retired:script"
    assert not rules.violations(set(files), files.__getitem__, [name])


@pytest.mark.parametrize("name,content,rule", [
    ("AGENTS.md", "`pnpm missing:script`", "script"),
    ("AGENTS.md", "[Spec](openspec/missing.md)", "link"),
    ("AGENTS.md", "[Outside](../outside.md)", "link"),
    ("CONTRIBUTING.md", "Run pnpm retired:script", "script"),
    ("CONTRIBUTING.md", "[Setup](missing.md)", "link"),
    ("apps/web/CLAUDE.md", "@CLAUDE.md", "bridge"),
    ("apps/web/AGENTS.md", "", "empty"),
    ("apps/web/AGENTS.md", None, "missing"),
    (".env.example", f"export EXAMPLE_API_KEY={TEST_MARKER}", "credential"),
    ("src/.env.production", TEST_MARKER, "private"),
    ("data/work.sqlite3", "", "private"),
    ("data/work.sqlite-wal", "", "private"),
    ("data/work.db-shm", "", "private"),
    ("data/work.sqlite3-journal", "", "private"),
    (".env.example", f"SERVICE_SECRET_KEY='{TEST_MARKER}'", "credential"),
    (".env.example", f"# OPENAI_API_KEY={TEST_MARKER}", "credential"),
    (".env.example", f"export   TOKEN={TEST_MARKER}", "credential"),
    ("src/Secrets/config", "", "private"),
    ("src/__pycache__/unused.pyc", "", "private"),
    ("apps/web/node_modules/a/index.js", "", "private"),
])
def test_single_input_mutations_have_safe_diagnostics(rules, files, name, content, rule):
    assert not rules.violations(set(files), files.__getitem__, None)
    if content is None:
        files.pop(name)
    else:
        files[name] = content
    errors = rules.violations(set(files), files.__getitem__, None)
    assert any(rule in error.lower() for error in errors)
    assert TEST_MARKER not in repr(errors)


@pytest.mark.parametrize("path", [
    "apps/api/app/a.py", ".github/workflows/ci.yml", "scripts/tool.sh", "pnpm-lock.yaml", "examples/web.ts",
    "tools/validate.py", "docs/tools/replay.mjs", "eslint.config.js",
])
def test_changelog_is_checked_on_the_actual_range_even_after_a_cancelled_push(rules, files, path):
    assert not rules.violations(set(files), files.__getitem__, [path, "docs/change-log.md"])
    assert rules.violations(set(files), files.__getitem__, [path])
    assert not rules.violations(set(files), files.__getitem__, ["docs/guide.md"])
    assert not rules.violations(set(files), files.__getitem__, ["index.html", "assets/showcase/desk.png"])


def test_staged_content_cannot_be_masked_by_a_different_worktree(rules, files, tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)

    git("init", "-q")
    for name, text in files.items():
        file = tmp_path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf8")
    git("add", "-f", "--", *files)
    rules.check(tmp_path, staged=True)
    (tmp_path / "AGENTS.md").write_text("`pnpm nonexistent`", encoding="utf8")
    git("add", "--", "AGENTS.md")
    (tmp_path / "AGENTS.md").write_text(files["AGENTS.md"], encoding="utf8")
    rules.check(tmp_path)
    with pytest.raises(ValueError, match="script"):
        rules.check(tmp_path, staged=True)
