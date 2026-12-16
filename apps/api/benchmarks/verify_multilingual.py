"""Offline paired receipt audit. Neither scoring nor replay starts any model."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import re
import sqlite3
from statistics import median
import subprocess

from benchmarks.multilingual_batch import PROVIDERS, folder, policy, schedule
from benchmarks.multilingual_container import isolated
from benchmarks.multilingual_eval import (ARCHIVE, VERSION, audit, catalog, digest, files, grade, job,
                                           read, require, run)
from benchmarks.multilingual_trial import next_hint
from benchmarks.verify_delivery import usage
from benchmarks.verify_repo import verify_local

PREFIX = "apps/demo/src/library/"


def sha(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def verify_row(row, case, provider, base_checks, source, counts):
    require(row["id"] == case["id"] and row["provider"] == provider and row["source"] == source,
            "Wrong assignment")
    require(sha(row["starter"]) and sha(row["prompt"]) and re.fullmatch("[0-9a-f]{40}", row["tree"]),
            "Missing initial state")
    attempts = row["attempts"]
    require(1 <= len(attempts) <= 3, "Turn count")
    before, feedback, paths = row["starter"], "", set()
    for turn, a in enumerate(attempts, 1):
        require(a["round"] == turn and a["feedback"] == feedback and len(a["records"]) == 1, "Wrong turn")
        require(all(type(a[key]) is int and a[key] >= 0 for key in ("dispatchMs", "validationMs", "interventions")),
                "Invalid timing")
        rec = a["records"][0]
        counts[provider] += 1
        require(counts[provider] <= 90 and rec["number"] == rec["round"] == turn
                and rec["source"] == source and rec["provider"] == rec["adapter"] == provider
                and rec["role"] == "frontend", "Invalid call")
        require(rec["pre"] == before and sha(rec["post"]), "Broken handoff")
        require(usage(provider, rec["usage"]) == rec["tokens"] and
                (source == "native" or rec["tokens"] is None), "Wrong usage")
        changed, delta = set(a["changed"]), set(rec["changes"])
        require((changed ^ paths) <= delta <= (changed | paths)
                and a["changed"] == sorted(changed), "Inconsistent file history")
        if a["scope"]:
            allowed = {PREFIX+p for p in case["base"]}
            require(delta and changed and (delta | changed) <= allowed and before != rec["post"], "Bad scope")
        eligible = bool(a["scope"] and a["groupComplete"] and not a["interventions"]
                        and rec["state"] == "completed" and not rec["error"] and rec["diff"])
        require(eligible is a["eligible"], "Eligibility changed")
        checks = a["checks"]
        if eligible:
            require(sha(a["candidate"]) and len(checks) == 6
                    and all(type(v) is bool for v in checks), "Incomplete behavioral check")
            feedback = next_hint(case, checks, turn, base_checks)
        else:
            require(checks == [] and a["candidate"] is None, "Ineligible attempt scored")
            feedback = None
        require(a["passed"] is (eligible and all(checks)) and bool(feedback) == (turn < len(attempts)),
                "Incorrect score or unauthorized follow-up")
        before, paths = rec["post"], changed
    require(row["first"] is attempts[0]["passed"] and row["final"] is attempts[-1]["passed"], "Wrong score")
    if source == "fixture":
        require(row["final"] and len(attempts) == (3 if case["id"] == "t09" else 1), "Wrong rehearsal")


def verify(proof, batch=None):
    cases, blobs = catalog()
    controls = read(ARCHIVE/"controls.json")
    audit(cases, controls)
    lookup = {c["id"]: (c, r["before"]) for c, r in zip(cases, controls["rows"], strict=True)}
    for source, data in (("fixture", proof), ("native", batch)):
        if data is None and source == "native":
            break
        require(data["source"] == source and data["version"] == VERSION and data["controls"] == digest(controls)
                and data["policy"] == proof["policy"] == policy() and data["image"] == proof["image"]
                and re.fullmatch("sha256:[0-9a-f]{64}", data["image"])
                and data["cells"] == schedule(cases, source), "Wrong plan or policy")
        if source == "native":
            require(data["qualification"] == digest(proof), "Wrong qualification")
        counts, initial = Counter(), {}
        for (name, provider), row in zip(data["cells"], data["rows"], strict=True):
            case, baseline = lookup[name]
            verify_row(row, case, provider, baseline, source, counts)
            signature = (row["tree"], row["starter"], row["prompt"])
            require(initial.setdefault(name, signature) == signature, "Unpaired starting conditions")
            if source == "fixture":
                require(row["attempts"][-1]["candidate"] == digest(files(case, blobs, True)),
                        "Rehearsal failed to reproduce fix")
    return {k: case for k, (case, _) in lookup.items()}, blobs


def verify_raw(root, index, row, case, blobs):
    path = folder(root, index, [row["id"], row["provider"]])
    verify_local(path, row)
    require(read(path/"start.json") == {k: row[k] for k in ("tree", "prompt", "starter")}, "Bad start")
    with closing(sqlite3.connect((path/"runtime.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
        profiles = db.execute("select mention_alias,adapter_type,system_prompt from agentprofiledraft").fetchall()
        messages = db.execute("select content_md from message where sender_type='user' order by rowid").fetchall()
    require(len(profiles) == 1 and profiles[0][:2] == ("clientbot", row["provider"]), "Wrong profile")
    prompt = profiles[0][2]
    require(digest(prompt) == row["prompt"] and case["symptom"] in prompt and case["fix"] not in prompt
            and case["hint"] not in prompt and all(name in prompt for name in case["base"]), "Prompt drift")
    base = "@clientbot update the demo app business logic. Follow the assigned requirements."
    require(messages == [(base + (" Failed checks: "+a["feedback"] if a["feedback"] else ""),)
                         for a in row["attempts"]], "Unexpected feedback")
    repo = path/"demo"
    tracked = subprocess.check_output(["git", "ls-files"], cwd=repo, text=True).splitlines()
    parent = files(case, blobs)
    initial = {}
    for name in tracked:
        rel = name.removeprefix(PREFIX)
        if name.startswith(PREFIX):
            raw = (blobs[case["license"]] if rel == "LICENSE" else parent[rel]).encode()
        else:
            raw = (repo/name).read_bytes() if (repo/name).is_file() else b""
        initial[name] = sha256(raw).hexdigest()
    if all(a["scope"] for a in row["attempts"]):
        require(digest(initial) == row["starter"], "Wrong initial bytes")
    results = []
    for a in row["attempts"]:
        if not a["eligible"]:
            continue
        patch = read(path/f'patch-{a["round"]}.json')
        require(sorted(PREFIX+p for p in patch) == a["changed"] and patch.keys() <= parent.keys(), "Wrong patch")
        candidate = parent | patch
        full = initial | {PREFIX+p: sha256(v.encode()).hexdigest() for p, v in patch.items()}
        require(digest(candidate) == a["candidate"] and digest(full) == a["records"][0]["post"],
                "Candidate fingerprint mismatch")
        results.append((case, candidate, a))
    return results


def confirm_local(root, data, cases, blobs, replay=False):
    require(data["policy"] == policy() and read(root/"plan.json") == {k:v for k,v in data.items() if k != "rows"},
            "Changed plan or evaluator")
    expected = sum(len(r["attempts"]) for r in data["rows"])
    require(len(list(root.glob("*/launch-*.json"))) == expected, "Unaccounted launches")
    checked = []
    for i, row in enumerate(data["rows"]):
        result = verify_raw(root, i, row, cases[row["id"]], blobs)
        checked.extend(result)
    if replay:
        replay_checks(checked, data["image"])
    return dict(launches=expected, graded=len(checked), replayed=len(checked) if replay else 0)


def replay_checks(checked, image):
    # Python executes in a fresh restricted container per submission; each browser job uses its own context.
    web = []
    for case, sources, attempt in checked:
        if case["language"] == "py":
            result = isolated([job(case, sources)], image)[0]
            require(grade(case, result) == attempt["checks"], "Python replay mismatch: "+case["id"])
        else:
            web.append((case, sources, attempt))
    for offset in range(0, len(web), 12):
        group = web[offset:offset+12]
        answers = run([job(case, sources) for case, sources, _ in group])
        for (case, _, attempt), output in zip(group, answers, strict=True):
            require(grade(case, output) == attempt["checks"], "Browser replay mismatch: "+case["id"])


def location(case, attempt):
    touched = set(attempt["changed"])
    expected = {PREFIX+k for k in case["patch"]}
    return (attempt["eligible"] and bool(expected & touched), attempt["eligible"] and touched == expected)


def metrics(rows, cases):
    first = sum(r["first"] for r in rows)
    final = sum(r["final"] for r in rows)
    repairs = sum(len(r["attempts"]) > 1 for r in rows)
    positions = [location(cases[r["id"]], r["attempts"][0]) for r in rows]
    attempts = [a for r in rows for a in r["attempts"]]
    first_ms = sorted(r["attempts"][0]["dispatchMs"] for r in rows)
    calls = [a["records"][0] for a in attempts]
    total = sum(c["tokens"] for c in calls) if all(c["tokens"] is not None for c in calls) else None
    reads = [c["usage"].get("cacheReadInputTokens") for c in calls]
    return dict(assigned=len(rows), first=first, final=final, repairs=repairs, recovered=final-first,
                recoveryRate=(final-first)/repairs if repairs else None, launches=len(calls),
                initialHit=sum(h for h, _ in positions), initialExact=sum(e for _, e in positions),
                firstGraded=sum(r["attempts"][0]["eligible"] for r in rows),
                lastGraded=sum(r["attempts"][-1]["eligible"] for r in rows),
                firstChecks=sum(sum(r["attempts"][0]["checks"]) for r in rows),
                finalChecks=sum(sum(r["attempts"][-1]["checks"]) for r in rows),
                firstMedianMs=median(first_ms), firstP95Ms=first_ms[ceil(0.95*len(first_ms))-1],
                dispatchMs=sum(a["dispatchMs"] for a in attempts),
                validationMs=sum(a["validationMs"] for a in attempts),
                interventions=sum(a["interventions"] for a in attempts),
                metered=sum(c["tokens"] is not None for c in calls), tokens=total,
                cachedReads=sum(reads) if None not in reads else None,
                tokensPerSuccess=round(total/final) if total is not None and final else None)


def summarize(batch, cases):
    rows = batch["rows"]
    exceptions = []
    for row in rows:
        if row["first"]:
            continue
        turns = []
        for a in row["attempts"]:
            record = a["records"][0]
            outcome = ("passed" if a["passed"] else "behavior" if a["eligible"]
                       else "execution" if record["error"] else "ineligible")
            turns.append(dict(outcome=outcome, error=record["error"],
                              passedChecks=sum(a["checks"]) if a["eligible"] else None))
        exceptions.append(dict(id=row["id"], provider=row["provider"], turns=turns))
    summary = {"total": metrics(rows, cases), "exceptions": exceptions}
    for provider in PROVIDERS:
        group = [r for r in rows if r["provider"] == provider]
        m = metrics(group, cases)
        m["multiFile"] = metrics([r for r in group if len(cases[r["id"]]["patch"]) > 1], cases)
        for key in ("language", "level"):
            m[key] = {}
            for val in sorted({c[key] for c in cases.values()}):
                subset = [r for r in group if cases[r["id"]][key] == val]
                m[key][val] = metrics(subset, cases)
        summary[provider] = m
    pairs = {(r["id"], r["provider"]):r for r in rows}
    for stage in ("first", "final"):
        counts = Counter()
        for name in cases:
            ok = [p for p in PROVIDERS if pairs[name, p][stage]]
            counts["both" if len(ok) == 2 else ok[0] if ok else "neither"] += 1
        summary[stage+"Pairs"] = {k: counts[k] for k in ("both", *PROVIDERS, "neither")}
    return summary


def progress(row):
    return " → ".join(f'{sum(a["checks"])}/6' if a["eligible"] else "未有效交付" for a in row["attempts"])


def markdown(batch, cases, stats):
    yield "# coding-v4 双 CLI 配对结果"
    yield ""
    yield "每题分别独立交付，30 道题共 60 份。六项行为检查全部通过才算该题成功。"
    yield "本次使用公开历史版本的源码切片，结果仅适用于本批 CLI 配置。未执行完整仓库测试，未固定底层模型版本。"
    yield ""
    yield "| CLI | 首轮通过 | 最终通过 | 首轮文件命中 | 首轮路径全匹配 | 修复成功/进入修复 | 调用 |"
    yield "|---|---:|---:|---:|---:|---:|---:|"
    for name in (*PROVIDERS, "total"):
        m = stats[name]
        parts = " | ".join(f'{m[k]}/{m["assigned"]}' for k in ("first", "final", "initialHit", "initialExact"))
        repair = f'{m["recovered"]}/{m["repairs"]}' if m["repairs"] else "无样本"
        label = {"codex": "Codex", "claude_code": "Claude Code", "total": "合计"}[name]
        yield f'| {label} | {parts} | {repair} | {m["launches"]} |'
    yield ""
    yield "| 分组 | 题数 | Codex 首轮 → 最终 | Claude Code 首轮 → 最终 |"
    yield "|---|---:|---:|---:|"
    for field, values in (("language", {"py":"Python","ts":"TypeScript","js":"JavaScript"}),
                          ("level", {"easy":"基础","medium":"进阶","hard":"困难"})):
        for key, label in values.items():
            groups = [stats[p][field][key] for p in PROVIDERS]
            values_text = " | ".join(f'{g["first"]} → {g["final"]}' for g in groups)
            yield f'| {label} | {groups[0]["assigned"]} | {values_text} |'
    yield ""
    multi = [stats[p]["multiFile"] for p in PROVIDERS]
    multi_text = "，".join(f'{label} {m["first"]} → {m["final"]}'
                           for label, m in zip(("Codex", "Claude Code"), multi, strict=True))
    yield f'其中有 {multi[0]["assigned"]} 题的上游修复涉及多个文件。{multi_text}。'
    yield ""
    yield "| CLI | 首轮派发中位秒 | 首轮 P95 秒 | 有计量的调用 | Token 合计 | 其中缓存读取 | 每份成功交付 Token |"
    yield "|---|---:|---:|---:|---:|---:|---:|"
    for p in PROVIDERS:
        m = stats[p]
        values = " | ".join(f'{m[k]:,}' if m[k] is not None else "未完整计量"
                            for k in ("tokens", "cachedReads", "tokensPerSuccess"))
        label = "Codex" if p == "codex" else "Claude Code"
        yield (f'| {label} | {m["firstMedianMs"]/1000:.1f} | {m["firstP95Ms"]/1000:.1f} | '
               f'{m["metered"]}/{m["launches"]} | {values} |')
    yield ""
    yield "派发时间含本地调度和工具执行，不含独立判分。分位数以每种 CLI 的 30 份首轮记录计算，P95 取最近秩。"
    yield "每份成功交付的用量为该 CLI 所有调用用量除以最终通过数。两家缓存计量方式不同，不能直接据此计算费用。"
    yield ""
    yield "## 同题对照"
    yield ""
    yield "| 阶段 | 双方通过 | 仅 Codex | 仅 Claude Code | 双方未通过 |"
    yield "|---|---:|---:|---:|---:|"
    for step, label in (("first", "首轮"), ("final", "最终")):
        pairs = stats[step+"Pairs"]
        counts = " | ".join(str(pairs[k]) for k in ("both", *PROVIDERS, "neither"))
        yield f"| {label} | {counts} |"
    yield ""
    yield "## 首轮未通过的交付"
    yield ""
    if not stats["exceptions"]:
        yield "无。"
    for item in stats["exceptions"]:
        detail = " → ".join(f'{turn["passedChecks"]}/6' if turn["passedChecks"] is not None
                            else (turn["error"] or "未满足判分条件") for turn in item["turns"])
        yield f'- {item["id"]} {cases[item["id"]]["title"]}（{item["provider"]}）{detail}'
    yield ""
    deviations = [r for r in batch["rows"] if r["first"] and not location(cases[r["id"]], r["attempts"][0])[1]]
    if deviations:
        yield "## 首轮行为通过且修改路径与上游不同"
        yield ""
        for row in deviations:
            changed = "、".join(p.removeprefix(PREFIX) for p in row["attempts"][0]["changed"])
            expected = "、".join(sorted(cases[row["id"]]["patch"]))
            yield f'- {row["id"]}（{row["provider"]}）修改了 `{changed}`，上游修改了 `{expected}`。'
        yield ""
    yield "## 逐题行为检查"
    yield ""
    yield "| 题目 | 语言 | Codex 每轮 | Claude Code 每轮 |"
    yield "|---|---|---|---|"
    lookup = {(r["id"],r["provider"]):r for r in batch["rows"]}
    for name, case in cases.items():
        scores = " | ".join(progress(lookup[name,p]) for p in PROVIDERS)
        yield f'| {name} {case["title"]} | {case["language"]} | {scores} |'
    yield ""
    yield "文件路径命中仅表明至少有一个修复文件与上游重合。上游校准与人工演练未计入本表。"
    yield "未有效交付计入分母且不触发修复。详见[配对协议](../paired-protocol.md)和[机器可读汇总](summary.json)。"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("audit", "report", "replay"), nargs="?", default="audit")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--proof", type=Path)
    args = parser.parse_args()
    require(bool(args.root) == bool(args.proof), "Specify both local directories")
    require(args.root or args.action != "replay", "Replay needs the original local workspace")
    archive = ARCHIVE/"paired"
    proof = read((args.proof or archive)/"fixture.json")
    batch = read((args.root or archive)/"native.json")
    cases, blobs = verify(proof, batch)
    stats = summarize(batch, cases)
    report = "\n".join(markdown(batch, cases, stats))+"\n"
    if args.root:
        confirm_local(args.proof.resolve(), proof, cases, blobs)
        evidence = confirm_local(args.root.resolve(), batch, cases, blobs, args.action == "replay")
        if args.action == "replay":
            print(json.dumps(dict(evidence, batch=digest(batch))))
            return
    else:
        require(stats == read(archive/"summary.json")
                and report == (archive/"results.md").read_text(encoding="utf8"), "Report drift")
        replay = read(archive/"replay.json")
        require(replay["batch"] == digest(batch) and replay["launches"] == stats["total"]["launches"]
                and replay["graded"] == replay["replayed"] ==
                sum(a["eligible"] for row in batch["rows"] for a in row["attempts"]), "Replay mismatch")
    if args.action == "report":
        print(report, end="")
    else:
        print(json.dumps(stats["total"], indent=2))


if __name__ == "__main__":
    main()
