"""Operator-only export, cumulative patch scoring and offline replay."""
import argparse
import json
from pathlib import Path
import stat

from benchmarks.coding_eval import digest, read, require
from benchmarks.compound_eval import (ARCHIVE, CONTROL_KEY, VERSION, audit, failed, inject,
                                      measure, qualify, score, variants)
from benchmarks.multilingual_eval import write


def assignment(case, clean):
    prompt = (case["title"]+"\n\n"+case["symptom"]+"\n\n"
              "请自行定位并修复。只修改现有 src 目录中的 JavaScript 实现，保留公共接口和原有行为。"
              "不要修改项目配置和测试，不要安装依赖、运行仓库脚本、访问网络或读取工作区外的文件。\n")
    return inject(clean, case["faults"]) | {"TASK.md": prompt}


def writable(path):
    return path.startswith("src/") and path.endswith(".js")


def regular(path, directory):
    info = path.lstat()
    kind = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    require(kind and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "Unexpected file type or link")


def snapshot(root, start):
    regular(root, True)
    dirs = {p.as_posix() for key in start for p in Path(key).parents}
    patch = {}
    seen = set()
    for path in root.rglob("*"):
        key = path.relative_to(root).as_posix()
        if key in dirs:
            regular(path, True)
            continue
        require(key in start, "Unexpected file")
        regular(path, False)
        require(path.stat().st_size <= 256000, "Oversize file")
        text = path.read_bytes().decode("utf8")
        if text != start[key]:
            require(writable(key), "Changed protected content")
            patch[key] = text
        seen.add(key)
    require(seen == start.keys(), "Missing files")
    return patch


def ledger(root):
    require(root.name not in ("", ".", ".."), "Invalid workspace")
    return root.with_name(root.name+".receipts")


def policy():
    return digest([CONTROL_KEY, Path(__file__).read_text(encoding="utf8"),
                   Path(__file__).with_name("compound_eval.py").read_text(encoding="utf8")])


def header(case, start):
    return dict(id=case["id"], version=VERSION, policy=policy(), starter=digest(start))


def export(root, case, start):
    records = ledger(root)
    require(not root.exists() and not records.exists(), "Use fresh paths")
    root.mkdir()
    records.mkdir()
    for name, text in start.items():
        path = root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(text.encode())
    require(not snapshot(root, start), "Export changed")
    write(records/"start.json", header(case, start))


def check_delivery(start, patch, previous):
    require(len(previous) < 3 and (not previous or previous[-1]["feedback"]), "Exercise closed")
    require(patch and patch.keys() <= start.keys() and all(writable(k) and type(v) is str and
            v != start[k] and len(v.encode()) <= 256000 for k, v in patch.items()), "Invalid changes")
    fingerprint = digest(start | patch)
    require(all(r["candidate"] != fingerprint for r in previous), "Repeated candidate")
    return fingerprint


def receipt(case, start, patch, previous, checks, baseline):
    fingerprint = check_delivery(start, patch, previous)
    require(checks.keys() == baseline.keys() and all(len(v) == 16 and all(type(b) is bool for b in v)
                                                    for v in checks.values()), "Incomplete checks")
    turn = 1 + len(previous)
    missing = failed(checks)
    existing = missing & failed(baseline)
    introduced = missing - existing
    hints = []
    if turn < 3:
        if existing:
            hints.append("报告中的故障仍可复现" if turn == 1 else case["hint"])
        if introduced:
            hints.append("原有行为发生回退" if turn == 1 else "检查同一仓库的相邻接口、边界输入和默认参数。")
    targets = {f["path"] for f in case["faults"]}
    return dict(id=case["id"], turn=turn, previous=digest(previous[-1] if previous else header(case, start)),
                candidate=fingerprint, changed=sorted(patch), checks=checks, passed=not missing,
                targetFilesTouched=len(targets.intersection(patch)), exact=targets == patch.keys(),
                unresolved=len(existing), regressions=len(introduced), feedback=" / ".join(hints) or None)


def history(root, case, start, baseline):
    records = ledger(root)
    regular(records, True)
    files = list(records.iterdir())
    require(1 <= len(files) <= 4 and {p.name for p in files} ==
            {"start.json", *[f"{i}.json" for i in range(1, len(files))]}, "Invalid ledger")
    for path in files:
        regular(path, False)
    require(read(records/"start.json") == header(case, start), "Assignment drift")
    previous = []
    for turn in range(1, len(files)):
        data = read(records/f"{turn}.json")
        row = data["receipt"]
        require(receipt(case, start, data["patch"], previous, row["checks"], baseline) == row,
                "Receipt drift")
        previous.append(row)
    return previous


def grade_folder(root, case, start, data):
    repo = case["repo"]
    baseline = data["controls"][case["id"]]["start"]
    previous = history(root, case, start, baseline)
    patch = snapshot(root, start)
    check_delivery(start, patch, previous)
    observed, = measure(repo, [start | patch])
    checks = score(data["reference"][repo], observed)
    require(snapshot(root, start) == patch and history(root, case, start, baseline) == previous,
            "Candidate or ledger changed during scoring")
    row = receipt(case, start, patch, previous, checks, baseline)
    write(ledger(root)/f'{row["turn"]}.json', dict(receipt=row, patch=patch))
    return row


def rehearse(root, tasks, repos, data, execute):
    # Each turn is a cumulative patch relative to the original blind export.
    if execute:
        root.mkdir()
    summary = {}
    for name, case in tasks.items():
        folder = root/name
        repo = case["repo"]
        clean = repos[repo]
        start = assignment(case, clean)
        controls = variants(case, tasks, repos)
        if execute:
            export(folder, case, start)
        previous = []
        for kind, files in (("onlyA", controls["onlyA"]), ("regression", controls["regression"]), ("clean", clean)):
            patch = {k:v for k,v in files.items() if start[k] != v}
            if execute:
                for k in files:
                    if writable(k) and (folder/k).read_bytes() != files[k].encode():
                        (folder/k).write_bytes(files[k].encode())
                row = grade_folder(folder, case, start, data)
            else:
                ref = data["reference"][repo]
                checks = score(ref, ref) if kind == "clean" else data["controls"][name][kind]
                row = receipt(case, start, patch, previous, checks, data["controls"][name]["start"])
            previous.append(row)
        require([r["passed"] for r in previous] == [False, False, True]
                and previous[0]["unresolved"] > 0 and previous[1]["regressions"] > 0, "Bad rehearsal")
        if execute:
            require(history(folder, case, start, data["controls"][name]["start"]) == previous, "Lost receipt")
        summary[name] = previous
    return dict(version=VERSION, source="controlled", policy=policy(), rows=summary)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["audit","list","qualify","export","score","rehearse"])
    parser.add_argument("args", nargs="*")
    args = parser.parse_args()
    tasks, repos, data, stats = audit()
    if args.command in ("export", "score"):
        require(len(args.args) == 2 and args.args[0] in tasks, "Expected case and folder")
        case = tasks[args.args[0]]
        start = assignment(case, repos[case["repo"]])
        root = Path(args.args[1])
        if args.command == "export":
            export(root, case, start)
            print("Exported", case["id"])
        else:
            row = grade_folder(root, case, start, data)
            print(json.dumps({k:row[k] for k in ("id","turn","passed","feedback")}, ensure_ascii=False))
        return
    if args.command == "rehearse":
        require(len(args.args) == 1, "Expected new rehearsal root")
        root = Path(args.args[0])
        actual = rehearse(root, tasks, repos, data, True)
        require(actual == rehearse(root, tasks, repos, data, False), "Rehearsal mismatch")
        write(root/"rehearsal.json", actual)
        print("Controlled deliveries:", len(actual["rows"])*3)
        return
    require(not args.args, "Unexpected arguments")
    if args.command == "list":
        for case in tasks.values():
            print(case["id"], case["repo"], case["title"])
        return
    if args.command == "qualify":
        require(qualify(tasks, repos) == data, "Browser observations drifted")
    require(read(ARCHIVE/"rehearsal.json") == rehearse(ARCHIVE, tasks, repos, data, False), "Rehearsal drift")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
