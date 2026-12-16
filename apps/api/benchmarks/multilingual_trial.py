"""Developer-only exercise export, offline scoring, and bounded feedback. No model calls."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from benchmarks.multilingual_container import isolated
from benchmarks.multilingual_eval import (ARCHIVE, VERSION, audit, catalog, digest, files,
                                           grade, job, qualification, read, require, run, signature, write)


def instructions(case):
    return (case["title"] + "\n\n" + case["symptom"] +
            "\n\n请自行定位故障，只修改现有源码，保留公共接口和正常行为。"
            "不要修改许可、任务说明或增加文件，不要联网或安装依赖。\n")


def export(case, blobs, folder):
    folder.mkdir()
    for name, text in {**files(case, blobs), "LICENSE": blobs[case["license"]],
                       "TASK.md": instructions(case)}.items():
        target = folder/name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as out:
            out.write(text.encode("utf8"))


def snapshot(case, blobs, folder):
    require(folder.is_dir() and not folder.is_symlink(), "Expected exercise directory")
    expected = set(case["base"]) | {"LICENSE", "TASK.md"}
    dirs = {part.as_posix() for name in expected for part in Path(name).parents}
    content = {}
    root = folder.resolve()
    for path in folder.rglob("*"):
        name = path.relative_to(folder).as_posix()
        require(not path.is_symlink() and not getattr(path, "is_junction", lambda: False)()
                and path.resolve().is_relative_to(root), "Linked entry")
        if path.is_dir():
            require(name in dirs, "Unexpected directory")
            continue
        require(name in expected and path.is_file() and path.stat().st_size <= 600_000, "Unexpected file")
        content[name] = path.read_bytes().decode("utf8")
    require(set(content) == expected and content.pop("TASK.md") == instructions(case)
            and content.pop("LICENSE") == blobs[case["license"]], "Modified prompt, notice or missing file")
    return content


def next_hint(case, checks, turn, baseline):
    if all(checks) or turn == 3:
        return None
    issues = []
    if any(not ok and not prior for ok, prior in zip(checks, baseline, strict=True)):
        issues.append(case["category"] if turn == 1 else case["hint"])
    if any(not ok and prior for ok, prior in zip(checks, baseline, strict=True)):
        issues.append("已有行为回退" if turn == 1 else "检查常规输入、返回类型及原有边界约定。")
    return " / ".join(issues)


def attempt(case, baseline, history, fingerprint, changed, checks):
    require(len(history) < 3 and (not history or history[-1]["feedback"]), "Exercise closed")
    require(len(checks) == 6 and all(type(ok) is bool for ok in checks), "Incomplete checks")
    require(changed and set(changed) <= case["base"].keys() and changed == sorted(set(changed)), "Invalid patch")
    require(len(fingerprint) == 64 and all(row["candidate"] != fingerprint for row in history),
            "Repeated or invalid delivery")
    turn = len(history)+1
    target = set(case["patch"])
    environment = {"grader": signature(), "trial": Path(__file__).read_text(encoding="utf8")}
    if case["language"] == "py":
        environment["image"] = os.getenv("AGENTHUB_EVAL_PYTHON_IMAGE", "")
        environment["runner"] = Path(__file__).with_name("multilingual_container.py").read_text(encoding="utf8")
    return dict(id=case["id"], version=VERSION, policy=digest(environment), turn=turn, candidate=fingerprint,
                previous=digest(history[-1]) if history else None, changed=changed, checks=checks,
                passed=all(checks), hit=bool(target.intersection(changed)), exact=target == set(changed),
                feedback=next_hint(case, checks, turn, baseline))


def score(case, blobs, baseline, folder):
    # Receipt directory stays outside the directory shown to the solver.
    ledger = folder.with_name(folder.name+".receipts")
    require(not ledger.is_symlink() and not getattr(ledger, "is_junction", lambda: False)(), "Linked ledger")
    history = []
    for index, path in enumerate(sorted(ledger.iterdir()) if ledger.exists() else [], 1):
        require(path.name == f"{index}.json" and not path.is_symlink(), "Broken ledger")
        record = read(path)
        require(record == attempt(case, baseline, history, record["candidate"], record["changed"],
                                  record["checks"]), "Changed evidence")
        history.append(record)
    candidate = snapshot(case, blobs, folder)
    original = files(case, blobs)
    changed = sorted(k for k in original if candidate[k] != original[k])
    fingerprint = digest(candidate)
    # Reject duplicates, successful or exhausted histories before executing code.
    attempt(case, baseline, history, fingerprint, changed, [False]*6)
    jobs = [job(case, candidate)]
    if case["language"] == "py":
        results = isolated(jobs, os.getenv("AGENTHUB_EVAL_PYTHON_IMAGE", ""))
    else:
        results = run(jobs)
    checks = grade(case, results[0])
    require(snapshot(case, blobs, folder) == candidate, "Changed during evaluation")
    row = attempt(case, baseline, history, fingerprint, changed, checks)
    ledger.mkdir(exist_ok=True)
    write(ledger/f'{row["turn"]}.json', row)
    return {k: row[k] for k in ("id", "turn", "passed", "feedback")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["audit", "qualify", "docker-check", "list", "export", "score"],
                        default="audit", nargs="?")
    parser.add_argument("id", nargs="?")
    parser.add_argument("folder", nargs="?", type=Path)
    args = parser.parse_args()
    cases, blobs = catalog()
    receipt = read(ARCHIVE/"controls.json")
    summary = audit(cases, receipt)
    require(digest(receipt) == "0e6d9480276debbed99b7a893f042b79f6887e5a5b2360d31ab0eaffdfde33c1",
            "Calibration receipt drift")
    if args.command in ("export", "score"):
        require(args.folder is not None and args.id is not None and args.folder.name not in ("", ".", ".."),
                "Expected a task ID and exercise directory")
        lookup = {c["id"]: (c, r["before"]) for c, r in zip(cases, receipt["rows"], strict=True)}
        require(args.id in lookup, "Unknown task")
        case, baseline = lookup[args.id]
        if args.command == "export":
            require(not args.folder.with_name(args.folder.name+".receipts").exists(), "Existing ledger")
            export(case, blobs, args.folder)
            print("Exported", args.id)
        else:
            print(json.dumps(score(case, blobs, baseline, args.folder), ensure_ascii=False))
        return
    require(not args.id and not args.folder, "Unexpected arguments")
    if args.command == "qualify":
        require(qualification(cases, blobs) == receipt, "Replay differs from frozen controls")
    if args.command == "docker-check":
        group = [c for c in cases if c["language"] == "py"]
        jobs = [job(c, files(c, blobs, fixed)) for c in group for fixed in (False, True)]
        observed = isolated(jobs, os.getenv("AGENTHUB_EVAL_PYTHON_IMAGE", ""))
        baseline = {row["id"]: row for row in receipt["rows"]}
        for i, c in enumerate(group):
            for j, field in enumerate(("before", "after")):
                require(grade(c, observed[2*i+j]) == baseline[c["id"]][field], "Docker calibration drift")
        print("Matched Python controls:", len(group), "pairs")
        return
    if args.command == "list":
        for c in cases:
            print(c["id"], c["language"], c["level"], c["title"])
        return
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(str(exc)) from None
