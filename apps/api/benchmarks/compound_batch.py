"""Explicit operator entry point. No network access during archive checks or rehearsals."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

from benchmarks.coding_eval import API, digest, read, require
from benchmarks.compound_eval import ARCHIVE, ROOT, VERSION, audit
from benchmarks.compound_trial import policy as scorer, rehearse, writable
from benchmarks.multilingual_batch import PROVIDERS, folder, policy as dispatcher
from benchmarks.multilingual_eval import write
from benchmarks.verify_repo import verify_local

PREFIX = "apps/demo/src/library/"


def policy():
    return digest([scorer(), dispatcher(), Path(__file__).read_text(encoding="utf8"),
                   (API/"tests/compound_native.py").read_text(encoding="utf8")])


def instruction(start):
    modules = "、".join(k[4:] for k in sorted(start) if writable(k))
    return ("请在隔离 Demo 中实际修复以下故障。项目根目录为 " + PREFIX +
            "，下文所有相对路径均相对于这个子目录。只读该项目，只修改其中已有的 src/*.js 实现，"
            "不要改外层应用，不要执行脚本、Git、测试或安装依赖。不可联网，不要硬编码。收到反馈后在当前修改基础上继续。"
            "完成后简短说明。\n" + start["TASK.md"] + "src 目录模块索引（未标注故障位置）\n" + modules)


def schedule(tasks, source):
    if source == "fixture":
        return [["r01","codex"],["r06","claude_code"],["r12","codex"],["r12","claude_code"]]
    return [[key, p] for n, key in enumerate(tasks) for p in (PROVIDERS if n % 2 == 0 else PROVIDERS[::-1])]


def check_fixture(data, tasks):
    require(data["source"] == "fixture" and data["cells"] == schedule(tasks, "fixture")
            and data["policy"] == policy() and data["version"] == VERSION, "Invalid fixture")
    for cell, row in zip(data["cells"], data["rows"], strict=True):
        require([row["id"],row["provider"]] == cell and row["source"] == "fixture"
                and row["final"] and len(row["attempts"]) == (3 if row["id"] == "r06" else 1),
                "Failed adapter rehearsal")


def launch(root, i, cell):
    target = folder(root, i, cell)
    if target.exists():
        require((target/"result.json").is_file(), "Unresolved cell "+target.name)
        return read(target/"result.json")
    env = dict(os.environ, AH_COMPOUND_ROOT=str(root), AH_COMPOUND_INDEX=str(i),
               AGENTHUB_DATABASE_URL="sqlite:///"+(root/f"bootstrap-{i}.db").as_posix(),
               AGENTHUB_LLM_PLANNER_ENABLED="false", AGENTHUB_LLM_PLANNER_PROVIDER="disabled")
    for key in ("AGENTHUB_EVAL_CI", "AGENTHUB_OPERATIONS_CONFIG", "PYTEST_ADDOPTS", "AGENTHUB_COMPARE"):
        env.pop(key, None)
    code = "import sys; sys.path.insert(0,'tests'); from compound_native import worker; worker()"
    result = subprocess.run([sys.executable, "-c", code], cwd=API, env=env)
    require(result.returncode == 0, "Worker failed "+target.name)
    return read(target/"result.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["fixture", "native", "continue"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--proof", type=Path)
    parser.add_argument("--approved-12-plus-24-per-cli", action="store_true")
    args = parser.parse_args()
    tasks, repos, data, _ = audit()
    require(read(ARCHIVE/"rehearsal.json") == rehearse(ARCHIVE, tasks, repos, data, False), "Calibration drift")
    root = args.root.resolve()
    require(not root.is_relative_to(ROOT), "External evidence directory required")
    source = "fixture" if args.action == "fixture" else "native"
    plan = dict(version=VERSION, source=source, policy=policy(), cells=schedule(tasks, source))
    if source == "native":
        require(not os.getenv("CI") and args.approved_12_plus_24_per_cli and args.proof, "Approval required")
        for name in ("CODEX_CLI_PATH", "CLAUDE_CODE_CLI_PATH"):
            require(Path(os.environ[name]).is_file(), "Missing local CLI")
        proof = args.proof.resolve()
        fixture = read(proof/"fixture.json")
        check_fixture(fixture, tasks)
        for i, row in enumerate(fixture["rows"]):
            verify_local(folder(proof,i,fixture["cells"][i]), row)
        plan["qualification"] = digest(fixture)
        os.environ["AH_COMPOUND_AUTH"] = "12+24"
        marker = dict(root=str(root), plan=digest(plan))
    if args.action == "continue":
        require(read(root/"plan.json") == plan and read(proof/"consumed.json") == marker, "Wrong continuation")
    else:
        root.mkdir()
        if source == "native":
            write(proof/"consumed.json", marker)
        write(root/"plan.json", plan)
    rows = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for offset in range(0,len(plan["cells"]),4):
            group = plan["cells"][offset:offset+4]
            futures = [pool.submit(launch,root,offset+i,c) for i,c in enumerate(group)]
            rows.extend(f.result() for f in futures)
            print("COMPLETE",len(rows),"first",sum(r["first"] for r in rows),
                  "final",sum(r["final"] for r in rows),flush=True)
    require(plan["policy"] == policy(), "Protocol changed")
    batch = dict(plan, rows=rows)
    if source == "fixture":
        check_fixture(batch, tasks)
    write(root/(source+".json"), batch)


if __name__ == "__main__":
    main()
