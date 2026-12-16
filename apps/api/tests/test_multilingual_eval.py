"""The default suite audits frozen evidence without starting Docker, a browser or a CLI."""
from copy import deepcopy
import json
import subprocess
import sys

import pytest

from benchmarks.multilingual_eval import (ARCHIVE, BASE, PYTHON, audit, catalog, digest, files,
                                         grade, matches, read, validate)
from benchmarks import multilingual_trial as trial


@pytest.fixture(scope="module")
def corpus():
    return catalog()


def test_versioned_controls_and_strata(corpus):
    cases, _ = corpus
    summary = audit(cases, read(ARCHIVE/"controls.json"))
    groups = summary["languages"].values()
    assert summary["repos"] == 6
    assert sum(g["fixed"] for g in groups) == 180
    assert sum(g["reproduced"] for g in groups) == 89
    assert sum(g["preserved"] for g in groups) == 91
    assert sum(g["crossFile"] for g in groups) == 4
    assert not {row["fix"] for row in cases} & {
        read(BASE.parent/"coding-v3"/(task["id"]+".json"))["fix"]
        for task in read(BASE.parent/"coding-v3/tasks.json")}


def test_source_expected_value_and_license_drift():
    data, tasks = read(BASE/"sources.json"), read(BASE/"tasks.json")
    modified = deepcopy(tasks)
    modified[0]["checks"][0][1] = ["unexpected"]
    with pytest.raises(ValueError):
        validate(data, modified)
    for key in (data["sources"][0]["license"], next(iter(data["sources"][0]["base"].values()))):
        altered = deepcopy(data)
        altered["blobs"][key] += "!"
        with pytest.raises(ValueError):
            validate(altered, tasks)
    data["sources"][0]["base"]["../outside.py"] = key
    with pytest.raises(ValueError):
        validate(data, tasks)


def test_invalid_controls_and_partial_results(corpus):
    cases, _ = corpus
    receipt = read(ARCHIVE/"controls.json")
    for field, value in (("before", [True]*6), ("before", [False]*6), ("after", [1]*6),
                         ("after", [True]*5), ("after", [False]*6), ("id", "t02")):
        bad = deepcopy(receipt)
        bad["rows"][0][field] = value
        with pytest.raises(ValueError):
            audit(cases, bad)
    with pytest.raises(ValueError):
        grade(cases[0], [{"value": 1}])
    assert not matches([1, 2], [True, 2])
    assert not matches(False, 0)
    assert matches([1.0, None], [1, None])


def test_all_exports_are_blind_and_never_overwrite(tmp_path, corpus):
    cases, blobs = corpus
    for case in cases:
        work = tmp_path/case["id"]
        trial.export(case, blobs, work)
        assert trial.snapshot(case, blobs, work) == files(case, blobs)
        prompt = (work/"TASK.md").read_text(encoding="utf8")
        assert case["symptom"] in prompt and case["hint"] not in prompt and case["fix"] not in prompt
        assert not any(p in prompt for p in case["patch"])
        with pytest.raises(FileExistsError):
            trial.export(case, blobs, work)


def test_scope_and_prompt_are_checked_before_scoring(tmp_path, corpus):
    cases, blobs = corpus
    case = cases[12]
    for k, name in enumerate(("TASK.md", "LICENSE", "extra.js")):
        folder = tmp_path/str(k)
        trial.export(case, blobs, folder)
        (folder/name).write_text("changed", encoding="utf8")
        with pytest.raises(ValueError):
            trial.snapshot(case, blobs, folder)


def test_repair_progression_and_duplicate_rejection(tmp_path, monkeypatch, corpus):
    cases, blobs = corpus
    case = cases[18]
    assert case["id"] == "t09"
    baseline = read(ARCHIVE/"controls.json")["rows"][18]["before"]
    folder = tmp_path/"demo"
    trial.export(case, blobs, folder)
    path = folder/next(iter(case["patch"]))
    feedback = []
    with pytest.raises(ValueError, match="Invalid patch"):
        trial.score(case, blobs, baseline, folder)
    for n in range(3):
        with path.open("a", encoding="utf8") as f:
            f.write("// change\n")
        observations = [{"value": result} if ok or n == 2 else {"error": True}
                        for ok, (_, result) in zip(baseline, case["checks"], strict=True)]
        monkeypatch.setattr(trial, "run", lambda jobs: [observations])
        feedback.append(trial.score(case, blobs, baseline, folder)["feedback"])
        with pytest.raises(ValueError):
            trial.score(case, blobs, baseline, folder)
    assert feedback == [case["category"], case["hint"], None]
    ledger = folder.with_name("demo.receipts")
    receipts = [read(ledger/f"{i}.json") for i in range(1, 4)]
    assert receipts[2]["previous"] == digest(receipts[1])
    receipts[0]["feedback"] = "tampered"
    (ledger/"1.json").write_text(json.dumps(receipts[0]), encoding="utf8")
    with pytest.raises(ValueError, match="Changed evidence"):
        trial.score(case, blobs, baseline, folder)


def test_regression_hint_and_stop(corpus):
    cases, _ = corpus
    case = cases[0]
    checks = [True]*5+[False]
    prior = [False]+[True]*5
    assert trial.next_hint(case, checks, 1, prior) == "已有行为回退"
    assert trial.next_hint(case, checks, 3, prior) is None
    assert trial.next_hint(case, [True]*6, 1, prior) is None
    previous = trial.attempt(case, prior, [], "a"*64, sorted(case["patch"]), [True]*6)
    with pytest.raises(ValueError):
        trial.attempt(case, prior, [previous], "b"*64, sorted(case["patch"]), checks)


def test_host_python_refuses_non_control_data():
    result = subprocess.run([sys.executable, "-I", "-S", str(PYTHON)], input=b"[]",
                            capture_output=True, timeout=10)
    assert result.returncode != 0 and b"restricted" in result.stderr


def test_python_candidate_never_falls_back_to_host(monkeypatch, corpus, tmp_path):
    cases, blobs = corpus
    case = cases[8]
    baseline = read(ARCHIVE/"controls.json")["rows"][8]["before"]
    work = tmp_path/"capacity"
    trial.export(case, blobs, work)
    path = next(iter(case["patch"]))
    (work/path).write_bytes(blobs[case["patch"][path]].encode())
    monkeypatch.delenv("AGENTHUB_EVAL_PYTHON_IMAGE", raising=False)
    monkeypatch.setattr(trial, "run", lambda *_: pytest.fail("host fallback"))
    with pytest.raises(ValueError, match="immutable"):
        trial.score(case, blobs, baseline, work)
    assert not work.with_name("capacity.receipts").exists()


def test_container_flags_are_fixed(monkeypatch):
    from benchmarks.multilingual_container import isolated
    image = "sha256:" + "e"*64
    calls = []

    def fake(args, **kwargs):
        calls.append(args)
        if "inspect" in args:
            config = {"Labels": {"io.agenthub.validation.profile": "fastapi-contract-v1"}}
            output = json.dumps([{"Id": image, "Os": "linux", "Config": config}])
        else:
            assert b"candidate-code" in kwargs["input"]
            assert not any("candidate-code" in arg for arg in args)
            output = "[[]]"
        return subprocess.CompletedProcess(args, 0, stdout=output.encode())

    monkeypatch.setattr(subprocess, "run", fake)
    with pytest.raises(ValueError):
        isolated([], "python:latest")
    assert not calls
    isolated([{"files": {"a.py": "candidate-code"}}], image)
    assert len(calls) == 2
    assert {"--network=none", "--pull=never", "--read-only", "--user=10001:10001",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--rm"} <= set(calls[1])
    assert not any(arg.startswith(("--volume", "--mount", "-v")) for arg in calls[1])


def test_rehearsal_links_each_round_to_a_reproducible_patch(corpus):
    cases, blobs = corpus
    evidence = read(ARCHIVE/"rehearsal.json")
    assert evidence["source"] == "offline-fixture"
    for language, case, results in (("ts", cases[18], [4, 5, 6]), ("py", cases[8], [6])):
        history = evidence[language]
        candidate = files(case, blobs)
        for i, (record, count) in enumerate(zip(history, results, strict=True)):
            if language == "ts":
                path = "src/map/reduce.ts" if i == 0 else "src/set/reduce.ts"
                raw = blobs[case["patch"][path]]
                if i == 1:
                    raw = raw.replace("arguments.length >= 3", "initialValue !== undefined")
                candidate[path] = raw
            else:
                path = "boltons/strutils.py"
                candidate[path] = candidate[path].replace("if abs_bytes <= next_size:", "if next_size > abs_bytes:")
            assert record["candidate"] == digest(candidate) and record["id"] == case["id"]
            assert record["previous"] == (digest(history[i-1]) if i else None)
            assert record["turn"] == i+1 and sum(record["checks"]) == count
            assert record["passed"] == (count == 6)
