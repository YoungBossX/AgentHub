"""Preview Git integration outside the Session and advance only a reviewed clean branch."""

import hashlib
import json
import os
import re
import subprocess

from app.container_exports import assert_canonical_directory
from app.session_git import GitConflict, _blob, _entries, _permit, _sensitive, _switch_check
from app.session_push import EXPIRED, _commits, _consume_review, _issue_review, _local, reviewed_changes
from app.session_remote import OID, scratch
from app.user_code_edits import _reserve
from app.user_patch import MAX_FILE_BYTES, MAX_TOTAL_BYTES, text_bytes


def _read_version(git, commit, path):
    entries = _entries(git("ls-tree", "-z", commit, "--", path))
    if path not in entries:
        return None, None
    entry = entries[path]
    value = text_bytes(_blob(git, entry))
    if _sensitive(value):
        raise GitConflict("冲突内容可能包含敏感信息。")
    return entry, value


def _fetch(git, url, ref):
    try:
        git("-c", "fetch.fsckObjects=true", "-c", "fetch.negotiationAlgorithm=noop",
            "fetch", "--no-write-fetch-head", "--no-tags", "--no-recurse-submodules",
            "--no-auto-maintenance", "--depth=21", url, ref + ":refs/heads/incoming")
        tip = git("rev-parse", "--verify", "refs/heads/incoming").decode().strip()
        if not OID.fullmatch(tip):
            raise ValueError("Invalid ref")
        return tip
    except (OSError, subprocess.SubprocessError) as exc:
        raise GitConflict("无法拉取当前会话的同名分支，请检查分支是否存在、网络和权限。") from exc


def _plan(git, head, tip):
    bases = git("merge-base", "--all", head, tip).decode().split()
    if len(bases) != 1:
        raise GitConflict("需要唯一的共同祖先。")
    base = bases[0]
    if tip == base:
        return {"status": "current", "base": base}, None, {}
    incoming = _commits(git, tip, base)
    conflicts, entries = [], {}
    if head == base:
        status, tree = "advance", tip
    else:
        _commits(git, head, base)
        status = "merge"
        raw = git("-c", "merge.renames=false", "merge-tree", "--write-tree", "--name-only",
                  "--no-messages", "-z", head, tip, conflicts=True)
        tree, *paths = raw.decode().rstrip("\0").split("\0")
        if not OID.fullmatch(tree):
            raise GitConflict("合并预览不可用。")
        touched = {item["path"] for commit in incoming for item in commit["files"]}
        for path in paths:
            _permit(path)
            if path not in touched:
                raise GitConflict("暂不支持目录或重命名冲突。")
            _, original = _read_version(git, base, path)
            ours, local = _read_version(git, head, path)
            theirs, source = _read_version(git, tip, path)
            if not (ours or theirs):
                raise GitConflict("无法解析冲突文件。")
            entries[path] = (ours, theirs)
            conflicts.append({"path": path, "base": original, "ours": local, "theirs": source})
    changes = reviewed_changes(git, head, tree, [0, 0], skip=entries)
    return ({"status": status, "base": base, "changes": changes, "conflicts": conflicts,
             "incoming": incoming}, tree, entries)


def _resolve(git, tree, conflicts, decisions):
    if set(decisions) != set(conflicts):
        raise GitConflict("请为每个冲突文件选择处理方式。")
    if not conflicts:
        return tree
    git("read-tree", tree)
    updates = bytearray()
    for path, (ours, theirs) in conflicts.items():
        decision = decisions[path]
        entry = ours if decision.choice == "ours" else theirs
        if decision.choice == "manual":
            value = decision.text
            if (value is None or "\0" in value or len(value.encode()) > MAX_FILE_BYTES
                    or _sensitive(value) or re.search(r"(?m)^(?:<{7}|={7}|>{7}|\|{7})(?:\s|$)", value)):
                raise GitConflict("手工结果包含冲突标记、疑似敏感内容或超出大小限制。")
            oid = git("hash-object", "-w", "--stdin", data=value.encode()).decode().strip()
            entry = ((ours or theirs)[0], oid)
        elif decision.text is not None:
            raise GitConflict("只有手工解决方式可填写内容。")
        mode, oid = entry or ("0", "0" * 40)
        updates.extend(f"{mode} {oid}\t{path}\0".encode())
    git("update-index", "-z", "--index-info", data=bytes(updates))
    return git("write-tree").decode().strip()


def _prepare(git, plan, tree, conflicts, decisions):
    head, tip = plan["head"], plan["tip"]
    tree = _resolve(git, tree, conflicts, decisions)
    changes = reviewed_changes(git, head, tree, [0, 0])
    if plan["status"] == "advance":
        target = tip
    else:
        destination = plan["branch"].rsplit("/", 1)[-1]
        message = f"Merge {plan['source']} into {destination}"
        target = git("-c", "user.name=AgentHub User", "-c", "user.email=user@agenthub.local",
                     "commit-tree", tree, "-p", head, "-p", tip, "-m", message).decode().strip()
    # Transfer only the validated result and reachable new ancestors. Never
    # import the transport's pack wholesale, temporary refs or unresolved blobs.
    pack = git("pack-objects", "--stdout", "--revs", data=f"{target}\n^{head}\n".encode())
    if not OID.fullmatch(target) or len(pack) > 2 * MAX_TOTAL_BYTES:
        raise GitConflict("合并对象超出大小限制。")
    return target, changes, pack


def _advance(git, root, plan, target, changes, pack):
    for change in changes:
        if change["beforeMode"] == "000000":
            path = root / change["path"]
            parent = path.parent
            while not os.path.lexists(parent) and parent != root:
                parent = parent.parent
            assert_canonical_directory(parent)
            if os.path.lexists(path):
                raise GitConflict("目标位置存在本地文件，已阻止覆盖。")
    git("index-pack", "--stdin", "--strict", data=pack)
    head = plan["head"]
    _switch_check(git, root, head, target)
    if (git("rev-parse", "HEAD").decode().strip() != head
            or git("symbolic-ref", "HEAD").decode().strip() != "refs/heads/" + plan["branch"]):
        raise GitConflict(EXPIRED)
    git("-c", f"branch.{plan['branch']}.mergeOptions=", "merge", "--ff-only", "--no-edit",
        "--no-autostash", "--no-overwrite-ignore", "--no-verify", "--no-stat", target)
    if git("rev-parse", "HEAD").decode().strip() != target:
        raise GitConflict("无法确认本地合并结果，请刷新检查。")


def integrate(db, session_id, service, request):
    applying = request.action == "apply"
    local = request.source is not None
    if (not request.confirm or applying != bool(request.ticket) or (not applying and request.decisions)
            or (local and (request.remote or request.repository))
            or (not local and not (request.remote and request.repository))):
        raise GitConflict("请选择唯一来源，先预览再确认。")
    binding, _, _, branches = _local(db, session_id, service, request, local_source=local)
    _, _, _, repo, branch, head, objects = binding
    scope = ("merge", request.source, binding)
    expected = _consume_review(scope, request.ticket) if applying else None
    db.rollback()
    try:
        with scratch(objects, repo) as (git, url):
            tip = branches[request.source] if local else _fetch(git, url, "refs/heads/" + branch)
            plan, tree, conflicts = _plan(git, head, tip)
            plan.update(head=head, tip=tip, branch=branch,
                        source=request.source or request.remote + "/" + branch.rsplit("/", 1)[-1])
            fingerprint = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
            if not applying:
                if tree:
                    plan["ticket"] = _issue_review(scope, fingerprint)
                return plan
            if not tree or expected != fingerprint:
                raise GitConflict(EXPIRED)
            target, changes, pack = _prepare(git, plan, tree, conflicts, request.decisions)
    except GitConflict:
        raise
    except (ValueError, subprocess.SubprocessError) as exc:
        raise GitConflict("无法安全合并。请检查共同历史、Demo 路径和文件类型。") from exc

    # Reserve SQLite only after network and merge preparation are finished.
    _reserve(db, session_id)
    actual, git, root, _ = _local(db, session_id, service, request, local_source=local)
    if actual != binding:
        raise GitConflict(EXPIRED)
    _advance(git, root, plan, target, changes, pack)
    return {"status": "applied", "head": target, "branch": branch}
