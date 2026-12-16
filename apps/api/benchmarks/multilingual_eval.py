"""Offline multilingual repair controls. Providers are never launched by this module."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from app.process_environment import project_process_env
from benchmarks.coding_eval import API, digest, read, require
from benchmarks.history_sources import oid
from benchmarks.multilingual_sources import BASE, PINS, REPOS

VERSION = "coding-v4"
ROOT = API.parents[1]
ARCHIVE = ROOT / "openspec/changes/agenthub-coding-v4"
PYTHON = ROOT / "scripts/multilingual-python.py"
BROWSER = ROOT / "scripts/multilingual-check.mjs"
SOURCE_KEY = "ff87536a1061862fd9e0623dad753eb853190eaf96fcddbc709b5730addf7164"
TASK_KEY = "fb089d482bb2015a86801934f6292108e7f8d3e6aeab92717b6e39504b72ba7b"


def validate(data, tasks):
    sources, blobs = data["sources"], data["blobs"]
    require(len(sources) == len(tasks) == len({r["fix"] for r in sources}) == 30, "Expected 30 fixes")
    require(len({t["symptom"] for t in tasks}) == 30, "Duplicated symptom")
    require(Counter(r["language"] for r in sources) == {"py": 10, "ts": 10, "js": 10}, "Language drift")
    used = set()
    for (name, code, short, level), src, task in zip(PINS, sources, tasks, strict=True):
        repo, lang, _ = REPOS[code]
        require(src["repo"] == repo and src["language"] == lang and src["level"] == level
                and src["id"] == task["id"] == name and src["fix"].startswith(short), "Wrong pin")
        require(all(re.fullmatch("[a-f0-9]{40}", src[k]) for k in ("parent", "fix"))
                and src["parent"] != src["fix"], "Revision mismatch")
        require(src["patch"] and src["patch"].keys() < src["base"].keys(), "Bad patch scope")
        for path, key in src["base"].items():
            require(re.fullmatch(r"(?:[a-zA-Z0-9_-]+/)+[a-zA-Z0-9_-]+\."+lang, path), "Unsafe file")
            require(path.split("/")[-1] not in task["symptom"], "Path hint")
            require(path not in src["patch"] or src["patch"][path] != key, "Empty patch")
        used.update([src["license"], *src["base"].values(), *src["patch"].values()])
        require(len(task["checks"]) == len({digest(x) for x, _ in task["checks"]}) == 6, "Duplicate input")
        require(task["hint"] and task["category"] and task["title"], "Missing feedback")
    require(used == set(blobs) and all(text and oid(text) == key for key, text in blobs.items()), "Bad blob")
    require(digest(data) == SOURCE_KEY and digest(tasks) == TASK_KEY, "Corpus drift")


def catalog():
    data, tasks = read(BASE/"sources.json"), read(BASE/"tasks.json")
    validate(data, tasks)
    return [dict(t, **s) for t, s in zip(tasks, data["sources"], strict=True)], data["blobs"]


def signature():
    return digest([VERSION, SOURCE_KEY, TASK_KEY, *[path.read_text(encoding="utf8")
                   for path in (Path(__file__), PYTHON, BROWSER, API/"benchmarks/multilingual_sources.py")]])


def files(case, blobs, fixed=False):
    keys = case["base"] | (case["patch"] if fixed else {})
    return {name: blobs[key] for name, key in keys.items()}


def job(case, sources):
    return dict(id=case["id"], files=sources, inputs=[x for x, _ in case["checks"]])


def run(jobs, python_controls=False):
    env = {k: v for k, v in project_process_env().items()
           if not k.upper().startswith(("VITE_", "NEXT_PUBLIC_", "PUBLIC_"))}
    if os.getenv("AGENTHUB_VALIDATION_BROWSER_CHANNEL"):
        env["AGENTHUB_VALIDATION_BROWSER_CHANNEL"] = os.environ["AGENTHUB_VALIDATION_BROWSER_CHANNEL"]
    command = [sys.executable, "-I", "-S", str(PYTHON)] if python_controls else ["node", str(BROWSER)]
    result = subprocess.run(command, cwd=ROOT, env=env, timeout=90 if len(jobs) > 1 else 20,
                            input=json.dumps(jobs).encode(), capture_output=True)
    require(result.returncode == 0, "Probe execution failed or blocked; no score")
    observations = json.loads(result.stdout)
    require(len(observations) == len(jobs), "Missing observations")
    return observations


def matches(expected, actual):
    # Python booleans compare equal to integers. JSON semantics must distinguish them.
    if type(expected) in (float, int):
        return type(actual) in (float, int) and expected == actual
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(
            matches(x, y) for x, y in zip(expected, actual, strict=True))
    return type(expected) is type(actual) and expected == actual


def grade(case, observations):
    require(len(observations) == 6 and all(isinstance(o, dict) for o in observations), "Partial grade")
    return [set(o) == {"value"} and matches(expected, o["value"])
            for (_, expected), o in zip(case["checks"], observations, strict=True)]


def qualification(cases, blobs):
    policy = signature()
    rows = []
    for python in (True, False):
        group = [c for c in cases if (c["language"] == "py") == python]
        jobs = [job(c, files(c, blobs, fixed)) for c in group for fixed in (False, True)]
        values = run(jobs, python_controls=python)
        for i, c in enumerate(group):
            before, after = (grade(c, values[2*i+j]) for j in (0, 1))
            require(any(before) and not all(before) and all(after), "Bad controls: "+c["id"])
            rows.append(dict(id=c["id"], before=before, after=after))
    require(policy == signature(), "Changed grader")
    return dict(version=VERSION, sources=SOURCE_KEY, tasks=TASK_KEY, policy=policy, rows=rows)


def audit(cases, receipt):
    require(receipt["version"] == VERSION and receipt["policy"] == signature()
            and receipt["sources"] == SOURCE_KEY and receipt["tasks"] == TASK_KEY, "Stale controls")
    stats = {}
    for case, row in zip(cases, receipt["rows"], strict=True):
        bad, good = row["before"], row["after"]
        require(case["id"] == row["id"] and len(bad) == len(good) == 6
                and all(type(v) is bool for v in bad+good)
                and any(bad) and not all(bad) and all(good), "Invalid control")
        group = stats.setdefault(case["language"], Counter())
        group.update(tasks=1, reproduced=bad.count(False), preserved=sum(bad), fixed=sum(good),
                     crossFile=int(len(case["patch"]) > 1))
    return dict(version=VERSION, repos=len({c["repo"] for c in cases}),
                levels=Counter(c["level"] for c in cases), languages=stats)


def write(path, data):
    with path.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, sort_keys=True, indent=2)
        stream.write("\n")
