"""No live provider or Docker daemon is required for the qualification gate tests."""
from pathlib import Path
import shutil
import sys
from xml.etree import ElementTree as ET

import pytest

from benchmarks import ci_qualification as gate


def junit(suite):
    root = ET.Element("testsuite")
    for node in sorted(gate.EXPECTED[suite]):
        module, name = node.split("::")
        ET.SubElement(root, "testcase", classname=module, name=name)
    return root


def test_native_control_is_required_but_does_not_add_container_coverage():
    assert [gate.verify_junit(key, junit(key)) for key in ("fixed", "projects", "delivery", "adaptive")] == [17, 7, 1, 1]
    root = junit("fixed")
    native, = [case for case in root if case.get("name").endswith("[native]")]
    root.remove(native)
    with pytest.raises(ValueError):
        gate.verify_junit("fixed", root)


@pytest.mark.parametrize("defect", ["skipped", "failure", "error", "repeat", "missing", "wrong-parameter", "wrong-file"])
def test_qualification_requires_exact_passing_cases(defect):
    root = junit("projects")
    if defect == "repeat":
        root[-1].attrib.update(root[0].attrib)
    elif defect == "missing":
        root.remove(root[0])
    elif defect == "wrong-parameter":
        root[0].set("name", "test_live_isolated_suite_pass_fail_and_no_tests[unrelated]")
    elif defect == "wrong-file":
        root[0].set("classname", "tests.test_unrelated")
    else:
        ET.SubElement(root[0], defect)
    with pytest.raises(ValueError):
        gate.verify_junit("projects", root)


def test_offline_runs_ignore_native_opt_ins_and_old_artifacts(tmp_path, monkeypatch):
    for key in ("AGENTHUB_COMPARE", "AGENTHUB_ADAPTIVE_TRIAL", "AGENTHUB_TEST_PROJECT_DOCKER",
                "AGENTHUB_OPERATIONS_CONFIG", "AGENTHUB_TEST_CONTAINER_VALIDATION", "AGENTHUB_EVAL_CI",
                "AGENTHUB_DATABASE_URL", "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "AGENTHUB_LLM_PLANNER_ENABLED"):
        monkeypatch.setenv(key, "native")
    docker = gate.environment("fixed", tmp_path)
    projects = gate.environment("projects", tmp_path)
    delivery = gate.environment("delivery", tmp_path)
    adaptive = gate.environment("adaptive", tmp_path)
    for env in (docker, projects, delivery, adaptive):
        assert env["AGENTHUB_LLM_PLANNER_ENABLED"] == "false"
        assert not {"AGENTHUB_DATABASE_URL", "AGENTHUB_OPERATIONS_CONFIG", "AGENTHUB_EVAL_CI",
                    "PYTEST_PLUGINS"}.intersection(env)
        assert "native" not in env.get("PYTEST_ADDOPTS", "")
    assert docker["AGENTHUB_VALIDATION_BACKEND"] == "docker"
    assert projects["AGENTHUB_VALIDATION_BACKEND"] == "native"
    assert projects["AGENTHUB_PROJECT_TESTS_ENABLED"] == "true"
    assert projects["AGENTHUB_TEST_PROJECT_DOCKER"] == "1"
    assert delivery["AGENTHUB_COMPARE"] == "fixture" and delivery["AGENTHUB_COMPARE_CASES"] == "4"
    assert "AGENTHUB_ADAPTIVE_TRIAL" not in delivery
    assert adaptive["AGENTHUB_ADAPTIVE_TRIAL"] == "fixture" and "AGENTHUB_COMPARE" not in adaptive
    for env in (delivery, adaptive):
        assert not {"AGENTHUB_TEST_PROJECT_DOCKER", "AGENTHUB_TEST_CONTAINER_VALIDATION"}.intersection(env)
        assert env["AGENTHUB_PROJECT_TESTS_ENABLED"] == "false"


def test_runner_uses_resolved_bash_and_fresh_test_root(monkeypatch):
    roots = []

    def simulate(argv, *, cwd, env, check):
        assert argv[0] == shutil.which("bash")
        assert argv[1:3] == ["scripts/sandbox.sh", "verify"] and check
        root = Path(env["AGENTHUB_PYTEST_TEMP_ROOT"])
        assert not any(root.iterdir())
        roots.append(root)
        results = root / "agenthub-pytest-api.synthetic"
        results.mkdir()
        ET.ElementTree(junit("fixed")).write(results / "results.xml")

    monkeypatch.setattr(gate.subprocess, "run", simulate)
    assert gate.run_suite("fixed") == gate.run_suite("fixed") == 17
    assert roots[0] != roots[1] and not any(root.exists() for root in roots)


@pytest.mark.parametrize("change", [{"source": "native"}, {"passed": False}, {"tokens": 1}, {"usage": [0]}])
def test_paid_or_incomplete_rows_cannot_pass_an_offline_experiment(change):
    rows = [dict(source="fixture", passed=True, tokens=None, usage=[None])] * 16
    gate.require_fixture_rows("delivery", rows)
    with pytest.raises(ValueError):
        gate.require_fixture_rows("delivery", rows[:-1] + [dict(rows[0], **change)])
    with pytest.raises(ValueError):
        gate.require_fixture_rows("adaptive", rows)


def test_failed_second_suite_never_reports_a_successful_group(tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(sys, "argv", ["ci_qualification", "scheduling"])
    suites = []

    def simulate(suite):
        suites.append(suite)
        if suite == "adaptive":
            raise ValueError("Missing execution records")
        return 1

    monkeypatch.setattr(gate, "run_suite", simulate)
    with pytest.raises(ValueError, match="Missing execution records"):
        gate.main()
    assert suites == ["delivery", "adaptive"]
    assert not summary.exists()
