"""Read-only consistency check of an archived or local coding-v1 trial."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import subprocess

from benchmarks.coding_eval import (API, TARGET, VERSION, catalog, matrix, read, require,
                                    success, summarize)
from benchmarks.verify_delivery import usage

ARCHIVE = API.parents[1] / "openspec/changes/agenthub-coding-eval"


def verify(batch):
    cases, key = catalog()
    rows = batch["rows"]
    require(batch["version"] == VERSION and batch["digest"] == key, "Catalog mismatch")
    require(re.fullmatch("[0-9a-f]{64}", batch["policy"]), "Missing policy digest")
    require([(r["id"], r["provider"]) for r in rows] == matrix(cases), "Missing or reordered cell")
    require(summarize(rows, "native") == batch["summary"], "Summary mismatch")
    profiles = set()
    for r in rows:
        require(type(r["elapsedMs"]) is int and r["elapsedMs"] > 0 and r["calls"] == 1, "Invalid timing or launches")
        require(r["tokens"] == usage(r["provider"], r["usage"]), "Usage mismatch")
        require(type(r["interventions"]) is int and r["interventions"] >= 0, "Invalid intervention count")
        require(re.fullmatch("[0-9a-f]{40}", r["tree"]), "Missing tree")
        if not r["scope"]:
            require(not r["build"] and not r["checks"] and "validation" not in r, "Out-of-scope score")
            continue
        v = r["validation"]
        require(type(r["validationMs"]) is int and r["validationMs"] > 0, "Invalid validation duration")
        for field in ("sourceDigest", "policyDigest"):
            require(re.fullmatch("[0-9a-f]{64}", v[field]), "Invalid validation digest")
        require(r["build"] == (v["build"] and not v["blocked"]), "Build mismatch")
        if v["build"]:
            require(v["stages"] == ["passed"] * 3 and v["browser"], "Missing build or browser")
            require(v["checks"] == [r["checks"]] and len(r["checks"]) == 6
                    and all(type(c) is bool for c in r["checks"]), "Incorrect check results")
            profiles.add((v["browser"], v["policyDigest"]))
        else:
            require(not r["checks"] and not v["checks"], "Unevaluated tests must remain empty")
    require(len(profiles) <= 1, "Different acceptance environments")
    pairs = list(zip(rows[::2], rows[1::2], strict=True))
    require(all(a["tree"] == b["tree"] for a,b in pairs), "Mismatched starting trees")
    return dict(summary=batch["summary"], bothPassed=sum(success(a) and success(b) for a,b in pairs),
                neitherPassed=sum(not success(a) and not success(b) for a,b in pairs),
                failures=[[r["id"], r["provider"]] for r in rows if not success(r)])


def markdown(batch):
    audit_result = verify(batch)
    rows = batch["rows"]
    groups = audit_result["summary"]
    cases, key = catalog()
    labels = {
        "delivery": "满额免运费", "recipients": "邮件名单清洗", "duration": "时长格式化",
        "paging": "商品分页", "booking": "预约时段合并", "stock": "库存事件去重",
        "versions": "版本排序", "percentile": "延迟分位数", "prorate": "按权重分摊金额",
        "dependencies": "依赖分批", "windows": "滑动窗口限流", "replay": "乱序事件合并",
    }
    levels = {"basic":"基础", "intermediate":"进阶", "advanced":"复杂"}
    providers = {"codex":"Codex", "claude_code":"Claude Code"}

    def amount(n):
        return f"{n:,}" if n is not None else "未知"

    def detail(row):
        if success(row):
            return "通过"
        if row["state"] != "completed" or row["error"]:
            return "执行失败"
        if not row["scope"] or not row["diff"]:
            return "范围或差异未通过"
        if not row["build"]:
            return "构建或浏览器未通过"
        if row["interventions"]:
            return "发生干预"
        return "行为未通过"

    lines = [
        "# coding-v1 双 CLI 首次交付记录", "",
        f"共 {len(cases)} 道独立题，{len(rows)} 次真实编码交付尝试。"
        f"双方均通过 {audit_result['bothPassed']} 道，均未通过 {audit_result['neitherPassed']} 道。"
        f"共通过 {sum(success(r) for r in rows)}/{len(rows)} 次。", "",
        "| CLI | 首次通过 | 记录到的干预次数 | 派发至结束中位耗时 | 用量覆盖 | 总 Token | 每次成功分摊 Token |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for p, name in providers.items():
        g = groups[p]
        lines.append(f"| {name} | {g['firstPass']}/{g['assigned']} | {g['interventions']} | "
                     f"{g['medianElapsedMs']/1000:.2f} 秒 | {g['metered']}/{g['launches']} | "
                     f"{amount(g['tokens'])} | {amount(g['tokensPerSuccess'])} |")
    lines.extend([
        "", "## 逐题明细", "",
        "| 难度 | 题目 | CLI | 首次结果 | 行为检查 | 派发至结束（秒） | 独立验收（秒） | Token |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: |",
    ])
    for r in rows:
        c = next(c for c in cases if c["id"] == r["id"])
        checks = f"{sum(r['checks'])}/6" if r["checks"] else "未执行"
        timing = f"{r['validationMs']/1000:.2f}" if "validationMs" in r else "未执行"
        lines.append(f"| {levels[c['level']]} | {labels[c['id']]} | {providers[r['provider']]} | {detail(r)} | "
                     f"{checks} | {r['elapsedMs']/1000:.2f} | {timing} | {amount(r['tokens'])} |")
    lines.extend([
        "", "## 统计口径", "",
        "- 每题每个 CLI 仅一次机会。完成状态、文件范围、差异记录、独立构建与 6 组行为检查全部通过，且无额外用户消息或审批请求，才计首次通过。",
        "- 耗时从规划与派发开始，到任务队列执行结束。独立验收可与下一次交付重叠，不包含在派发耗时中。",
        "- 每次成功分摊用量包含失败消耗。任一回执缺失则对应组总量及均摊记为未知。两个 CLI 的缓存口径不同，用量不能换算为实际账单。",
        "- 每道题都是受控的单文件 TypeScript 修复。未覆盖跨仓库修改、多人协作或生产环境。12 道题不足以推断通用编程能力。",
        "", f"题集 SHA-256 `{key}`", "", f"执行协议摘要 `{batch['policy']}`",
    ])
    return "\n".join(lines) + "\n"


def verify_cell(directory, row):
    from app.automatic_validation import capture_validation_source

    label = row["id"] + "-" + row["provider"]
    cell = directory / label
    root = cell / "demo"
    require(read(cell / "launch.json") == {k:row[k] for k in ("id","provider","source")}, "Missing launch")
    require(row == read(cell / "result.json"), "Result mismatch")
    initial = read(cell / "delivery.json")
    require(initial == {k:v for k,v in row.items() if k not in
                        {"validation","validationMs","build","checks"}}, "Delivery mismatch")
    with closing(sqlite3.connect((cell / "runtime.sqlite3").resolve().as_uri()+"?mode=ro", uri=True)) as db:
        require(db.execute("pragma quick_check").fetchone() == ("ok",), "Invalid SQLite evidence")
        records = db.execute("select id,state,error_code,metrics_json,worktree_path from taskrun").fetchall()
        require(len(records) == 1, "Unexpected number of attempts")
        rid, state, error, metrics, worktree = records[0]
        require(Path(worktree).resolve() == root.resolve(), "Mismatched worktree")
        m = json.loads(metrics)
        require(state == row["state"] and error == row["error"] and m["adapterType"] == row["provider"]
                and not m.get("retryOfRunId"), "Run mismatch")
        receipt = m.get("providerUsage") or {}
        if row["tokens"] is not None:
            expected = {"codex": ("codex_result", "input_includes_cache_plus_output"),
                        "claude_code": ("claude_cli_result", "uncached_input_plus_cache_plus_output")}
            require((receipt.get("source"), receipt.get("tokenConvention")) == expected[row["provider"]],
                    "Unexpected CLI usage source")
        require(row["tokens"] == usage(row["provider"], receipt) and
                all(receipt.get(k) == v for k,v in row["usage"].items()), "Raw usage mismatch")
        count = db.execute("select count(*) from message where sender_type='user'").fetchone()[0]
        approvals = db.execute("select count(*) from taskrunevent where event_type='approval.requested'").fetchone()[0]
        require(row["interventions"] == count - 1 + approvals, "Intervention mismatch")
        diff = db.execute("select count(*) from artifact where artifact_type='diff' and task_run_id=?", (rid,)).fetchone()
        require(row["diff"] == bool(diff[0]), "Missing diff evidence")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

    require(git("rev-parse","HEAD^{tree}") == row["tree"], "Tree mismatch")
    scope = (git("diff","--name-only","HEAD","--") == TARGET
             and not git("ls-files","--others","--exclude-standard"))
    require(scope == row["scope"], "Scope mismatch")
    if scope:
        current, _ = capture_validation_source(root)
        require(current["sourceFingerprint"] == row["validation"]["sourceDigest"], "Changed source")


def verify_qualification(proof, batch):
    require(proof["digest"] == batch["digest"] and proof["policy"] == batch["policy"],
            "Qualification does not match this protocol")
    for kind in ("starter", "reference"):
        r = proof[kind]
        require(r["build"] and not r["blocked"] and r["stages"] == ["passed"] * 3, "Invalid qualification")
        require(len(r["checks"]) == 12 and all(
            len(v) == 6 and all(type(value) is bool for value in v)
            and all(v) == (kind == "reference") for v in r["checks"]), "Invalid grading control")
    require([r["provider"] for r in proof["smoke"]] == ["codex", "claude_code"] and
            all(r["source"] == "fixture" and r["tokens"] is None and success(r)
                for r in proof["smoke"]), "Missing offline provider control")
    for r in batch["rows"]:
        if r["scope"]:
            v = r["validation"]
            require(v["policyDigest"] == proof["reference"]["policyDigest"], "Grading profile changed")
            if v["build"]:
                require(v["browser"] == proof["reference"]["browser"], "Browser changed")


def audit(path):
    batch = read(path / "native.json" if path.is_dir() else path)
    result = verify(batch)
    if path == ARCHIVE / "native.json":
        verify_qualification(read(ARCHIVE / "qualified.json"), batch)
    if path.is_dir():
        plan = read(path / "plan.json")
        require(all(batch[k] == plan[k] for k in ("version","digest","policy")), "Plan mismatch")
        require(plan["order"] == [[r["id"],r["provider"]] for r in batch["rows"]], "Order mismatch")
        require(len(list(path.glob("*/launch.json"))) == len(batch["rows"]), "Unaccounted launch")
        for row in batch["rows"]:
            verify_cell(path, row)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path, nargs="?", default=ARCHIVE / "native.json")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    report = audit(args.path)
    if args.markdown:
        print(markdown(read(args.path / "native.json" if args.path.is_dir() else args.path)), end="")
    else:
        print(json.dumps(report, indent=2))
