"""Read-only, explicitly confirmed suggestions for a Session's staged changes."""

import hashlib
import json
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

from app.agent_creation import select_no_tool_planner
from app.canonical_context import filter_protected_values
from app.config import get_settings
from app.models import Session
from app.planner_providers import resolve_planner_provider
from app.session_git import TARGETS, GitConflict, _sensitive, inspect
from app.session_push import EXPIRED, _consume_review, _issue_review
from app.user_code_edits import _idle
from app.user_edit_fences import pending_user_edit

MAX_INPUT = 32 * 1024


class CommitSubject(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message: str


def _prepared(db, session, worktrees, revision):
    if not session or session.archived_at or pending_user_edit(db, session.id):
        raise GitConflict("当前会话不能生成说明。")
    _idle(db, session.id)
    state, _, _, _ = inspect(session, worktrees, history=False)
    if state["revision"] != revision:
        raise GitConflict("版本已变化，请刷新并重新核对暂存内容。")
    files = [{"path": f["path"], "status": f["index"], "diff": f["stagedDiff"]}
             for f in state["files"] if f["index"]]
    if not state["branch"] or not files or state["blockedIndex"]:
        raise GitConflict("请在会话分支上暂存可完整审阅的 Demo 文件。")
    payload = {"agentToolPolicy": "planner_no_tools", "commitMessageRequest": {"files": files}}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    if len(encoded) > MAX_INPUT or filter_protected_values(payload) != payload:
        raise GitConflict("暂存内容包含受保护信息或超过 32 KiB，请分批处理或手动填写。")

    args, _, scope, identity = select_no_tool_planner(db, session.workspace_id)
    if scope is not None and any(not any(t.target_id in scope and t.permits_path(f["path"])
                                         for t in TARGETS) for f in files):
        raise GitConflict("暂存文件超出当前 Planner 的目标范围。")
    settings = get_settings()
    if not (args["provider_id"] or args["provider_preset_id"] or settings.llm_planner_enabled):
        raise GitConflict("请在运行设置中启用 Planner，或手动填写说明。")
    try:
        provider = resolve_planner_provider(settings, **args)
    except (OSError, ValueError) as exc:
        raise GitConflict("请检查 Planner 配置，或手动填写说明。") from exc
    if provider.planner_source != "real_llm":
        raise GitConflict("请配置真实 Planner，或手动填写说明。")
    # Show the actual provider and API host, never the URL path, credentials or query.
    endpoint = getattr(provider, "_base_url", "")
    destination = " · ".join(filter(None, [
        provider.provider_id, urlsplit(endpoint).hostname, getattr(provider, "_model", None),
    ]))
    if not destination.isprintable() or _sensitive(destination) or filter_protected_values(destination) != destination:
        raise GitConflict("无法安全显示 Planner 信息，请检查运行设置。")
    fingerprint = hashlib.sha256(encoded + json.dumps([identity, destination, endpoint]).encode()).hexdigest()
    return payload, provider, destination, fingerprint


def _subject(raw):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError
        return dict(pairs)

    if not isinstance(raw, str) or len(raw.encode()) > 4096:
        raise ValueError
    text = CommitSubject.model_validate(json.loads(raw, object_pairs_hook=unique)).message
    if (not text.strip() or not text.isprintable() or len(text) > 160 or _sensitive(text)
            or "[redacted]" in text.lower() or filter_protected_values(text) != text):
        raise ValueError
    return text.strip()


def suggest(db, session, worktrees, request):
    session_id = session.id
    binding = ("commit-message", session_id, request.revision)
    generate = request.action == "generate"
    if generate != request.confirm or generate != bool(request.ticket):
        raise GitConflict("请先预览并确认生成。")
    reviewed = _consume_review(binding, request.ticket) if generate else None
    payload, provider, destination, fingerprint = _prepared(db, session, worktrees, request.revision)
    if not generate:
        return {"provider": destination, "ticket": _issue_review(binding, fingerprint),
                "paths": [f["path"] for f in payload["commitMessageRequest"]["files"]]}
    if reviewed != fingerprint:
        raise GitConflict(EXPIRED)
    db.rollback()
    from app.bot_usage import BudgetExceeded, call_service
    try:
        result = call_service(db, session_id, "commit", "提交说明", provider, payload)
        if result.status != "succeeded" or result.planner_source != "real_llm":
            raise ValueError
        message = _subject(result.raw_output)
    except BudgetExceeded as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, "生成失败或返回内容不可用，请检查 Planner 或手动填写。") from exc
    if _prepared(db, db.get(Session, session_id), worktrees, request.revision)[3] != reviewed:
        raise GitConflict(EXPIRED)
    return {"message": message, "provider": destination}
