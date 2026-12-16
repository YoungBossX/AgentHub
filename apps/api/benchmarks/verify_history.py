"""Recompute coding-v3 eligibility, localization, handoffs and behavioral scores."""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from benchmarks.history_eval import (ARCHIVE, PROVIDERS, VERSION, allowed_next, catalog, complete,
                                     destination, digest, feedback, locations, passed, plan, read, require)
from benchmarks.verify_delivery import usage
from benchmarks.verify_repo import verify_local


def sha(key):
    return re.fullmatch("[0-9a-f]{64}", key) is not None


def controls_for(controls, cases, key):
    require(controls["version"] == VERSION and controls["digest"] == key and sha(controls["policy"]),
            "Wrong dataset")
    mapping = {}
    for case, row in zip(cases, controls["rows"], strict=True):
        bad, good = row["before"], row["after"]
        require(row["id"] == case["id"] and re.fullmatch("[0-9a-f]{40}", row["tree"]), "Wrong control")
        for run in (bad, good):
            require(complete(dict(run, eligible=True)) and run["stages"] == ["passed"]*3
                    and run["browser"] and sha(run["profile"]) and sha(run["candidate"]), "Invalid control")
        require(any(bad["checks"]) and not all(bad["checks"]) and all(good["checks"])
                and bad["candidate"] != good["candidate"]
                and all(bad[k] == good[k] for k in ("browser", "profile")), "Missing red/green calibration")
        mapping[row["id"]] = (case, row)
    return mapping


def verify_row(row, case, control, provider, source, counts):
    require(row["source"] == source and row["id"] == case["id"] and row["provider"] == provider
            and row["tree"] == control["tree"], "Wrong assignment")
    attempts = row["attempts"]
    require(1 <= len(attempts) <= 3, "Invalid attempt count")
    before = control["before"]["candidate"]
    allowed = {destination(k) for k in case["before"]}
    files = set()
    reason = ""
    for turn, attempt in enumerate(attempts, 1):
        require(attempt["turn"] == attempt["round"] == turn and attempt["feedback"] == reason
                and len(attempt["records"]) == 1, "Invalid delivery")
        record = attempt["records"][0]
        counts[provider] += 1
        require(record["source"] == source and record["adapter"] == record["provider"] == provider
                and record["role"] == "frontend" and record["number"] == counts[provider] <= 12
                and record["round"] == turn, "Invalid launch")
        require(record["pre"] == before and sha(record["post"]), "Broken handoff")
        require(usage(provider, record["usage"]) == record["tokens"]
                and (source == "native" or record["tokens"] is None), "Wrong token count")
        require(all(type(attempt[k]) is int and attempt[k] >= 0
                    for k in ("dispatchMs", "validationMs", "interventions")), "Invalid timing or intervention")
        current, changes = set(attempt["files"]), set(record["changes"])
        require(current ^ files <= changes and changes <= (files | current)
                and attempt["files"] == sorted(current), "Inconsistent path history")
        if attempt["scope"]:
            require(changes and current and changes <= allowed and current <= allowed
                    and record["post"] != before, "Bad scope")
        files, before = current, record["post"]
        for key, value in locations(case, files).items():
            require(attempt[key] is value, "Incorrect location score")
        eligible = bool(attempt["scope"] and attempt["groupComplete"] and not attempt["interventions"]
                        and record["state"] == "completed" and not record["error"] and record["diff"])
        require(attempt["eligible"] is eligible, "Inconsistent eligibility")
        if eligible:
            require(attempt["candidate"] == before, "Wrong graded source")
        if attempt["build"]:
            require(complete(attempt) and all(attempt[k] == control["after"][k]
                    for k in ("profile", "browser", "stages")), "Unqualified grade")
        else:
            require(not attempt["checks"] or not eligible or not all(attempt["checks"]), "Unbuilt success")
        require(allowed_next(attempt) == (turn < len(attempts)), "Missing or unauthorized follow-up")
        if turn < len(attempts):
            reason = feedback(case, attempt)
    require(row["first"] is passed(attempts[0]) and row["final"] is passed(attempts[-1]), "Incorrect score")
    if source == "fixture":
        require(row["final"] and before == control["after"]["candidate"]
                and len(attempts) == (3 if case["id"] == "precision" else 1), "Incomplete rehearsal")


def verify(controls, proof, native=None):
    cases, key = catalog()
    mapping = controls_for(controls, cases, key)
    for source, batch, schedule in [("fixture", proof, plan(cases)[::2]), ("native", native, plan(cases))]:
        if batch is None and source == "native":
            break
        require(batch["source"] == source and batch["version"] == VERSION and batch["digest"] == key
                and batch["controls"] == digest(controls) and sha(batch["policy"])
                and batch["policy"] == proof["policy"], "Wrong batch")
        counts = Counter()
        for (name, provider), row in zip(schedule, batch["rows"], strict=True):
            verify_row(row, *mapping[name], provider, source, counts)
        require(counts == batch["launches"], "Wrong budget")
    return mapping

def metrics(rows):
    n = len(rows)
    attempts = [a for r in rows for a in r["attempts"]]
    usage_totals = [a["records"][0]["tokens"] for a in attempts]
    first, final = (sum(r[k] for r in rows) for k in ("first", "final"))
    repaired = sum(len(r["attempts"]) > 1 for r in rows)
    return dict(assigned=n, first=first, final=final, recovered=final-first, repaired=repaired,
                recoveryRate=(final-first)/repaired if repaired else None,
                firstHit=sum(r["attempts"][0]["eligible"] and r["attempts"][0]["hit"] for r in rows),
                firstExact=sum(r["attempts"][0]["eligible"] and r["attempts"][0]["exact"] for r in rows),
                finalChecks=sum(sum(r["attempts"][-1]["checks"]) for r in rows if complete(r["attempts"][-1])),
                graded=sum(complete(r["attempts"][-1]) for r in rows),
                launches=len(attempts), metered=sum(t is not None for t in usage_totals),
                tokens=sum(usage_totals) if None not in usage_totals else None,
                dispatchMs=sum(a["dispatchMs"] for a in attempts),
                validationMs=sum(a["validationMs"] for a in attempts),
                interventions=sum(a["interventions"] for a in attempts))


def verify_messages(folder, case, row):
    db_uri = (folder/"runtime.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(db_uri, uri=True)) as db:
        profiles = db.execute("select mention_alias,adapter_type,system_prompt from agentprofiledraft").fetchall()
        messages = db.execute("select content_md from message where sender_type='user' order by rowid").fetchall()
    require(len(profiles) == 1 and profiles[0][:2] == ("clientbot", row["provider"]), "Wrong Bot")
    prompt = profiles[0][2]
    require(prompt.endswith(case["symptom"]) and case["fix"] not in prompt
            and not any(name.split("/")[-1] in prompt for name in case["before"]), "Wrong or leading prompt")
    base = "@clientbot update the demo app business logic. Follow the assigned requirements."
    expected = [(base + (" Failed checks: " + a["feedback"] if a["feedback"] else ""),) for a in row["attempts"]]
    require(messages == expected, "Unexpected user input or hints")
    return prompt.removesuffix(case["symptom"])


def preflight(calibration, fixture):
    # A transplanted JSON or an environment mismatch must fail before any paid launch.
    from app.automatic_validation import capture_validation_source
    controls, proof = read(calibration), read(fixture)
    verify(controls, proof)
    require(fixture.name == "qualified.json" and not fixture.with_suffix(".consumed.json").exists(),
            "Expected unused local rehearsal")
    for pos, row in enumerate(proof["rows"], 1):
        folder = fixture.parent/f'{pos:02}-{row["id"]}'
        verify_local(folder, row)
        current, _ = capture_validation_source(folder/"demo")
        grade = row["attempts"][-1]
        require(current["policyFingerprint"] == grade["profile"]
                and current["sourceFingerprint"] == grade["candidate"], "Rehearsal environment changed")


def audit(path=None, calibration=None, fixture=None):
    base = ARCHIVE if path is None else path
    local = (base/"plan.json").exists()
    controls = read(calibration or (ARCHIVE if local else base)/"controls.json")
    proof = read(fixture or (base if (base/"qualified.json").exists() else ARCHIVE)/"qualified.json")
    if local:
        require((base/"native.json").exists() or (base/"qualified.json").exists(), "Incomplete batch")
    native = read(base/"native.json") if (base/"native.json").exists() else None
    mapping = verify(controls, proof, native)
    if local:
        batch = native or proof
        expected = [[r["id"], r["provider"]] for r in batch["rows"]]
        require(read(base/"plan.json") == dict(cells=expected, policy=batch["policy"], digest=batch["digest"]),
                "Plan mismatch")
        require(len(list(base.glob("*/launch-*.json"))) == sum(batch["launches"].values()), "Extra batch launch")
        instructions = set()
        for pos, row in enumerate(batch["rows"], 1):
            folder = base/f'{pos:02}-{row["id"]}'
            verify_local(folder, row)
            instructions.add(verify_messages(folder, mapping[row["id"]][0], row))
        require(len(instructions) == 1, "Unequal instructions")
    red = {row["id"]: row["before"]["checks"].count(False) for row in controls["rows"]}
    summary = dict(version=VERSION, digest=proof["digest"], reproduced=red, upstreamPass=12*len(red),
                   fixtureRounds=[len(r["attempts"]) for r in proof["rows"]], native=None)
    if native:
        rows = native["rows"]
        groups = {p: metrics([r for r in rows if r["provider"] == p]) for p in PROVIDERS}
        summary["native"] = dict(total=metrics(rows), **groups)
    return summary, native


def markdown(summary, native):
    yield "# coding-v3 历史缺陷评测"
    yield ""
    yield f"题集指纹 `{summary['digest']}`"
    yield ""
    yield "| 题目 | 缺陷版本失败 | 上游修复通过 | 离线演练轮数 |"
    yield "|---|---:|---:|---:|"
    for (name, failed), rounds in zip(summary["reproduced"].items(), summary["fixtureRounds"], strict=True):
        yield f"| {name} | {failed}/12 | 12/12 | {rounds} |"
    yield ""
    yield "演练使用上游补丁，单独验证流程。"
    if not native:
        yield "当前目录没有真实批次。"
        return
    yield ""
    yield "| CLI | 首轮通过 | 最终通过 | 首轮命中 | 首轮文件全匹配 | 修复成功/进入修复 | 调用 | Token 合计 |"
    yield "|---|---:|---:|---:|---:|---:|---:|---:|"
    for key in (*PROVIDERS, "total"):
        m = summary["native"][key]
        scores = " | ".join(f'{m[k]}/{m["assigned"]}' for k in ("first", "final", "firstHit", "firstExact"))
        recovery = f'{m["recovered"]}/{m["repaired"]}' if m["repaired"] else "无样本"
        tokens = m["tokens"] if m["tokens"] is not None else "计量不完整"
        yield f'| {key} | {scores} | {recovery} | {m["launches"]} | {tokens} |'
    yield ""
    yield "| 题目 | CLI | 每轮通过项 | 首轮命中 | 首轮文件全匹配 | 最终通过 |"
    yield "|---|---|---|---|---|---|"
    for row in native["rows"]:
        rounds = row["attempts"]
        scores = " → ".join(f'{sum(a["checks"])}/12' if complete(a) else "未完整验收" for a in rounds)
        hit, exact, final = ["是" if v else "否" for v in (rounds[0]["eligible"] and rounds[0]["hit"],
                             rounds[0]["eligible"] and rounds[0]["exact"], row["final"])]
        yield f'| {row["id"]} | {row["provider"]} | {scores} | {hit} | {exact} | {final} |'
    yield ""
    cases = {c["id"]: c for c in catalog()[0]}
    for row in native["rows"]:
        for a in row["attempts"]:
            if complete(a) and not passed(a):
                labels = Counter(item[0] for item, ok in zip(cases[row["id"]]["checks"], a["checks"], strict=True)
                                 if not ok)
                detail = "、".join(f"{label} {n} 项" for label, n in labels.items())
                yield f'- {row["id"]} · {row["provider"]} 第 {a["turn"]} 轮未通过{detail}。'
    yield ""
    yield "文件命中按与上游修复路径的交集计算。判分看独立行为检查，未完整验收计为未通过。"
    yield "同一批 4 题配对运行，不能当作 8 道独立题。Token 口径随服务商而异。"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", nargs="?", type=Path)
    parser.add_argument("controls", nargs="?", type=Path)
    parser.add_argument("qualified", nargs="?", type=Path)
    parser.add_argument("--markdown", action="store_true")
    opts = parser.parse_args()
    summary, native = audit(opts.path, opts.controls, opts.qualified)
    print("\n".join(markdown(summary, native)) if opts.markdown else json.dumps(summary, indent=2))
