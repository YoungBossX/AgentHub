"""Record session budgets and model calls without any message or credential content."""
from alembic import op
import sqlalchemy as sa

from app.migration_runtime import require_owned_connection
from migrations.usage_v4 import HEAD, USAGE_TABLES

revision = HEAD
down_revision = "0003_bot_rooms"
branch_labels = depends_on = None


def upgrade():
    require_owned_connection(op.get_context().config)
    types = {"VARCHAR": sa.String, "INTEGER": sa.Integer, "DATETIME": sa.DateTime}
    for name, table in USAGE_TABLES.items():
        op.create_table(name, *(sa.Column(c["name"], types[c["type"]],
                        *(sa.ForeignKey(ref) for ref in c["references"]), nullable=False,
                        primary_key=c["primary_key"]) for c in table["columns"]))
        for index in table["indexes"]:
            op.create_index(index["name"], name, index["columns"], unique=index["unique"])


def downgrade():
    raise ValueError("Automatic destructive downgrade is disabled. Use a verified backup.")
