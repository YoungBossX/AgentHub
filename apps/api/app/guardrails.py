import json
import shlex
import sys
from pathlib import Path
from typing import Literal, Optional, Sequence, Union

from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session as DbSession

from app.events import append_task_run_event
from app.instruction_contracts import RiskLevel
from app.native_sessions import NativeLaunch
from app.models import Task, TaskRun
from app.models import utc_now
from app.repository_paths import protected_repository_path_category

ApprovalType = Literal["product_confirmation", "security_approval"]

PROJECT_COMMANDS = {
    ("pnpm", "check"),
    ("pnpm", "test"),
    ("pnpm", "db:init"),
    ("pnpm", "dev:api"),
    ("pnpm", "dev:web"),
    ("pnpm", "demo:dev"),
}
# Setup and Git mutations belong to separate operator/server flows. Matching
# only the subcommand would also accept e.g. worktree prune or diff --output.
GIT_CHECKS = {
    ("rev-parse", "HEAD"), ("rev-parse", "--show-toplevel"), ("rev-parse", "--is-inside-work-tree"),
    ("status",), ("status", "--short"), ("status", "--porcelain"), ("status", "--porcelain", "-z"),
    ("worktree", "list"), ("worktree", "list", "--porcelain"), ("worktree", "list", "--porcelain", "-z"),
    ("diff",), ("diff", "-p"), ("diff", "--stat"), ("diff", "--name-only"), ("diff", "--check"),
    ("apply", "--check"),
}
SYSTEM_PATH_PREFIXES = (
    Path("/bin"),
    Path("/dev"),
    Path("/etc"),
    Path("/private"),
    Path("/sbin"),
    Path("/System"),
    Path("/usr"),
    Path("/var"),
)


class GuardrailModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class ApprovalRequestPayload(GuardrailModel):
    approval_type: ApprovalType = Field(alias="approvalType")
    reason: str
    requested_action: str = Field(alias="requestedAction")
    risk_level: RiskLevel = Field(alias="riskLevel")
    command: Optional[str] = None
    path: Optional[str] = None
    expires_at: Optional[str] = Field(default=None, alias="expiresAt")


class GuardrailDecision(GuardrailModel):
    allowed: bool
    approval: Optional[ApprovalRequestPayload] = None


CommandInput = Union[str, Sequence[str]]


def evaluate_command(
    command: CommandInput,
    *,
    expected_cwd: Optional[Union[str, Path]] = None,
    expected_image_paths: Sequence[str] = (),
    expected_mcp_tools: Sequence[str] = (),
    expected_launch: dict | None = None,
    expected_native: NativeLaunch | None = None,
    expected_discussion: str | None = None,
    expected_live: bool = False,
) -> GuardrailDecision:
    parts = _command_parts(command)
    display = shlex.join(parts)
    if not parts:
        return _approval_decision(
            reason="Empty or malformed commands are not executable.",
            requested_action=display,
            command=display,
        )

    if expected_launch:
        from app.bot_settings import launch_args

        binary = Path(parts[0]).name.lower().removesuffix(".exe")
        adapter = {"codex": "codex", "claude": "claude_code"}.get(binary)
        try:
            options = launch_args(adapter, expected_launch)
        except ValueError:
            options = []
        if not options or parts[1:1 + len(options)] != options:
            return _approval_decision(reason="Bot launch options do not match the selected profile.",
                                      requested_action=display, command=display)
        parts = [parts[0], *parts[1 + len(options):]]

    if expected_live:
        if (not expected_native or expected_native.adapter != "claude_code" or expected_discussion
                or parts[-3:] != ["--input-format", "stream-json", "--replay-user-messages"]):
            return _approval_decision(reason="Invalid live input command.",
                                      requested_action="live input", command="live input")
        parts = parts[:-1]
    if expected_discussion:
        from app.room_cli import validate
        if (not expected_native and not expected_image_paths and not expected_mcp_tools
                and validate(parts, expected_discussion, expected_cwd)):
            return GuardrailDecision(allowed=True)
        return _approval_decision(reason="Invalid discussion command.",
                                  requested_action="room discussion", command="room discussion")

    if expected_native:
        if (not expected_image_paths and not expected_mcp_tools
                and _native_command(parts, expected_native, expected_cwd)):
            return GuardrailDecision(allowed=True)
        return _approval_decision(reason="Invalid native session command.",
                                  requested_action="native session", command="native session")

    if _is_allowed_project_command(parts) or _is_allowed_runtime_command(
        parts,
        expected_cwd=expected_cwd,
        expected_image_paths=expected_image_paths,
        expected_mcp_tools=expected_mcp_tools,
    ):
        return GuardrailDecision(allowed=True)

    return _approval_decision(
        reason="Command is outside the P0 allowlist.",
        requested_action=display,
        command=display,
    )


def evaluate_path(path: Union[str, Path], worktree_path: Union[str, Path]) -> GuardrailDecision:
    candidate = Path(path).expanduser()
    worktree = Path(worktree_path).expanduser().resolve(strict=False)
    if not candidate.is_absolute():
        candidate = worktree / candidate
    # Check the supplied name as well as its destination before following links.
    if candidate.is_relative_to(worktree) and _is_protected_path(candidate, worktree):
        return _path_approval(candidate, "Path is protected by P0 guardrails.")
    candidate = candidate.resolve(strict=False)

    try:
        candidate.relative_to(worktree)
    except ValueError:
        if _is_system_path(candidate):
            return _path_approval(
                candidate,
                "System paths are outside the assigned session worktree.",
            )
        return _path_approval(
            candidate,
            "Path is outside the assigned session worktree.",
        )

    if _is_protected_path(candidate, worktree):
        return _path_approval(candidate, "Path is protected by P0 guardrails.")

    return GuardrailDecision(allowed=True)


def evaluate_target_path(
    path: Union[str, Path],
    worktree_path: Union[str, Path],
    *,
    allowed_paths: Sequence[str],
    denied_paths: Sequence[str],
) -> GuardrailDecision:
    base_decision = evaluate_path(path, worktree_path)
    if not base_decision.allowed:
        return base_decision

    candidate = Path(path).expanduser()
    worktree = Path(worktree_path).expanduser().resolve(strict=False)
    if not candidate.is_absolute():
        candidate = worktree / candidate
    candidate = candidate.resolve(strict=False)
    relative = _normalize_relative(candidate, worktree)

    if _matches_any_path(relative, denied_paths):
        return _path_approval(
            candidate,
            "Path is denied by the registered target policy.",
        )
    if not _matches_any_path(relative, allowed_paths):
        return _path_approval(
            candidate,
            "Path is outside the registered target allowed paths.",
        )
    return GuardrailDecision(allowed=True)


def evaluate_network_access(network_approved: bool = False) -> GuardrailDecision:
    if network_approved is True:
        return GuardrailDecision(allowed=True)

    return _approval_decision(
        reason="Network access is disabled by default for P0 agent execution.",
        requested_action="network access",
    )


def request_task_run_approval(
    db: DbSession,
    task_run_id: str,
    payload: ApprovalRequestPayload,
):
    task_run = db.get(TaskRun, task_run_id)
    if task_run is None:
        raise ValueError(f"TaskRun not found: {task_run_id}")

    task = db.get(Task, task_run.task_id)
    if task is None:
        raise ValueError(f"Task not found for TaskRun: {task_run_id}")

    now = utc_now()
    task.status = "waiting_approval"
    task.updated_at = now
    task_run.state = "waiting_approval"
    task_run.updated_at = now
    db.add(task)
    db.add(task_run)

    return append_task_run_event(
        db,
        task_run_id=task_run.id,
        event_type="approval.requested",
        payload_json=_payload_json(payload),
    )


def approve_task_run(db: DbSession, task_run_id: str) -> None:
    _resolve_task_run_approval(
        db,
        task_run_id=task_run_id,
        task_status="running",
        run_state="queued",
        event_payload={"approved": True},
    )


def deny_task_run(db: DbSession, task_run_id: str, reason: str) -> None:
    _resolve_task_run_approval(
        db,
        task_run_id=task_run_id,
        task_status="failed",
        run_state="failed",
        event_payload={"approved": False, "reason": reason},
        error_code="APPROVAL_DENIED",
        error_message=reason,
    )


def _command_parts(command: CommandInput) -> list[str]:
    try:
        parts = shlex.split(command) if isinstance(command, str) else list(command)
    except (TypeError, ValueError):
        return []
    return parts if all(isinstance(part, str) and "\0" not in part for part in parts) else []


def _is_allowed_project_command(parts: list[str]) -> bool:
    return tuple(parts) in PROJECT_COMMANDS


def _is_allowed_runtime_command(
    parts: list[str],
    *,
    expected_cwd: Optional[Union[str, Path]],
    expected_image_paths: Sequence[str] = (),
    expected_mcp_tools: Sequence[str] = (),
) -> bool:
    if parts[0] == "git":
        return _git_arguments(parts, expected_cwd) in GIT_CHECKS

    if _is_vite_preview_command(parts):
        return True

    if _is_codex_command(parts, expected_cwd=expected_cwd, expected_image_paths=expected_image_paths, expected_mcp_tools=expected_mcp_tools):
        return True

    if _is_claude_code_command(parts):
        return True

    return False


def _native_command(parts: list[str], launch: NativeLaunch, cwd) -> bool:
    # Normalize ONLY the exact server-selected persistence arguments, then
    # require every original containment flag and standard-input boundary.
    if launch.adapter == "codex":
        suffix = ["resume", launch.resume_id] if launch.resume_id else []
        tail = ["--ignore-user-config", "--ignore-rules", *suffix, "--", "-"]
        if parts[-len(tail):] != tail:
            return False
        original = [*parts[:-len(tail)], "--ephemeral", *tail[:2], "--", "-"]
        return _is_codex_command(original, expected_cwd=cwd)
    suffix = ["--resume", launch.resume_id] if launch.resume_id else []
    if (len(parts) != 19 + len(suffix) or parts[15:15 + len(suffix)] != suffix
            or parts[9] == "Read" or parts[-2:] != ["--input-format", "stream-json"]):
        return False
    return _is_claude_code_command([*parts[:15], "--no-session-persistence", *parts[15 + len(suffix):]])


def _is_codex_command(
    parts: list[str],
    *,
    expected_cwd: Optional[Union[str, Path]],
    expected_image_paths: Sequence[str] = (),
    expected_mcp_tools: Sequence[str] = (),
) -> bool:
    if expected_mcp_tools:
        from app.mcp_connections import config_arguments
        try:
            prefix = config_arguments(expected_mcp_tools)
        except ValueError:
            return False
        if parts[1:1 + len(prefix)] != prefix:
            return False
        parts = [parts[0], *parts[1 + len(prefix):]]
    if expected_image_paths:
        image_args = [part for path in expected_image_paths for part in ("--image", path)]
        count = len(image_args)
        if (len(expected_image_paths) > 4 or parts[-2:] != ["--", "-"]
            or parts[-2-count:-2] != image_args):
            return False
        parts = [*parts[:-2-count], *parts[-2:]]
    if (
        sys.platform == "win32"
        and len(parts) == 17
        and parts[1:3] == ["-c", 'windows.sandbox="unelevated"']
    ):
        # Recognize only this fixed native sandbox prefix, then check the full
        # original containment profile. Arbitrary config overrides stay blocked.
        parts = [parts[0], *parts[3:]]
    return (
        len(parts) == 15
        and Path(parts[0]).name.lower() in {"codex", "codex.exe"}
        and parts[1:6]
        == ["--ask-for-approval", "never", "exec", "--json", "--cd"]
        and expected_cwd is not None
        and _resolved_path(parts[6]) == _resolved_path(expected_cwd)
        and parts[7:14]
        == [
            "--skip-git-repo-check",
            "--sandbox",
            "workspace-write",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--",
        ]
        and bool(parts[14])
    )


def _resolved_path(path: Union[str, Path]) -> Path:
    return Path(path).expanduser().resolve(strict=False)


def _git_arguments(parts: list[str], expected_cwd: str | Path | None = None) -> tuple[str, ...]:
    if not parts or parts[0] != "git":
        return ()

    index = 1
    seen_cwd = False
    while index < len(parts):
        if parts[index] == "-C" and not seen_cwd and index + 1 < len(parts):
            folder = parts[index + 1]
            if not folder or "\x00" in folder or expected_cwd is None:
                return ()
            root = _resolved_path(expected_cwd)
            if (root / folder).resolve(strict=False) != root:
                return ()
            seen_cwd = True
            index += 2
        elif parts[index] == "--no-pager":
            index += 1
        else:
            break
    return tuple(parts[index:])


def _is_vite_preview_command(parts: list[str]) -> bool:
    return (
        len(parts) == 6
        and parts[:4] == ["pnpm", "dev", "--host", "127.0.0.1"]
        and parts[4] == "--port"
        and len(parts[5]) <= 5 and parts[5].isascii() and parts[5].isdigit()
        and 1 <= int(parts[5]) <= 65535
    )


def _is_claude_code_command(parts: list[str]) -> bool:
    if len(parts) == 22 and parts[18] == "--json-schema":
        from app.native_reviews import native_assessment_schema_json

        if parts[9] != "Read" or parts[11] != "Read" or parts[19] != native_assessment_schema_json():
            return False
        parts = [*parts[:18], *parts[20:]]
    if len(parts) == 20 and parts[-2:] == ["--input-format", "stream-json"]:
        parts = [*parts[:-2], "--", "<stdin>"]
    return (
        len(parts) == 20
        and Path(parts[0]).name.lower() in {"claude", "claude.exe"}
        and parts[1:9]
        == [
            "--print",
            "--verbose",
            "--output-format",
            "stream-json",
            "--include-partial-messages",
            "--permission-mode",
            "dontAsk",
            "--allowedTools",
        ]
        and parts[9] in {"Read,Write,Edit,MultiEdit", "Read"}
        and parts[11] == parts[9]
        and [parts[10], *parts[12:17]]
        == [
            "--tools",
            "--restricted",
            "--safe-mode",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--max-budget-usd",
        ]
        and bool(parts[17])
        and parts[18] == "--"
        and bool(parts[19])
    )


def _is_system_path(path: Path) -> bool:
    return any(path == prefix or prefix in path.parents for prefix in SYSTEM_PATH_PREFIXES)


def _is_protected_path(path: Path, worktree: Path) -> bool:
    return protected_repository_path_category(path.relative_to(worktree).as_posix()) is not None


def _normalize_relative(path: Path, worktree: Path) -> str:
    try:
        return path.relative_to(worktree).as_posix()
    except ValueError:
        return path.as_posix()


def _matches_any_path(path: str, patterns: Sequence[str]) -> bool:
    normalized = path.replace("\\", "/").strip().strip("/")
    return any(_matches_path_pattern(normalized, pattern) for pattern in patterns)


def _matches_path_pattern(path: str, pattern: str) -> bool:
    normalized_pattern = pattern.replace("\\", "/").strip().strip("/")
    if not normalized_pattern:
        return False
    if normalized_pattern.endswith("*"):
        return path.startswith(normalized_pattern[:-1])
    if "/" not in normalized_pattern:
        return normalized_pattern in path.split("/")
    return path == normalized_pattern or path.startswith(f"{normalized_pattern}/")


def _approval_decision(
    reason: str,
    requested_action: str,
    command: Optional[str] = None,
) -> GuardrailDecision:
    return GuardrailDecision(
        allowed=False,
        approval=ApprovalRequestPayload(
            approvalType="security_approval",
            reason=reason,
            requestedAction=requested_action,
            riskLevel="high",
            command=command,
        ),
    )


def _path_approval(path: Path, reason: str) -> GuardrailDecision:
    return GuardrailDecision(
        allowed=False,
        approval=ApprovalRequestPayload(
            approvalType="security_approval",
            reason=reason,
            requestedAction=f"edit {path}",
            riskLevel="high",
            path=str(path),
        ),
    )


def _payload_json(payload: ApprovalRequestPayload) -> str:
    return json.dumps(
        payload.model_dump(by_alias=True, exclude_none=True),
        separators=(",", ":"),
    )


def _resolve_task_run_approval(
    db: DbSession,
    task_run_id: str,
    task_status: str,
    run_state: str,
    event_payload: dict,
    error_code: Optional[str] = None,
    error_message: Optional[str] = None,
) -> None:
    task_run = db.get(TaskRun, task_run_id)
    if task_run is None:
        raise ValueError(f"TaskRun not found: {task_run_id}")

    task = db.get(Task, task_run.task_id)
    if task is None:
        raise ValueError(f"Task not found for TaskRun: {task_run_id}")

    now = utc_now()
    task.status = task_status
    task.updated_at = now
    task_run.state = run_state
    task_run.error_code = error_code
    task_run.error_message = error_message
    task_run.updated_at = now
    db.add(task)
    db.add(task_run)

    append_task_run_event(
        db,
        task_run_id=task_run.id,
        event_type="task.state",
        payload_json=json.dumps(event_payload, separators=(",", ":")),
    )
