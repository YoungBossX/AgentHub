"""Offline coding-v5 paired audit and independent local replay. No provider entry points."""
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

from benchmarks.compound_batch import (PREFIX, PROVIDERS, check_fixture, folder, instruction, policy,
                                       schedule)
from benchmarks.compound_eval import ARCHIVE, VERSION, audit, failed, measure, score
from benchmarks.compound_trial import (assignment, digest, header, read, receipt, require,
                                       snapshot, writable)
from benchmarks.verify_delivery import usage
from benchmarks.verify_repo import verify_local

PAIRED = ARCHIVE/"paired"


def valid_hash(value):
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{64}", value))


def validate_grade(case, baseline, g, previous, changed, turn):
    bits = g["checks"]
    require(bits.keys() == baseline.keys() and all(len(v) == 16 and all(type(b) is bool for b in v)
                                                  for v in bits.values()), "Partial grading")
    remaining = failed(bits) & failed(baseline)
    regressed = failed(bits) - failed(baseline)
    hints = []
    if turn < 3:
        if remaining:
            hints.append("报告中的故障仍可复现" if turn == 1 else case["hint"])
        if regressed:
            hints.append("原有行为发生回退" if turn == 1 else "检查同一仓库的相邻接口、边界输入和默认参数。")
    targets = {f["path"] for f in case["faults"]}
    require(g["id"] == case["id"] and g["turn"] == turn and g["previous"] == digest(previous)
            and g["unresolved"] == len(remaining) and g["regressions"] == len(regressed)
            and g["changed"] == sorted(changed) and g["targetFilesTouched"] == len(changed & targets)
            and g["exact"] is (changed == targets) and g["passed"] is (not failed(bits))
            and g["feedback"] == (" / ".join(hints) or None), "Incorrect grade or feedback")


def verify_row(row, cell, source, case, start, baseline, counts):
    name, provider = cell
    require([row["id"], row["provider"]] == cell and row["source"] == source
            and valid_hash(row["starter"]) and re.fullmatch("[a-f0-9]{40}", row["tree"])
            and row["prompt"] == digest(instruction(start)), "Assignment drift")
    attempts = row["attempts"]
    require(1 <= len(attempts) <= 3, "Invalid turn count")
    expected = ""
    pre = row["starter"]
    earlier = set()
    candidates = set()
    allowed = {PREFIX+k for k in start if writable(k)}
    previous = header(case, start)
    for turn, a in enumerate(attempts, 1):
        require(a["round"] == turn and a["feedback"] == expected and len(a["records"]) == 1
                and all(type(a[k]) is int and a[k] >= 0 for k in ("interventions","validationMs","dispatchMs")),
                "Incorrect turn")
        record = a["records"][0]
        counts[provider] += 1
        require(counts[provider] <= 36 and record["provider"] == record["adapter"] == provider
                and record["role"] == "frontend" and record["number"] == turn == record["round"]
                and record["source"] == source and record["pre"] == pre and valid_hash(record["post"])
                and record["tokens"] == usage(provider, record["usage"])
                and (source == "native" or record["tokens"] is None), "Invalid launch or metering")
        paths = set(a["changed"])
        delta = set(record["changes"])
        require(a["changed"] == sorted(paths) and earlier ^ paths <= delta <= earlier | paths,
                "Broken patch lineage")
        if a["scope"]:
            require(delta and paths and (delta | paths) <= allowed and pre != record["post"], "Invalid scope")
        ok = bool(a["scope"] and a["groupComplete"] and not a["interventions"]
                  and record["state"] == "completed" and not record["error"] and record["diff"])
        g = a["grade"]
        require(a["eligible"] is ok and a["issue"] in (None,"ungraded","repeated")
                and (not a["issue"] or ok) and (g is not None) == (ok and not a["issue"]), "Invalid eligibility")
        if g is not None:
            require(valid_hash(g["candidate"]) and g["candidate"] not in candidates, "Repeated grade")
            candidates.add(g["candidate"])
            validate_grade(case, baseline, g, previous, {p.removeprefix(PREFIX) for p in paths}, turn)
            previous = g
        expected = g["feedback"] if g else None
        require(bool(expected) == (turn < len(attempts)) and a["passed"] is bool(g and g["passed"]),
                "Unauthorized follow-up or wrong outcome")
        pre, earlier = record["post"], paths
    require(row["first"] is attempts[0]["passed"] and row["final"] is attempts[-1]["passed"], "Score drift")


def verify(proof, batch=None):
    tasks, repos, data, _ = audit()
    check_fixture(proof, tasks)
    for source, run in (("fixture", proof), ("native", batch)):
        if run is None:
            break
        require(run["source"] == source and run["version"] == VERSION and run["policy"] == policy()
                and run["cells"] == schedule(tasks, source), "Changed plan")
        if source == "native":
            require(run["qualification"] == digest(proof), "Unqualified trial")
        starts, counts = {}, Counter()
        for cell, row in zip(run["cells"], run["rows"], strict=True):
            key = cell[0]
            case = tasks[key]
            clean = repos[case["repo"]]
            start = assignment(case, clean)
            verify_row(row, cell, source, case, start, data["controls"][key]["start"], counts)
            state = (row["starter"],row["prompt"],row["tree"])
            require(starts.setdefault(key, state) == state, "Different pair starts")
            if source == "fixture":
                require(row["attempts"][-1]["grade"]["candidate"] == digest(start | clean),
                        "Failed reference control")
    return tasks, repos, data


def local_row(root, index, row, case, repos, data):
    cell = [row["id"], row["provider"]]
    path = folder(root, index, cell)
    verify_local(path, row)
    require(read(path/"start.json") == {k:row[k] for k in ("tree","prompt","starter")}, "Invalid start")
    with closing(sqlite3.connect((path/"runtime.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
        profiles = db.execute("select mention_alias,adapter_type,system_prompt from agentprofiledraft").fetchall()
        messages = db.execute("select content_md from message where sender_type='user' order by rowid").fetchall()
    repo = case["repo"]
    start = assignment(case, repos[repo])
    require(profiles == [("clientbot",row["provider"],instruction(start))], "Wrong prompt or adapter")
    text = "@clientbot update the demo app business logic. Follow the assigned requirements."
    require(messages == [(text + (" Failed checks: "+a["feedback"] if a["feedback"] else ""),)
                         for a in row["attempts"]], "Unexpected feedback")
    demo = path/"demo"
    tracked = subprocess.check_output(["git","ls-files"], cwd=demo, text=True).splitlines()
    require({p.removeprefix(PREFIX) for p in tracked if p.startswith(PREFIX)} == set(start), "Partial repository")
    original = {p:sha256((start[p.removeprefix(PREFIX)].encode() if p.startswith(PREFIX)
                          else (demo/p).read_bytes())).hexdigest() for p in tracked}
    require(digest(original) == row["starter"], "Wrong input bytes")
    previous = []
    jobs = []
    for a in row["attempts"]:
        if not a["eligible"]:
            continue
        patch = read(path/f'patch-{a["round"]}.json')
        require(sorted(PREFIX+p for p in patch) == a["changed"] and patch.keys() <= start.keys(), "Patch drift")
        full = original | {PREFIX+k:sha256(v.encode()).hexdigest() for k,v in patch.items()}
        require(digest(full) == a["records"][0]["post"], "Wrong output digest")
        if a["issue"]:
            require((a["issue"] == "repeated") == any(r["candidate"] == digest(start | patch)
                                                      for r in previous), "Invalid skip")
            continue
        g = a["grade"]
        require(g == receipt(case, start, patch, previous, g["checks"], data["controls"][case["id"]]["start"]),
                "Invalid local grade")
        previous.append(g)
        jobs.append((repo,start | patch,g))
    if row["attempts"][-1]["eligible"]:
        require(snapshot(demo/PREFIX, start) == patch, "Wrong final cumulative patch")
    return jobs


def confirm(root, run, tasks, repos, data, replay=False):
    plan = read(root/"plan.json")
    require(plan == {k:v for k,v in run.items() if k != "rows"}, "Plan drift")
    count = sum(len(r["attempts"]) for r in run["rows"])
    require(len(list(root.glob("*/launch-*.json"))) == count, "Unaccounted launch")
    jobs = []
    for i,row in enumerate(run["rows"]):
        jobs.extend(local_row(root, i, row, tasks[row["id"]], repos, data))
    if replay:
        for repo in repos:
            group = [(candidate,g) for name,candidate,g in jobs if name == repo]
            for offset in range(0,len(group),12):
                chunk = group[offset:offset+12]
                answers = measure(repo, [item[0] for item in chunk])
                for (_,g), output in zip(chunk, answers, strict=True):
                    require(score(data["reference"][repo],output) == g["checks"], "Replay drift "+g["id"])
    return dict(batch=digest(run), launches=count, graded=len(jobs), replayed=len(jobs) if replay else 0)


def metrics(rows):
    first = sum(r["first"] for r in rows)
    final = sum(r["final"] for r in rows)
    follow = sum(len(r["attempts"]) > 1 for r in rows)
    attempts = [a for r in rows for a in r["attempts"]]
    calls = [a["records"][0] for a in attempts]
    first_ms = sorted(r["attempts"][0]["dispatchMs"] for r in rows)
    tokens = sum(c["tokens"] for c in calls) if all(c["tokens"] is not None for c in calls) else None
    reads = [c["usage"].get("cacheReadInputTokens") for c in calls]
    result = dict(assigned=len(rows), first=first, final=final, enteredRepair=follow,
                  recovered=final-first, recoveryRate=(final-first)/follow if follow else None,
                  launches=len(calls), dispatchMs=sum(a["dispatchMs"] for a in attempts),
                  validationMs=sum(a["validationMs"] for a in attempts),
                  graded=sum(a["grade"] is not None for a in attempts),
                  interventions=sum(a["interventions"] for a in attempts),
                  firstMedianMs=median(first_ms), firstP95Ms=first_ms[ceil(len(rows)*0.95)-1],
                  metered=sum(c["tokens"] is not None for c in calls), tokens=tokens,
                  cachedReads=sum(reads) if None not in reads else None,
                  tokensPerSuccess=round(tokens/final) if tokens is not None and final else None)
    for label, index in (("initial",0),("terminal",-1)):
        grades = [r["attempts"][index]["grade"] for r in rows if r["attempts"][index]["grade"]]
        regressed = sum(bool(g["regressions"]) for g in grades)
        result[label] = dict(graded=len(grades), bothTouched=sum(g["targetFilesTouched"] == 2 for g in grades),
                             exact=sum(g["exact"] for g in grades),
                             unresolved=sum(g["unresolved"] for g in grades),
                             newFailures=sum(g["regressions"] for g in grades),
                             regressed=regressed, regressionRate=regressed/len(grades) if grades else None,
                             checksPassed=sum(64-g["unresolved"]-g["regressions"] for g in grades))
    return result


def summarize(run, tasks, repos):
    reference = {key:digest(assignment(c,repos[c["repo"]]) | repos[c["repo"]]) for key,c in tasks.items()}
    rows = run["rows"]
    summary = {"total": metrics(rows)}
    for provider in PROVIDERS:
        group = [r for r in rows if r["provider"] == provider]
        summary[provider] = metrics(group)
        summary[provider]["initialByteMatches"] = [
            r["id"] for r in group if r["first"] and
            r["attempts"][0]["grade"]["candidate"] == reference[r["id"]]
        ]
        summary[provider]["byRepo"] = {name:metrics([r for r in group if tasks[r["id"]]["repo"] == name])
                                       for name in ("array","format","color")}
    pairs = {(r["id"], r["provider"]):r for r in rows}
    for stage in ("first","final"):
        counts = dict.fromkeys(("both", *PROVIDERS, "neither"),0)
        for key in tasks:
            ok = [p for p in PROVIDERS if pairs[key,p][stage]]
            counts["both" if len(ok) == 2 else ok[0] if ok else "neither"] += 1
        summary[stage+"Pairs"] = counts
    return summary


def progress(a):
    g = a["grade"]
    if not g:
        return a["records"][0]["error"] or a["issue"] or "未有效交付"
    return f'{64-g["unresolved"]-g["regressions"]}/64（{g["unresolved"]}，{g["regressions"]}）'


def markdown(batch, tasks, stats):
    yield "# coding-v5 真实配对评测"
    yield ""
    yield "每题分配给 Codex 与 Claude Code 各一次。每份交付须通过 16 项目标检查和 48 项相邻检查。"
    yield "首轮与最终通过率均保留未判分的交付。文件命中要求两个故障文件均被修改，路径全匹配还要求没有多改文件。"
    yield ""
    yield "| CLI | 首轮通过 | 最终通过 | 首轮双文件命中 | 首轮路径全匹配 | 首轮新增回归/已判分 | 修复成功/进入修复 | 调用 |"
    yield "|---|---:|---:|---:|---:|---:|---:|---:|"
    labels = {"codex":"Codex", "claude_code":"Claude Code", "total":"合计"}
    for p, label in labels.items():
        m = stats[p]
        g = m["initial"]
        n = m["assigned"]
        repair = f'{m["recovered"]}/{m["enteredRepair"]}' if m["enteredRepair"] else "无样本"
        yield (f'| {label} | {m["first"]}/{n} | {m["final"]}/{n} | {g["bothTouched"]}/{n} | {g["exact"]}/{n} | '
               f'{g["regressed"]}/{g["graded"]} | {repair} | {m["launches"]} |')
    yield ""
    yield "| 仓库 | Codex 首轮 → 最终 | Claude Code 首轮 → 最终 |"
    yield "|---|---:|---:|"
    for name in ("array","format","color"):
        groups = [stats[p]["byRepo"][name] for p in PROVIDERS]
        values = " | ".join(f'{g["first"]}/4 → {g["final"]}/4' for g in groups)
        yield f"| d3-{name} | {values} |"
    yield ""
    yield "| 阶段 | 双方通过 | 仅 Codex | 仅 Claude Code | 均未通过 |"
    yield "|---|---:|---:|---:|---:|"
    for stage, label in (("firstPairs","首轮"),("finalPairs","最终")):
        counts = " | ".join(str(stats[stage][p]) for p in ("both", *PROVIDERS, "neither"))
        yield f"| {label} | {counts} |"
    yield ""
    yield "## 补充核对"
    yield ""
    yield "按首轮通过的候选计算，比较全部导出文件内容与上游参考树的摘要。此项不影响判分。"
    yield ""
    for p in PROVIDERS:
        matches = stats[p]["initialByteMatches"]
        different = [r["id"] for r in batch["rows"] if r["provider"] == p and r["first"] and r["id"] not in matches]
        details = "，内容不同的题为 " + "、".join(different) if different else ""
        yield f'- {labels[p]} 完全一致 {len(matches)}/{stats[p]["first"]}{details}。'
    yield ""
    yield "## 耗时与用量"
    yield ""
    yield "| CLI | 首轮中位秒 | 首轮 P95 秒 | 有用量记录的调用 | Token 合计 | 其中缓存读取 | 每份成功交付 Token |"
    yield "|---|---:|---:|---:|---:|---:|---:|"
    for p in PROVIDERS:
        m = stats[p]
        values = " | ".join(f'{m[k]:,}' if m[k] is not None else "无完整数据"
                            for k in ("tokens","cachedReads","tokensPerSuccess"))
        yield (f'| {labels[p]} | {m["firstMedianMs"]/1000:.1f} | {m["firstP95Ms"]/1000:.1f} | '
               f'{m["metered"]}/{m["launches"]} | {values} |')
    yield ""
    yield "耗时包含调度与 CLI 工具执行，不含独立判分。并发环境下每组仅 12 个首轮样本，最近秩 P95 即该组最大值。"
    yield "每份成功交付用量为该 CLI 全部回执用量除以最终通过数。缓存计量口径不同，未核实账单。"
    yield ""
    yield "## 逐题结果"
    yield ""
    yield "括号内为原有故障剩余项、新增回归项。箭头表示获得反馈后的下一轮，未判分的交付单列状态。"
    yield ""
    yield "| 题目 | Codex | Claude Code |"
    yield "|---|---|---|"
    lookup = {(r["id"],r["provider"]):r for r in batch["rows"]}
    for key, c in tasks.items():
        groups = [" → ".join(progress(a) for a in lookup[key,p]["attempts"]) for p in PROVIDERS]
        yield f'| {key} {c["title"]} | {groups[0]} | {groups[1]} |'
    yield ""
    yield "双文件未完全命中或多改文件的首轮有效交付如下。"
    yield ""
    exceptions = [r for r in batch["rows"] if r["attempts"][0]["grade"] and not r["attempts"][0]["grade"]["exact"]]
    if not exceptions:
        yield "无。"
    for row in exceptions:
        g = row["attempts"][0]["grade"]
        yield f'- {row["id"]} {labels[row["provider"]]} 命中 {g["targetFilesTouched"]}/2，修改了 {"、".join(g["changed"])}。'
    yield ""
    yield "人工注入的故障只覆盖三个 JavaScript 仓库。未固定底层模型版本，未运行上游全量测试，不能外推生产成功率。"
    yield "参阅[协议](../paired-protocol.md)、[汇总](summary.json)和[重放回执](replay.json)。"


def check_archive(batch, tasks, stats):
    proof = read(PAIRED/"replay.json")
    total = stats["total"]
    require(proof == dict(batch=digest(batch), launches=total["launches"], graded=total["graded"],
                          replayed=total["graded"]), "Invalid replay receipt")
    require(read(PAIRED/"summary.json") == stats and (PAIRED/"results.md").read_text(encoding="utf8")
            == "\n".join(markdown(batch,tasks,stats))+"\n", "Archive drift")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["audit","report","replay"],nargs="?",default="audit")
    parser.add_argument("--root",type=Path)
    parser.add_argument("--proof",type=Path)
    args = parser.parse_args()
    require(bool(args.root) == bool(args.proof) and (args.root or args.action != "replay"),
            "Replay needs both original directories")
    fixture = read((args.proof or PAIRED)/"fixture.json")
    batch = read((args.root or PAIRED)/"native.json")
    tasks, repos, data = verify(fixture,batch)
    stats = summarize(batch,tasks,repos)
    if args.root:
        root, proof = args.root.resolve(), args.proof.resolve()
        require(read(proof/"consumed.json") == dict(root=str(root),plan=digest(read(root/"plan.json"))),
                "Missing qualification binding")
        confirm(proof,fixture,tasks,repos,data)
        evidence = confirm(root,batch,tasks,repos,data,args.action=="replay")
        if args.action == "replay":
            print(json.dumps(evidence))
            return
    else:
        check_archive(batch,tasks,stats)
    if args.action == "report":
        print("\n".join(markdown(batch,tasks,stats)))
    else:
        print(json.dumps(stats["total"],indent=2))


if __name__ == "__main__":
    main()
