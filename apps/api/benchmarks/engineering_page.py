"""Build or validate the public view without reading any external run folders."""
import argparse
import json
import re

from benchmarks.coding_eval import read, require
from benchmarks.compound_eval import ROOT
from benchmarks.engineering import ARCHIVE, catalog
from benchmarks.verify_engineering import verify


def public(data):
    cases, _, _ = catalog()
    result = {}
    for name, rows in data["rows"].items():
        control = data["calibration"]["controls"][name]
        evidence = []
        for row in rows:
            evidence.append(dict(provider=row["provider"], edits=row["edits"],
                                 passed=64-len(row["missing"]) if row["eligible"] else None,
                                 error=row["error"], tokens=row["tokens"], dispatchMs=row["dispatchMs"]))
        case = cases[name]
        result[name] = dict(repo=case["repo"], title=case["title"], symptom=case["symptom"],
                            rows=evidence, start=64-len(control["start"]),
                            onlyA=64-len(control["right"]), onlyB=64-len(control["left"]))
    example = result["e02"]
    initial, first, reference = data["supplement"]["e02"]
    require(initial == ["2","1"] and first == reference == ["1","0"], "Wrong example")
    example["example"] = "按字段对 [0, 2] 求均值却得到 2。查找 [3, 3] 的首个最大值，返回了第二个元素的索引 1。"
    example["rows"][0]["example"] = "均值恢复为 1，并列最大值返回索引 0。"
    counts = data["totals"]
    a, b, c = (counts[k] for k in ("single", "relay", "gated"))
    finding = (f"固定接力多调用了 {b['calls']-a['calls']} 次 CLI，通过题数从 {a['passed']} 题变为 {b['passed']} 题。"
               f"按需回放比固定接力少调用 {b['calls']-c['calls']} 次。")
    if a["passed"] == a["tasks"] == b["passed"] and not b["unreported"]:
        finding = (f"{a['tasks']} 题首轮已全部通过。按需接力回放可跳过 {b['calls']-c['calls']} 次调用，"
                   f"比固定接力少用 {1-c['tokens']/b['tokens']:.2%} 的 Token。")
    if b["unreported"]:
        finding += f" * 有 {b['unreported']} 次调用未报告 Token，仅合计已知用量。"
    reviews = [rows[1] for rows in data["rows"].values() if len(rows) == 2]
    changed = sum(r["eligible"] for r in reviews)
    unchanged = sum(r["error"] == "TASK_RUN_NO_CHANGES" for r in reviews)
    budget = sum(r["error"] == "CLAUDE_CODE_BUDGET_EXCEEDED" for r in reviews)
    failed = len(reviews) - changed - unchanged - budget
    breakdown = (f"{len(reviews)} 次复核中，{unchanged} 次未改动文件，"
                 f"{budget} 次触发 Claude Code 单次预算上限，产生 {changed} 份有效新补丁。")
    if failed:
        breakdown += f"另有 {failed} 次其他异常。"
    if len(reviews) < a["tasks"]:
        breakdown += f"另有 {a['tasks']-len(reviews)} 题首轮未交付，未接力。"
    return dict(cases=result, totals=counts, finding=finding, breakdown=breakdown)


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--render", action="store_true")
    data = read(ARCHIVE/"paired.json")
    verify(data)
    path = ROOT/"index.html"
    html = path.read_text(encoding="utf8")
    block, = re.finditer(r'<script type="application/json" id="trial-data">([^<]+)</script>', html)
    payload = public(data)
    if args.parse_args().render:
        body = json.dumps(payload, ensure_ascii=False, separators=(",",":")).replace("<", r"\u003c")
        html = html[:block.start(1)] + body + html[block.end(1):]
        path.write_text(html, encoding="utf8", newline="\n")
    else:
        require(json.loads(block[1]) == payload, "Page differs from benchmark")
    print(payload["finding"])


if __name__ == "__main__":
    main()
