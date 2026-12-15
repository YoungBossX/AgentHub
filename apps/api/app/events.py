import asyncio
import json
import sqlite3
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import AsyncIterator, DefaultDict, Optional
from uuid import UUID

from sqlalchemy import tuple_
from sqlalchemy.exc import OperationalError
from sqlmodel import Session as DbSession
from sqlmodel import func, select

from app.models import Task, TaskRun, TaskRunEvent


class SessionEventWakeup:
    """Coalesce cross-thread notifications without retaining event payloads."""

    maxsize = 1

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._event = asyncio.Event()
        self._state_lock = Lock()
        self._pending = False

    def notify(self) -> None:
        with self._state_lock:
            if self._pending:
                return
            self._pending = True
        try:
            self._loop.call_soon_threadsafe(self._event.set)
        except RuntimeError:
            with self._state_lock:
                self._pending = False

    async def get(self) -> None:
        await self._event.wait()
        with self._state_lock:
            self._event.clear()
            self._pending = False

    def qsize(self) -> int:
        with self._state_lock:
            return int(self._pending)

    def empty(self) -> bool:
        return self.qsize() == 0


@dataclass(frozen=True)
class SessionEventSubscriber:
    queue: SessionEventWakeup


_session_subscribers: DefaultDict[str, list[SessionEventSubscriber]] = defaultdict(list)


class EventWriteConflict(RuntimeError):
    code = 'EVENT_WRITE_CONFLICT'


def raise_event_write_conflict(error: OperationalError) -> None:
    """Translate only SQLite write contention; transaction owners handle rollback."""
    code = getattr(error.orig, 'sqlite_errorcode', 0)
    if isinstance(error.orig, sqlite3.OperationalError) and isinstance(code, int) and code & 0xff in {5, 6}:
        raise EventWriteConflict('Event write ownership is unavailable; retry a fresh database transaction.') from error
    raise error


def _acquire_event_write_guard(db: DbSession, task_run_id: str) -> None:
    try:
        with db.no_autoflush:
            # Even a zero-row UPDATE reserves SQLite's writer before the MAX
            # read. Callers must flush new parents before staging their event.
            db.connection().exec_driver_sql('UPDATE taskrun SET id=id WHERE id=?', (task_run_id,))
    except OperationalError as error:
        raise_event_write_conflict(error)


def _naive_utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _next_persisted_event_created_at(
    db: DbSession,
    *,
    event_id: str,
) -> datetime:
    latest = db.exec(
        select(func.max(TaskRunEvent.created_at)).where(TaskRunEvent.id != event_id)
    ).one()
    candidate = _naive_utc_now()
    if latest is not None and candidate <= latest:
        return latest + timedelta(microseconds=1)
    return candidate


def format_session_cursor(event: TaskRunEvent) -> str:
    return _format_cursor(event.created_at, event.id)


def _format_cursor(created_at: datetime, raw_id: str) -> str:
    event_id = str(UUID(raw_id))
    if created_at.tzinfo is not None or event_id != raw_id:
        raise ValueError("Session cursor must use a server-issued timestamp and event id")
    return f"{created_at.isoformat()}|{event_id}"


def parse_session_cursor(cursor: str) -> tuple[datetime, str]:
    if not isinstance(cursor, str):
        raise ValueError("Invalid session event cursor")

    timestamp, separator, event_id = cursor.partition("|")
    if not separator or "|" in event_id:
        raise ValueError("Invalid session event cursor")

    try:
        created_at = datetime.fromisoformat(timestamp)
        normalized_event_id = str(UUID(event_id))
    except ValueError as exc:
        raise ValueError("Invalid session event cursor") from exc

    if (
        created_at.tzinfo is not None
        or created_at.isoformat() != timestamp
        or normalized_event_id != event_id
    ):
        raise ValueError("Invalid session event cursor")
    return created_at, event_id


def append_task_run_event(
    db: DbSession,
    task_run_id: str,
    event_type: str,
    payload_json: str = "{}",
) -> TaskRunEvent:
    try:
        event = stage_task_run_event(
            db,
            task_run_id=task_run_id,
            event_type=event_type,
            payload_json=payload_json,
        )
        db.commit()
    except OperationalError as error:
        raise_event_write_conflict(error)
    db.refresh(event)
    publish_task_run_event(db, event)
    return event


def stage_task_run_event(
    db: DbSession,
    task_run_id: str,
    event_type: str,
    payload_json: str = "{}",
) -> TaskRunEvent:
    _acquire_event_write_guard(db, task_run_id)
    with db.no_autoflush:
        max_sequence = db.exec(
            select(func.max(TaskRunEvent.sequence)).where(
                TaskRunEvent.task_run_id == task_run_id
            )
        ).one()
    sequence = int(max_sequence or 0) + 1
    event = TaskRunEvent(
        task_run_id=task_run_id,
        event_type=event_type,
        payload_json=payload_json,
        sequence=sequence,
        created_at=_naive_utc_now(),
    )
    db.add(event)
    db.flush([event])
    # Allocate the cursor timestamp while the write guard is held through commit
    # so later committed events cannot receive an older
    # cursor, even when their TaskRun-local sequence starts again at one.
    with db.no_autoflush:
        event.created_at = _next_persisted_event_created_at(db, event_id=event.id)
    db.add(event)
    db.flush([event])
    return event


def publish_task_run_event(db: DbSession, event: TaskRunEvent) -> None:
    task_run_id = event.task_run_id
    session_id = session_id_for_task_run(db, task_run_id)
    if session_id is not None:
        publish_event(session_id, event)


# Probe in index order before scoping to a Session. Scoping first makes SQLite
# sort an entire long run. Only ownership and cursor columns cross the probe.
_ORDER = (TaskRunEvent.created_at, TaskRunEvent.id)
_KEYS = select(*_ORDER, Task.session_id).select_from(TaskRunEvent).join(TaskRun).join(Task)
_NEWEST = _KEYS.order_by(*(col.desc() for col in _ORDER))
_TAIL = _NEWEST.limit(8)
# After a burst from another session, use the time index for long histories.
# A correlated ownership test keeps SQLite from sorting every event in the run.
_RECENT_FLOOR = (
    select(TaskRunEvent.created_at).order_by(TaskRunEvent.created_at.desc())
    .offset(16_384 - 1).limit(1).scalar_subquery()
)


def _latest_after_peer_burst(db: DbSession, session_id: str):
    scoped = _KEYS.where(Task.session_id == session_id)
    # Empty and small sessions are cheaper to search by ownership alone.
    if db.exec(scoped.offset(1023).limit(1)).first() is not None:
        owned = (
            select(TaskRun.id).join(Task)
            .where(TaskRun.id == TaskRunEvent.task_run_id, Task.session_id == session_id)
            .exists()
        )
        recent = db.exec(
            select(*_ORDER)
            .where(TaskRunEvent.created_at >= func.coalesce(_RECENT_FLOOR, datetime.min), owned)
            .order_by(*(col.desc() for col in _ORDER)).limit(1)
        ).first()
        if recent is not None:
            return recent
    return db.exec(_NEWEST.where(Task.session_id == session_id).limit(1)).first()


def latest_session_event_cursor(db: DbSession, session_id: str) -> str | None:
    tail = db.exec(_TAIL).all()
    for stamp, event_id, owner in tail:
        if owner == session_id:
            return _format_cursor(stamp, event_id)
    if len(tail) == 8:  # A busy peer can fill the entire probe.
        row = _latest_after_peer_burst(db, session_id)
        if row:
            return _format_cursor(row[0], row[1])
    return None


def list_session_events(
    db: DbSession,
    session_id: str,
    after: str | None = None,
    *,
    through: str | None = None,
    limit: int | None = None,
) -> list[TaskRunEvent]:
    lower = parse_session_cursor(after) if after is not None else None
    upper = parse_session_cursor(through) if through is not None else None
    if limit is not None and limit < 1:
        raise ValueError("Session event replay limit must be positive")
    if lower is not None and upper is not None and lower >= upper:
        return []
    key = tuple_(*_ORDER)
    bounds = []
    if lower is not None:
        bounds.append(key > lower)
    if upper is not None:
        bounds.append(key <= upper)

    if limit is not None and limit <= 128:
        budget = 4 * limit
        rows = db.exec(_KEYS.where(*bounds).order_by(*_ORDER).limit(budget)).all()
        ids = [event_id for _, event_id, owner in rows if owner == session_id]
        # A short page ends a replay cycle. Never return one just because the
        # probe filled up with peer events.
        if len(ids) >= limit or len(rows) < budget:
            if not ids:
                return []
            return db.exec(select(TaskRunEvent).where(TaskRunEvent.id.in_(ids[:limit])).order_by(*_ORDER)).all()

    scoped = select(TaskRunEvent).join(TaskRun).join(Task).where(Task.session_id == session_id, *bounds)
    return db.exec(scoped.order_by(*_ORDER).limit(limit)).all()


def session_id_for_task_run(db: DbSession, task_run_id: str) -> Optional[str]:
    return db.exec(
        select(Task.session_id)
        .join(TaskRun)
        .where(TaskRun.id == task_run_id)
    ).first()


def publish_event(session_id: str, event: TaskRunEvent) -> None:
    for subscriber in list(_session_subscribers.get(session_id, ())):
        # The event itself is already durable. Keep only one payload-free wake
        # per subscriber; the stream replays every row from SQLite by cursor.
        subscriber.queue.notify()


def encode_sse_event(event: TaskRunEvent) -> str:
    cursor = format_session_cursor(event)
    payload = {
        "id": event.id,
        "taskRunId": event.task_run_id,
        "eventType": event.event_type,
        "payload": json.loads(event.payload_json),
        "sequence": event.sequence,
        "createdAt": event.created_at.isoformat(),
        "cursor": cursor,
    }
    return (
        f"id: {cursor}\n"
        f"data: {json.dumps(payload, separators=(',', ':'))}\n\n"
    )


def event_is_after_session_cursor(event: TaskRunEvent, cursor: str | None) -> bool:
    if cursor is None:
        return True
    created_at, event_id = parse_session_cursor(cursor)
    return (event.created_at, event.id) > (created_at, event_id)


@asynccontextmanager
async def subscribe_session_events(
    session_id: str,
) -> AsyncIterator[SessionEventWakeup]:
    loop = asyncio.get_running_loop()
    queue = SessionEventWakeup(loop)
    subscriber = SessionEventSubscriber(queue=queue)
    _session_subscribers[session_id].append(subscriber)
    try:
        yield queue
    finally:
        _session_subscribers[session_id].remove(subscriber)
        if not _session_subscribers[session_id]:
            del _session_subscribers[session_id]
