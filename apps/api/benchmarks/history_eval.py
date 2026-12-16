"""History benchmark policy. Source fixtures are lossless Git blob snapshots."""
from pathlib import PurePosixPath
import re

from benchmarks.coding_eval import API, PROVIDERS, digest, read, require
from benchmarks.history_sources import BASE, UPSTREAM, oid

VERSION = "coding-v3"
ARCHIVE = API.parents[1] / "openspec/changes/agenthub-coding-v3"
PREFIX = "apps/demo/src/library/"


def plan(cases):
    return [(c["id"], p) for i,c in enumerate(cases)
            for p in (PROVIDERS if i%2 == 0 else PROVIDERS[::-1])]


def destination(name):
    return PREFIX + name.removeprefix("src/")


def validate(cases):
    require([c["id"] for c in cases] == list(UPSTREAM), "Unexpected task order")
    require(len({c["symptom"] for c in cases}) == len(cases), "Duplicate symptoms")
    for c in cases:
        require((c["repo"],c["fix"]) == UPSTREAM[c["id"]], "Wrong revision")
        require(re.fullmatch("[a-f0-9]{40}",c["parent"]) and c["parent"] != c["fix"], "Bad parent")
        require(c["license"] and oid(c["license"]) == c["licenseBlob"], "Missing notice")
        require(c["after"] and set(c["after"]) <= set(c["before"]), "Invalid fix scope")
        for field, rev in (("before","parent"), ("after","fix")):
            group = c[field]
            require(c["blobs"][c[rev]] == {p:oid(v) for p,v in group.items()}, "Changed Git blob")
            for path in group:
                require(re.fullmatch(r"src/(?:[\w-]+/)*[\w-]+\.js",path), "Unexpected source path")
                require(PurePosixPath(path).name not in c["symptom"], "Location leaked")
        require(all(c["before"][p]!=v for p,v in c["after"].items()), "Ineffective fix")
        require(len(c["checks"])==len({digest(x) for _,x,_ in c["checks"]})==12, "Invalid test count")
        require({label for label,_,_ in c["checks"]}==set(c["hints"]), "Unmapped feedback")


def catalog():
    cases = []
    for task in read(BASE/"tasks.json"):
        key = task["id"]
        require(key in UPSTREAM, "Unknown id")
        pair = read(BASE/(key+".json"))
        require(key == pair["id"], "Mismatched source")
        cases.append(dict(pair,**task))
    validate(cases)
    key = digest([cases,plan(cases)])
    require(read(BASE/"manifest.json")==dict(version=VERSION,bugs=4,checks=48,sha256=key), "History dataset drift")
    return cases,key


def complete(row):
    return (row["eligible"] is True and row["build"] is True and len(row["checks"])==12
            and all(type(v) is bool for v in row["checks"]))


def passed(row):
    return complete(row) and all(row["checks"])


def allowed_next(row):
    return row["turn"] in (1,2) and complete(row) and not all(row["checks"])


def feedback(case,row):
    require(allowed_next(row), "Feedback unavailable")
    categories = list(dict.fromkeys(item[0] for item,ok in zip(case["checks"],row["checks"],strict=True) if not ok))
    return " / ".join(categories if row["turn"]==1 else [case["hints"][k] for k in categories])


def locations(c, files):
    expected = {destination(path) for path in c["after"]}
    return dict(hit=bool(expected.intersection(files)), exact=expected==set(files))
