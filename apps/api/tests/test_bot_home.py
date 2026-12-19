import pytest
from fastapi import HTTPException

from app.bot_settings import BotSettings, bot_settings
from app.routes.bot_home import PersonalNote, home, remember
from test_custom_agents import save, task, workspace_id
from test_group_auto_execution import runtime


def test_separate_profiles_and_preserve_settings(runtime):
    db, _ = runtime
    wid = workspace_id(db)
    a = save(db, mention_alias="anna", bot_settings=BotSettings(duty="UI", memory="old"))
    b = save(db, mention_alias="ben")
    first = task(db, a)
    second = task(db, b)
    second.status = "completed"
    db.add(second)
    db.commit()
    assert [x["taskId"] for x in home(wid, a.id, db)["pending"]] == [first.id]
    assert not home(wid, b.id, db)["pending"]
    assert [x["taskId"] for x in home(wid, b.id, db)["history"]] == [second.id]
    remember(wid, a.id, PersonalNote(memory="  current  ", previous="old"), db)
    assert bot_settings(db, wid)[a.id].duty == "UI"
    assert home(wid, a.id, db)["memory"] == "current"
    assert home(wid, b.id, db)["memory"] == ""
    with pytest.raises(HTTPException) as stale:
        remember(wid, a.id, PersonalNote(memory="overwrite", previous="old"), db)
    assert stale.value.status_code == 409
    db.rollback()
    with pytest.raises(HTTPException):
        remember("other", a.id, PersonalNote(memory="outside", previous="current"), db)
    db.rollback()
    assert home(wid, a.id, db)["memory"] == "current"
