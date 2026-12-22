from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
import yaml

from benchmarks import ci_acceptance as ci


@pytest.mark.parametrize("job,profile,channel", [("checks", "ubuntu", "chrome"), ("windows", "windows", "msedge")])
def test_ci_enables_browser_and_evidence_checks_in_the_same_step(job, profile, channel):
    path = Path(__file__).resolve().parents[3] / ".github/workflows/ci.yml"
    workflow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert {"push", "pull_request"} <= workflow["on"].keys()
    config = workflow["jobs"][job]
    assert config["runs-on"].startswith(profile + "-")
    assert config["env"]["AGENTHUB_VALIDATION_BROWSER_CHANNEL"] == channel
    [step] = [s for s in config["steps"] if s.get("env", {}).get("AGENTHUB_CI_ACCEPTANCE") == profile]
    assert step["env"]["AGENTHUB_TEST_ROOM_BROWSER"] == "1"
    assert "continue-on-error" not in step and "continue-on-error" not in config
    if profile == "windows":
        for module in (*ci.WINDOWS_CHECKS, "tests.test_room_browser"):
            assert module.replace(".", "/") + ".py" in step["run"].split()
    else:
        assert "scripts/test-api.sh" in step["run"]
        assert "-p benchmarks.ci_acceptance --ci-group acceptance" in step["run"]
        commands = "\n".join(s.get("run", "") for s in config["steps"]).splitlines()
        assert {"pnpm check", "pnpm test:local", "pnpm test:web", "pnpm demo:api:test"} <= set(commands)
        assert step["env"]["AGENTHUB_EVAL_CI"] == "1"


def report():
    suite = ET.Element("testsuite")
    for mode in "split compare repair assistance direct live branch working relay".split():
        ET.SubElement(suite, "testcase", classname="tests.test_room_browser", name=f"test_room_browser[{mode}]")
    return suite


def test_linux_requires_all_browser_scenarios_but_allows_platform_skips():
    suite = report()
    other = ET.SubElement(suite, "testcase", classname="tests.test_task_run_scope", name="test_windows")
    ET.SubElement(other, "skipped", message="Windows only")
    assert "9/9" in ci.verify(suite, windows=False)


@pytest.mark.parametrize("problem", ["missing", "duplicate", "skipped", "failure", "error", "renamed"])
def test_browser_result_must_be_unique_complete_and_successful(problem):
    suite = report()
    if problem == "missing":
        suite.remove(suite[0])
    elif problem == "duplicate":
        suite.append(suite[0])
    elif problem == "renamed":
        suite[0].set("name", "test_room_browser[unknown]")
    else:
        ET.SubElement(suite[0], problem)
    with pytest.raises(ValueError, match="room_browser"):
        ci.verify(suite, windows=False)


def test_windows_requires_platform_checks_and_only_accepts_specific_skip_reasons():
    suite = report()
    with pytest.raises(ValueError, match="test_task_run_scope"):
        ci.verify(suite, windows=True)
    for module, name in ci.WINDOWS_CHECKS.items():
        ET.SubElement(suite, "testcase", classname=module, name=name)
    scope = "tests.test_task_run_scope"
    for name, reason in ci.WINDOWS_SKIPS.items():
        case = ET.SubElement(suite, "testcase", classname=scope, name=name)
        ET.SubElement(case, "skipped", message=reason)
    assert "9/9" in ci.verify(suite, windows=True)
    suite[-1][0].set("message", "some other reason")
    with pytest.raises(ValueError, match=scope):
        ci.verify(suite, windows=True)
    suite[-1].set("name", "test_scope_workers_check_named_streams")
    with pytest.raises(ValueError, match="test_scope_workers_check_named_streams"):
        ci.verify(suite, windows=True)
