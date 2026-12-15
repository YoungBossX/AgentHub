"""Explicit direct Bot continuity. Provider identifiers never come from the client."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from uuid import UUID

from sqlmodel import select

from app.models import Task, TaskRun
from app.task_run_scope import TaskRunScopeError

KEY = "_nativeSession"
UNAVAILABLE = "没有可验证的原生会话，或上次执行未成功。请显式选择“新建并保留”。"


class NativeIdentityError(TaskRunScopeError):
    """An authenticated provider event did not match the requested thread."""


def valid_id(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value and UUID(value).int != 0
    except ValueError:
        return False


@dataclass(frozen=True)
class NativeLaunch:
    adapter: str
    resume_id: str | None = None

    def __post_init__(self):
        if self.adapter not in {"codex", "claude_code"} or (
            self.resume_id is not None and not valid_id(self.resume_id)
        ):
            raise ValueError(UNAVAILABLE)


def _scope(db, session, task, metrics, worktree):
    from app.target_registry import effective_write_scope_identity, get_target_for_workspace

    plan = json.loads(task.plan_json)
    bot = metrics["agentSelection"]["customProfile"]
    root = Path(worktree).resolve(strict=True)
    target_id = plan["targetId"]
    if session.session_type == "project":
        from app.managed_projects import project_target
        permitted = target_id == project_target(db, session).target_id
    else:
        permitted = session.session_type == "demo" and target_id in ("demo-frontend", "demo-backend")
    if (plan.get("botMode") != "direct" or bot["id"] != plan["agentProfileId"]
            or task.intent_type not in ("frontend_change", "backend_change")
            or not permitted
            or task.session_id != session.id or not root.is_dir()
            or root != Path(session.worktree_path).resolve(strict=True)
            or bot["toolPolicy"] not in ("codex_coding", "claude_file_edit")
            or bot["adapterType"] != metrics["adapterType"] or metrics.get("mcpBinding")
            or plan.get("executionMode") == "isolated_write"):
        raise ValueError("仅支持受管项目或内置 Demo 的自定义直聊编码 Bot，不能同时启用 MCP 或隔离写入。")
    target = get_target_for_workspace(db, session.workspace_id, target_id)
    stat = root.stat()
    owner = [session.workspace_id, session.id, bot["id"], target_id]
    context = [owner, str(root), stat.st_dev, stat.st_ino, session.bound_branch,
               bot["providerId"], bot["adapterType"], bot["toolPolicy"], bot["role"],
               metrics["agentInstructionBinding"], effective_write_scope_identity(target),
               metrics["skillBinding"]["packages"]]
    digest = hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()
    return owner, digest


def _previous(db, session_id, owner):
    # Called under the same SQLite writer reservation that creates the TaskRun.
    rows = db.exec(select(TaskRun).join(Task, Task.id == TaskRun.task_id).where(
        Task.session_id == session_id, TaskRun.metrics_json.contains(KEY)
    ).order_by(TaskRun.created_at.desc(), TaskRun.id.desc()).execution_options(populate_existing=True))
    for row in rows:
        entry = json.loads(row.metrics_json).get(KEY)
        if entry and entry.get("owner") == owner:
            return row, entry
    return None, {}


def reserve(db, session, task, metrics, worktree, mode, *, fresh=False):
    if mode not in ("new", "resume"):
        raise ValueError(UNAVAILABLE)
    owner, scope = _scope(db, session, task, metrics, worktree)
    previous, saved = _previous(db, session.id, owner)
    if previous and previous.state not in ("completed", "failed", "interrupted", "cancelled"):
        raise ValueError("此 Bot 的原生会话仍在执行，请稍后再试。")
    from app.dag_integration import latest_run
    from app.task_runs import require_task_run_scope_passed

    last = latest_run(db, task.id)
    if last and (last.id != metrics.get("retryOfRunId") or last.state not in ("failed", "interrupted")):
        raise ValueError("该任务已有更新的运行，请刷新。")
    if fresh and mode != "resume":
        raise ValueError("只能对续接任务显式新建会话。")
    entry = {"mode": "new" if fresh else mode, "scope": scope, "owner": owner, "requestedMode": mode}
    if entry["mode"] == "resume":
        if (not previous or previous.state != "completed" or saved.get("scope") != scope
                or previous.worktree_path != worktree or not valid_id(saved.get("id"))):
            raise ValueError(UNAVAILABLE)
        require_task_run_scope_passed(db, previous.id)
        entry.update(sourceRunId=previous.id, resumeId=saved["id"])
    metrics[KEY] = entry


def launch_for(db, session, task, run, metrics, adapter):
    entry = metrics.get(KEY)
    if entry is None and not json.loads(task.plan_json).get("nativeSession"):
        return None
    try:
        owner, scope = _scope(db, session, task, metrics, run.worktree_path)
        from app.agent_instructions import capture_agent_instruction
        from app.custom_agents import require_custom_agent
        from app.models import Agent
        from app.task_runs import require_task_run_scope_passed

        bot = metrics["agentSelection"]["customProfile"]
        profile = require_custom_agent(db, session.workspace_id, bot["id"])
        instruction = capture_agent_instruction(db, workspace_id=session.workspace_id,
            agent=db.get(Agent, run.agent_id), role=bot["role"], profile=profile)
        if (not entry or entry["scope"] != scope or entry["owner"] != owner
                or instruction != metrics["agentInstructionBinding"] or profile.adapter_type != adapter
                or profile.tool_policy != bot["toolPolicy"] or profile.provider_id != bot["providerId"]
                or owner[-1] not in json.loads(profile.supported_targets_json)
                or entry.get("requestedMode", entry["mode"]) != json.loads(task.plan_json)["nativeSession"]
                or adapter != metrics["adapterType"]):
            raise ValueError()
        if entry["mode"] == "new":
            return NativeLaunch(adapter)
        source = db.get(TaskRun, entry["sourceRunId"], populate_existing=True)
        saved = json.loads(source.metrics_json)[KEY] if source else {}
        if (not source or source.state != "completed" or saved["scope"] != scope
                or saved["owner"] != owner or saved["id"] != entry["resumeId"]
                or source.worktree_path != run.worktree_path or entry["mode"] != "resume"
                or db.get(Task, source.task_id).session_id != session.id):
            raise ValueError()
        require_task_run_scope_passed(db, source.id)
        return NativeLaunch(adapter, saved["id"])
    except (ValueError, TypeError, KeyError, OSError) as exc:
        raise TaskRunScopeError("NATIVE_SESSION_UNAVAILABLE", UNAVAILABLE) from exc


def observe(db, run, launch, event):
    """Called inside the adapter event ownership fence before SSE publication."""
    metrics = json.loads(run.metrics_json)
    entry = metrics[KEY]
    payload = event.payload
    key = "threadId" if launch.adapter == "codex" else "sessionId"
    identity = payload.pop(key, None)
    payload.pop("stderr", None)
    payload.pop("command", None)
    if event.type == "completed" and identity is not None and entry.get("id") != identity:
        raise NativeIdentityError("NATIVE_SESSION_MISMATCH", UNAVAILABLE)
    if event.type == "task.state" and identity is not None:
        if (not valid_id(identity) or payload.get("adapter") != launch.adapter
                or identity != (launch.resume_id or entry.get("id") or identity)):
            raise NativeIdentityError("NATIVE_SESSION_MISMATCH", UNAVAILABLE)
        if not launch.resume_id and not entry.get("id"):
            # A new session cannot adopt another previously recorded thread.
            others = db.exec(select(TaskRun.metrics_json).where(
                TaskRun.id != run.id, TaskRun.metrics_json.contains(identity)))
            if any(json.loads(raw).get(KEY, {}).get("id") == identity for raw in others):
                raise NativeIdentityError("NATIVE_SESSION_MISMATCH", UNAVAILABLE)
        entry["id"] = identity
        run.metrics_json = json.dumps(metrics, separators=(",", ":"))
        db.add(run)
    if event.type == "completed" and not valid_id(entry.get("id")):
        raise NativeIdentityError("NATIVE_SESSION_UNVERIFIED", UNAVAILABLE)
    if event.type == "error":
        event.payload = {"code": payload.get("code", "NATIVE_SESSION_FAILED"), "adapter": launch.adapter,
                         "message": "原生会话执行失败，未自动重开。请检查 CLI 状态后选择“新建并保留”。"}
