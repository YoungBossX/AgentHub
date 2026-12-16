"""Only the existing trusted Vite build and a sandboxed browser see submissions."""
import json
from pathlib import Path
import threading

from app.automatic_validation import run_command, validate_copy
from app.validation_browser import output_fingerprint
from benchmarks.coding_eval import API, require


def seed(source, cases, kind):
    names = []
    for index, case in enumerate(cases):
        name = "rules" if len(cases)==1 else f"rules{index}"
        code = case["signature"] + " {\n  " + case[kind] + "\n}\n"
        (source / (name + ".ts")).write_bytes(code.encode())
        names.append(name)
    imports = "".join(f'import {{solve as {name}}} from "./{name}"\n' for name in names)
    with (source / "main.tsx").open("ab") as stream:
        stream.write(("\n" + imports + "Object.assign(window, {codingRules: [" + ",".join(names) + "]})\n").encode())


def grade(root, cases):
    response = {}

    def runner(argv, cwd, env, cancelled):
        result = run_command(argv, cwd, env, cancelled)
        if "--test" not in argv or result["status"] != "passed":
            return result
        output = Path(env["AGENTHUB_VALIDATION_OUTPUT"])
        before = output_fingerprint(output)
        harness = API.parents[1] / "scripts/coding-eval-check.mjs"
        vectors = json.dumps([c["tests"] for c in cases], ensure_ascii=True)
        browser = run_command([argv[0], str(harness)], cwd, dict(env, AGENTHUB_EVAL_VECTORS=vectors),
                              cancelled, timeout=30)
        require(output_fingerprint(output) == before, "Validation assets changed")
        require(browser["status"]=="passed", "Browser unavailable: " + browser["status"])
        response.update(json.loads(browser["log"]))
        return result

    receipt = validate_copy(root, threading.Event(), runner=runner)
    ok = receipt["status"]=="passed"
    if ok:
        checks = response["checks"]
        require(len(checks)==len(cases) and all(len(g)==6 and all(type(v) is bool for v in g) for g in checks),
                "Invalid browser evidence")
    return dict(build=ok, checks=response.get("checks", []), blocked=response.get("blocked", True),
                browser=response.get("version"), sourceDigest=receipt["sourceFingerprint"],
                policyDigest=receipt["policyFingerprint"],
                stages=[c["status"] for c in receipt["commands"]])
