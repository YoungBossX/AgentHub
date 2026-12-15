"""Named host dispatch. No command, path or SSH options supplied by the caller."""
import json
import os
from time import monotonic
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import Field

from app.automation import check_daily
from app.custom_agents import require_custom_agent
from app.dependencies import get_db, get_worktree_service
from sqlmodel import select

from app.models import Session, Task
from app.operations import Name, Strict, options
from app.operator_tools import checked, consult, invoke
from app.routes.messages import create_message
from app.schemas import MessageCreateRequest

router = APIRouter(prefix="/remote")


def command(host):
    exe = Path(host.executable)
    if not exe.is_absolute() or not exe.is_file():
        raise ValueError()
    if host.platform == "wsl":
        if exe.name.lower() != "wsl.exe":
            raise ValueError()
        return [str(exe), "--distribution", host.alias, "--exec", "python3", "-m", "app.remote_worker"]
    if exe.name.lower() not in ("ssh", "ssh.exe"):
        raise ValueError()
    python = "python" if host.platform == "windows" else "python3"
    return [str(exe), "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
            "-oClearAllForwardings=yes", "-oForwardAgent=no", "-oConnectTimeout=8",
            host.alias, python, "-m", "app.remote_worker"]


def exchange(host, body, timeout=30):
    profile = options().hosts[host]
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "LANG") if k in os.environ}
    raw = invoke(command(profile), env, json.dumps(checked(body), ensure_ascii=False), timeout)
    response = checked(json.loads(raw))
    if not isinstance(response.get("result"), str) or not response["result"]:
        raise ValueError()
    return response


class Job(Strict):
    name: Name
    action: Literal["analyze", "check", "develop", "progress", "health"]
    confirmed: bool = False
    message: Name | None = None
    text: str = Field(default="", max_length=6000)
    account: Name | None = None


@router.post("/worker")
def receive(job: Job, background: BackgroundTasks, db=Depends(get_db), service=Depends(get_worktree_service)):
    cfg = options()
    if job.action == "analyze":
        bot = cfg.analysts.get(job.name)
        if not bot or bot.host or not job.text:
            raise HTTPException(404)
        return {"result": consult(job.name, job.account, job.text)[:7000]}
    binding = cfg.workers.get(job.name)
    session = db.get(Session, binding.session) if binding else None
    if not session or session.session_type not in ("demo", "project") or session.archived_at:
        raise HTTPException(404)
    if session.session_type == "project":
        from app.managed_projects import project_target
        try:
            project_target(db, session)
        except ValueError:
            raise HTTPException(409, "项目绑定已失效") from None
    if job.action == "health":
        try:
            require_custom_agent(db, session.workspace_id, binding.profile)
        except ValueError:
            return {"result": "连接正常 · Bot 不可用"}
        return {"result": "连接正常 · " + ("可派单" if binding.allowTasks else "仅可查看")}
    if job.action == "check":
        return {"result": check_daily(db, session, service)[:3000]}
    if job.action == "progress":
        from app.mobile import progress
        data = progress(db, session, limit=4, message=job.message)
        return {"result": "\n".join(f"{r['title']} · {r['state']}\n{r['diff'][:1200]}" for r in data) or "暂无任务"}
    if not binding.allowTasks or not job.confirmed or not job.text.strip() or "@" in job.text:
        raise HTTPException(403)
    try:
        bot = require_custom_agent(db, session.workspace_id, binding.profile)
    except ValueError:
        raise HTTPException(403) from None
    message = create_message(session.id, MessageCreateRequest(
        contentMd=f"@{bot.mention_alias} {checked(job.text)}", botMode="direct"), background, db)
    planned = db.exec(select(Task).where(Task.session_id == session.id,
                                           Task.created_by_message_id == message.id)).all()
    state = f"已生成 {len(planned)} 个任务" if planned else "未生成执行任务，请查看目标会话回复"
    if len(planned) == 1:
        from app.mobile_dispatch import request_start
        from app.routes.messages import schedule_task_run_execution
        dispatch = request_start(db, planned[0], worker=job.name)
        if dispatch == "queued":
            schedule_task_run_execution(background)
        state += " · " + {"queued": "已入队", "waiting_dependency": "等待前置任务", "waiting_target_lock": "等待工作区",
                 "blocked": "受阻，请检查目标会话"}.get(dispatch, "请在目标会话核对启动条件")
    return {"message": message.id, "result": f"@{bot.mention_alias} · {state} · 消息 {message.id}"}


class Group(Strict):
    names: list[Name] = Field(min_length=1, max_length=6)
    action: Literal["check", "develop", "progress", "health"]
    receipts: dict[Name, Name] = Field(default_factory=dict, max_length=6)
    text: str = Field(default="", max_length=3000)
    confirmed: bool = False


@router.get("")
def inventory():
    cfg = options()
    return [{"name": name, "host": host, "platform": cfg.hosts[host].platform}
            for name, host in cfg.peers.items() if host in cfg.hosts]


@router.post("/group")
def group(request: Group):
    cfg = options()
    if len(set(request.names)) != len(request.names) or any(
            cfg.peers.get(name) not in cfg.hosts for name in request.names):
        raise HTTPException(400)
    develop = request.action == "develop"
    if develop and (not request.confirmed or not request.text.strip() or "@" in request.text):
        raise HTTPException(403)
    text = checked(request.text) if develop else ""

    def dispatch(name):
        start = monotonic()
        try:
            payload = {"name": name, "action": request.action, "text": text}
            if develop:
                payload["confirmed"] = True
            if request.action == "progress" and name in request.receipts:
                payload["message"] = request.receipts[name]
            data = exchange(cfg.peers[name], payload)
            return {"name": name, "ok": True, "result": data["result"],
                    "elapsedMs": round((monotonic() - start) * 1000),
                    "message": data.get("message") if develop else None}
        except Exception:
            return {"name": name, "ok": False, "result": "未确认执行结果，请在目标机检查，未自动重试"}

    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(dispatch, request.names))
