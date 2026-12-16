"""Frozen coding-v2 trial design, independent of native provider execution."""
from pathlib import Path

from app.contacts_contract import BOUNDARIES, REVIEW, check_ids
from benchmarks.coding_eval import API, PROVIDERS, digest, read, require

VERSION = "coding-v2"
BASE = API / "evals" / VERSION
ARCHIVE = API.parents[1] / "openspec/changes/agenthub-coding-v2"
FRONT = "apps/demo/src/"
BACK = "apps/demo-api/app/main.py"
SERIES = ("first", "second", "flow")


def validate(tasks):
    require(len(tasks) == 6 and [t.get("contract") for t in tasks] == [None]*4 + [BOUNDARIES, REVIEW],
            "Unexpected repository cohorts")
    for field in ("id", "prompt"):
        require(len({t[field].strip().casefold() for t in tasks}) == 6, "Duplicate " + field)
    for task in tasks[:4]:
        require(len(task["stages"]) == 2 and len(set(paths(task)["frontend"])) == 2, "Missing stage")
        for stage in task["stages"]:
            require(stage["file"].isidentifier() and stage["fn"].isidentifier()
                    and stage["starter"] != stage["reference"], "Invalid module")
        for key, size in (("triples",3), ("pairs",2)):
            group = task[key]
            require(len(group) == len({digest(v[0]) for v in group}) == 6
                    and all(len(v) == size for v in group), "Invalid vectors")


def cells(tasks):
    singles = [(t["id"], {"frontend": p}) for i, t in enumerate(tasks[:4])
               for p in (PROVIDERS if i%2 == 0 else PROVIDERS[::-1])]
    return singles + [(t["id"], {"backend": PROVIDERS[i], "frontend": PROVIDERS[1-i]})
                      for i, t in enumerate(tasks[4:])]


def catalog():
    tasks = read(BASE / "cases.json")
    validate(tasks)
    key = digest([tasks, cells(tasks), [expected(t) for t in tasks]])
    require(read(BASE / "manifest.json") == dict(version=VERSION, tasks=6, cells=10, sha256=key), "Catalog drift")
    return tasks, key


def paths(task):
    if "contract" in task:
        return {"backend":[BACK], "frontend":[FRONT+"App.tsx"]}
    return {"frontend":[FRONT + s["file"] + ".ts" for s in task["stages"]]}


def expected(task):
    if "contract" in task:
        return check_ids(task["contract"])
    return [f"{s}.{i}" for s in SERIES for i in range(1,7)]


def valid_behavior(task, row):
    names = expected(task)
    return (row["eligible"] is True and row["build"] is True and row["count"] == len(names)
            and len(set(row["failed"])) == len(row["failed"]) and set(row["failed"]) <= set(names))


def passed(task, row):
    return valid_behavior(task, row) and not row["failed"]


def repair_roles(task, row):
    if row["round"] != 1 or not valid_behavior(task,row) or not row["failed"]:
        return []
    if "contract" not in task:
        return ["frontend"]
    roles = set()
    for name in row["failed"]:
        edge = name.split(".")[-1]
        if name.startswith("api.") or edge in ("case_insensitive_duplicate","same_local_distinct_domain","persist"):
            roles.add("backend")
        elif edge in ("create","duplicate","initial"):
            roles.update(("backend","frontend"))
        else:
            roles.add("frontend")
    return [r for r in ("backend","frontend") if r in roles]


def feedback(task, row):
    if "contract" in task:
        return ", ".join(sorted({name.split(".")[-1] for name in row["failed"]}))
    return ", ".join(s for s in SERIES if any(n.startswith(s+".") for n in row["failed"]))
