"""Review bounded demo history before an explicit push."""

import hashlib
import json
from pathlib import Path
import secrets
import subprocess
from threading import Lock
import time

from app.container_exports import assert_canonical_directory
from app.models import Session
from app.session_git import (
    MAX_CHANGES, GitConflict, _blob, _check_integrations, _diff, _permit, _sensitive, inspect,
)
from app.session_remote import OID, destinations, transport
from app.session_repository import branch_prefix
from app.user_code_edits import _idle, _reserve
from app.user_edit_fences import pending_user_edit
from app.user_patch import MAX_TOTAL_BYTES, text_bytes

# Single-user local runtime. Expiry, restart and eviction all require a new preview.
_reviews = {}
_lock = Lock()
EXPIRED = "预览已失效，请重新查询并核对。"


def _issue_review(binding, fingerprint):
    with _lock:
        while len(_reviews) >= 64:
            _reviews.pop(next(iter(_reviews)))
        token = secrets.token_hex(32)
        _reviews[token] = (time.monotonic() + 300, binding, fingerprint)
        return token


def _consume_review(binding, token):
    with _lock:
        entry = _reviews.pop(token, None)
        if not entry or entry[0] <= time.monotonic() or entry[1] != binding:
            raise GitConflict(EXPIRED)
        return entry[2]


def reviewed_changes(git, before_tree, after_tree, budget, skip=()):
    parts = git("diff-tree", "-r", "-z", "--no-abbrev", "--no-renames", "--no-commit-id",
                before_tree, after_tree, "--").split(b"\0")[:-1]
    budget[0] += len(parts) // 2
    if budget[0] > MAX_CHANGES:
        raise GitConflict("审阅范围超过 32 项文件变动。")
    files = []
    for meta, name in zip(parts[::2], parts[1::2]):
        path = name.decode()
        _permit(path)
        if path in skip:
            continue
        old, new, before, after, change = meta.decode()[1:].split()
        texts = []
        for mode, oid in ((old, before), (new, after)):
            data = b"" if mode == "000000" else _blob(git, (mode, oid))
            budget[1] += len(data)
            text = text_bytes(data)
            if _sensitive(text) or budget[1] > MAX_TOTAL_BYTES or text.count("\n") > 12000:
                raise GitConflict("提交历史存在疑似敏感内容或超过审阅上限。")
            texts.append(text)
        files.append({"path": path, "change": change, "diff": _diff(path, *texts),
                      "beforeMode": old, "afterMode": new})
    return files


def _commits(git, head, base):
    # Traverse both sides of a merge. Even a reverted file remains in Git history.
    git("merge-base", "--is-ancestor", base, head)
    ids = git("rev-list", "--topo-order", "--max-count=21", head, "^" + base, "--").decode().split()
    if len(ids) > 20 or (head != base and not ids):
        raise GitConflict("一次最多审阅 20 条提交。")
    commits, budget = [], [0, 0]
    for oid in reversed(ids):
        if not OID.fullmatch(oid) or int(git("cat-file", "-s", oid)) > 8192:
            raise GitConflict("提交元数据超出审阅范围。")
        raw = git("cat-file", "commit", oid).decode()
        headers, message = raw.split("\n\n", 1)
        lines = headers.splitlines()
        if (len(lines) not in (4, 5) or not lines[0].startswith("tree ")
                or not lines[-2].startswith("author ") or not lines[-1].startswith("committer ")
                or _sensitive(raw)):
            raise GitConflict("历史中存在敏感信息或无法审阅的提交元数据。")
        parents = []
        for line in lines[1:-2]:
            parent = line.removeprefix("parent ")
            if not line.startswith("parent ") or not OID.fullmatch(parent):
                raise ValueError("Invalid parent")
            if parent not in ids and parent != base:
                git("merge-base", "--is-ancestor", parent, base)
            parents.append(parent)
        files = reviewed_changes(git, parents[0], oid, budget)
        commits.append({"oid": oid, "message": message.strip(), "author": lines[-2][7:],
                        "committer": lines[-1][10:], "files": files, "parents": parents})
    if any(len(row["parents"]) == 2 for row in commits):
        reviewed_changes(git, base, head, [0, 0])
    return commits


def _review(git, head, tip, default):
    if tip == head:
        return {"status": "synced", "base": tip, "commits": []}
    try:
        anchor = tip or default
        base = git("merge-base", head, anchor).decode().strip()
    except ValueError as exc:
        raise GitConflict("本地没有可验证的远端历史，请先拉取对应分支。") from exc
    if tip and base != tip:
        raise GitConflict("远端已领先或分叉，请先预览拉取并合并。")
    if not tip and head == base:
        return {"status": "unchanged", "base": base, "commits": []}
    try:
        commits = _commits(git, head, base)
    except GitConflict:
        raise
    except ValueError as exc:
        raise GitConflict("提交历史含非 Demo 路径、受保护内容或不支持的文件。") from exc
    return {"status": "advance" if tip else "create", "base": base, "commits": commits}


def _local(db, session_id, service, request, *, local_source=False):
    session = db.get(Session, session_id)
    if not session or session.archived_at or pending_user_edit(db, session_id):
        raise GitConflict("会话不可用或存在未完成的编辑。")
    _idle(db, session_id)
    state, root, git, _ = inspect(session, service, history=False)
    if not state["branch"] or state["revision"] != request.revision:
        raise GitConflict("请刷新并检查当前会话分支。")
    if state["files"] or state["hidden"]:
        raise GitConflict("请先整理所有未提交改动。")
    if local_source:
        if request.source not in state["branches"] or request.source == state["branch"]:
            raise GitConflict("请选择本会话的其他分支。")
    elif destinations(root).get(request.remote) != request.repository:
        raise GitConflict("远程配置已变化或不可用，请刷新。")
    _check_integrations(db, session, git, None)
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip())
    if not OID.fullmatch(state["head"]):
        raise GitConflict("当前 Git 对象格式不支持 GitHub 推送。")
    if (common / "info" / "grafts").exists() or (common / "shallow").exists():
        raise GitConflict("需要完整的 Git 历史。")
    objects = assert_canonical_directory(common / "objects")
    branch = branch_prefix(session) + state["branch"]
    binding = (session_id, request.revision, request.remote, request.repository, branch, state["head"], objects)
    return binding, git, root, state["branches"]


def publish(db, session_id, service, request):
    pushing = request.action == "push"
    if not request.confirm or pushing != bool(request.ticket):
        raise GitConflict("请先预览，再单独确认推送。")
    binding, git, _, _ = _local(db, session_id, service, request)
    _, _, _, repo, branch, head, objects = binding
    ref = "refs/heads/" + branch
    expected = _consume_review(binding, request.ticket) if pushing else None
    db.rollback()  # Never hold the SQLite writer reservation over the network.
    sending = False
    try:
        with transport(objects, repo) as exchange:
            tip, default = exchange(ref)
            plan = _review(git, head, tip, default)
            result = {**plan, "branch": branch, "head": head, "remoteHead": tip,
                      "repository": repo, "remote": request.remote}
            fingerprint = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
            if not pushing:
                if plan["commits"]:
                    result["ticket"] = _issue_review(binding, fingerprint)
                return result
            if expected != fingerprint or not plan["commits"]:
                raise GitConflict(EXPIRED)
            _reserve(db, session_id)
            if _local(db, session_id, service, request)[0] != binding:
                raise GitConflict(EXPIRED)
            db.rollback()
            # The authorized source is immutable. Later local edits or checkout
            # changes cannot substitute a different commit while this runs.
            sending = True
            exchange(ref, head=head, previous=tip)
            if exchange(ref)[0] != head:
                raise GitConflict("未能验证推送结果，请重新查询远端状态。")
            return {"status": "verified", "head": head, "branch": branch, "repository": repo}
    except (OSError, subprocess.SubprocessError) as exc:
        if sending:
            raise GitConflict("推送未获验证。请先重新查询远端，勿重复推送。") from exc
        raise GitConflict("无法查询 GitHub，请检查网络、仓库权限和本机 Git 登录状态。") from exc
