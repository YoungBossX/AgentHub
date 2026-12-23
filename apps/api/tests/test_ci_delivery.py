"""Check real deployment metadata and exercise the selector without GitHub credentials."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from benchmarks import ci_acceptance as ci
from benchmarks.agent_eval import load_catalog

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def delivery(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import ci_delivery

    return ci_delivery


@pytest.mark.parametrize("changes,mode,publish", [
    (["docs/local-usage.md", "CONTRIBUTING.md"], "docs", False),
    (["README.md"], "site", False),
    (["assets/showcase/desk.png", "index.html"], "site", True),
    (["index.html", "docs/readme.md"], "full", True),
    (["apps/api/app/main.py", "docs/change-log.md"], "full", False),
    ([".github/workflows/pages.yml"], "full", True),
    ([".github/workflows/ci.yml"], "full", True),
    (["scripts/ci_delivery.py"], "full", True),
    ([".github/actions/setup/action.yml"], "full", False),
    (["docs/moved.py", "docs/moved.md"], "full", False),
    (["docs/notes.md\nmalformed.md"], "full", False),
    (["docs/AGENTS.md"], "full", False),
    (["docs/evidence/receipt.md"], "full", False),
    (["docs/superpowers/specs/durable.md"], "full", False),
    (["openspec/changes/example/tasks.md"], "full", False),
    (["unexpected"], "full", False),
    ([], "full", False),
])
def test_exact_affected_set(delivery, changes, mode, publish):
    assert delivery.classify(changes, "push", "V1") == (mode, publish)


def test_uncertain_base_after_cancelled_push_and_dispatch(delivery):
    assert delivery.classify(None, "push", "V1") == ("full", True)
    assert delivery.classify(None, "pull_request", "V1") == ("full", False)
    assert delivery.classify(["README.md"], "workflow_dispatch", "V1") == ("full", False)
    assert delivery.classify([], "workflow_dispatch", "V1", True) == ("full", True)
    for branch in ["dev", "main", "v1", "test"]:
        assert not delivery.classify(["index.html"], "push", branch)[1]
        assert not delivery.classify([], "workflow_dispatch", branch, True)[1]
    assert not delivery.classify(["index.html"], "pull_request", "V1", True)[1]


def test_plan_does_not_trust_a_document_after_an_unverified_push(delivery, monkeypatch, tmp_path):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    output = tmp_path / "workflow_output"
    env = dict(GITHUB_EVENT_NAME="push", GITHUB_REF_NAME="V1", BASE_SHA="a" * 40,
               GITHUB_SHA=head, GITHUB_OUTPUT=str(output), GITHUB_STEP_SUMMARY=str(tmp_path / "summary"))
    monkeypatch.setattr(delivery, "changes", lambda *args: ["docs/local-usage.md"])
    for green in ["", "b" * 40, env["BASE_SHA"]]:
        delivery.plan(dict(env, GREEN_SHA=green))
    assert output.read_text().splitlines() == [
        "mode=full", "publish=true", "mode=full", "publish=true", "mode=docs", "publish=false",
    ]
    with pytest.raises(ValueError, match="Checkout"):
        delivery.plan(dict(env, GITHUB_SHA="c" * 40))


def test_full_fallback_does_not_skip_the_actual_change_log_check(delivery, monkeypatch, tmp_path):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    monkeypatch.setattr(delivery, "changes", lambda *args: ["scripts/example.py"])
    with pytest.raises(ValueError, match="change-log"):
        delivery.plan(dict(GITHUB_SHA=head, GITHUB_EVENT_NAME="push", GITHUB_REF_NAME="V1",
                           BASE_SHA="a" * 40, GREEN_SHA="", GITHUB_OUTPUT=str(tmp_path / "output"),
                           GITHUB_STEP_SUMMARY=str(tmp_path / "summary")))
    assert not (tmp_path / "output").exists()


def test_pages_pack_is_closed_and_never_reuses_a_directory(delivery, tmp_path):
    bundle = tmp_path / "public"
    delivery.package(ROOT, bundle)
    names = {p.relative_to(bundle).as_posix() for p in bundle.rglob("*") if p.is_file()}
    assert names == delivery.PUBLIC and len(names) == 11
    assert (bundle / "index.html").read_bytes() == (ROOT / "index.html").read_bytes()
    with pytest.raises(FileExistsError):
        delivery.package(ROOT, bundle)
    (bundle / "index.html").write_text('<img src="private.png">')
    with pytest.raises(ValueError, match="assets"):
        delivery.package(bundle, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def test_pages_does_not_follow_symlinked_parents(delivery, tmp_path, monkeypatch):
    # No elevated symlink creation privileges required on Windows.
    actual = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda p: p == ROOT / "assets" or actual(p))
    with pytest.raises(ValueError):
        delivery.package(ROOT, tmp_path / "invalid")


def test_ci_groups_are_disjoint_complete_and_keep_the_eval_and_browser_gates():
    catalog, _ = load_catalog()
    frozen = {row["node"].split("::")[0] for row in catalog["regression"]}
    frozen.add("tests/test_room_browser.py")
    paths = {p.relative_to(ROOT / "apps/api").as_posix() for p in Path(__file__).parent.rglob("test_*.py")}
    paths.add("tests/a_new_directory/test_unknown.py")
    groups = {key: {p for p in paths if ci.group_for(p, frozen) == key} for key in ci.GROUPS}
    assert set(groups) == {"acceptance", "collaboration", "core"}
    assert all(groups.values()) and set.union(*groups.values()) == paths
    assert sum(map(len, groups.values())) == len(paths)
    assert frozen <= groups["acceptance"]
    assert "tests/test_room_incremental.py" in groups["collaboration"]
    assert "tests/a_new_directory/test_unknown.py" in groups["core"]


def workflow(name):
    return yaml.load((ROOT / ".github/workflows" / name).read_text("utf8"), Loader=yaml.BaseLoader)


@pytest.mark.parametrize("job,channel", [("checks", "chrome"), ("api", "chrome"), ("windows", "msedge")])
def test_every_api_runner_probes_its_own_browser_before_testing(job, channel):
    config = workflow("ci.yml")["jobs"][job]
    assert config["env"]["AGENTHUB_VALIDATION_BROWSER_CHANNEL"] == channel
    steps = config["steps"]
    [setup] = [i for i, step in enumerate(steps) if step.get("uses") == "./.github/actions/setup"]
    [probe] = [i for i, step in enumerate(steps) if step.get("run") == "node scripts/ci-browser-probe.mjs"]
    first_test = next(i for i, step in enumerate(steps) if "scripts/test-api.sh" in step.get("run", ""))
    assert setup < probe < first_test
    assert steps[probe]["timeout-minutes"] == "3"
    assert not {"if", "continue-on-error", "env"}.intersection(steps[probe])


def test_required_jobs_and_publish_permissions():
    cfg = workflow("ci.yml")
    assert set(cfg["on"]["push"]["branches"]) == {"V1", "main", "dev"}
    assert {"pull_request", "workflow_dispatch"} <= cfg["on"].keys()
    assert cfg["permissions"] == {"contents": "read"}
    jobs = cfg["jobs"]
    assert set(jobs["api"]["strategy"]["matrix"]["group"]) == {"collaboration", "core"}
    assert set(jobs["gate"]["needs"]) == {"plan", "checks", "api", "windows"}
    assert "always()" in jobs["gate"]["if"]
    assert "needs.gate.result == 'success'" in jobs["pages"]["if"]
    assert set(jobs["pages"]["needs"]) == {"plan", "gate"}
    assert jobs["pages"]["uses"] == "./.github/workflows/pages.yml"
    for job in ["plan", "checks", "api", "windows", "gate"]:
        assert "write" not in jobs[job].get("permissions", {}).values()
    pages = workflow("pages.yml")
    assert set(pages["on"]) == {"workflow_call"}
    assert pages["jobs"]["package"]["permissions"] == {"contents": "read"}
    deploy = pages["jobs"]["deploy"]
    assert deploy["needs"] == "package" and deploy["environment"]["name"] == "github-pages"
    assert "refs/heads/V1" in pages["jobs"]["package"]["if"]
    assert "git/ref/heads/V1" in deploy["steps"][0]["run"]
    assert "GITHUB_SHA" in deploy["steps"][0]["run"]
    assert set(workflow("container-validation.yml")["on"]) == {"workflow_dispatch"}


def test_extended_qualification_is_manual_only_and_independent_of_pages():
    manual = workflow("container-validation.yml")
    assert manual["permissions"] == {"contents": "read"}
    selection = manual["on"]["workflow_dispatch"]["inputs"]["suite"]
    assert selection["options"] == ["all", "docker", "scheduling"] and selection["default"] == "all"
    assert set(manual["jobs"]) == {"qualify", "scheduling"}
    for key, suite in (("qualify", "docker"), ("scheduling", "scheduling")):
        job = manual["jobs"][key]
        assert job["if"] == f"inputs.suite == 'all' || inputs.suite == '{suite}'"
        assert not {"needs", "permissions", "continue-on-error"}.intersection(job)
        commands = [step.get("run", "") for step in job["steps"]]
        assert commands[-1] == f"bash scripts/qualify-ci.sh {suite}"
        assert all("continue-on-error" not in step and "if" not in step for step in job["steps"])
        if suite == "docker":
            assert commands.index("node scripts/ci-browser-probe.mjs") < commands.index("pnpm sandbox:doctor")
        else:
            assert not any("sandbox:" in command for command in commands)
    for name in ("ci.yml", "pages.yml"):
        ordinary = (ROOT / ".github/workflows" / name).read_text("utf8")
        for text in ("container-validation.yml", "qualify-ci.sh", "AGENTHUB_TEST_CONTAINER_VALIDATION",
                     "AGENTHUB_TEST_PROJECT_DOCKER", "AGENTHUB_COMPARE", "AGENTHUB_ADAPTIVE_TRIAL"):
            assert text not in ordinary


def test_gate_script_rejects_skipped_cancelled_and_failed_prerequisites():
    [gate] = workflow("ci.yml")["jobs"]["gate"]["steps"]
    for mode, checks, api, windows, plan, passed in [
        ("docs", "skipped", "skipped", "skipped", "success", True),
        ("site", "success", "skipped", "skipped", "success", True),
        ("full", "success", "success", "success", "success", True),
        ("full", "success", "skipped", "success", "success", False),
        ("full", "success", "success", "failure", "success", False),
        ("site", "cancelled", "skipped", "skipped", "success", False),
        ("docs", "skipped", "skipped", "skipped", "failure", False),
    ]:
        env = dict(os.environ, MODE=mode, CHECKS=checks, API=api, WINDOWS=windows,
                   PLAN=plan, GITHUB_SHA="fixture", GITHUB_STEP_SUMMARY="/dev/null")
        result = subprocess.run([shutil.which("bash"), "-e", "-c", gate["run"]], env=env, timeout=10)
        assert (result.returncode == 0) is passed


def test_pinned_actions_and_cache_inputs():
    for path in (ROOT / ".github").rglob("*.yml"):
        content = path.read_text("utf8")
        for ref in re.findall(r"uses:\s*(\S+)", content):
            assert ref.startswith("./") or re.fullmatch(r"[\w./-]+@[a-f0-9]{40}", ref), ref
    setup = (ROOT / ".github/actions/setup/action.yml").read_text("utf8")
    for token in ("apps/api/requirements.txt", "cache: pip", "cache: pnpm", "--frozen-lockfile"):
        assert token in setup
