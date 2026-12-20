"""Frozen session-local follow-up queue. No existing task grants future turns."""
from migrations.rooms_v3 import column

HEAD = "0005_bot_turns"
TURN_TABLES = {
    "botturnqueue": {
        "columns": [column("id", reference="session.id"), column("state_json"),
                    column("status"), column("version", "INTEGER")],
        "indexes": [],
    },
}
