"""Operator-only calibration. No model process can be started here."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from benchmarks.repo_eval import API, BASE, VERSION, catalog, digest, expected, paths, require
from repo_fixtures import assess, solution, workspace
from test_parallel_bot_groups import git


def policy():
    root = API.parents[1]
    files = [Path(__file__), Path(__file__).with_name("repo_fixtures.py"), BASE / "contacts.tsx",
             API / "tests/test_contacts_feedback_contract.py", API / "benchmarks/repo_eval.py",
             API / "benchmarks/coding_grader.py", root / "scripts/coding-eval-check.mjs",
             root / "scripts/workflow-contacts-check.mjs", root / "scripts/workflow-api-bridge.py"]
    return digest([f.read_text(encoding="utf8") for f in files])


def write(path, data):
    with path.open("x", encoding="utf8") as stream:
        json.dump(data, stream, sort_keys=True, indent=2)


def check(output, task):
    folder = output / task["id"]
    with workspace(folder, task) as (_, root):
        tree = git(root,"rev-parse","HEAD^{tree}")
        before = assess(root,task)
        for role in paths(task):
            for name,data in solution(task,role).items():
                (root / name).write_bytes(data.encode())
        after = assess(root,task)
        row = dict(id=task["id"], tree=tree, starter=before, reference=after)
        write(folder / "control.json",row)
        print("CONTROL", task["id"], before["stages"], before["failed"], after,flush=True)
        require(before["count"] == after["count"] == len(expected(task)), "Missing checks")
        require(before["failed"] and after["build"] and not after["failed"], task["id"])
        require(before["profile"] == after["profile"] and before["browser"] == after["browser"], "Policy drift")
        return row


def test_controls(tmp_path_factory):
    output = tmp_path_factory.getbasetemp().parent
    tasks,key = catalog()
    signature = policy()
    print("CONTROLS", output, flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda t: check(output,t), tasks))
    require(policy()==signature, "Controls changed")
    write(output / "controls.json",dict(version=VERSION,digest=key,policy=signature,rows=rows))
