"""Opt-in repository trials. Never collected by the regular test suite."""
import asyncio
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic

from sqlmodel import select

from app.claude_code_adapter import SubprocessClaudeCodeRunner
from app.codex_adapter import SubprocessCodexRunner
from app.group_execution import enqueue_ready_group_tasks
from app.group_summaries import capture_group_evidence
from app.models import Artifact, Message, Session, TaskRun, TaskRunEvent
from app.planning import plan_for_message
from app.provider_gateway import ProviderHealthResult
from app.run_engine import BoundedRunDispatcher
from app.task_runs import create_task_run
from benchmarks.repo_eval import (PROVIDERS, VERSION, catalog, cells, digest, expected, feedback,
                                  passed, paths, read, repair_roles, require)
from benchmarks.verify_delivery import usage
from repo_controls import policy, write
from repo_fixtures import assess, module, solution, workspace
from test_codex_adapter import FakeCodexProcess
from test_custom_agents import save
from test_parallel_bot_groups import git

ALIASES = {"frontend":"clientbot", "backend":"servicebot"}


def trial_policy():
    return digest([policy(), Path(__file__).read_text(encoding="utf8")])


def snapshot(root):
    tracked = git(root, "ls-files").splitlines()
    extra = git(root, "ls-files","--others").splitlines()
    result = {name:"untracked" for name in extra}
    for name in tracked:
        file = root / name
        require(not file.is_symlink() and file.resolve().is_relative_to(root.resolve()), "Linked path")
        if file.is_file():
            require(file.stat().st_size < 4_000_000, "Large output")
            result[name] = sha256(file.read_bytes()).hexdigest()
    return result


def changed(before, after):
    return sorted(k for k in set(before) | set(after) if before.get(k)!=after.get(k))


def configure(db, task, roles):
    bindings = {}
    for role, provider in roles.items():
        alias = ALIASES[role]
        tools = {} if provider=="codex" else dict(provider_id="local-claude-code-cli",tool_policy="claude_file_edit")
        if "contract" in task:
            scope = ("只负责后端，只改 apps/demo-api/app/main.py。" if role=="backend" else
                     "只负责前端，只改 apps/demo/src/App.tsx，使用相对路径 /api/contacts。")
        else:
            scope = ("从 apps/demo/src/pipeline.ts 和 types.ts 入手定位两个业务模块中的缺陷，"
                     "保持导出接口不变，只改这两个实现模块。两阶段都要独立正确，不能修改输入。")
        prompt = (scope + "不要改配置、测试、入口或其他文件，不要执行测试、Git、安装或联网。"
                  "直接修复并简要说明。任务要求：" + task["prompt"])
        profile = save(db, mention_alias=alias, display_name=alias.title(), role=role,
                       supported_targets=["demo-"+role], system_prompt=prompt, **tools)
        bindings[role] = dict(profileId=profile.id, mode=role)
    return bindings


def dispatch(db, task, bindings, roles, reason):
    group = len(roles)>1
    aliases = {ALIASES[k]: bindings[k] for k in roles}
    context = {"_botMode":"coordinated" if group else "direct","botBindings":aliases}
    text = " ".join("@"+a for a in aliases)
    text += " update demo app and backend contacts" if group else (
        " update demo backend API" if "backend" in roles else " update the demo app business logic")
    text += ". Follow the assigned requirements."
    if reason:
        text += " Failed checks: " + reason
    msg = Message(session_id=db.exec(select(Session)).one().id,sender_type="user",
                  content_md=text,context_json=json.dumps(context))
    db.add(msg)
    db.commit()
    tasks = plan_for_message(db,msg,text)
    require(len(tasks)==len(roles), "Wrong plan size")
    if group:
        require([json.loads(t.plan_json)["targetId"] for t in tasks]==["demo-backend","demo-frontend"],
                "Unexpected group roles")
        enqueue_ready_group_tasks(db)
    else:
        create_task_run(db,tasks[0].id)
    asyncio.run(BoundedRunDispatcher(max_concurrency=1).run_until_idle(db))
    db.expire_all()
    evidence = capture_group_evidence(db,msg.id) if group else None
    return [t.id for t in tasks], not group or bool(evidence and evidence["outcome"]=="completed")


def bind(patch, root, task, assigned, folder, source, launches, starts, number, inject):
    patch.setattr("app.group_planning.apply_native_group_plan",lambda *args: None)

    def install(cls, provider):
        start = cls.start

        def bounded(self, command, cwd, **kwargs):
            require(Path(cwd).resolve()==root.resolve(), "Wrong workspace")
            index = len(starts)
            require(index<len(assigned) and launches[provider]<12, "Exceeded budget")
            role = list(assigned)[index]
            require(assigned[role]==provider, "Wrong provider")
            before = snapshot(root)
            launches[provider] += 1
            record = dict(provider=provider,role=role,number=launches[provider],round=number,
                          source=source,pre=digest(before))
            write(folder / f"launch-{number}-{role}.json",record)
            starts.append((record,before))
            if source=="native":
                return start(self,command,cwd,**kwargs)
            for path,data in solution(task,role).items():
                if inject and number==1 and path==paths(task)[role][-1]:
                    data = module(task,1,"starter") + "// incomplete fixture\n"
                (root / path).write_bytes(data.encode())
            events = ([dict(type="item.completed",item=dict(type="agent_message",text="Done")),
                       dict(type="turn.completed")] if provider=="codex"
                      else [dict(type="result",subtype="success",result="Done")])
            return FakeCodexProcess(stdout="".join(json.dumps(v)+"\n" for v in events))
        patch.setattr(cls,"start",bounded)

    if source=="fixture":
        def health(self,p):
            return ProviderHealthResult(provider_id=p.provider_id,adapter_type=p.adapter_type,
                                        status="healthy",available=True,reason="offline fixture")
        patch.setattr("app.provider_gateway.ProviderHealthProbe._check_cli_provider",health)
    install(SubprocessCodexRunner,"codex")
    install(SubprocessClaudeCodeRunner,"claude_code")


def receipt(db, task_id):
    runs = db.exec(select(TaskRun).where(TaskRun.task_id==task_id)).all()
    require(len(runs)==1, "Missing or repeated TaskRun")
    run = runs[0]
    meta = json.loads(run.metrics_json)
    require(not meta.get("retryOfRunId"), "Unexpected system retry")
    adapter = meta["adapterType"]
    data = meta.get("providerUsage") or {}
    tokens = usage(adapter,data)
    fields = ["status","inputTokens","outputTokens","cacheReadInputTokens","cacheCreationInputTokens","tokenTotal"]
    diff = db.exec(select(Artifact.id).where(Artifact.task_run_id==run.id,Artifact.artifact_type=="diff")).first()
    return dict(adapter=adapter,state=run.state,error=run.error_code,diff=bool(diff),tokens=tokens,
                usage={k:data.get(k) for k in fields})


def execute(folder, task, roles, tree, monkeypatch, launches, source, inject=False):
    with workspace(folder,task) as (db,root):
        require(git(root,"rev-parse","HEAD^{tree}")==tree,"Starter tree changed")
        original = snapshot(root)
        bindings = configure(db,task,roles)
        allowed = paths(task)
        attempts = []
        assigned = roles
        reason = ""
        for number in (1,2):
            starts = []
            before = snapshot(root)
            with monkeypatch.context() as patch:
                bind(patch,root,task,assigned,folder,source,launches,starts,number,inject)
                begin = monotonic()
                ids,group_ok = dispatch(db,task,bindings,assigned,reason)
                dispatch_ms = round((monotonic()-begin)*1000)
            after = snapshot(root)
            require(len(starts)==len(ids), "Interrupted dispatch; retain incomplete batch")
            require(starts[0][1]==before,"Changed before launch")
            records = []
            for (launch,inputs), outputs, task_id in zip(starts,[s[1] for s in starts[1:]]+[after],ids,strict=True):
                r = receipt(db,task_id)
                require(r["adapter"]==launch["provider"],"Adapter mismatch")
                records.append(dict(launch,**r,changes=changed(inputs,outputs),post=digest(outputs)))
            delta = changed(original,after)
            in_scope = (set(delta)=={p for files in allowed.values() for p in files}
                        and all(r["changes"] and set(r["changes"])<=set(allowed[r["role"]]) for r in records)
                        and git(root,"rev-parse","HEAD^{tree}")==tree)
            messages = db.exec(select(Message).where(Message.sender_type=="user")).all()
            approvals = db.exec(select(TaskRunEvent).where(TaskRunEvent.event_type=="approval.requested")).all()
            interventions = len(messages)-number+len(approvals)
            eligible = bool(group_ok and in_scope and interventions==0 and all(
                r["state"]=="completed" and r["diff"] and not r["error"] for r in records))
            print("RUN",folder.name,number,[(r["role"],r["state"],r["error"],r["changes"]) for r in records],
                  "scope",in_scope,"group",group_ok,flush=True)
            details = dict(round=number,records=records,dispatchMs=dispatch_ms,eligible=eligible,scope=in_scope,
                           groupComplete=group_ok,interventions=interventions,feedback=reason)
            write(folder / f"delivery-{number}.json",details)
            start = monotonic()
            result = assess(root,task) if eligible else dict(build=False,count=0,failed=[])
            require(after==snapshot(root),"Unstable grading input")
            row = dict(details,**result,validationMs=round(1000*(monotonic()-start)))
            attempts.append(row)
            write(folder / f"attempt-{number}.json",row)
            print("GRADE",folder.name,number,passed(task,row),row["failed"],flush=True)
            follow = repair_roles(task,row)
            if not follow:
                break
            assigned = {k:roles[k] for k in follow}
            reason = feedback(task,row)
        result = dict(id=task["id"],roles=roles,tree=tree,source=source,attempts=attempts,
                      first=passed(task,attempts[0]),final=passed(task,attempts[-1]))
        write(folder / "result.json",result)
        return result


def controls():
    path = Path(os.environ["AGENTHUB_REPO_CONTROLS"]).resolve()
    data = read(path)
    tasks,key = catalog()
    require(data["digest"]==key and data["policy"]==policy(),"Stale controls")
    for task, row in zip(tasks,data["rows"],strict=True):
        a,b = row["starter"],row["reference"]
        require(row["id"]==task["id"] and a["count"]==b["count"]==len(expected(task)) and a["failed"]
                and b["build"] and not b["failed"],"Unqualified input")
    return data


def test_smoke(tmp_path_factory,monkeypatch):
    output = tmp_path_factory.getbasetemp().parent
    data = controls()
    tasks,key = catalog()
    print("FIXTURE",output,flush=True)
    rows = []
    launches = Counter()
    for index, cell_index in [(0,0),(4,8),(5,9)]:
        task = tasks[index]
        roles = cells(tasks)[cell_index][1]
        result = execute(output/task["id"],task,roles,data["rows"][index]["tree"],monkeypatch,
                         launches,"fixture",inject=index==0)
        require(result["final"] and result["first"]==(index!=0),"Invalid simulation")
        rows.append(result)
    write(output/"qualified.json",dict(digest=key,policy=trial_policy(),source="fixture",rows=rows))


def test_native(tmp_path_factory,monkeypatch):
    output = tmp_path_factory.getbasetemp().parent
    require(not os.getenv("CI") and os.environ.get("AGENTHUB_REPO_AUTH")=="6+6-per-cli",
            "A new per-provider budget must be approved")
    data = controls()
    tasks,key = catalog()
    signature = trial_policy()
    q = Path(os.environ["AGENTHUB_REPO_QUALIFIED"]).resolve()
    proof = read(q)
    require(proof["source"]=="fixture" and proof["digest"]==key and proof["policy"]==signature,
            "Stale simulation")
    for idx,row in zip((0,4,5),proof["rows"],strict=True):
        require(row["id"]==tasks[idx]["id"] and row["tree"]==data["rows"][idx]["tree"]
                and row["source"]=="fixture" and row["final"] and row["first"]==(idx!=0),
                "Unqualified simulation")
    for name in ("CODEX_CLI_PATH","CLAUDE_CODE_CLI_PATH"):
        require(Path(os.environ[name]).is_file(), "Missing executable")
    write(q.with_suffix(".consumed.json"),dict(output=output.name,digest=key))
    write(output/"plan.json",dict(digest=key,policy=signature,cells=cells(tasks)))
    print("NATIVE",output,flush=True)
    launches = Counter()
    rows = []
    index = {t["id"]:(t,ctl) for t,ctl in zip(tasks,data["rows"],strict=True)}
    for pos,(name,roles) in enumerate(cells(tasks),1):
        task,control = index[name]
        require(catalog()[1]==key and trial_policy()==signature,"Source drift")
        row = execute(output/f"{pos:02}-{name}",task,roles,control["tree"],monkeypatch,launches,"native")
        rows.append(row)
        for attempt in row["attempts"]:
            if attempt["build"]:
                reference = control["reference"]
                require(attempt["profile"]==reference["profile"] and attempt["browser"]==reference["browser"],
                        "Acceptance environment changed")
    write(output/"native.json",dict(version=VERSION,digest=key,policy=signature,rows=rows,launches=dict(launches)))
    print("COMPLETE",launches,flush=True)
