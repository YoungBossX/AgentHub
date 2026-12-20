"""One local, non-replayable input pipe per explicitly armed native attempt."""

import json
import logging
from queue import Queue
from threading import Lock, Thread

from fastapi import HTTPException
from sqlmodel import Session as DB, select

from app.attachment_inputs import claude_input
from app.events import append_task_run_event, publish_task_run_event, stage_task_run_event
from app.models import Message, Task, TaskRun, TaskRunEvent, new_id, utc_now
from app.native_sessions import KEY, launch_for, valid_id
from app.task_run_scope import TaskRunScopeError
from app.user_code_edits import _reserve

log = logging.getLogger(__name__)
_channels = {}
_lock = Lock()
LIMIT = 3


class LiveInput:
    """Only the pump writes to the pipe. A slow or closed reader cannot hold a SQLite lock."""

    def __init__(self, stream, initial):
        self.frames = Queue()
        self.frames.put(initial)
        self.key = None
        self.native_id = None
        self.authority = None
        self.closed = False
        self.pending = None
        Thread(target=self._pump, args=(stream,), daemon=True).start()

    def _pump(self, stream):
        try:
            with stream:
                while (frame := self.frames.get()) is not None:
                    if self.closed:
                        break
                    stream.write(frame)
                    stream.flush()
        except (OSError, ValueError):
            self.close()

    def close(self):
        with _lock:
            if not self.closed:
                self.closed = True
                if _channels.get(self.key) is self:
                    del _channels[self.key]
                self.frames.put(None)

    def observe(self, key, event, authority):
        kind = event.get("type")
        if kind in {"result", "completed", "turn.completed", "error"}:
            self.close()
        identity = event.get("session_id")
        if kind == "system" and event.get("subtype") == "init" and valid_id(identity) and authority:
            with _lock:
                if not self.closed and self.key is None:
                    self.key = key
                    self.native_id = identity
                    self.authority = authority
                    _channels[key] = self
        if kind != "user" or event.get("isReplay") is not True:
            return False
        with _lock:
            pending = self.pending
            if self.closed or not pending or identity != self.native_id or event.get("uuid") != pending[0]:
                return True
        _acknowledge(self, *pending)
        with _lock:
            self.pending = None
        return True


def _acknowledge(channel, delivery, engine):
    sid, run_id, _ = channel.key
    try:
        with DB(engine) as db:
            _reserve(db, sid)
            run = db.get(TaskRun, run_id)
            if run and _channel(db, sid, run) is channel:
                append_task_run_event(db, run_id, "turn.received", json.dumps({"id": delivery}))
    except Exception as exc:
        # Losing an acknowledgement never justifies a second write.
        log.warning("Could not save operator input receipt (%s)", type(exc).__name__)


def _channel(db, sid, run):
    with _lock:
        channel = _channels.get((sid, run.id, run.adapter_run_id))
    # No database reads under the global pipe lock. The authority refreshes the
    # task, queue and target lock before any operator writes have been staged.
    if (not channel or not channel.authority(db, run.adapter_run_id)
            or run.state not in ("streaming", "applying_changes")
            or json.loads(run.metrics_json).get(KEY, {}).get("id") != channel.native_id):
        return None
    return channel


def status(db, session, run):
    receipts = db.exec(select(TaskRunEvent.event_type, TaskRunEvent.payload_json).where(
        TaskRunEvent.task_run_id == run.id,
        TaskRunEvent.event_type.in_(["turn.steer", "turn.received"])
    ).order_by(TaskRunEvent.sequence)).all()
    channel = _channel(db, session.id, run)
    with _lock:
        if channel and channel.closed:
            channel = None
        waiting = channel.pending[0] if channel and channel.pending else None
    accepted = {json.loads(body)["id"] for event, body in receipts if event == "turn.received"}
    items = [dict(id=key, status="received" if key in accepted else
                  "pending" if key == waiting else "unconfirmed")
             for event, body in receipts if event == "turn.steer" for key in [json.loads(body)["id"]]]
    return dict(canInject=bool(channel and not waiting and len(items) < LIMIT), steers=items)


def send(db, session, row, run, text):
    """Called with the operator write reservation. Commit the intent before enqueueing."""
    channel = _channel(db, session.id, run)
    if not channel:
        raise HTTPException(409, "当前进程已失效。")
    task = db.get(Task, run.task_id)
    try:
        native = launch_for(db, session, task, run, json.loads(run.metrics_json), "claude_code")
        if not native or not json.loads(task.plan_json).get("liveInput"):
            raise ValueError()
    except (ValueError, TaskRunScopeError) as exc:
        raise HTTPException(409, "助手或执行范围已变化，请重新核对。") from exc
    delivery = new_id()
    frame = json.loads(claude_input("用户对本轮的补充，原范围及权限不变。\n" + text, ()))
    frame["uuid"] = delivery
    engine = db.get_bind()
    row.version += 1
    db.add(row)
    db.add(Message(session_id=session.id, sender_type="user", content_md="本轮补充请求 · " + text,
                   context_json=json.dumps({"steerId": delivery, "runId": run.id})))
    event = stage_task_run_event(db, run.id, "turn.steer", json.dumps({"id": delivery}))
    with _lock:
        if (_channels.get(channel.key) is not channel or channel.pending
                or not run.lease_expires_at or run.lease_expires_at <= utc_now()):
            raise HTTPException(409, "当前轮已结束或仍在等待确认。")
        db.commit()
        channel.pending = delivery, engine
        channel.frames.put(json.dumps(frame, ensure_ascii=False) + "\n")
    publish_task_run_event(db, event)
