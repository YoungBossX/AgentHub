"""Frozen coding-v5 reference observations and fault-isolation controls."""
from collections import Counter
import json
import os
import subprocess

from app.process_environment import project_process_env
from benchmarks.coding_eval import digest, read, require
from benchmarks.compound_sources import BASE, TREE_KEY, trees
from benchmarks.multilingual_eval import ROOT

ARCHIVE = ROOT/"openspec/changes/agenthub-coding-v5"
DRIVER = ROOT/"scripts/compound-check.mjs"
TASK_KEY = "0702cc15186057d93090328c786f9dee5e3062a808b596290e966cd13b1a78ff"
CONTROL_KEY = "1e85f9b089b5fa92f56b2cb024baa75527d6d445402880f7d691f836da6b2b63"
VERSION = "coding-v5"


def catalog():
    repos = trees()
    tasks = read(BASE/"tasks.json")
    require(digest(tasks) == TASK_KEY and len(tasks) == len({c["id"] for c in tasks}) == 12
            and Counter(c["repo"] for c in tasks) == dict.fromkeys(repos, 4), "Task drift")
    for case in tasks:
        faults = case["faults"]
        require(len(faults) == len({f["path"] for f in faults}) == 2, "Need two separate sites")
        for f in faults:
            source = repos[case["repo"]][f["path"]]
            require(source.count(f["clean"]) == f["n"] and f["clean"] != f["broken"]
                    and f["path"].startswith("src/") and f["path"].endswith(".js"), "Bad injection")
    return {c["id"]: c for c in tasks}, repos


def inject(clean, faults):
    result = clean.copy()
    for f in faults:
        path = f["path"]
        result[path] = result[path].replace(f["clean"], f["broken"])
    return result


def variants(case, tasks, repos):
    repo = case["repo"]
    same = [c for c in tasks.values() if c["repo"] == repo]
    other = same[(same.index(case)+1) % len(same)]
    faults = case["faults"]
    clean = repos[repo]
    return dict(start=inject(clean, faults), onlyA=inject(clean, faults[:1]),
                onlyB=inject(clean, faults[1:]), regression=inject(clean, other["faults"][:1]))


def measure(repo, candidates):
    # Never import a candidate into the host. Do not even expose upstream configs to the browser.
    jobs = [dict(repo=repo, sources={k: v for k, v in files.items() if k.startswith("src/") and k.endswith(".js")})
            for files in candidates]
    env = {k: v for k, v in project_process_env().items()
           if not k.upper().startswith(("VITE_", "NEXT_PUBLIC_", "PUBLIC_"))}
    if os.getenv("AGENTHUB_VALIDATION_BROWSER_CHANNEL"):
        env["AGENTHUB_VALIDATION_BROWSER_CHANNEL"] = os.environ["AGENTHUB_VALIDATION_BROWSER_CHANNEL"]
    result = subprocess.run(["node", str(DRIVER)], cwd=ROOT, env=env, capture_output=True,
                            input=json.dumps(jobs).encode(), timeout=20+len(jobs)*4)
    require(result.returncode == 0 and len(result.stdout) <= 2000000, "Probe blocked or incomplete")
    answers = json.loads(result.stdout)
    require(type(answers) is list and len(answers) == len(jobs), "Incomplete observations")
    return answers


def score(reference, observed):
    require(type(observed) is dict and observed.keys() == reference.keys() and len(reference) == 4,
            "Missing probe group")
    result = {}
    for key, expected in reference.items():
        values = observed[key]
        require(type(values) is list and len(values) == len(expected) == 16, "Partial observations")
        result[key] = [digest(v) == digest(e) for v, e in zip(values, expected, strict=True)]
    return result


def signature():
    return digest([VERSION, TREE_KEY, TASK_KEY, DRIVER.read_text(encoding="utf8")])


def qualify(tasks, repos):
    result = dict(version=VERSION, signature=signature(), reference={}, controls={})
    for repo, files in repos.items():
        group = [c for c in tasks.values() if c["repo"] == repo]
        jobs = {(c["id"], kind): tree for c in group for kind, tree in variants(c, tasks, repos).items()}
        reference, *answers = measure(repo, [files, *jobs.values()])
        result["reference"][repo] = reference
        for (key, kind), observed in zip(jobs, answers, strict=True):
            result["controls"].setdefault(key, {})[kind] = score(reference, observed)
    return result


def failed(row):
    return {(key, i) for key, bits in row.items() for i, ok in enumerate(bits) if not ok}


def validate(data, tasks, repos):
    require(data["version"] == VERSION and data["signature"] == signature()
            and data["controls"].keys() == tasks.keys() and data["reference"].keys() == repos.keys(),
            "Wrong release")
    for name, case in tasks.items():
        ref = data["reference"][case["repo"]]
        require(set(ref) == {k for k, c in tasks.items() if c["repo"] == case["repo"]}
                and all(len(v) == 16 for v in ref.values())
                and all(tag not in json.dumps(ref) for tag in ('"exception"', '"unsupported"')), "Bad oracle")
        rows = data["controls"][name]
        require(set(rows) == {"start", "onlyA", "onlyB", "regression"}, "Missing control")
        for row in rows.values():
            require(row.keys() == ref.keys() and all(len(bits) == 16 and all(type(b) is bool for b in bits)
                                                    for bits in row.values()), "Incomplete control")
        start, a, b, reg = [failed(rows[k]) for k in ("start", "onlyA", "onlyB", "regression")]
        require(any(k == name for k, _ in a-b) and any(k == name for k, _ in b-a)
                and start == a | b and len(start) < 64, "Indistinct sites "+name)
        require(reg and all(k != name for k, _ in reg), "Weak regression "+name)
    return dict(tasks=len(tasks), repositories=len(repos), checksPerTask=64, distinctProbes=192,
                failingAtStart=sum(len(failed(c["start"])) for c in data["controls"].values()),
                partialRepairsRejected=2*len(tasks), regressionRepairsRejected=len(tasks))


def audit():
    tasks, repos = catalog()
    data = read(ARCHIVE/"controls.json")
    require(digest(data) == CONTROL_KEY, "Changed controls")
    return tasks, repos, data, validate(data, tasks, repos)
