"""Opt-in developer trial. Excluded from default test discovery."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from time import monotonic

from sqlmodel import select

from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.models import Message, Session
from app.planning import plan_for_message
from app.provider_gateway import ProviderHealthResult
from app.run_engine import BoundedRunDispatcher
from app.task_runs import create_task_run
from benchmarks.coding_eval import (API, TARGET, VERSION, PROVIDERS, catalog, digest, matrix,
                                    read, require, success, summarize)
from benchmarks.coding_grader import grade, seed
from benchmarks.verify_delivery import usage
from test_codex_adapter import FakeCodexProcess
from test_custom_agents import save
from test_group_auto_execution import group_runtime
from test_parallel_bot_groups import git, prepare

INSTRUCTION = (
    "仅修复 apps/demo/src/rules.ts 的 solve 函数，读取该文件后直接编辑。保持导出签名。"
    "同步纯函数，禁止修改输入，不可依赖外部数据。不要改其他文件、执行测试、联网、安装或使用 Git。"
    "无需提问，完成后简短说明。需求如下。"
)


def policy():
    files = [Path(__file__), API / "benchmarks/coding_grader.py", API / "benchmarks/coding_eval.py",
             API.parents[1] / "scripts/coding-eval-check.mjs"]
    return digest([f.read_text(encoding="utf8") for f in files])


def write(path, value):
    with path.open("x", encoding="utf8") as f:
        json.dump(value, f, indent=2, sort_keys=True)


def oracle(output, cases):
    proof = {}
    for kind in ("starter", "reference"):
        directory = output / ("db-" + kind)
        directory.mkdir()
        runtime = group_runtime(directory, directory / "demo")
        _, src = next(runtime)
        try:
            root = prepare(src)
            seed(src, cases, kind)
            result = grade(root, cases)
            require(result["build"] and not result["blocked"], "Browser or build failure")
            for case, checks in zip(cases, result["checks"], strict=True):
                require(all(checks) == (kind=="reference"), case["id"])
            proof[kind] = result
        finally:
            runtime.close()
    return proof


def gate(patch, repo, case, provider, source, cell, launch):
    def bind(cls, adapter):
        start = cls.start

        def bounded(self, command, cwd, **kwargs):
            require(Path(cwd).resolve()==repo.resolve() and provider==adapter, "Wrong root or provider")
            require(git(repo, "status", "--porcelain") == "", "Unclean start")
            launch(adapter)
            write(cell / "launch.json", dict(provider=adapter, id=case["id"], source=source))
            if source=="native":
                return start(self, command, cwd, **kwargs)
            rule = repo / TARGET
            rule.write_text(rule.read_text(encoding="utf8").replace(case["starter"],case["reference"]),encoding="utf8")
            events = ([dict(type="item.completed",item=dict(type="agent_message",text="Done")),dict(type="turn.completed")]
                      if provider=="codex" else [dict(type="result",subtype="success",result="Done")])
            return FakeCodexProcess(stdout="".join(json.dumps(e)+"\n" for e in events))

        patch.setattr(cls, "start", bounded)

    if source=="fixture":
        def health(self, p):
            return ProviderHealthResult(provider_id=p.provider_id, adapter_type=p.adapter_type,
                                        status="healthy", available=True, reason="offline fixture")
        patch.setattr("app.provider_gateway.ProviderHealthProbe._check_cli_provider", health)
    bind(SubprocessCodexRunner, "codex")
    bind(SubprocessClaudeCodeRunner, "claude_code")


def dispatch(db, case, provider):
    config = {} if provider=="codex" else dict(provider_id="local-claude-code-cli", tool_policy="claude_file_edit")
    profile = save(db, mention_alias="alpha", display_name="Alpha", system_prompt=INSTRUCTION + case["prompt"], **config)
    context = {"_botMode":"direct", "botBindings":{"alpha":{"profileId":profile.id, "mode":"frontend"}}}
    msg = Message(session_id=db.exec(select(Session)).one().id, sender_type="user",
                  content_md="@alpha update the demo app business logic in apps/demo/src/rules.ts. "
                             "Follow the assigned solve requirements. " + case["prompt"],
                  context_json=json.dumps(context))
    db.add(msg)
    db.commit()
    tasks = plan_for_message(db, msg, msg.content_md)
    require(len(tasks)==1, "Unexpected task count")
    create_task_run(db, tasks[0].id)
    asyncio.run(BoundedRunDispatcher(max_concurrency=1).run_until_idle(db))


def evidence(cell, provider):
    uri = (cell / "runtime.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        require(db.execute("pragma quick_check").fetchone()==("ok",), "Invalid database")
        records = db.execute("select state,error_code,metrics_json,id from taskrun").fetchall()
        require(len(records)==1, "Unexpected TaskRun count")
        state, error, raw, run = records[0]
        metrics = json.loads(raw)
        require(metrics["adapterType"]==provider and not metrics.get("retryOfRunId"), "Unexpected adapter or retry")
        diff = db.execute("select count(*) from artifact where task_run_id=? and artifact_type='diff'",(run,)).fetchone()[0]
        messages = db.execute("select count(*) from message where sender_type='user'").fetchone()[0]
        approvals = db.execute("select count(*) from taskrunevent where event_type='approval.requested'").fetchone()[0]
        require(messages>=1, "Missing request")
    receipt = metrics.get("providerUsage") or {}
    tokens = usage(provider, receipt)
    fields = ("status","inputTokens","outputTokens","cacheReadInputTokens","cacheCreationInputTokens","tokenTotal")
    return dict(state=state,error=error,diff=bool(diff),interventions=messages-1+approvals,
                tokens=tokens, usage={k:receipt.get(k) for k in fields})


def execute(output, case, provider, source, patch, launch):
    cell = output / (case["id"] + "-" + provider)
    cell.mkdir()
    runtime = group_runtime(cell, cell / "demo")
    db, src = next(runtime)
    try:
        root = prepare(src)
        seed(src, [case], "starter")
        git(root,"add","apps/demo/src")
        git(root,"commit","-qm","Isolated business rule")
        tree = git(root,"rev-parse","HEAD^{tree}")
        gate(patch, root, case, provider, source, cell, launch)
        begin = monotonic()
        dispatch(db, case, provider)
        elapsed = round((monotonic()-begin)*1000)
    finally:
        runtime.close()
    row = dict(id=case["id"], provider=provider, source=source, tree=tree,
               elapsedMs=elapsed, calls=int((cell / "launch.json").exists()), **evidence(cell,provider))
    row["scope"] = (git(root,"rev-parse","HEAD^{tree}")==tree and
                    git(root,"diff","--name-only","HEAD","--")==TARGET and
                    not git(root,"ls-files","--others","--exclude-standard"))
    print("DELIVERY", case["id"], provider, row["state"], row["error"], row["scope"], row["tokens"], flush=True)
    write(cell / "delivery.json", row)
    return cell, row


def score_cell(cell, row, case):
    result = dict(row, checks=[], build=False)
    if row["scope"]:
        begin = monotonic()
        receipt = grade(cell / "demo", [case])
        result.update(build=receipt["build"] and not receipt["blocked"],
                      checks=receipt["checks"][0] if receipt["checks"] else [],
                      validationMs=round((monotonic()-begin)*1000), validation=receipt)
    write(cell / "result.json", result)
    print("GRADE", row["id"], row["provider"], success(result), sum(result["checks"]), flush=True)
    return result



def test_qualification(tmp_path_factory, monkeypatch):
    output = tmp_path_factory.getbasetemp().parent
    cases, key = catalog()
    proof = dict(digest=key, policy=policy(), **oracle(output, cases))
    smoke = []
    for provider in PROVIDERS:
        with monkeypatch.context() as patch:
            cell, row = execute(output, cases[0], provider, "fixture", patch, lambda _: None)
        smoke.append(score_cell(cell, row, cases[0]))
        require(success(smoke[-1]) and row["tokens"] is None, "Fixture dispatch failed")
    require(smoke[0]["tree"]==smoke[1]["tree"], "Fixture trees differ")
    write(output / "qualified.json", dict(proof, smoke=smoke))


def test_native(tmp_path_factory, monkeypatch):
    output = tmp_path_factory.getbasetemp().parent
    require(os.getenv("AGENTHUB_CODING_AUTH")=="codex=12,claude_code=12", "Explicit authorization required")
    cases, key = catalog()
    path = Path(os.environ["AGENTHUB_CODING_QUALIFIED"]).resolve()
    qualification = read(path)
    require(qualification["digest"]==key and qualification["policy"]==policy(), "Stale qualification")
    for kind in ("starter","reference"):
        evidence_row = qualification[kind]
        require(evidence_row["build"] and not evidence_row["blocked"] and len(evidence_row["checks"])==12
                and all(len(v)==6 and all(v)==(kind=="reference") for v in evidence_row["checks"]), "Bad qualification")
    require([r["provider"] for r in qualification["smoke"]]==list(PROVIDERS)
            and all(r["source"]=="fixture" and success(r) for r in qualification["smoke"]), "Smoke gate failed")
    for name in ("CODEX_CLI_PATH", "CLAUDE_CODE_CLI_PATH"):
        require(Path(os.environ[name]).is_file(), "CLI path unavailable")
    write(path.with_suffix(".consumed.json"), dict(output=output.name, digest=key))
    write(output / "plan.json", dict(version=VERSION,digest=key,policy=policy(),order=matrix(cases)))
    print("NATIVE BATCH",output,flush=True)
    launches = set()
    jobs = []
    index = {c["id"]: c for c in cases}
    with ThreadPoolExecutor(max_workers=1) as pool:
        for cid, provider in matrix(cases):
            def launch(adapter):
                pair = (cid, adapter)
                require(adapter==provider and pair not in launches and
                        sum(p==provider for _,p in launches)<12, "Budget exhausted")
                launches.add(pair)

            for job in jobs:
                if job.done():
                    job.result()
            with monkeypatch.context() as patch:
                cell, row = execute(output,index[cid],provider,"native",patch,launch)
            jobs.append(pool.submit(score_cell,cell,row,index[cid]))
            require(row["calls"]==1, "No provider launched, inspect the cell before continuing")
        rows = [job.result() for job in jobs]
    require(policy()==qualification["policy"] and catalog()[1]==key, "Batch changed during execution")
    require(all(a["tree"]==b["tree"] for a,b in zip(rows[::2],rows[1::2])), "Unpaired sources")
    result = dict(version=VERSION, digest=key, policy=policy(), rows=rows, summary=summarize(rows,"native"))
    write(output / "native.json", result)
    print("SUMMARY",result["summary"],flush=True)
