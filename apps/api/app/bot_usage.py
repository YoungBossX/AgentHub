"""Session dispatch accounting. Reservations are attempts, not invoices or API request counts."""

from collections import defaultdict
from datetime import timedelta
import json

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, func
from sqlmodel import select

from app.execution_telemetry import _number
from app.models import BotBudget, BotRoom, BotRoomPost, BotServiceCall, Session, Task, TaskRun, utc_now
from app.user_code_edits import TERMINAL, _reserve


class Limits(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    maxCalls: int | None = Field(default=None, ge=0, le=1000000)
    pauseAtTokens: int | None = Field(default=None, ge=1, le=10**12)
    pauseAtUsd: float | None = Field(default=None, gt=0, le=10**7)


class BudgetExceeded(ValueError):
    pass


def clean(usage):
    usage = usage if isinstance(usage, dict) else {}
    return {
        "tokenTotal": _number(usage.get("tokenTotal"), integer=True),
        "estimatedCostUsd": _number(usage.get("estimatedCostUsd")),
    }


def entry(key, actor, label, adapter, kind, state, started, usage, elapsed=None):
    return dict(
        id=key,
        botId=actor,
        name=label,
        adapter=adapter,
        kind=kind,
        state=state,
        startedAt=started,
        elapsedMs=_number(elapsed),
        active=state not in TERMINAL | {"stopped", "expired"},
        **clean(usage),
    )


def records(db, sid):
    # Project a few fields in SQLite, never load prompts, source, raw output or large scope snapshots.
    metrics = case((func.json_valid(TaskRun.metrics_json), TaskRun.metrics_json), else_="{}")
    plan = case((func.json_valid(Task.plan_json), Task.plan_json), else_="{}")
    query = (
        select(
            TaskRun.id,
            TaskRun.agent_id,
            TaskRun.state,
            TaskRun.created_at,
            func.json_extract(metrics, "$.adapterType"),
            func.json_extract(metrics, "$.agentSelection.customProfile.id"),
            func.json_extract(metrics, "$.agentSelection.customProfile.mentionAlias"),
            func.json_extract(metrics, "$.agentSelection.role"),
            func.json_extract(metrics, "$.providerUsage.tokenTotal"),
            func.json_extract(metrics, "$.providerUsage.estimatedCostUsd"),
            func.json_extract(metrics, "$.executionTiming.adapterWallMs"),
            func.json_extract(plan, "$.roomBatch.mode"),
            func.json_extract(plan, "$.planner"),
        )
        .join(Task, Task.id == TaskRun.task_id)
        .where(Task.session_id == sid)
    )
    for key, aid, state, created, adapter, profile, alias, role, tokens, usd, elapsed, mode, planner in db.exec(
        query
    ):
        kind = mode or (
            "group"
            if planner
            in {
                "explicit_group_v1",
                "dynamic_manager_v1",
                "llm_v1",
                "contract_first_v1",
                "orchestrator_external_target_v1",
            }
            else "task"
        )
        yield entry(
            key,
            profile or aid,
            "@" + alias if alias else role or "编程助手",
            adapter or "unknown",
            kind,
            state,
            created.isoformat(),
            {"tokenTotal": tokens, "estimatedCostUsd": usd},
            elapsed,
        )

    teams = db.exec(
        select(BotRoomPost.metadata_json)
        .join(BotRoom, BotRoom.id == BotRoomPost.room_id)
        .where(BotRoom.session_id == sid, BotRoomPost.kind == "team")
    )
    now = utc_now()
    for metadata in teams:
        team = json.loads(metadata)["team"]
        actors = {m["id"]: m for m in team["members"]}
        for call in team["calls"]:
            member = actors[call["botId"]]
            state = call["status"]
            if state == "running" and team["expires"] <= now.isoformat():
                state = "expired"
            yield entry(
                call["id"],
                member["id"],
                "@" + member["alias"],
                member["adapter"],
                "discussion",
                state,
                call["startedAt"],
                call.get("usage"),
                call.get("elapsedMs"),
            )

    for call in db.exec(select(BotServiceCall).where(BotServiceCall.session_id == sid)):
        state = call.state
        if state == "running" and now - call.created_at > timedelta(hours=1):
            state = "expired"
        usage = json.loads(call.usage_json)
        yield entry(
            call.id,
            usage.get("botId") or "service-" + call.kind,
            call.actor,
            usage.get("adapter", "planner"),
            call.kind,
            state,
            call.created_at.isoformat(),
            usage,
            round((call.updated_at - call.created_at).total_seconds() * 1000) if state in TERMINAL else None,
        )


def measured(rows, key):
    values = [r[key] for r in rows if r[key] is not None]
    return dict(known=len(values), unknown=len(rows) - len(values), sum=round(sum(values), 9) if values else None)


def totals(rows):
    return dict(
        dispatches=len(rows),
        active=sum(item["active"] for item in rows),
        tokens=measured(rows, "tokenTotal"),
        usd=measured(rows, "estimatedCostUsd"),
    )


def reason(limits, rows, needed=1):
    if limits.maxCalls is not None and len(rows) + needed > limits.maxCalls:
        return "本次派发会超出会话次数预算。"
    for threshold, key, unit in (
        (limits.pauseAtTokens, "tokenTotal", "Token"),
        (limits.pauseAtUsd, "estimatedCostUsd", "费用"),
    ):
        if threshold is not None:
            if any(not row["active"] and row[key] is None for row in rows):
                return f"已有派发缺少{unit}回执，无法核对预算，已暂停新派发。"
            if sum(row[key] for row in rows if row[key] is not None) >= threshold:
                return f"已达到会话{unit}预算，已暂停新派发。"
    return None


def policy(db, sid):
    row = db.get(BotBudget, sid, populate_existing=True)
    return (Limits.model_validate_json(row.limits_json), row.version) if row else (Limits(), 0)


def require_capacity(db, sid, needed=1):
    """The caller holds the Session writer reservation until its dispatch is recorded."""
    limits, _ = policy(db, sid)
    if not any(value is not None for value in limits.model_dump().values()):
        return
    attempts = [row for row in records(db, sid) if row["adapter"] != "scripted_mock"]
    if message := reason(limits, attempts, needed):
        raise BudgetExceeded(message)


def summary(db, sid):
    limits, version = policy(db, sid)
    all_rows = sorted(records(db, sid), key=lambda row: (row["active"], row["startedAt"], row["id"]), reverse=True)
    rows = [row for row in all_rows if row["adapter"] != "scripted_mock"]
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["botId"]].append(row)
    bots = [dict(id=key, name=items[0]["name"], **totals(items)) for key, items in grouped.items()]
    return dict(
        **totals(rows),
        limits=limits.model_dump(),
        version=version,
        billingVerified=False,
        blocked=reason(limits, rows),
        mockCount=len(all_rows) - len(rows),
        remaining=None if limits.maxCalls is None else max(0, limits.maxCalls - len(rows)),
        bots=bots,
        recent=rows[:50],
    )


def call_service(db, sid, kind, actor, provider, payload, *, bot_id=None):
    """Reserve before external I/O, including when no TaskRun will be created."""
    if getattr(provider, "planner_source", None) != "real_llm":
        return provider.create_plan(payload)
    _reserve(db, sid)
    session = db.get(Session, sid)
    if not session or session.archived_at:
        db.rollback()
        raise BudgetExceeded("无法为已关闭的会话派发。")
    try:
        require_capacity(db, sid)
    except BudgetExceeded:
        db.rollback()
        raise
    attribution = {"botId": bot_id} if bot_id else {}
    call = BotServiceCall(session_id=sid, kind=kind, actor=actor, usage_json=json.dumps(attribution))
    key = call.id
    db.add(call)
    db.commit()
    result = None
    try:
        result = provider.create_plan(payload)
        return result
    finally:
        current = db.get(BotServiceCall, key, populate_existing=True)
        if current:
            current.state = "completed" if getattr(result, "status", None) == "succeeded" else "failed"
            current.usage_json = json.dumps({**attribution, **clean(getattr(result, "provider_usage", None))})
            current.updated_at = utc_now()
            db.commit()
