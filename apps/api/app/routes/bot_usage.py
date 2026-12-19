"""Current Session monitoring. Saving a budget never starts or resumes work."""

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from sqlmodel import Session as DB

from app.bot_usage import Limits, summary
from app.dependencies import get_db
from app.models import BotBudget
from app.routes.bot_rooms import Input, scope

router = APIRouter(prefix="/sessions/{session_id}/bot-usage")


class Budget(Input):
    version: int = Field(ge=0)
    limits: Limits


@router.get("")
def read(session_id: str, response: Response, db: DB = Depends(get_db)):
    scope(db, session_id)
    response.headers["Cache-Control"] = "no-store"
    return summary(db, session_id)


@router.put("")
def save(session_id: str, data: Budget, db: DB = Depends(get_db)):
    scope(db, session_id, write=True)
    row = db.get(BotBudget, session_id)
    if data.version != (row.version if row else 0):
        raise HTTPException(409, "预算已在别处变更，请刷新后重试。")
    if not row:
        row = BotBudget(id=session_id)
    row.limits_json = data.limits.model_dump_json()
    row.version = data.version + 1
    db.add(row)
    db.commit()
    return summary(db, session_id)
