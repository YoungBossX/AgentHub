"""Frozen tables for opt-in session budgets and content-free service receipts."""
from migrations.rooms_v3 import column

HEAD = "0004_bot_usage"

USAGE_TABLES = {
    "botbudget": {
        "columns": [column("id", reference="session.id"), column("limits_json"), column("version", "INTEGER")],
        "indexes": [],
    },
    "botservicecall": {
        "columns": [column("id"), column("session_id", reference="session.id"), column("kind"), column("actor"),
                    column("state"), column("usage_json"), column("created_at", "DATETIME"), column("updated_at", "DATETIME")],
        "indexes": [dict(name="ix_botservicecall_session_id", columns=["session_id"], unique=False)],
    },
}
