"""Reassign one incomplete or conflicting split slot under a fresh approval."""

import json

from app import room_coding as coding, room_delivery as delivery
from app.agent_creation import _digest
from app.bot_usage import require_capacity
from app.models import Artifact, BotRoom
from app.user_code_edits import _idle
from app.user_edit_fences import pending_user_edit

MAX_REPAIRS = 3


def prepare(db, session, room, batch, data, service):
    _idle(db, session.id)
    if (
        batch["mode"] != "split"
        or db.get(Artifact, batch["editId"])
        or pending_user_edit(db, session.id)
        or not data.assignment.strip()
    ):
        raise ValueError("Repair unavailable")
    require_capacity(db, session.id)
    from app.room_evaluation import detail

    view = detail(db, session, batch, service)
    candidates = view["candidates"]
    failed_checks = data.runId in view.get("evaluation", {}).get("repairable", [])
    if (
        view["state"] not in {"blocked", "conflict"}
        and not failed_checks
        or any(c["state"] == "invalid" for c in candidates)
    ):
        raise ValueError("Cannot verify current split")
    item = next((i for i in batch["items"] if i["runId"] == data.runId), None)
    if not item or sum(h["reason"] == "repair" for h in item.get("history", [])) >= MAX_REPAIRS:
        raise ValueError("No current slot")
    task, run = delivery.current_run(db, session, item)
    plan = json.loads(task.plan_json)
    inputs = plan["roomInput"]
    if (
        plan.get("planner") != coding.PLANNER
        or plan["roomBatch"]["id"] != batch["id"]
        or task.created_by_message_id != batch["id"]
        or _digest(inputs) != item["inputDigest"]
        or run.base_ref != batch["base"]
    ):
        raise ValueError("Assignment changed")
    current = next(c for c in candidates if c["runId"] == data.runId)
    if (
        current["state"] == "completed"
        and not failed_checks
        and not set(current["files"]).intersection(view.get("conflicts", []))
    ):
        raise ValueError("Only conflicting or unsuccessful slots can be restarted")
    others = [c for c in candidates if c["runId"] != data.runId]
    available = coding.writers(db, session, room, coding.project_target(db, session))
    member = available.get(data.memberId)
    if not member or any(c["bot"]["id"] == data.memberId for c in others):
        raise ValueError("Incompatible replacement")
    preview = dict(
        runId=data.runId,
        base=batch["base"],
        version=room.version,
        project=batch["project"],
        member=coding.safe(member),
        assignment=coding.safe(data.assignment.strip()),
        topic=coding.safe(inputs["topic"]),
        files=inputs["files"],
        evidence=_digest(view),
        preserved=[
            dict(alias=c["bot"]["alias"], files=c["files"], runId=c["runId"], digest=c["digest"])
            for c in others
            if c["patch"]
        ],
    )
    return preview, item, plan


def start(db, room, batch, review, item, plan):
    member = review["member"]
    # No inherited peer authority, private memory or prior CLI answer is forwarded.
    plan.update(
        agentProfileId=member["id"],
        agentMentionAlias=member["alias"],
        agentProfileDisplayName=member["name"],
        roomInput=dict(
            member=member,
            assignment=review["assignment"],
            topic=review["topic"],
            files=review["files"],
            retained={p["runId"]: p["digest"] for p in review["preserved"]},
        ),
    )
    coding.requeue(db, batch, item, plan, reason="repair")
    if previous_report := batch.pop("evaluation", None):
        item["history"][-1]["evaluation"] = previous_report["fingerprint"]
    if "help" in item:
        item["history"][-1]["help"] = item.pop("help")
    coding.save_batch(coding.batch_row(db, room, batch["id"]), batch)
    db.commit()
    return dict(runId=item["runId"])


def verify_retained(db, session, group, target, retained):
    room = db.get(BotRoom, group["roomId"])
    batch = coding.lookup(db, room, group["id"])
    items = {i["runId"]: i for i in batch["items"]}
    for key, fingerprint in retained.items():
        if key not in items:
            raise ValueError("Peer has a newer run")
        diff, _ = delivery.candidate(db, session, items[key], target)
        if _digest(diff.patch_text) != fingerprint:
            raise ValueError("Preserved output changed")
