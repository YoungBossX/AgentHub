"""Add an empty per-session direct follow-up queue."""
from alembic import op
import sqlalchemy as sa

from app.migration_runtime import require_owned_connection
from migrations.turns_v5 import HEAD

revision = HEAD
down_revision = "0004_bot_usage"
branch_labels = depends_on = None


def upgrade():
    require_owned_connection(op.get_context().config)
    op.create_table("botturnqueue",
                    sa.Column("id", sa.String, sa.ForeignKey("session.id"), primary_key=True),
                    sa.Column("state_json", sa.String, nullable=False),
                    sa.Column("status", sa.String, nullable=False),
                    sa.Column("version", sa.Integer, nullable=False))


def downgrade():
    raise ValueError("Automatic destructive downgrade is disabled. Use a verified backup.")
