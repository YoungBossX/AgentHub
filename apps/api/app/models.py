from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from sqlmodel import Field, SQLModel
from sqlalchemy import Column, Index, LargeBinary


def new_id() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    # Persist UTC without tzinfo for compatibility with existing SQLite rows,
    # serialized API timestamps and lease comparisons.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    email: str = Field(index=True, unique=True)
    name: str
    avatar_url: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)


class Workspace(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    name: str = Field(index=True)
    repo_url: str
    root_path: str
    default_branch: str
    created_at: datetime = Field(default_factory=utc_now)


class ExternalProjectTarget(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    workspace_id: str = Field(foreign_key="workspace.id", index=True)
    target_id: str = Field(index=True, unique=True)
    name: str
    root_path: str
    project_type: str = "unknown"
    allowed_paths_json: str = "[]"
    denied_paths_json: str = "[]"
    dev_command: Optional[str] = None
    test_command: Optional[str] = None
    check_command: Optional[str] = None
    build_command: Optional[str] = None
    preview_command: Optional[str] = None
    staging_output_dir: Optional[str] = None
    staging_serve_command: Optional[str] = None
    deploy_provider_ids_json: str = "[]"
    package_manager: Optional[str] = None
    detected_framework: Optional[str] = None
    analysis_status: str = "manual"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class MemorySnapshot(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    workspace_id: Optional[str] = Field(default=None, foreign_key="workspace.id", index=True)
    schema_version: str = "memory_snapshot_v1"
    agents_md_hash: str
    claude_md_hash: str
    project_memory_version: str
    user_preference_version: str
    target_registry_version: str
    runtime_config_version: str
    context_pack_hash: str
    meta_json: str = "{}"
    created_at: datetime = Field(default_factory=utc_now)


class MemoryItem(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    workspace_id: Optional[str] = Field(default=None, foreign_key="workspace.id", index=True)
    scope: str = Field(index=True)
    memory_type: str = Field(index=True)
    source: str = Field(index=True)
    status: str = Field(default="pending_review", index=True)
    trust_level: str = Field(default="untrusted", index=True)
    title: str
    content_md: str
    content_hash: str
    version: int = 1
    importance: int = 50
    target_ids_json: str = "[]"
    agent_roles_json: str = "[]"
    last_used_at: Optional[datetime] = None
    superseded_by: Optional[str] = Field(default=None, foreign_key="memoryitem.id")
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Session(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    workspace_id: str = Field(foreign_key="workspace.id", index=True)
    title: str
    session_type: str = "demo"
    bound_branch: str
    worktree_path: str = Field(index=True, unique=True)
    active_frontend_target_id: Optional[str] = None
    active_backend_target_id: Optional[str] = None
    memory_snapshot_id: Optional[str] = Field(default=None, foreign_key="memorysnapshot.id")
    status: str = "active"
    pinned_at: Optional[datetime] = None
    archived_at: Optional[datetime] = None
    last_message_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class BotTurnQueue(SQLModel, table=True):
    id: str = Field(primary_key=True, foreign_key="session.id")
    state_json: str = "{}"
    status: str = "empty"
    version: int = 0


class BotBudget(SQLModel, table=True):
    id: str = Field(primary_key=True, foreign_key="session.id")
    limits_json: str = "{}"
    version: int = 1


class BotServiceCall(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    kind: str
    actor: str
    state: str = "running"
    usage_json: str = "{}"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class BotRoom(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    name: str
    members_json: str
    version: int = 1
    updated_at: datetime = Field(default_factory=utc_now)


class BotRoomPost(SQLModel, table=True):
    __table_args__ = (Index("ix_botroompost_sequence", "room_id", "sequence", unique=True),)
    id: str = Field(default_factory=new_id, primary_key=True)
    room_id: str = Field(foreign_key="botroom.id")
    sequence: int
    kind: str
    body: str
    metadata_json: str = "{}"
    created_at: datetime = Field(default_factory=utc_now)


class Message(SQLModel, table=True):
    __table_args__ = (Index("ix_message_session_order", "session_id", "created_at", "id"),
                      Index("ix_message_session_pins", "session_id", "pinned_at", "created_at", "id"))
    id: str = Field(default_factory=new_id, primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    sender_type: str
    sender_id: Optional[str] = None
    content_md: str
    message_kind: str = "chat"
    parent_message_id: Optional[str] = Field(default=None, foreign_key="message.id")
    stream_state: str = "complete"
    context_json: str = "{}"
    regeneration_json: str = "{}"
    pinned_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utc_now)


class MessageAttachment(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    message_id: Optional[str] = Field(default=None, foreign_key="message.id", index=True)
    position: int = 0
    filename: str
    kind: str
    media_type: str
    byte_size: int
    sha256: str
    extraction_status: str
    text_content: str = ""
    text_truncated: bool = False
    image_width: Optional[int] = None
    image_height: Optional[int] = None
    image_media_type: Optional[str] = None
    image_sha256: Optional[str] = None
    payload: bytes = Field(sa_column=Column(LargeBinary, nullable=False), exclude=True)
    image_payload: Optional[bytes] = Field(default=None, sa_column=Column(LargeBinary), exclude=True)
    created_at: datetime = Field(default_factory=utc_now)


class Agent(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    name: str
    role: str = Field(index=True, unique=True)
    adapter_type: str
    provider: str
    default_model: Optional[str] = None
    system_prompt: str = ""
    capabilities_json: str = "{}"
    permission_profile_json: str = "{}"
    enabled: bool = True
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class AgentProfileDraft(SQLModel, table=True):
    __table_args__ = (Index("ux_custom_agent_workspace_alias", "workspace_id", "mention_alias", unique=True),)
    id: str = Field(default_factory=new_id, primary_key=True)
    workspace_id: str = Field(foreign_key="workspace.id", index=True)
    display_name: str
    avatar_initials: str
    role: str = Field(index=True)
    adapter_type: str
    provider_id: str
    capability_tags_json: str = "[]"
    supported_targets_json: str = "[]"
    supported_modes_json: str = "[]"
    safe_for_write: bool = False
    safe_for_review: bool = True
    description: str = ""
    status: str = "draft_only"
    system_prompt: str = ""
    mention_alias: Optional[str] = None
    tool_policy: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class WorkspaceSkill(SQLModel, table=True):
    __table_args__ = (Index("ux_workspace_skill_name", "workspace_id", "name", unique=True),)
    id: str = Field(default_factory=new_id, primary_key=True)
    workspace_id: str = Field(foreign_key="workspace.id", index=True)
    name: str
    package_json: str
    revision: int = 1
    updated_at: datetime = Field(default_factory=utc_now)


class WorkspaceMcpConnection(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    workspace_id: str = Field(foreign_key="workspace.id", index=True, unique=True)
    config_json: str = "{}"
    revision: int = 1
    updated_at: datetime = Field(default_factory=utc_now)


class AgentRuntimeConfig(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    workspace_id: Optional[str] = Field(
        default=None,
        foreign_key="workspace.id",
        index=True,
        unique=True,
    )
    scope: str = "workspace"
    roles_json: str = "{}"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Task(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    created_by_message_id: Optional[str] = Field(default=None, foreign_key="message.id")
    title: str
    intent_type: str
    status: str = "pending"
    priority: int = 0
    plan_json: str = "{}"
    depends_on_task_ids: str = "[]"
    assigned_agent_id: Optional[str] = Field(default=None, foreign_key="agent.id")
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class TaskRun(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    task_id: str = Field(foreign_key="task.id", index=True)
    agent_id: str = Field(foreign_key="agent.id", index=True)
    adapter_run_id: Optional[str] = None
    state: str
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    runner_id: Optional[str] = None
    last_heartbeat_at: Optional[datetime] = None
    lease_expires_at: Optional[datetime] = None
    stale_detected_at: Optional[datetime] = None
    stale_reason: Optional[str] = None
    worktree_path: str
    base_ref: Optional[str] = None
    head_ref: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    metrics_json: str = "{}"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class TaskRunEvent(SQLModel, table=True):
    __table_args__ = (Index('ux_taskrunevent_run_sequence', 'task_run_id', 'sequence', unique=True),)
    id: str = Field(default_factory=new_id, primary_key=True)
    task_run_id: str = Field(foreign_key="taskrun.id", index=True)
    event_type: str
    payload_json: str = "{}"
    sequence: int
    created_at: datetime = Field(default_factory=utc_now, index=True)


class SessionQueueEntry(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    task_id: str = Field(foreign_key="task.id", index=True)
    task_run_id: str = Field(foreign_key="taskrun.id", index=True, unique=True)
    queue_kind: str = Field(default="main", index=True)
    access_mode: str = Field(default="write", index=True)
    target_id: Optional[str] = Field(default=None, index=True)
    target_lock_key: Optional[str] = Field(default=None, index=True)
    position: int = Field(index=True)
    state: str = Field(default="queued", index=True)
    blocked_reason: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    updated_at: datetime = Field(default_factory=utc_now)


class TargetLock(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True, repr=False)
    lock_key: str = Field(index=True, unique=True)
    target_id: str = Field(index=True)
    session_id: Optional[str] = Field(default=None, foreign_key="session.id", index=True)
    task_run_id: Optional[str] = Field(default=None, foreign_key="taskrun.id", index=True)
    worker_id: Optional[str] = Field(default=None, index=True)
    mode: str = Field(default="write")
    state: str = Field(default="released", index=True)
    lease_expires_at: Optional[datetime] = None
    acquired_at: Optional[datetime] = None
    released_at: Optional[datetime] = None
    release_reason: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class PreviewDeployJob(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True)
    source_task_run_id: str = Field(foreign_key="taskrun.id", index=True)
    job_type: str = Field(index=True)
    state: str = Field(default="queued", index=True)
    attempt: int = 1
    port: Optional[int] = None
    error_code: Optional[str] = None
    evidence_json: str = "{}"
    created_at: datetime = Field(default_factory=utc_now)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    updated_at: datetime = Field(default_factory=utc_now)


class Artifact(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    task_run_id: str = Field(foreign_key="taskrun.id", index=True)
    artifact_type: str
    title: str
    status: str
    version: int = 1
    storage_uri: Optional[str] = None
    meta_json: str = "{}"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ArtifactVersion(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    artifact_id: str = Field(foreign_key="artifact.id", index=True)
    version: int = 1
    parent_version_id: Optional[str] = Field(default=None, foreign_key="artifactversion.id")
    source_task_run_id: Optional[str] = Field(default=None, foreign_key="taskrun.id")
    parent_artifact_id: Optional[str] = Field(default=None, foreign_key="artifact.id")
    git_base_ref: Optional[str] = None
    git_head_ref: Optional[str] = None
    changed_files_json: str = "[]"
    summary: str = ""
    content_md: str = ""
    content_hash: str = ""
    editor_source: str = "system"
    created_at: datetime = Field(default_factory=utc_now)


class Diff(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    artifact_id: str = Field(foreign_key="artifact.id", index=True)
    base_ref: str
    head_ref: str
    patch_text: str
    changed_files_json: str = "[]"
    stats_json: str = "{}"
    created_at: datetime = Field(default_factory=utc_now)


class Review(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    artifact_id: str = Field(foreign_key="artifact.id", index=True)
    reviewed_diff_artifact_id: str = Field(foreign_key="artifact.id", index=True)
    reviewer_agent_id: Optional[str] = Field(default=None, foreign_key="agent.id")
    adapter_type: str
    status: str
    risk_level: str
    summary: str
    files_reviewed_json: str = "[]"
    findings_json: str = "[]"
    suggested_changes_json: str = "[]"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Preview(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    artifact_id: str = Field(foreign_key="artifact.id", index=True)
    port: int
    url: str
    command: str
    process_id: Optional[int] = None
    health_status: str
    status_reason: Optional[str] = None
    expires_at: Optional[datetime] = None
    last_checked_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Deployment(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    artifact_id: str = Field(foreign_key="artifact.id", index=True)
    provider: str
    environment: str
    commit_sha: Optional[str] = None
    url: Optional[str] = None
    status: str
    deploy_log_uri: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class SessionExecutionLedger(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    session_id: str = Field(foreign_key="session.id", index=True, unique=True)
    current_goal: Optional[str] = None
    active_agents_json: str = "[]"
    latest_task_id: Optional[str] = Field(default=None, foreign_key="task.id")
    latest_task_run_id: Optional[str] = Field(default=None, foreign_key="taskrun.id")
    latest_diff_artifact_id: Optional[str] = Field(default=None, foreign_key="artifact.id")
    latest_changed_files_json: str = "[]"
    latest_preview_id: Optional[str] = Field(default=None, foreign_key="preview.id")
    latest_preview_url: Optional[str] = None
    latest_preview_health: Optional[str] = None
    latest_deployment_id: Optional[str] = Field(default=None, foreign_key="deployment.id")
    latest_deployment_provider: Optional[str] = None
    latest_deployment_status: Optional[str] = None
    last_successful_adapter: Optional[str] = None
    summary_md: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
