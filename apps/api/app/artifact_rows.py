"""Read task cards and their typed details in one statement."""
from typing import TypeVar

from sqlmodel import Session, select

from app.models import Artifact, Deployment, Diff, Preview, Review


Detail = TypeVar("Detail", Deployment, Diff, Preview, Review)


def task_artifact_rows(db: Session, run_id: str, kind: str, detail: type[Detail]):
    # Legacy detail foreign keys are not unique. Match the old .first() lookup
    # rather than duplicating a card (or probing a second preview process).
    first_id = (
        select(detail.id).where(detail.artifact_id == Artifact.id)
        .correlate(Artifact).limit(1).scalar_subquery()
    )
    return db.exec(
        select(Artifact, detail)
        .join(detail, detail.id == first_id)
        .where(Artifact.task_run_id == run_id, Artifact.artifact_type == kind)
        .order_by(Artifact.created_at, Artifact.id)
    ).all()
