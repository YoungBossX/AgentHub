from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any, Optional

from app.artifact_versions import (
    ArtifactVersionError, StoredArtifactVersion, list_artifact_versions, record_artifact_version,
    stored_artifact_version,
)
from app.canonical_context import filter_protected_values
from app.models import Artifact, ArtifactVersion, Task, TaskRun, utc_now
from app.schemas import ArtifactWorkbenchArtifactResponse, ArtifactWorkbenchVersionResponse
from sqlmodel import Session as DbSession
from sqlmodel import select


class ArtifactWorkbenchError(ValueError):
    pass

ArtifactRendererKind = str

WEB_PREVIEW_TYPES = {"preview", "web_preview", "staging_preview"}
MARKDOWN_DOCUMENT_TYPES = {"markdown", "markdown_document", "document"}
TEXT_DOCUMENT_TYPES = {"text", "text_document", "command_evidence", "handoff"}
CODE_SNIPPET_TYPES = {"code", "code_snippet"}
EDITABLE_ARTIFACT_TYPES = {"markdown_document", "text_document", "code_snippet"}


class ArtifactVersionWorkbenchMetadata(ArtifactWorkbenchVersionResponse, frozen=True):
    def to_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)


class ArtifactWorkbenchMetadata(ArtifactWorkbenchArtifactResponse, frozen=True):
    versions: list[ArtifactVersionWorkbenchMetadata]

    def to_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)


def artifact_workbench_metadata(
    artifact: Artifact,
    *,
    versions: Optional[list[StoredArtifactVersion]] = None,
) -> ArtifactWorkbenchMetadata:
    safe_meta = safe_artifact_meta(artifact)
    renderer_kind = classify_artifact_renderer(artifact.artifact_type)
    artifact_hash = _artifact_content_hash(artifact, safe_meta=safe_meta, renderer_kind=renderer_kind)
    return ArtifactWorkbenchMetadata(
        artifact_id=artifact.id,
        task_run_id=artifact.task_run_id,
        artifact_type=artifact.artifact_type,
        title=artifact.title,
        status=artifact.status,
        version=artifact.version,
        renderer_kind=renderer_kind,
        editable=is_artifact_editable(artifact.artifact_type),
        content_hash=artifact_hash,
        safe_meta=safe_meta,
        versions=[_version_metadata(version, artifact_hash) for version in versions or []],
        created_at=artifact.created_at,
        updated_at=artifact.updated_at,
    )


def list_session_artifact_workbench(
    db: DbSession,
    session_id: str,
) -> list[ArtifactWorkbenchMetadata]:
    # Both reads use the same scope without hydrating tasks, run metrics or
    # user-edit recovery snapshots, or binding one parameter per historical ID.
    visible = select(Artifact).join(TaskRun).join(Task).where(
        Task.session_id == session_id, Artifact.artifact_type != "user_code_edit",
    )
    artifacts = db.exec(visible.order_by(Artifact.created_at, Artifact.id)).all()
    if not artifacts:
        return []
    versions = {artifact.id: [] for artifact in artifacts}
    records = select(ArtifactVersion).where(
        ArtifactVersion.artifact_id.in_(visible.with_only_columns(Artifact.id))
    ).order_by(ArtifactVersion.artifact_id, ArtifactVersion.version, ArtifactVersion.created_at, ArtifactVersion.id)
    for record in db.exec(records):
        if record.artifact_id in versions:
            versions[record.artifact_id].append(stored_artifact_version(record))
    return [artifact_workbench_metadata(item, versions=versions[item.id]) for item in artifacts]


def artifact_workbench_metadata_for_id(
    db: DbSession,
    artifact_id: str,
) -> ArtifactWorkbenchMetadata:
    artifact = db.get(Artifact, artifact_id)
    if artifact is None:
        raise ArtifactWorkbenchError(f"Artifact not found: {artifact_id}")
    return artifact_workbench_metadata(
        artifact,
        versions=list_artifact_workbench_versions(db, artifact_id),
    )


def list_artifact_workbench_versions(
    db: DbSession,
    artifact_id: str,
) -> list[StoredArtifactVersion]:
    try:
        return list_artifact_versions(db, artifact_id)
    except ArtifactVersionError as exc:
        raise ArtifactWorkbenchError(str(exc)) from exc


def artifact_workbench_version_for_id(
    db: DbSession,
    artifact_id: str,
    version_id: str,
) -> ArtifactVersionWorkbenchMetadata:
    artifact = db.get(Artifact, artifact_id)
    if artifact is None:
        raise ArtifactWorkbenchError(f"Artifact not found: {artifact_id}")
    record = db.exec(select(ArtifactVersion).where(
        ArtifactVersion.artifact_id == artifact_id, ArtifactVersion.id == version_id,
    )).first()
    if record is None:
        raise ArtifactWorkbenchError(f"Artifact version not found: {version_id}")
    return artifact_workbench_metadata(artifact, versions=[stored_artifact_version(record)]).versions[0]


def save_artifact_workbench_edit(
    db: DbSession,
    artifact_id: str,
    *,
    content_md: str,
    summary: str = "",
    editor_source: str = "user",
) -> ArtifactVersionWorkbenchMetadata:
    artifact = db.get(Artifact, artifact_id)
    if artifact is None:
        raise ArtifactWorkbenchError(f"Artifact not found: {artifact_id}")
    if not is_artifact_editable(artifact.artifact_type):
        raise ArtifactWorkbenchError(
            f"Artifact type '{artifact.artifact_type}' is not editable"
        )
    if not content_md:
        raise ArtifactWorkbenchError("Artifact edit content cannot be empty")

    existing_versions = list_artifact_workbench_versions(db, artifact_id)
    latest = existing_versions[-1] if existing_versions else None
    next_version = (latest.version if latest is not None else artifact.version) + 1
    content_hash = _hash_payload(
        {
            "artifactId": artifact.id,
            "version": next_version,
            "contentMd": content_md,
            "editorSource": editor_source,
        }
    )
    stored = record_artifact_version(
        db,
        artifact,
        source_task_run_id=artifact.task_run_id,
        parent_version_id=latest.id if latest is not None else None,
        changed_files=[],
        summary=summary or "Artifact workbench edit.",
        content_md=content_md,
        content_hash=content_hash,
        editor_source=editor_source,
        version=next_version,
    )
    artifact.version = next_version
    artifact.updated_at = utc_now()
    db.add(artifact)
    db.commit()
    db.refresh(artifact)
    return artifact_workbench_metadata(artifact, versions=[stored]).versions[0]


def classify_artifact_renderer(artifact_type: str) -> ArtifactRendererKind:
    normalized = artifact_type.strip().lower()
    if normalized in WEB_PREVIEW_TYPES:
        return "web_preview"
    if normalized in MARKDOWN_DOCUMENT_TYPES:
        return "markdown_document"
    if normalized in TEXT_DOCUMENT_TYPES:
        return "text_document"
    if normalized in CODE_SNIPPET_TYPES:
        return "code_snippet"
    if normalized in {"diff", "review", "deployment"}:
        return normalized
    return "unknown"


def is_artifact_editable(artifact_type: str) -> bool:
    return classify_artifact_renderer(artifact_type) in EDITABLE_ARTIFACT_TYPES and (
        artifact_type.strip().lower() in EDITABLE_ARTIFACT_TYPES
    )


def safe_artifact_meta(artifact: Artifact) -> dict[str, Any]:
    try:
        parsed = json.loads(artifact.meta_json)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    filtered = filter_protected_values(parsed)
    return filtered if isinstance(filtered, dict) else {}


def _version_metadata(version: StoredArtifactVersion, artifact_hash: str) -> ArtifactVersionWorkbenchMetadata:
    if not version.content_hash:
        content_hash = _hash_payload({
            "artifactId": version.artifact_id,
            "version": version.version,
            "summary": version.summary,
            "changedFiles": version.changed_files,
            "contentMd": version.content_md,
            "artifactContentHash": artifact_hash,
        })
        version = replace(version, content_hash=content_hash)
    return ArtifactVersionWorkbenchMetadata.model_validate(version)


def _artifact_content_hash(
    artifact: Artifact,
    *,
    safe_meta: dict[str, Any],
    renderer_kind: ArtifactRendererKind,
) -> str:
    return _hash_payload(
        {
            "artifactType": artifact.artifact_type,
            "title": artifact.title,
            "status": artifact.status,
            "version": artifact.version,
            "rendererKind": renderer_kind,
            "safeMeta": safe_meta,
        }
    )


def _hash_payload(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"
