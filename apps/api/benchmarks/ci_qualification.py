"""Operator-only checks. Keep the normal CI, API test and Pages paths independent."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from xml.etree import ElementTree as ET

from benchmarks import verify_adaptive, verify_delivery
from benchmarks.verify_delivery import require


ROOT = Path(__file__).resolve().parents[3]
CONTROL = "tests.test_container_validation_data::test_existing_rows_blob_schema_and_legacy_receipt_survive_new_validation[native]"
# Pin the skipped cases by identity. A green subset or another passing parameter
# must not make up a missing case, even if the total count still looks right.
EXPECTED = {
    "fixed": {
        CONTROL,
        "tests.test_container_validation_data::test_existing_rows_blob_schema_and_legacy_receipt_survive_new_validation[docker]",
        *("tests.test_container_validation_real::" + name for name in (
            "test_required_environment_is_real",
            "test_real_fixed_profiles_accept_and_reject_source[False-vite-build-smoke-v1]",
            "test_real_fixed_profiles_accept_and_reject_source[False-fastapi-contract-v1]",
            "test_real_fixed_profiles_accept_and_reject_source[True-vite-build-smoke-v1]",
            "test_real_fixed_profiles_accept_and_reject_source[True-fastapi-contract-v1]",
            "test_real_readonly_input_root_no_credentials_network_or_host_access",
            "test_real_pid_memory_and_cpu_cgroup_limits_are_enforced",
            "test_real_active_container_excludes_a_second_process_from_capacity",
            "test_real_frontend_export_rejects_oversized_output",
            "test_real_logs_deadline_cancellation_and_exact_cleanup",
            "test_real_inflight_interruption_recovers_only_owned_resources[create-crash]",
            "test_real_inflight_interruption_recovers_only_owned_resources[check-crash]",
            "test_real_inflight_interruption_recovers_only_owned_resources[export-crash]",
            "test_real_inflight_interruption_recovers_only_owned_resources[check-cancel]",
            "test_real_inflight_interruption_recovers_only_owned_resources[export-cancel]",
            "test_real_scripted_write_diff_docker_validation_and_native_preview",
        )),
    },
    "projects": {
        "tests.test_room_project_docker::" + name for name in (
            "test_live_isolated_suite_pass_fail_and_no_tests[node]",
            "test_live_isolated_suite_pass_fail_and_no_tests[python]",
            "test_live_project_timeout_is_not_a_pass_and_reclaims_the_worker",
            "test_live_multiple_files_with_skips_or_a_silent_module_are_incomplete[node]",
            "test_live_multiple_files_with_skips_or_a_silent_module_are_incomplete[python]",
            "test_live_python_http_confirmation_and_receipt",
            "test_live_large_split_from_import_to_manual_delivery",
        )
    },
    "delivery": {"tests.test_delivery_comparison::test_delivery_matrix"},
    "adaptive": {"tests.test_adaptive_comparison::test_adaptive_matrix"},
}
GROUPS = {"docker": ("fixed", "projects"), "scheduling": ("delivery", "adaptive")}
SELECTORS = {
    "fixed": ("scripts/sandbox.sh", "verify"),
    "projects": ("scripts/test-api.sh", "tests/test_room_project_docker.py"),
    "delivery": ("scripts/test-api.sh", "tests/test_delivery_comparison.py::test_delivery_matrix"),
    "adaptive": ("scripts/test-api.sh", "tests/test_adaptive_comparison.py::test_adaptive_matrix"),
}


def environment(suite, directory):
    # Only the Docker checks may receive the operator's prepared image bindings.
    keep = {"AGENTHUB_VALIDATION_BROWSER_CHANNEL"}
    if suite in GROUPS["docker"]:
        keep.update({"AGENTHUB_VALIDATION_DOCKER_CONTEXT", "AGENTHUB_VALIDATION_FRONTEND_IMAGE_ID",
                     "AGENTHUB_VALIDATION_BACKEND_IMAGE_ID"})
    env = {k: v for k, v in os.environ.items() if (k in keep or not k.upper().startswith("AGENTHUB_"))
           and k.upper() not in {"PYTEST_ADDOPTS", "PYTEST_PLUGINS", "GITHUB_STEP_SUMMARY"}}
    env.update(AGENTHUB_PYTEST_TEMP_ROOT=directory.as_posix(), AGENTHUB_LLM_PLANNER_ENABLED="false",
               AGENTHUB_LLM_PLANNER_PROVIDER="disabled", AGENTHUB_PROJECT_TESTS_ENABLED="false",
               AGENTHUB_VALIDATION_BACKEND="native", PYTHONDONTWRITEBYTECODE="1")
    if suite == "fixed":
        env["AGENTHUB_VALIDATION_BACKEND"] = "docker"
    elif suite == "projects":
        env.update(AGENTHUB_PROJECT_TESTS_ENABLED="true", AGENTHUB_TEST_PROJECT_DOCKER="1")
    elif suite == "delivery":
        env.update(AGENTHUB_COMPARE="fixture", AGENTHUB_COMPARE_CASES="4")
    elif suite == "adaptive":
        env["AGENTHUB_ADAPTIVE_TRIAL"] = "fixture"
    return env


def verify_junit(suite, root):
    found = Counter()
    for case in root.iter("testcase"):
        node = case.attrib["classname"] + "::" + case.attrib["name"]
        require(not any(case.find(tag) is not None for tag in ("skipped", "error", "failure")),
                f"{suite}: required test did not pass")
        found[node] += 1
    require(found == Counter(EXPECTED[suite]), f"{suite}: missing, repeated or unexpected test")
    return len(found) - found[CONTROL]


def require_fixture_rows(suite, rows):
    require(len(rows) == {"delivery": 16, "adaptive": 18}[suite], "Incomplete experiment")
    require(all(r["source"] == "fixture" and r["passed"] is True and r["tokens"] is None
                and all(t is None for t in r["usage"]) for r in rows), "Invalid offline result")


def run_suite(suite):
    # Windows CreateProcess may pick System32's WSL launcher before Git Bash.
    bash = shutil.which("bash")
    require(bash is not None, "Bash is required to run the isolated test harness")
    # Both comparison tests create the same filenames. Each invocation owns a
    # fresh test root, including its Git samples, database, logs and JUnit file.
    with tempfile.TemporaryDirectory(prefix="ahq-") as temp:
        base = Path(temp).resolve()
        subprocess.run([bash, *SELECTORS[suite], "-p", "no:cacheprovider", "--tb=short", "--show-capture=no"],
                       cwd=ROOT, env=environment(suite, base), check=True)
        report, = base.glob("agenthub-pytest-api.*/results.xml")
        count = verify_junit(suite, ET.parse(report).getroot())
        if suite in GROUPS["scheduling"]:
            rows = json.loads((report.parent / "comparison.json").read_text(encoding="utf8"))["rows"]
            require_fixture_rows(suite, rows)
            if suite == "adaptive":
                audited = verify_adaptive.audit(report.parent)
            else:
                audited = verify_delivery.audit(report.parent, fixture=True)
            for mode, stats in sorted(audited["groups"].items()):
                print(f"{suite}/{mode}: {stats['finalPass']}/{stats['total']} passed, "
                      f"{stats['attempts']} simulated turns")
            print(f"{suite}: verified {len(rows)} offline cells against their databases", flush=True)
        return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=GROUPS)
    group = parser.parse_args().group
    total = sum(run_suite(suite) for suite in GROUPS[group])
    if group == "docker":
        summary = f"Docker 专项通过 {total}/24 项。固定容器 17 项，受管项目 7 项。另核验 1 项原生对照。"
    else:
        summary = f"离线调度通过 {total}/2 项。四种协作模式 16/16，自适应调度 18/18。使用模拟提供方。"
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf8") as output:
            print(summary, file=output)


if __name__ == "__main__":
    main()
