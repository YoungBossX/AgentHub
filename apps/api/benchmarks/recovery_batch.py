"""Independent, single-use operator batch. No retries and no mutation of old batches."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

from benchmarks import compound_eval as v5, multilingual_eval as v4
from benchmarks.compound_batch import policy as paired_policy
from benchmarks.multilingual_eval import API, ROOT, digest, read, require, write
from benchmarks.recovery_eval import qualify
from benchmarks.verify_repo import verify_local

CELLS = [[name, "claude_code"] for name in ("p04", "r05", "r07", "r10")] + [
    ["r07", "codex"], ["r10", "codex"]]


def feedback(name, provider):
    if provider == "claude_code":
        return ""
    return {"r07": "有效位计算还需保持小上界、零和负上界的兼容性。",
            "r10": "注意保留原有中性灰的浮点通道表示，避免修改正常的转换路径。"}[name]


def policy():
    files = [Path(__file__), API/"tests/recovery_native.py", API/"benchmarks/recovery_eval.py",
             API/"app/claude_code_adapter.py", API/"app/codex_adapter.py"]
    return digest([paired_policy(), *[p.read_text(encoding="utf8") for p in files]])


def verify(root, plan):
    require(read(root/"plan.json") == plan and plan["policy"] == policy(), "Plan changed")
    rows = []
    for name, provider in CELLS:
        folder = root/f"{name}-{provider}"
        result = read(folder/"result.json")
        row, = result["attempts"]
        record, = row["records"]
        require(result["id"] == name and result["provider"] == record["provider"] == provider
                and result["source"] == record["source"] == plan["source"]
                and row["feedback"] == feedback(name, provider), "Unexpected delivery")
        verify_local(folder, result)
        if plan["source"] == "fixture":
            require(row["eligible"] and row["passed"] and row["checks"] == [True]*(6 if name == "p04" else 64)
                    and not any(row["differences"].values()), "Calibration failed")
        rows.append(digest(result))
    return rows


def launch(root, index, plan):
    env = dict(os.environ, AH_RECOVERY_ROOT=str(root), AH_RECOVERY_INDEX=str(index),
               AGENTHUB_DATABASE_URL="sqlite:///"+(root/f"bootstrap-{index}.db").as_posix(),
               AGENTHUB_LLM_PLANNER_ENABLED="false", AGENTHUB_LLM_PLANNER_PROVIDER="disabled")
    for key in ("AGENTHUB_EVAL_CI", "AGENTHUB_OPERATIONS_CONFIG", "PYTEST_ADDOPTS", "AGENTHUB_COMPARE"):
        env.pop(key, None)
    if plan["source"] == "native":
        env["AH_RECOVERY_AUTH"] = digest(plan)
    code = "import sys; sys.path.insert(0,'tests'); from recovery_native import worker; worker()"
    subprocess.run([sys.executable, "-c", code], cwd=API, env=env, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["fixture", "native"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--old-v5", type=Path, required=True)
    parser.add_argument("--approved-4-claude-2-codex", action="store_true")
    args = parser.parse_args()
    base = args.root.resolve()
    require(not base.is_relative_to(ROOT), "External evidence required")
    proof = base/"fixture"
    root = base/args.action
    if args.action == "native":
        require(not os.getenv("CI") and args.approved_4_claude_2_codex, "Explicit approval required")
        for key in ("CLAUDE_CODE_CLI_PATH", "CODEX_CLI_PATH"):
            require(Path(os.environ[key]).is_file(), "Missing local CLI")
    cases, _ = v4.catalog()
    v4.audit(cases, read(v4.ARCHIVE/"controls.json"))
    calibration = qualify(args.old_v5.resolve(), *v5.audit()[:3])
    plan = dict(source="fixture", cells=CELLS, policy=policy(), calibration=calibration,
                image=os.environ["AGENTHUB_EVAL_PYTHON_IMAGE"])
    if args.action == "native":
        rows = verify(proof, plan)
        require(rows == read(proof/"verified.json"), "Unverified fixture")
        plan = dict(plan, source="native", proof=digest(rows))
    root.mkdir()
    if args.action == "native":
        write(proof/"consumed.json", digest(plan))
    write(root/"plan.json", plan)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda i: launch(root, i, plan), range(len(CELLS))))
    write(root/"verified.json", verify(root, plan))


if __name__ == "__main__":
    main()
