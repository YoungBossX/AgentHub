"""Opt-in GitHub transport for previously configured Session destinations."""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import tempfile

from app.process_environment import project_process_env
from app.session_git import GitConflict, _sensitive
from app.session_repository import run_git

GITHUB = re.compile(r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,104})/?")
REMOTE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
OID = re.compile(r"[a-f0-9]{40}")


def destinations(root: Path) -> dict[str, str]:
    """Never return a raw URL, helper, rewrite rule or embedded credential."""
    config = run_git(root, "config", "--local", "--null", "--get-regexp",
                     r"^remote\..*\.(url|pushurl|mirror)$", ignore_check=True)
    candidates = {}
    for record in config.split(b"\0"):
        if record:
            key, _, value = record.partition(b"\n")
            if b"." not in key[7:]:
                continue
            name, field = key.decode(errors="replace")[7:].rsplit(".", 1)
            candidates.setdefault(name, {}).setdefault(field, []).append(value)
    result = {}
    for name, options in candidates.items():
        urls = options.get("url", [])
        if (not REMOTE.fullmatch(name) or len(urls) != 1 or "mirror" in options
                or options.get("pushurl", urls) != urls or _sensitive(name)):
            continue
        url = urls[0].decode(errors="replace")
        match = GITHUB.fullmatch(url)
        if not match or _sensitive(url):
            continue
        repo = match[1].removesuffix(".git")
        if not repo.split("/")[1].strip(".") or ".." in repo or repo.endswith(".git"):
            continue
        # Resolve effective fetch/push URLs, including global and worktree overrides.
        try:
            if all(run_git(root, "remote", "get-url", *flags, "--all", name).splitlines() == urls
                   for flags in ((), ("--push",))):
                result[name] = repo
        except ValueError:
            continue
    return result


def _endpoint(repo):
    return "https", "https://github.com/" + repo + ".git"


@contextmanager
def scratch(objects: Path, repo: str | None):
    """Disposable index and objects, with the local object store read-only as an alternate."""
    protocol, url = _endpoint(repo) if repo else ("none", None)
    env = {**project_process_env(), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_NO_LAZY_FETCH": "1",
           "GIT_ALLOW_PROTOCOL": protocol, "GIT_NO_REPLACE_OBJECTS": "1"}
    with tempfile.TemporaryDirectory(prefix="agenthub-git-transport-") as directory:
        def git(*args, data=None, conflicts=False):
            result = subprocess.run(
                ["git", "--literal-pathspecs", "-c", "http.followRedirects=false", "-c", "http.sslVerify=true",
                 "-c", "credential.interactive=false", "-c", "credential.helper=manager",
                 "-c", "core.hooksPath=", "-c", "push.negotiate=false", "-c", "gc.auto=0", *args],
                cwd=directory, env=env, input=data, stdin=subprocess.DEVNULL if data is None else None,
                capture_output=True, timeout=30)
            if result.returncode and not (conflicts and result.returncode == 1):
                result.check_returncode()
            if conflicts and result.returncode and not result.stdout.rstrip(b"\0").count(b"\0"):
                raise GitConflict("无法识别合并冲突。")
            return result.stdout

        git("init", "--bare", "--template=", "--quiet")
        if os.pathsep in str(objects):
            raise GitConflict("当前对象目录无法安全隔离。")
        env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = str(objects)
        yield git, url


@contextmanager
def transport(objects: Path, repo: str):
    with scratch(objects, repo) as (git, url):
        def exchange(ref, *, head=None, previous=None):
            if head is None:
                raw = git("ls-remote", url, "HEAD", ref)
                refs = {}
                for line in raw.decode().splitlines():
                    oid, name = line.split("\t", 1)
                    if name in ("HEAD", ref) and OID.fullmatch(oid):
                        refs[name] = oid
                if not refs.get("HEAD"):
                    raise GitConflict("远端缺少可核对的默认分支。")
                return refs.get(ref), refs["HEAD"]
            # Explicit lease is compare-and-swap. The caller has already proved
            # the exact old tip is an ancestor by walking raw commit parents.
            git("push", "--porcelain", "--no-verify", "--no-follow-tags",
                "--recurse-submodules=no", f"--force-with-lease={ref}:{previous or ''}",
                url, f"{head}:{ref}")

        yield exchange
