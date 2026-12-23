"""Explicit operator tools. Text only, outside the TaskRun write/preview pipeline."""
import json
import os
import subprocess
import tempfile
import time
from contextlib import contextmanager
from datetime import date
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, ValidationError
from sqlmodel import select

from app.bot_settings import bot_settings
from app.custom_agent_schemas import BotSaveRequest
from app.dependencies import get_db
from app.model_output import model_object
from app.models import AgentProfileDraft, WorkspaceSkill
from app.operations import Name, Strict, ledger, options
from app.routes.agent_settings import create_custom_agent
from app.routes.skills import SkillSaveRequest, require_workspace, write_skill
from app.session_files import CREDENTIAL, PRIVATE as PRIVATE_FILE, _sensitive
from app.session_git import PRIVATE as PRIVATE_GIT_PATH
from app.validation_process import start_process, stop_process

router = APIRouter(prefix="/operator")
PRESETS = {
    "opencode": ["run", "Analyze the supplied text only. Do not use tools."],
    "gemini": ["-p", "Analyze stdin only. Do not use tools.", "--approval-mode", "plan"],
    "cursor": ["-p", "--mode", "ask", "Analyze stdin only. Do not use tools."],
    "custom": [],
}


def checked(value):
    if isinstance(value, dict):
        for k, v in value.items():
            checked(k)
            checked(v)
    elif isinstance(value, list):
        for item in value:
            checked(item)
    elif isinstance(value, str) and ("\0" in value or _sensitive(value) or CREDENTIAL.search(value)):
        raise HTTPException(400, "内容疑似包含敏感信息")
    return value


@contextmanager
def analysis_folder():
    temp = tempfile.TemporaryDirectory(prefix="agenthub-analysis-")
    try:
        yield temp.name
    finally:
        # Windows can release a killed job's working directory after its parent exits.
        for attempt in range(20):
            try:
                temp.cleanup()
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.1)


def invoke(argv, env, text, timeout):
    """Bound both pipes. Job/process-group cleanup also applies to descendants."""
    with analysis_folder() as folder:
        sandbox = {**env, **{k: folder for k in ("HOME", "USERPROFILE", "TMP", "TEMP", "TMPDIR",
                                                "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME")}}
        process = start_process(argv, cwd=folder, env=sandbox, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        output = []

        def exchange():
            try:
                with process.stdin:
                    process.stdin.write(text.encode())
                with process.stdout:
                    output.append(process.stdout.read(32769))
            except OSError:
                pass

        thread = Thread(target=exchange, daemon=True)
        thread.start()
        try:
            thread.join(timeout)
            if thread.is_alive() or not output or len(output[0]) > 32768 or process.wait(timeout=2):
                raise ValueError()
            return output[0].decode()
        finally:
            stop_process(process)
            thread.join(2)
            process.stdout.close()


def reserve(account, limit):
    with ledger() as conn:
        result = conn.execute("""INSERT INTO usage VALUES(?,?,1)
            ON CONFLICT(day,account) DO UPDATE SET calls=calls+1 WHERE calls < ?""",
                              (date.today().isoformat(), account, limit))
        if not result.rowcount:
            raise HTTPException(429, "该账号今日调用次数已用完")


def consult(name, account, text, *, coding=False):
    checked(text)
    config = options()
    bot, identity = config.analysts.get(name), config.accounts.get(account)
    if not bot or not identity or account not in bot.accounts:
        raise HTTPException(404, "未配置该分析 Bot 或账号")
    if coding and (bot.host or not bot.allowCode):
        raise HTTPException(403, "未授权该工具在本机生成代码草稿")
    try:
        if bot.host:
            from app.remote import exchange
            reserve(account, identity.daily)
            return exchange(bot.host, {"action": "analyze", "name": name, "account": account,
                                      "text": text}, bot.timeout)["result"]
        exe = Path(bot.executable)
        if not exe.is_absolute() or not exe.is_file() or exe.suffix.lower() in (".bat", ".cmd", ".ps1"):
            raise ValueError()
        args = PRESETS[bot.provider] if bot.args is None else bot.args
        if "{model}" in args:
            if not bot.model:
                raise HTTPException(400, "程序参数要求配置模型名称")
            args = [bot.model if arg == "{model}" else arg for arg in args]
        if coding and bot.args is None:
            args = ["Return complete replacement code from stdin only. Do not use tools or markdown."
                    if a.startswith("Analyze ") else a for a in args]
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "LANG") if k in os.environ}
        env["PATH"] = str(exe.parent) + os.pathsep + os.defpath
        secret = ""
        if identity.variable:
            secret = os.environ["AGENTHUB_ACCOUNT_" + account]
            if not secret:
                raise ValueError()
            env[identity.variable] = secret
        reserve(account, identity.daily)
        result = invoke([str(exe), *args], env, text, bot.timeout)
        if not result.strip() or (secret and secret in result):
            raise ValueError()
        if coding:
            answer = (CodeAnswer.model_validate(model_object(result)) if bot.codeFormat == "json"
                      else CodeAnswer(code=result))
            if not answer.code.strip() or (secret and secret in answer.code):
                raise ValueError()
            checked(answer.code)
            if answer.usage:
                with ledger() as conn:
                    conn.execute("""INSERT INTO code_usage VALUES(?,?,1,?,?)
                        ON CONFLICT(day,account) DO UPDATE SET samples=samples+1,
                        inputs=inputs+excluded.inputs, outputs=outputs+excluded.outputs""",
                                 (date.today().isoformat(), account, answer.usage.inputTokens,
                                  answer.usage.outputTokens))
            return answer
        return checked(result.strip())
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, "分析失败，请检查程序、账号、超时及输出限制") from None


class Query(Strict):
    account: Name
    text: str = Field(min_length=1, max_length=6000)


class CodeUsage(Strict):
    inputTokens: int = Field(ge=0, le=100000000)
    outputTokens: int = Field(ge=0, le=100000000)


class CodeAnswer(Strict):
    code: str = Field(min_length=1, max_length=32768)
    usage: CodeUsage | None = None


class CodeQuery(Strict):
    account: Name
    path: str = Field(min_length=1, max_length=300)
    instruction: str = Field(min_length=1, max_length=2000)
    source: str = Field(max_length=24000)
    confirm: bool


@router.post("/analysts/{name}/code")
def propose_code(name: str, request: CodeQuery):
    from app.user_patch import UserPatchError, validate_path
    try:
        validate_path(request.path)
    except UserPatchError:
        raise HTTPException(403, "该路径不允许生成代码") from None
    if PRIVATE_FILE.search(request.path) or PRIVATE_GIT_PATH.search(request.path):
        raise HTTPException(403, "该路径不允许生成代码")
    if not request.confirm or not request.instruction.strip():
        raise HTTPException(403, "需确认发送当前代码和要求")
    fields = checked(request.model_dump(include={"path", "source", "instruction"}))
    fields["task"] = "Return the complete updated file only. Do not use tools."
    return consult(name, request.account, json.dumps(fields, ensure_ascii=False), coding=True)


@router.post("/analysts/{name}")
def ask(name: str, request: Query):
    return {"result": consult(name, request.account, request.text)}


@router.get("")
def registry():
    config = options()
    used = {}
    reported = {}
    if config.accounts:
        with ledger() as conn:
            used = dict(conn.execute("SELECT account,calls FROM usage WHERE day=?", (date.today().isoformat(),)))
            reported = {a: dict(samples=n, inputTokens=i, outputTokens=o) for a, n, i, o in conn.execute(
                "SELECT account,samples,inputs,outputs FROM code_usage WHERE day=?", (date.today().isoformat(),))}
    return {"analysts": [{"name": name, "provider": bot.provider, "host": bot.host,
                           "coding": bot.allowCode and not bot.host, "model": bot.model,
                           "accounts": [{"name": a, "used": used.get(a, 0), "limit": config.accounts[a].daily,
                                         **({"reported": reported[a]} if a in reported else {})}
                                        for a in bot.accounts if a in config.accounts]}
                          for name, bot in config.analysts.items()],
            "servers": [{"name": k, "tools": v.tools} for k, v in config.servers.items()]}


def mcp_call(server, tool, arguments):
    # Streamable HTTP, JSON responses only. Never follow redirects or advertise client tools.
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}

    def rpc(method, params, index=None):
        client = HTTPConnection("127.0.0.1", server.port, timeout=5)
        body = {"jsonrpc": "2.0", "method": method, "params": params}
        if index is not None:
            body["id"] = index
        try:
            client.request("POST", "/mcp", json.dumps(body).encode(), headers)
            response = client.getresponse()
            if index is None and response.status in (200, 202, 204):
                return
            if response.status != 200:
                raise ValueError()
            if index == 1 and response.getheader("Mcp-Session-Id"):
                headers["Mcp-Session-Id"] = response.getheader("Mcp-Session-Id")
            raw = response.read(65537)
            if len(raw) > 65536:
                raise ValueError()
            data = json.loads(raw)
            if data["jsonrpc"] != "2.0" or data["id"] != index:
                raise ValueError()
            return data["result"]
        finally:
            client.close()

    result = rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                "clientInfo": {"name": "AgentHub", "version": "1"}}, 1)
    if result["protocolVersion"] not in ("2025-03-26", "2025-06-18", "2025-11-25"):
        raise ValueError()
    headers["MCP-Protocol-Version"] = result["protocolVersion"]
    rpc("notifications/initialized", {})
    allowed = [t["name"] for t in rpc("tools/list", {}, 2)["tools"] if t["name"] in server.tools
               and t.get("annotations", {}).get("readOnlyHint") is True]
    if not tool:
        return ", ".join(allowed) or "无匹配只读工具"
    if tool not in allowed:
        raise ValueError()
    response = rpc("tools/call", {"name": tool, "arguments": arguments}, 3)
    if response.get("isError"):
        raise ValueError()
    return checked("\n".join(t["text"] for t in response["content"] if t["type"] == "text")[:12000])


class ToolQuery(Strict):
    tool: Name | None = None
    arguments: dict[str, str] = Field(default_factory=dict, max_length=12)


@router.post("/servers/{name}")
def call(name: str, request: ToolQuery):
    server = options().servers.get(name)
    if not server or (request.tool and request.tool not in server.tools) or len(request.model_dump_json()) > 4096:
        raise HTTPException(400, "未授权的服务或请求")
    checked(request.arguments)
    try:
        return {"result": mcp_call(server, request.tool, request.arguments)}
    except Exception:
        raise HTTPException(502, "MCP 服务不可用或未声明工具只读") from None


@router.get("/packages/{workspace}")
def packages(workspace: str, db=Depends(get_db)):
    require_workspace(db, workspace)
    bots = db.exec(select(AgentProfileDraft).where(AgentProfileDraft.workspace_id == workspace,
                                                    AgentProfileDraft.tool_policy != "")).all()
    skills = db.exec(select(WorkspaceSkill).where(WorkspaceSkill.workspace_id == workspace)).all()
    return [{"kind": "bot", "id": p.id, "name": p.display_name} for p in bots] + [
        {"kind": "skill", "id": p.id, "name": p.name} for p in skills]


@router.post("/packages/{workspace}/{kind}/{item}")
def export_package(workspace: str, kind: str, item: str, db=Depends(get_db)):
    require_workspace(db, workspace)
    if kind == "bot" and (p := db.get(AgentProfileDraft, item)) and p.workspace_id == workspace and p.tool_policy:
        prefs = bot_settings(db, workspace).get(item)
        data = {"displayName": p.display_name, "avatarInitials": p.avatar_initials, "mentionAlias": p.mention_alias,
                "description": p.description, "systemPrompt": p.system_prompt, "providerId": p.provider_id,
                "toolPolicy": p.tool_policy, "role": "auto" if p.safe_for_write else p.role,
                "capabilityTags": json.loads(p.capability_tags_json),
                "supportedTargets": json.loads(p.supported_targets_json),
                "botSettings": prefs.model_dump(exclude={"memory"}) if prefs else None}
    elif kind == "skill" and (p := db.get(WorkspaceSkill, item)) and p.workspace_id == workspace:
        package = json.loads(p.package_json)
        data = {k: package[k] for k in ("markdown", "references", "roles")}
    else:
        raise HTTPException(404)
    return checked({"version": 1, "kind": kind, "data": data})


class Bundle(Strict):
    version: int
    kind: str
    data: dict


@router.post("/packages/{workspace}")
def import_package(workspace: str, bundle: Bundle, db=Depends(get_db)):
    if bundle.version != 1 or len(bundle.model_dump_json()) > 100000:
        raise HTTPException(400)
    data = checked(bundle.data)
    try:
        if bundle.kind == "skill":
            request = SkillSaveRequest.model_validate({**data, "enabled": False, "defaultAgents": [],
                                                      "expectedRevision": 0})
            if request.expected_revision or request.default_agents:
                raise HTTPException(400)
            write_skill(workspace, request, db)
        elif bundle.kind == "bot":
            request = BotSaveRequest.model_validate({**data, "enabled": False})
            if request.bot_settings and request.bot_settings.memory:
                raise HTTPException(400)
            create_custom_agent(workspace, request, db)
        else:
            raise HTTPException(400)
    except ValidationError:
        raise HTTPException(400, "请检查配置格式") from None
    return {"enabled": False}
