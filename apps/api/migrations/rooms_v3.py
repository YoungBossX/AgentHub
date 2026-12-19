"""Frozen room tables for the additive 0003 revision."""
HEAD = "0003_bot_rooms"


def column(name, kind="VARCHAR", reference=None):
    return dict(name=name, type=kind, nullable=False, primary_key=name == "id",
                references=[reference] if reference else [])


ROOM_TABLES = {
    "botroom": {
        "columns": [column("id"), column("session_id", reference="session.id"), column("name"),
                    column("members_json"), column("version", "INTEGER"), column("updated_at", "DATETIME")],
        "indexes": [dict(name="ix_botroom_session_id", columns=["session_id"], unique=False)],
    },
    "botroompost": {
        "columns": [column("id"), column("room_id", reference="botroom.id"), column("sequence", "INTEGER"),
                    column("kind"), column("body"), column("metadata_json"), column("created_at", "DATETIME")],
        "indexes": [dict(name="ix_botroompost_sequence", columns=["room_id", "sequence"], unique=True)],
    },
}
