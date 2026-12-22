"""Check the JUnit report from this API invocation before CI can pass."""

from collections import Counter
import os
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest


ROOM_MODES = {
    "split": "讨论分工", "compare": "同题择优", "repair": "冲突返工",
    "assistance": "分工求助", "direct": "连续追问", "live": "运行中补充",
    "branch": "历史分叉", "working": "带入未提交改动", "relay": "群内接力",
}
# One Windows-only sentinel per suite catches a missing file or a wrong runner.
# All other tests in the focused job must also run, subject to the two skips below.
WINDOWS_CHECKS = {
    "tests.test_business_contracts": "test_windows_browser_retains_host_profile_only_in_trusted_driver",
    "tests.test_execution_worktrees": "test_windows_worktree_checkout_preserves_a_long_multibyte_owner",
    "tests.test_external_workspaces": "test_registration_rejects_windows_system_roots",
    "tests.test_target_registry": "test_windows_case_insensitive_protected_paths_cannot_be_allowed",
    "tests.test_task_run_scope": "test_scope_workers_check_named_streams",
    "tests.test_user_code_edits": "test_windows_held_handles_block_external_writers_and_parent_replacement",
    "tests.test_windows_connection_cleanup": "test_real_callback_recovers_once_and_server_wait_completes",
}
WINDOWS_SKIPS = {
    "test_posix_exact_case_semantics_keeps_distinct_git_spelling_ordinary": "exact-case POSIX semantics regression",
    "test_windows_directory_path_observation_ignores_transient_enumeration_bit":
        "runtime does not expose the transient directory bit",
}

GROUPS = ("acceptance", "collaboration", "core")


def group_for(module, frozen):
    if module in frozen:
        return "acceptance"
    if module.startswith(("tests/test_room_", "tests/test_session_", "tests/test_work")):
        return "collaboration"
    return "core"


def pytest_addoption(parser):
    parser.addoption("--ci-group", choices=GROUPS, required=True)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Enabled explicitly with -p. Keep module fixtures and Agent Eval together."""
    from benchmarks.agent_eval import load_catalog

    group = config.getoption("--ci-group")
    catalog, _ = load_catalog()
    frozen = {row["node"].split("::", 1)[0] for row in catalog["regression"]}
    frozen.add("tests/test_room_browser.py")
    selected, other = [], []
    for item in items:
        module = item.nodeid.split("::", 1)[0]
        (selected if group_for(module, frozen) == group else other).append(item)
    if not selected:
        raise pytest.UsageError(f"Empty CI group: {group}")
    print(f"API group {group}: {len(selected)} of {len(items)} cases")
    config.hook.pytest_deselected(items=other)
    items[:] = selected


def verify(report: ET.Element, *, windows: bool) -> str:
    browser = {("tests.test_room_browser", f"test_room_browser[{mode}]") for mode in ROOM_MODES}
    required = browser | set(WINDOWS_CHECKS.items()) if windows else browser
    passed = Counter()
    skipped = []
    for case in report.iter("testcase"):
        module, name = case.attrib["classname"], case.attrib["name"]
        if not windows and module != "tests.test_room_browser":
            continue
        if case.find("failure") is not None or case.find("error") is not None:
            raise ValueError(f"Failed CI case {module}.{name}")
        skip = case.find("skipped")
        if skip is not None:
            if (not windows or module != "tests.test_task_run_scope" or name not in WINDOWS_SKIPS
                    or skip.get("message") != WINDOWS_SKIPS[name]):
                raise ValueError(f"Unexpected skip {module}.{name}")
            skipped.append(WINDOWS_SKIPS[name])
            continue
        passed[module, name] += 1
    missing = sorted(f"{module}.{name}" for module, name in required if passed[module, name] != 1)
    if missing:
        raise ValueError("Expected exactly one pass per CI case: " + ", ".join(missing))
    count = sum(passed[node] for node in browser)
    summary = f"协作流程通过 {count}/{len(browser)}，覆盖" + "、".join(ROOM_MODES.values()) + "。"
    if windows:
        summary += f"\n\nWindows 专项含浏览器，共通过 {passed.total()} 项，按环境跳过 {len(skipped)} 项。"
        summary += "".join(f"\n- {reason}" for reason in skipped)
    return summary


if __name__ == "__main__":
    profile, filename = sys.argv[1:]
    if (profile, sys.platform) not in {("windows", "win32"), ("ubuntu", "linux")}:
        raise SystemExit(f"Unexpected acceptance profile/platform: {profile}/{sys.platform}")
    summary = verify(ET.parse(filename).getroot(), windows=profile == "windows")
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as output:
            print(f"## {profile.title()} · 协作验收\n\n{summary}\n", file=output)
