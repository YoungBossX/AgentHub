"""Additional routing cases. Reserve is available only via the explicit gate."""
import pytest

from app.planning_intents import recognize_intent, parse_frontend_intent, parse_app_contract_intent
from benchmarks.agent_eval import prompts
from test_adaptive_scheduling import schedule, runtime


def pytest_generate_tests(metafunc):
    if "example" in metafunc.fixturenames:
        split = metafunc.config.getoption("agent_eval_split", default="regression")
        metafunc.parametrize("example", prompts(split), ids=lambda row: row["id"])


def test_routing(example, request):
    expected = example["expected"]
    text = example["content"]
    if example["kind"] == "schedule":
        preview, _ = request.getfixturevalue("schedule")
        actual = preview(text)
    else:
        actual = recognize_intent(text).to_payload()
        if example.get("mustNotRuleExecute"):
            assert parse_frontend_intent(text, include_login_creation=True) is None
            assert parse_app_contract_intent(text) is None
    assert {key: actual[key] for key in expected} == expected
