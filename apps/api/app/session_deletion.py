"""Permanent, single-session SQLite deletion. No filesystem operations."""

from fastapi import HTTPException
from sqlalchemy import case, delete, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session as DbSession, select

from app.message_regeneration import regeneration_view
from app.models import (
    Artifact, ArtifactVersion, Deployment, Diff, ExternalProjectTarget, MemorySnapshot, Message, MessageAttachment,
    BotRoom, BotRoomPost, Preview, PreviewDeployJob, Review, Session, SessionExecutionLedger,
    SessionQueueEntry, TargetLock, Task, TaskRun, TaskRunEvent,
)
from app.schemas import SessionDeleteRequest
from app.user_code_edits import TERMINAL, _idle, _reserve
from app.user_edit_fences import pending_user_edit
from app.user_patch import UserPatchConflict


def delete_session_records(db: DbSession, session_id: str, request: SessionDeleteRequest) -> None:
    if not request.confirm:
        raise HTTPException(400, "请先确认永久删除会话。")
    try:
        # Take the same SQLite writer reservation as user edits before checking ownership or activity.
        _reserve(db, session_id)
        session = db.get(Session, session_id)
        if not session or session.workspace_id != request.workspace_id:
            raise HTTPException(404, "会话不存在。")
        if session.title != request.expected_title or session.updated_at != request.expected_updated_at:
            raise HTTPException(409, "会话已更新，请刷新并重新确认。")
        from app.room_teams import require_inactive
        require_inactive(db, session_id)
        try:
            _idle(db, session_id)
        except UserPatchConflict as exc:
            raise HTTPException(409, "会话有执行中或排队的任务，请先等待结束或中断任务。") from exc
        if pending_user_edit(db, session_id):
            raise HTTPException(409, "请先处理未完成的文件编辑。")
        if db.exec(select(Message.id).where(Message.session_id == session_id,
                                           Message.stream_state == "streaming")).first() or (
            regeneration_view(db, session_id, [])["preparing"]
        ):
            raise HTTPException(409, "会话正在生成消息，请稍后重试。")

        tasks = select(Task.id).where(Task.session_id == session_id)
        runs = select(TaskRun.id).where(TaskRun.task_id.in_(tasks))
        artifacts = select(Artifact.id).where(Artifact.task_run_id.in_(runs))
        job = select(PreviewDeployJob.id).where(PreviewDeployJob.session_id == session_id,
                                                PreviewDeployJob.state.notin_(TERMINAL))
        preview = select(Preview.id).where(Preview.artifact_id.in_(artifacts),
                                           Preview.health_status != "stopped", Preview.process_id.is_not(None))
        if db.exec(job).first() or db.exec(preview).first():
            raise HTTPException(409, "请先停止预览并等待预览或部署任务结束。")

        # Keep ownership subqueries valid until their children are gone. A foreign
        # reference (e.g. another session's review) must roll back the entire change.
        def remove(model, scope):
            db.execute(delete(model).where(scope).execution_options(synchronize_session=False))

        from app.models import BotBudget, BotServiceCall, BotTurnQueue
        remove(BotTurnQueue, BotTurnQueue.id == session_id)
        remove(BotBudget, BotBudget.id == session_id)
        remove(BotServiceCall, BotServiceCall.session_id == session_id)
        remove(BotRoomPost, BotRoomPost.room_id.in_(select(BotRoom.id).where(BotRoom.session_id == session_id)))
        for model in (BotRoom, SessionExecutionLedger, PreviewDeployJob, SessionQueueEntry, TargetLock, MessageAttachment):
            remove(model, model.session_id == session_id)
        for model in (Review, Deployment, Preview, Diff, ArtifactVersion):
            remove(model, model.artifact_id.in_(artifacts))
        remove(Artifact, Artifact.task_run_id.in_(runs))
        remove(TaskRunEvent, TaskRunEvent.task_run_id.in_(runs))
        remove(TaskRun, TaskRun.task_id.in_(tasks))
        remove(Task, Task.session_id == session_id)
        remove(Message, Message.session_id == session_id)
        snapshot_id = session.memory_snapshot_id
        if session.session_type == "project":
            from app.managed_projects import PREFIX
            remove(ExternalProjectTarget, (ExternalProjectTarget.workspace_id == session.workspace_id)
                   & (ExternalProjectTarget.target_id == PREFIX + session_id)
                   & (ExternalProjectTarget.root_path == session.worktree_path))
        remove(Session, Session.id == session_id)
        if snapshot_id:
            # Workspace memories are independent. Only a session-created, now
            # unreferenced snapshot bound to this session is eligible.
            shared = select(Session.id).where(Session.memory_snapshot_id == snapshot_id).exists()
            reason = case((func.json_valid(MemorySnapshot.meta_json),
                           func.json_extract(MemorySnapshot.meta_json, "$.reason")))
            remove(MemorySnapshot, (MemorySnapshot.id == snapshot_id)
                   & (MemorySnapshot.workspace_id == request.workspace_id)
                   & reason.in_(("session_create", "session_default", "explicit_session_refresh"))
                   & ~shared)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "会话仍有关联记录，已取消本次删除。") from exc
    except Exception:
        db.rollback()
        raise
