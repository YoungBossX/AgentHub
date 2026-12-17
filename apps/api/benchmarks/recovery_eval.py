"""Supplemental compatibility checks, independent of the frozen coding-v5 score."""
import json
import os
import subprocess

from app.process_environment import project_process_env
from benchmarks.compound_eval import ARCHIVE, DRIVER, ROOT, digest, measure, read, require, score
from benchmarks.compound_trial import assignment, writable

PROBES = {
    "r07": """
import {precisionRound} from "/src/index.js"
export default {precision:[[1,1],[1,0],[1,-1],[.1,1.1],[.01,.99],[.01,1],[.01,1.01]]
    .map(args=>()=>precisionRound(...args))}
""",
    "r10": """
import {cubehelix,rgb} from "/src/index.js"
const gray = v=>cubehelix(rgb(v,v,v))
const levels = Array.from({length:256},(_,i)=>i)
export default {
    channels:levels.map(v=>()=>{const c=gray(v);return [c.h,c.s,c.l]}),
    hex:levels.map(v=>()=>gray(v).formatHex())
}
""",
}
SIZES = {"r07": {"precision": 7}, "r10": {"channels": 256, "hex": 256}}


def differences(name, clean, candidate):
    if name not in PROBES:
        return {}
    # Keep the frozen driver's sandbox and number encoding. Only trusted probe text
    # enters the program. Candidate modules travel as data on stdin as in coding-v5.
    driver = DRIVER.read_text(encoding="utf8")
    _, marker, body = driver.partition("async function measure(browser,")
    require(marker and body, "Unexpected browser driver")
    program = (driver.split("const probes =", 1)[0] +
               "const probes = " + json.dumps(PROBES) + "\n" + marker + body)
    jobs = [dict(repo=name, sources={k: v for k, v in files.items() if writable(k)})
            for files in (clean, candidate)]
    env = {k: v for k, v in project_process_env().items()
           if not k.upper().startswith(("VITE_", "NEXT_PUBLIC_", "PUBLIC_"))}
    if os.getenv("AGENTHUB_VALIDATION_BROWSER_CHANNEL"):
        env["AGENTHUB_VALIDATION_BROWSER_CHANNEL"] = os.environ["AGENTHUB_VALIDATION_BROWSER_CHANNEL"]
    result = subprocess.run(["node", "--input-type=module", "-e", program], cwd=ROOT, env=env,
                            input=json.dumps(jobs).encode(), capture_output=True, timeout=30)
    require(result.returncode == 0 and len(result.stdout) <= 2000000, "Supplement blocked")
    expected, actual = json.loads(result.stdout)
    require(expected.keys() == actual.keys() == SIZES[name].keys(), "Missing group")
    failures = {}
    for group, size in SIZES[name].items():
        ref, got = expected[group], actual[group]
        require(type(ref) is list and type(got) is list and len(ref) == len(got) == size,
                "Incomplete supplemental observations")
        require(all(v[0] == {"channels": "array", "hex": "string", "precision": "number"}[group]
                    for v in ref), "Invalid reference")
        failures[group] = [i for i, (a, b) in enumerate(zip(ref, got, strict=True)) if digest(a) != digest(b)]
    return failures


def assess(case, clean, data, candidate):
    repo = case["repo"]
    observed, = measure(repo, [candidate])
    checks = score(data["reference"][repo], observed)
    return [v for group in checks.values() for v in group], differences(case["id"], clean, candidate)


def qualify(old, tasks, repos, data):
    """Replay both known positives for the original checks and negatives for the new ones."""
    evidence = {}
    for name in PROBES:
        record = read(ARCHIVE/"paired"/f"{name}-supplement.json")
        case = tasks[name]
        clean = repos[case["repo"]]
        start = assignment(case, clean)
        path, = old.glob(f"*-{name}-codex/patch-1.json")
        candidate = start | read(path)
        require(digest(candidate) == record["candidate"], "Wrong archived patch")
        checks, diff = assess(case, clean, data, candidate)
        expected = ({"precision": [0, 1, 2]} if name == "r07"
                    else {"channels": record["changed"], "hex": []})
        require(checks == [True]*64 and diff == expected, "Did not reproduce historical differences")
        evidence[name] = dict(candidate=digest(candidate), fixed=sum(checks), differences=diff)
    return evidence
