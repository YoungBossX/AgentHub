"""Signed relay events and a local daily read-only Demo inspection."""
import ast
import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import time
from datetime import datetime
from urllib.parse import urlsplit

from http.client import HTTPSConnection
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import Session as DbSession

from app import session_files
from app.dependencies import get_db, get_worktree_service
from app.models import Message, Session
from app.operations import ledger, options
from app.repositories import create_session_message
from app.user_edit_files import UserEditFiles

router = APIRouter(prefix="/automations")
DESTINATIONS = {"slack": ("hooks.slack.com", "/services/"),
                "feishu": ("open.feishu.cn", "/open-apis/bot/v2/hook/"),
                "dingtalk": ("oapi.dingtalk.com", "/robot/send?access_token=")}


def notify(platform, name):
    url = os.environ["AGENTHUB_" + platform.upper() + "_HOOK"]
    host, prefix = DESTINATIONS[platform]
    if not url.startswith("https://" + host + prefix) or urlsplit(url).netloc != host:
        raise ValueError()
    text = f"AgentHub · {name} 检查完成，请在本机查看报告。"
    body = {"slack": {"text": text}, "feishu": {"msg_type": "text", "content": {"text": text}},
            "dingtalk": {"msgtype": "text", "text": {"content": text}}}[platform]
    # Avoid HTTP client request logging: the URL itself contains a credential.
    client = HTTPSConnection(host, timeout=6)
    try:
        client.request("POST", url.removeprefix("https://" + host), json.dumps(body).encode(),
                       {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise ValueError()
        data = response.read(4096)
    finally:
        client.close()
    if platform == "slack":
        if data.strip() != b"ok":
            raise ValueError()
    elif json.loads(data).get("code" if platform == "feishu" else "errcode") != 0:
        raise ValueError()


def findings(text):
    return {key: len(re.findall(pattern, text, re.I | re.M)) for key, pattern in (
        ("未处理标记", r"\b(?:TODO|FIXME)\b"), ("调试输出", r"\bconsole\.log\("),
        ("冲突标记", r"^(?:<{7}|>{7})"), ("跳过测试", r"\b(?:it|test|describe)\.skip\("),
        ("疑似敏感配置", session_files.CREDENTIAL.pattern)
    )}


def check_daily(db, session, service):
    snapshot = session_files.browse(db, session, service)
    root, head, _ = session_files._owned(db, session, service)
    if head != snapshot["head"]:
        raise ValueError()
    notes = []
    with UserEditFiles(root) as files:
        for item in snapshot["files"]:
            path = item["path"]
            text = session_files._check_text(files.read(path))
            checks = findings(text)
            if path.endswith(".py"):
                try:
                    ast.parse(text)
                except SyntaxError as exc:
                    checks[f"语法错误 L{exc.lineno}"] = 1
            problems = [f"{k}×{v}" for k, v in checks.items() if v]
            if problems:
                notes.append(path + " " + "，".join(problems))
    return f"每日静态检查 {head[:8]} · {len(snapshot['files'])} 个文件，{len(notes)} 个需关注\n" + "\n".join(notes[:10])


def classify(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError()
    for pattern, result in [
        ("crash|报错|失败|bug|error", "故障排查 · 先核对复现步骤与最近变更，补回归测试"),
        ("文档|docs|readme", "文档维护 · 核对示例与当前接口"),
        ("feature|需求|支持", "功能需求 · 明确验收条件与兼容性"),
    ]:
        if re.search(pattern, text, re.I):
            return result
    return "待分类 · 需补充影响范围和预期结果"


def analyze(kind, data):
    # Relays enrich PRs with patches and failed CI runs with job steps.
    if kind == "issue" and data["action"] == "opened":
        issue = data["issue"]
        return f"Issue #{int(issue['number'])} · " + classify(issue["title"] + "\n" + (issue.get("body") or ""))
    if kind == "pr" and data["action"] in ("opened", "synchronize", "reopened"):
        patches = data["files"]
        if not patches or len(patches) > 100:
            raise ValueError()
        lines = [f"PR #{int(data['number'])} · 静态审查 {len(patches)} 个文件"]
        for i, item in enumerate(patches, 1):
            added = "\n".join(s[1:] for s in item["patch"].splitlines() if s.startswith("+"))
            changes = [f"{k}×{v}" for k, v in findings(added).items() if v]
            if changes:
                lines.append(f"文件 {i} · " + "，".join(changes))
        return "\n".join(lines) if len(lines) > 1 else lines[0] + " · 未命中预设规则"
    if kind == "ci" and data["action"] == "completed" and data["workflow_run"]["conclusion"] == "failure":
        for i, job in enumerate(data["jobs"], 1):
            if job["conclusion"] == "failure":
                steps = [str(n) for n, s in enumerate(job["steps"], 1) if s["conclusion"] == "failure"]
                return f"CI #{int(data['workflow_run']['id'])} · 首个失败作业 {i}，失败步骤 " + (", ".join(steps) or "未知")
    if kind in ("slack", "feishu", "dingtalk", "webhook"):
        if kind == "slack":
            event = data["event"]
            if event.get("bot_id") or event.get("subtype") or event["type"] != "message":
                raise ValueError()
            text = event["text"]
        elif kind == "feishu":
            if data["event"]["sender"]["sender_type"] != "user":
                raise ValueError()
            text = json.loads(data["event"]["message"]["content"])["text"]
        else:
            text = data["text"]["content"] if kind == "dingtalk" else data["text"]
        return kind + " · " + classify(text)
    raise ValueError()


def require_rule(name):
    rule = options().rules.get(name)
    if not rule:
        raise HTTPException(404, "规则未启用")
    return rule


def rule_scope(rule):
    return hashlib.sha256(rule.model_dump_json().encode()).hexdigest()


def execute(db, service, name, rule, delivery, report="", retry=False):
    scope = rule_scope(rule)
    key = delivery if retry else hashlib.sha256(f"{name}/{scope}/{delivery}".encode()).hexdigest()
    now = int(time.time())
    with ledger() as conn:
        if conn.execute("SELECT 1 FROM paused WHERE rule=?", (name,)).fetchone():
            raise HTTPException(409, "已暂停")
        row = conn.execute("SELECT * FROM runs WHERE id=? AND rule=? AND scope=?", (key, name, scope)).fetchone()
        if retry:
            if not row or (row["status"] != "failed" and
                           not (row["status"] == "running" and row["updated"] < now - 600)):
                raise HTTPException(409, "无法重试")
            report = row["report"]
            conn.execute("UPDATE runs SET attempts=attempts+1,status='running',updated=? WHERE id=?", (now, key))
        elif row:
            return {"id": key, "status": "duplicate"}
        else:
            conn.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)",
                         (key, name, scope, delivery if rule.trigger == "daily" else "", report[:1800], "running", 1, now))
    status = "failed"
    try:
        session = db.get(Session, rule.session)
        if not session or session.archived_at:
            raise ValueError()
        message = db.get(Message, key[:32])
        if not message:
            if rule.trigger == "daily":
                report = check_daily(db, session, service)
            if rule.analyst:
                from app.operator_tools import consult
                answer = consult(rule.analyst, rule.account, report[:1800])
                report = report[:900] + "\n" + rule.analyst + " · " + answer[:800]
            create_session_message(db, session, Message(
                id=key[:32], session_id=session.id, sender_type="system",
                content_md=f"自动化 · {name}\n\n{report[:1800]}"))
        if rule.notify:
            notify(rule.notify, name)
        status = "completed"
    except Exception:
        db.rollback()
    with ledger() as conn:
        conn.execute("UPDATE runs SET status=?,report=?,updated=? WHERE id=?",
                     (status, report[:1800], int(time.time()), key))
    return {"id": key, "status": status}


def daily(db, service, now):
    for name, rule in options().rules.items():
        if rule.trigger == "daily" and now.strftime("%H:%M") >= rule.at:
            try:
                execute(db, service, name, rule, now.date().isoformat())
            except HTTPException as exc:
                if exc.status_code != 409:
                    raise


async def schedule(engine):
    if not os.getenv("AGENTHUB_OPERATIONS_CONFIG"):
        return

    def tick():
        with DbSession(engine) as db:
            daily(db, get_worktree_service(), datetime.now())

    while True:
        current = asyncio.create_task(asyncio.to_thread(tick))
        try:
            await asyncio.shield(current)
        except asyncio.CancelledError:
            # A cancelled to_thread await alone would release the database lease too soon.
            await asyncio.gather(current, return_exceptions=True)
            raise
        except Exception:
            logging.getLogger(__name__).warning("Local automation tick unavailable")
        await asyncio.sleep(60)


@router.get("")
def overview():
    rules = options().rules
    if not rules:
        return {"rules": [], "runs": []}
    with ledger() as conn:
        paused = {r[0] for r in conn.execute("SELECT rule FROM paused")}
        scopes = {name: rule_scope(rule) for name, rule in rules.items()}
        runs = [{k: r[k] for k in r.keys() if k != "scope"} for r in conn.execute(
            "SELECT id,rule,status,updated,attempts,report,scope FROM runs ORDER BY updated DESC, rowid DESC LIMIT 100")
                if scopes.get(r["rule"]) == r["scope"]]
    return {"rules": [{"name": k, **v.model_dump(), "paused": k in paused} for k, v in rules.items()], "runs": runs}


@router.post("/{name}/events")
async def ingress(name: str, request: Request, db=Depends(get_db), service=Depends(get_worktree_service)):
    rule = require_rule(name)
    secret = os.getenv("AGENTHUB_RELAY_SECRET", "")
    stamp = request.headers.get("x-timestamp", "")
    event = request.headers.get("x-delivery", "")
    if (rule.trigger == "daily" or len(secret) < 32 or not re.fullmatch(r"\d{10}", stamp)
            or abs(time.time() - int(stamp)) > 300 or not re.fullmatch(r"[\w-]{1,96}", event, re.ASCII)):
        raise HTTPException(403)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 65536:
            raise HTTPException(413)
        body.extend(chunk)
    expected = hmac.new(secret.encode(), f"{name}.{stamp}.{event}.".encode() + body, "sha256").hexdigest()
    if not hmac.compare_digest(expected.encode(), request.headers.get("x-signature", "").encode()):
        raise HTTPException(403)
    try:
        report = analyze(rule.trigger, json.loads(body))
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        raise HTTPException(422, "事件不匹配或缺少分析数据") from None
    return await asyncio.to_thread(execute, db, service, name, rule, event, report)


@router.post("/{name}/{action}")
def control(name: str, action: str, run: str = "", db=Depends(get_db), service=Depends(get_worktree_service)):
    rule = require_rule(name)
    if action == "retry":
        return execute(db, service, name, rule, run, retry=True)
    if action not in ("pause", "resume"):
        raise HTTPException(404)
    with ledger() as conn:
        conn.execute("INSERT OR IGNORE INTO paused VALUES(?)" if action == "pause" else
                     "DELETE FROM paused WHERE rule=?", (name,))
    return {"paused": action == "pause"}
