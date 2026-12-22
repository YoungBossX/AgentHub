"""Report on verified patch bytes. Inspect again after checking, before publishing."""

from pathlib import Path
from threading import BoundedSemaphore

from app import room_coding as coding, room_delivery as delivery, room_project_tests, room_test_sandbox
from app.agent_creation import _digest
from app.managed_projects import _snapshot, project_target
from app.models import Artifact, utc_now
from app.room_checks import POLICY, check_snapshot
from app.user_code_edits import _idle
from app.user_patch import prepare_text_patch

GATE = BoundedSemaphore(1)


def recommendation(mode, results):
    if mode != "compare":
        return None, "按分工合并后的完整快照验收，仍需人工核对。"
    if len(results) < 2:
        return None, "可验收方案不足两份，不作推荐。"
    winners = [r for r in results if r["status"] == "passed"]
    if len(winners) > 1:
        return None, "多份方案通过全部检查，请比较差异后自行选择。"
    if not winners:
        return None, "没有方案通过全部检查，请先核对失败或未执行的项目。"
    if any(r["status"] == "partial" for r in results):
        return None, "其他方案有未完成的检查，现有证据不足以推荐。"
    return winners[0]["runIds"][0], "仅此方案通过全部固定检查，其余可验收方案有失败项。"


def fingerprint(batch, view, profile, project_policy=None):
    return _digest(
        [
            POLICY,
            profile,
            project_policy,
            batch["id"],
            batch["project"],
            view["mode"],
            view["base"],
            [
                [c["runId"], c["inputDigest"], c["state"], c.get("digest"), c.get("diffId")]
                for c in view["candidates"]
            ],
        ]
    )


def detail(db, session, batch, service):
    view = delivery.inspect(db, session, batch, service)
    if room_test_sandbox.get_settings().project_tests_enabled:
        view["projectTestsEnabled"] = True
    report = batch.get("evaluation")
    if report and view.get("receipt"):
        view["evaluation"] = report
    elif report and view["state"] == "ready" and report.get("policy") == POLICY:
        policy = None
        if report["profile"] == "isolated":
            try:
                policy = room_test_sandbox.policy(report.get("projectKind"))
            except ValueError:
                return view
        if report["fingerprint"] == fingerprint(batch, view, report["profile"], policy):
            view["evaluation"] = report
    return view


def _current(db, session, room, key, service, ids):
    batch = coding.lookup(db, room, key)
    _idle(db, session.id)
    if db.get(Artifact, batch["editId"]) or [i["runId"] for i in batch["items"]] != ids:
        raise ValueError("Changed attempts")
    view = delivery.inspect(db, session, batch, service)
    if view["state"] != "ready":
        raise ValueError("Unverified inputs")
    return batch, view


def evaluate(db, session, room, key, service, ids, profile, *, authorize=None):
    from app.routes.bot_rooms import scope, find_room

    sid, rid = session.id, room.id
    if (profile == "isolated") != (authorize is not None):
        raise ValueError("Project execution requires an explicit review")
    batch, view = _current(db, session, room, key, service, ids)
    target = project_target(db, session)
    policy = room_test_sandbox.policy(target.type) if authorize is not None else None
    binding = fingerprint(batch, view, profile, policy)
    snapshot = _snapshot(Path(session.worktree_path), target, batch["base"])
    baseline = {k: raw.decode("utf-8") for k, (_, raw) in snapshot.items()}
    available = [c for c in view["candidates"] if c["patch"]]
    groups = [[c] for c in available] if view["mode"] == "compare" else [available]
    # Check the same patch parser and approved base as actual delivery.
    plans = []
    for group in groups:
        changes = prepare_text_patch(
            "".join(c["patch"] for c in group),
            read_file=lambda path: snapshot[path][1],
            permits=target.permits_path,
        )
        if any(c.after is None or c.before is None for c in changes):
            raise ValueError("Only existing project files can be evaluated")
        plans.append(([c["runId"] for c in group], {c.path: c.after.decode("utf-8") for c in changes}))
    db.rollback()
    if authorize is not None:
        worker, review = room_project_tests.prepare(target.type, baseline, plans)
        review.update(base=view["base"], binding=_digest([binding, batch]))
        if ticket := authorize(review):
            return dict(**review, ticket=ticket)
    results = []
    for index, (runs, changes) in enumerate(plans):
        checked = check_snapshot(baseline, changes, "source" if authorize is not None else profile)
        if authorize is not None:
            room_project_tests.attach(checked, worker, review, index, {**baseline, **changes})
        results.append(dict(runIds=runs, files=sorted(changes), patchFingerprint=_digest(changes), **checked))
    choice, reason = recommendation(view["mode"], results)
    if authorize is not None:
        if room_test_sandbox.policy(target.type) != policy:
            raise ValueError("Project policy changed during validation")
        choice, reason = None, "隔离项目测试仅供核对，请结合实际差异和测试范围自行判断。"
    # No caller-provided result, path, command or choice is accepted.
    session = scope(db, sid, write=True)
    room = find_room(db, session, rid)
    current, latest = _current(db, session, room, key, service, ids)
    if fingerprint(current, latest, profile, policy) != binding or current != batch:
        raise ValueError("Input changed during evaluation")
    failed_files = {
        path for r in results for c in r["checks"] if c["status"] == "failed" for path in c["files"]
    }
    repairable = [
        c["runId"] for c in available if view["mode"] == "split" and failed_files.intersection(c["files"])
    ]
    report = dict(
        profile=profile,
        policy=POLICY,
        fingerprint=binding,
        completedAt=utc_now().isoformat(),
        repairable=repairable,
        results=results,
        recommendation=choice,
        reason=reason,
    )
    if authorize is not None:
        report["projectKind"] = target.type
    current["evaluation"] = report
    coding.save_batch(coding.batch_row(db, room, key), current)
    db.commit()
    return report
