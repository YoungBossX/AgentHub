"""Trusted coding-v2 fixture builder and independent acceptance."""
from contextlib import contextmanager
from pathlib import Path
import threading

from app.automatic_validation import validate_copy
from app.backend_validation import validate_backend_copy
from app.contacts_contract import BOUNDARIES
from app.workflow_acceptance import contacts_acceptance
from benchmarks.coding_grader import grade
from benchmarks.repo_eval import API, BACK, BASE, FRONT, SERIES, expected, paths, require
from test_contacts_feedback_contract import CHINESE_APP, REVIEW_APP
from test_group_auto_execution import group_runtime
from test_parallel_bot_groups import git, prepare


def module(task, i, kind):
    s = task["stages"][i]
    args, result = ("Input","Items") if i == 0 else ("Items","Result")
    header = 'import type { Input, Items, Result } from "./types"\n'
    if i == 1 and task["id"] == "shipment":
        header += 'const initial = new Map([["a",3],["b",2]])\n'
    return header + f'export function {s["fn"]}(x: {args}): {result} {{\n' + s[kind] + "\n}\n"


def solution(task, role):
    files = paths(task)[role]
    if "contract" not in task:
        return {name: module(task, i, "reference") for i, name in enumerate(files)}
    if role == "frontend":
        return {files[0]: CHINESE_APP if task["contract"] == BOUNDARIES else REVIEW_APP}
    text = (API.parents[1] / BACK).read_text(encoding="utf8")
    text = text.replace("contact.email == payload.email","contact.email.casefold() == payload.email.casefold()")
    text = text.replace("    if any(", "    if not payload.name.strip():\n        raise HTTPException(status_code=422)\n    if any(")
    return {BACK:text}


def seed(repo, task):
    src = repo / FRONT
    if "contract" in task:
        service = repo / BACK
        service.parent.mkdir(parents=True)
        (service.parent / "__init__.py").touch()
        backend = (API.parents[1] / BACK).read_text(encoding="utf8")
        ui = (BASE / "contacts.tsx").read_text(encoding="utf8")
        if task["contract"] != BOUNDARIES:
            backend = backend.replace("contact.email == payload.email", "contact.email.casefold() == payload.email.casefold()")
            backend = backend.replace("    if any(", '    if not payload.name.strip(" "):\n        raise HTTPException(status_code=422)\n    if any(')
            ui = ui.replace("    setSaving(true)", "    if (!name.trim()) { setProblem('姓名不能为空白'); return }\n    setSaving(true)")
        (src / "App.tsx").write_bytes(ui.encode())
        service.write_bytes(backend.encode())
    else:
        (src / "types.ts").write_bytes((task["types"]+"\n").encode())
        names = []
        for i,s in enumerate(task["stages"]):
            (src / (s["file"]+".ts")).write_bytes(module(task,i,"starter").encode())
            names.append(f'import {{ {s["fn"]} as step{i} }} from "./{s["file"]}"')
        bridge = '\n'.join(names) + '\nimport type { Input } from "./types"\n'
        bridge += "export const run = (x:Input) => step1(step0(x))\nexport { step0, step1 }\n"
        (src / "pipeline.ts").write_bytes(bridge.encode())
        with (src / "main.tsx").open("ab") as stream:
            stream.write(b'\nimport {step0, step1, run} from "./pipeline"\nObject.assign(window, {codingRules:[step0,step1,run]})\n')
    git(repo,"add","apps")
    git(repo,"commit","-qm","Repository scenario")


@contextmanager
def workspace(directory, task):
    directory.mkdir()
    fixture = group_runtime(directory, directory / "demo")
    db, source = next(fixture)
    try:
        root = prepare(source)
        seed(root, task)
        yield db, root
    finally:
        fixture.close()


def assess(repo, task):
    if "contract" not in task:
        vectors = [[[x,y] for x,y,_ in task["triples"]], task["pairs"], [[x,z] for x,_,z in task["triples"]]]
        result = grade(repo, [{"tests":v} for v in vectors])
        checks = [c for group in result["checks"] for c in group]
        return dict(build=result["build"] and not result["blocked"], count=len(checks),
                    failed=[k for k,v in zip(expected(task),checks) if not v],
                    profile=result["policyDigest"], browser=result["browser"], stages=result["stages"])
    cancel = threading.Event()
    front = validate_copy(repo, cancel)
    back = validate_backend_copy(repo, cancel)
    integrated = contacts_acceptance(repo, cancel, contract=task["contract"])
    checks = integrated.get("checks",[])
    names = [c["id"] for c in checks]
    ok = (front["status"] == back["status"] == "passed" and integrated["status"] in {"passed","failed"}
          and names == expected(task))
    return dict(build=ok, count=len(checks), failed=[c["id"] for c in checks if c["status"]!="passed"],
                profile=integrated.get("policyFingerprint"), browser=integrated.get("browserVersion"),
                stages=[front["status"],back["status"],integrated["status"]])
