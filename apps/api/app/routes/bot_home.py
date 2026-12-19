"""Workspace-local Bot history and explicit personal preferences."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, update, case
from sqlmodel import Session as DbSession, select

from app.bot_settings import BotSettings, bot_settings, save_settings
from app.dependencies import get_db
from app.models import AgentProfileDraft, Session, Task, Workspace

router = APIRouter(prefix="/workspaces/{workspace_id}/bots")
ACTIVE = ("pending", "queued", "running", "blocked", "waiting_dependency", "waiting_target_lock",
          "waiting_approval", "interrupted", "failed")


def member(db, workspace_id, profile_id):
    profile = db.get(AgentProfileDraft, profile_id)
    if not profile or profile.workspace_id != workspace_id or not profile.tool_policy or profile.status != "available":
        raise HTTPException(404, "助手已停用或不属于当前工作区。")
    return profile


@router.get("/{profile_id}/home")
def home(workspace_id: str, profile_id: str, db: DbSession = Depends(get_db)):
    if not db.get(Workspace, workspace_id):
        raise HTTPException(404, "工作区不存在。")
    plan = case((func.json_valid(Task.plan_json), Task.plan_json), else_="{}")
    if profile_id == "coding":
        scope = func.json_extract(plan, "$.routing") == "coding_assistant"
        memory = None
    else:
        member(db, workspace_id, profile_id)
        scope = func.json_extract(plan, "$.agentProfileId") == profile_id
        memory = bot_settings(db, workspace_id).get(profile_id, BotSettings()).memory
    query = (select(Task.id, Task.title, Task.status, Session.id, Session.title, Task.updated_at)
             .join(Session, Session.id == Task.session_id)
             .where(Session.workspace_id == workspace_id, Session.archived_at.is_(None), scope)
             .order_by(Task.updated_at.desc(), Task.id.desc()))

    def items(statement):
        return [dict(taskId=t, task=title, status=status, sessionId=sid, session=name, updatedAt=when)
                for t, title, status, sid, name, when in db.exec(statement.limit(50))]

    return dict(memory=memory, pending=items(query.where(Task.status.in_(ACTIVE))), history=items(query))


class PersonalNote(BaseModel):
    previous: str = Field(max_length=2000)
    memory: str = Field(max_length=2000, pattern=r"^[^\x00]*$")


@router.put("/{profile_id}/memory")
def remember(workspace_id: str, profile_id: str, note: PersonalNote, db: DbSession = Depends(get_db)):
    db.execute(update(AgentProfileDraft).where(AgentProfileDraft.id == profile_id,
               AgentProfileDraft.workspace_id == workspace_id).values(updated_at=AgentProfileDraft.updated_at))
    member(db, workspace_id, profile_id)
    settings = bot_settings(db, workspace_id).get(profile_id, BotSettings())
    if settings.memory != note.previous:
        raise HTTPException(409, "记忆已在别处更新，请重新打开主页后再编辑。")
    settings.memory = note.memory.strip()
    save_settings(db, workspace_id, profile_id, settings)
    db.commit()
    return {"memory": settings.memory}
