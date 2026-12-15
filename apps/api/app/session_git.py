"""User-confirmed local Git operations. No adapter or remote entry point."""

import difflib
import hashlib
import json
from pathlib import Path
import re

from sqlmodel import select

from app.execution_worktrees import requires_integration
from app.models import Task, TaskRun
from app.process_environment import redact_process_evidence
from app.session_repository import BRANCH_NAME, OBJECT_ID, branch_prefix, managed_head, run_git
from app.target_registry import get_target
from app.user_code_edits import _idle
from app.user_edit_fences import pending_user_edit
from app.user_edit_files import UserEditFiles
from app.user_patch import MAX_FILE_BYTES, MAX_TOTAL_BYTES, text_bytes, validate_path


class GitConflict(ValueError):
    pass


TARGETS = (get_target("demo-frontend"), get_target("demo-backend"))
PRIVATE = re.compile(r"(?i)(credential|secret|private[-_]?key|access[-_]?token|password|\.pem$|\.key$|\.pfx$|\.p12$|id_rsa)")
SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-)[\w-]{16,}|AKIA[A-Z0-9]{16}")
IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "REBASE_HEAD", "rebase-merge",
               "rebase-apply", "sequencer", "BISECT_LOG", "index.lock")
MAX_CHANGES = 32


def _sensitive(value):
    return bool(SECRET.search(value)) or redact_process_evidence(value) != value


def _permit(path, targets=TARGETS):
    validate_path(path)
    if (not any(target.permits_path(path) for target in targets)
            or any(part.startswith(".") for part in path.split("/"))
            or PRIVATE.search(path) or _sensitive(path)):
        raise ValueError("Unavailable path")


def _commands(root):
    # No lazy object fetches, recursive checkout, external filters, hooks or signing.
    flags = ["--literal-pathspecs", "-c", f"core.hooksPath={root / '.git' / 'HEAD'}", "-c", "protocol.allow=never", "-c", "submodule.recurse=false",
             "-c", "commit.gpgSign=false", "-c", "gc.auto=0", "-c", "maintenance.auto=false"]
    filters = run_git(root, "config", "--name-only", "--get-regexp",
                        r"^filter\..*\.(clean|smudge|process|required)$", ignore_check=True)
    for key in set(filters.decode().splitlines()):
        if not re.fullmatch(r"filter\.[\w.-]+\.(clean|smudge|process|required)", key):
            raise ValueError("Unsupported filter")
        flags.extend(["-c", key + ("=false" if key.endswith(".required") else "=")])

    def git(*args, data=None):
        return run_git(root, *flags, *args, data=data)
    return git


def _branches(git, prefix):
    refs = git("for-each-ref", "--format=%(refname) %(objectname) %(symref)", "refs/heads/" + prefix)
    result = {}
    for line in refs.decode().splitlines():
        ref, oid, symbolic = line.split(" ", 2)
        name = ref.removeprefix("refs/heads/" + prefix)
        if not symbolic and BRANCH_NAME.fullmatch(name) and OBJECT_ID.fullmatch(oid) and not _sensitive(name):
            result[name] = oid
    return result


def _history(git, head, branches):
    log = git("log", "--no-show-signature", "--topo-order", "-20", "--format=%H%x00%P%x00%s",
              head, *sorted(set(branches.values())), "--")
    result = []
    for line in log.decode(errors="replace").split("\n"):
        if line:
            oid, parents, subject = line.split("\0", 2)
            result.append({"oid": oid, "parents": parents.split(),
                           "subject": "（说明已隐藏）" if _sensitive(subject) else subject[:160]})
    return result


def _entries(raw):
    entries = {}
    for line in raw.split(b"\0"):
        if line:
            meta, path = line.split(b"\t", 1)
            mode, kind, obj = meta.decode().split()
            entries[path.decode()] = (mode, obj if kind == "blob" else kind)
    return entries


def _blob(git, entry):
    if entry is None:
        return b""
    mode, oid = entry
    if (mode not in ("100644", "100755") or not OBJECT_ID.fullmatch(oid)
            or int(git("cat-file", "-s", oid)) > MAX_FILE_BYTES):
        raise ValueError("Unsupported entry")
    return git("cat-file", "blob", oid)


def _diff(path, before, after):
    lines = difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                 fromfile="a/" + path, tofile="b/" + path)
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)


def _files(git, root, head, project=None):
    from app.session_files import _check_text, _target
    raw = git("status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all",
              "--ignore-submodules=none")
    records = [entry for entry in raw.split(b"\0") if entry]
    status = {}
    hidden = 0
    blocked = False
    for entry in records:
        if b"U" in entry[:2] or entry[:2] in (b"AA", b"DD"):
            raise GitConflict("存在未解决的 Git 冲突，请先在本地处理。")
        try:
            path = entry[3:].decode()
            if project:
                _target(path, project)
            else:
                _permit(path)
        except ValueError:
            blocked |= entry[:1] not in (b" ", b"?")
            hidden += 1
            continue
        x, y = entry[:2].decode()
        # A staged deletion followed by recreating the path is reported twice.
        if path in status:
            if {status[path], (x, y)} != {("D", " "), ("?", "?")}:
                raise GitConflict("文件状态不明确，请刷新。")
            x, y = "D", "?"
        status[path] = (x, y)
    if len(status) > MAX_CHANGES:
        raise GitConflict("一次最多审阅 32 个文件，请先在本地分批整理。")
    base = _entries(git("ls-tree", "-z", head, "--", *status)) if status else {}
    index = _entries(git("ls-files", "--stage", "-z", "--", *status)) if status else {}
    visible, versions = [], {}
    total = 0
    with UserEditFiles(root) as files:
        for path, (x, y) in status.items():
            staged = x not in " ?"
            try:
                before = _blob(git, base.get(path))
                cached = _blob(git, index.get(path)) if staged else before
                working = files.read(path)
                decode = _check_text if project else text_bytes
                texts = [decode(data) for data in (before, cached, working or b"")]
                if any(_sensitive(text) for text in texts):
                    raise ValueError("Sensitive content")
            except (ValueError, OSError):
                blocked |= staged
                continue
            total += sum(len(data) for data in (before, cached, working or b""))
            if total > MAX_TOTAL_BYTES or any(text.count("\n") > 12000 for text in texts):
                raise GitConflict("差异过大，请在本地分批整理后刷新。")
            versions[path] = (index.get(path), hashlib.sha256(working).hexdigest() if working is not None else None)
            visible.append({"path": path, "index": x if staged else "", "worktree": y.strip(),
                            "stagedDiff": _diff(path, texts[0], texts[1]) if staged else "",
                            "workingDiff": _diff(path, texts[1], texts[2]) if y != " " else ""})
    return visible, hidden + len(status) - len(visible), blocked, versions


def inspect(session, service, *, history=True):
    from sqlalchemy.orm import object_session
    from app.managed_projects import project_target

    if session.session_type not in ("demo", "project"):
        raise GitConflict("仅支持受管会话。")
    root, head, branch = managed_head(session, service)
    project = project_target(object_session(session), session) if session.session_type == "project" else None
    git = _commands(root)
    control = Path(git("rev-parse", "--absolute-git-dir").decode().strip())
    if not project and Path((control / "gitdir").read_text(encoding="utf-8").strip()) != root / ".git":
        raise ValueError("Invalid registration")
    if any((control / marker).exists() for marker in IN_PROGRESS):
        raise GitConflict("有未结束的 Git 操作，请处理完成后刷新。")
    branches = _branches(git, branch_prefix(session))
    if branch and branches.get(branch) != head:
        raise ValueError("Branch changed")
    files, hidden, blocked, versions = _files(git, root, head, project)
    state = {"head": head, "branch": branch, "branches": branches, "files": files,
             "hidden": hidden, "blockedIndex": blocked}
    if project:
        from app.managed_projects import metadata
        info = metadata(session, project)
        state["project"] = {"base": info["base"], "source": info["source"]}
    binding = json.dumps([session.id, state, versions], sort_keys=True).encode()
    state["revision"] = hashlib.sha256(binding).hexdigest()
    if history:
        state["history"] = _history(git, head, branches)
    return state, root, git, versions


def _switch_check(git, root, head, destination, project=None):
    from app.session_files import _check_text, _target
    raw = git("diff-tree", "-r", "-z", "--no-abbrev", "--no-renames", "--no-commit-id", head, destination, "--")
    parts = raw.split(b"\0")[:-1]
    if len(parts) > 2 * MAX_CHANGES:
        raise GitConflict("分支差异超出审阅范围。")
    with UserEditFiles(root) as files:
        for meta, name in zip(parts[::2], parts[1::2]):
            path = name.decode()
            if project:
                _target(path, project)
            else:
                _permit(path)
            old, new, before, after, _ = meta.decode()[1:].split()
            if old != "000000" and files.read(path) is None:
                raise ValueError("Missing file")
            for mode, oid in ((old, before), (new, after)):
                decode = _check_text if project else text_bytes
                if mode != "000000" and _sensitive(decode(_blob(git, (mode, oid)))):
                    raise ValueError("Sensitive content")


def _commit(git, session, state, message, versions):
    staged = {f["path"]: versions[f["path"]][0] for f in state["files"] if f["index"]}
    if (not state["branch"] or not staged or state["blockedIndex"] or not message.strip()
            or len(message) > 160 or not message.isprintable() or _sensitive(message)):
        raise GitConflict("请核对会话分支、暂存文件和单行提交说明。")
    tree = git("write-tree").decode().strip()
    head = state["head"]
    changed = git("diff-tree", "-r", "-z", "--name-only", "--no-renames", head, tree, "--")
    if set(changed.decode().split("\0")[:-1]) != set(staged):
        raise GitConflict("暂存范围已改变，请刷新后重试。")
    actual = _entries(git("ls-tree", "-z", tree, "--", *staged))
    if any(actual.get(path) != entry for path, entry in staged.items()):
        raise GitConflict("暂存内容已改变，请刷新后重试。")
    oid = git("-c", "user.name=AgentHub User", "-c", "user.email=user@agenthub.local",
              "commit-tree", tree, "-p", head, "-m", message.strip()).decode().strip()
    ref = "refs/heads/" + branch_prefix(session) + state["branch"]
    git("update-ref", "--no-deref", ref, oid, head)


def _check_integrations(db, session, git, destination):
    from app.dag_integration import integration_for_run, latest_run

    runs = db.exec(select(TaskRun).join(Task, Task.id == TaskRun.task_id).where(
        Task.session_id == session.id, TaskRun.state == "completed"))
    for run in runs:
        if not requires_integration(run) or latest_run(db, run.task_id).id != run.id:
            continue
        proof = integration_for_run(db, run)
        if proof is None:
            raise GitConflict("存在尚未整合的并行任务。")
        if destination:
            try:
                git("merge-base", "--is-ancestor", json.loads(proof.meta_json)["mergeCommit"], destination)
            except ValueError as exc:
                raise GitConflict("该分支未包含当前会话已整合的并行任务。") from exc


def apply(db, session, service, request):
    _idle(db, session.id)
    if session.archived_at or pending_user_edit(db, session.id):
        raise GitConflict("请先恢复会话或处理未完成的编辑。")
    state, root, git, versions = inspect(session, service, history=False)
    if not request.confirm or request.revision != state["revision"]:
        raise GitConflict("未确认操作或版本已变化，请刷新并重新核对。")
    action, value = request.action, request.value
    _check_integrations(db, session, git, state["branches"].get(value) if action == "switch" else None)
    if action in ("stage", "unstage"):
        file = next((item for item in state["files"] if item["path"] == value), None)
        if not file or not file["worktree" if action == "stage" else "index"]:
            raise GitConflict("文件不可操作，请刷新。")
        if action == "unstage":
            git("restore", "--staged", "--", value)
        elif file["worktree"] == "D":
            if (root / value).exists():
                raise GitConflict("文件已重新出现，请刷新。")
            git("update-index", "--force-remove", "--", value)
        else:
            with UserEditFiles(root) as files:
                data = files.read(value)
                entry, digest = versions[value]
                if data is None or hashlib.sha256(data).hexdigest() != digest:
                    raise GitConflict("文件内容已变化，请刷新。")
                oid = git("hash-object", "-w", "--path=" + value, "--stdin", data=data).decode().strip()
                mode = entry[0] if entry else "100644"
                if _sensitive(text_bytes(_blob(git, (mode, oid)))):
                    raise GitConflict("暂存内容可能包含敏感信息。")
                git("update-index", "--add", "--cacheinfo", mode, oid, value)
        return
    if action == "commit":
        _commit(git, session, state, value, versions)
        return
    if not BRANCH_NAME.fullmatch(value) or _sensitive(value):
        raise GitConflict("请用小写字母开头，仅使用小写字母、数字、短横线和下划线。")
    name = branch_prefix(session) + value
    options = ["switch", "--no-guess", "--no-overwrite-ignore", "--no-recurse-submodules"]
    if action == "create" and value not in state["branches"]:
        git(*options, "--no-track", "-c", name, state["head"])
    elif (action == "switch" and state["branch"] and value in state["branches"]
          and not state["files"] and not state["hidden"]):
        from app.managed_projects import project_target
        project = project_target(db, session) if state.get("project") else None
        _switch_check(git, root, state["head"], state["branches"][value], project)
        git(*options, name)
    else:
        raise GitConflict("请检查分支名称，切换前需提交所有改动。")
    session.bound_branch = name
    db.add(session)
