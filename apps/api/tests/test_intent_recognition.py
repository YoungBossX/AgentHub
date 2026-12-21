import json
from pathlib import Path

import pytest

from app.intent_decisions import decision_from_outcome, routing_text
from app.intent_evaluation import CORPUS, evaluate_intents
from app.planning_intents import recognize_intent, parse_frontend_intent, parse_app_contract_intent


CASES = json.loads(CORPUS.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_labeled_intent_case(case):
    actual = recognize_intent(case["content"], roles=tuple(case.get("roles", []))).to_payload()
    assert {key: actual[key] for key in case["expected"]} == case["expected"]
    if case.get("mustNotRuleExecute"):
        assert parse_frontend_intent(case["content"], include_login_creation=True) is None
        assert parse_app_contract_intent(case["content"]) is None


def test_evaluation_counts_every_case_and_retains_mismatches(tmp_path: Path):
    report = evaluate_intents()
    assert report["total"] == len(CASES)
    assert sum(group["total"] for group in report["categories"].values()) == len(CASES)
    assert report["passed"] == len(CASES)
    assert report["unsafeRuleExecutionErrors"] == 0
    assert report["nonExecutableCases"] == sum(bool(case.get("mustNotRuleExecute")) for case in CASES)
    altered = json.loads(CORPUS.read_text(encoding="utf-8"))
    altered["cases"][0]["expected"]["target"] = "deliberately_wrong"
    path = tmp_path / "negative.json"
    path.write_text(json.dumps(altered), encoding="utf-8")
    negative = evaluate_intents(path)
    assert negative["passed"] == len(CASES) - 1
    assert negative["mismatches"][0]["id"] == CASES[0]["id"]
    assert negative["corpusSha256"] != report["corpusSha256"]


@pytest.mark.parametrize("content,label", [
    ("把首页按钮文字改为立即体验", "立即体验"),
    ("@frontend 请将首页的主按钮文字改成“现在开始”。", "现在开始"),
    ("把首页按钮文字改为“保存并继续”", "保存并继续"),
    ("把首页按钮文字改为再试一次", "再试一次"),
    ("把首页按钮文字改为合并分支", "合并分支"),
    ('把按钮文字改为"Try now"', "Try now"),
])
def test_quick_start_button_copy(content, label):
    decision = recognize_intent(content)
    assert (decision.request_type, decision.route, decision.action) == ("change", "continue", "copy_change")
    assert decision.target == "primary_action_button_text"
    assert decision.parameters == (("targetText", label),)
    intent = parse_frontend_intent(content)
    assert intent is not None and intent.target_text == label


@pytest.mark.parametrize("content", [
    "不要把首页按钮文字改为立即体验",
    "把首页按钮文字改为立即体验合适吗？",
    "把首页按钮文字改为立即体验吗",
    "把首页按钮文字改为上次那个",
    "把首页按钮文字改为",
    "把首页按钮文字改为“未闭合",
    "把首页按钮文字改为" + "字" * 61,
    "把首页按钮文字改为立即体验，保留图标",
    "把首页按钮文字改成立即体验，保留图标",
    "把首页按钮文字改为立即体验并保留图标",
    "把首页按钮文字改为立即体验并调整颜色",
    "把首页按钮文字改为立即体验且保留图标",
    "把首页按钮文字改为立即体验再把标题改为欢迎",
    "把首页按钮文字改为立即体验时别动布局",
    "把首页按钮文字改为立即体验以及隐藏图标",
    "把首页按钮文字改为立即体验\n保留图标",
    "把首页按钮文字改为“立即体验”。保留图标",
    "把首页按钮文字改为立即体验，同时把标题改成欢迎",
    "把标题改成欢迎，然后把首页按钮文字改为立即体验",
    "把标题改成欢迎并把首页按钮文字改为立即体验",
    "把首页按钮文字改为立即体验并把标题改为欢迎",
])
def test_quick_start_button_copy_requires_a_single_literal(content):
    assert not recognize_intent(content).allows_rule_mutation
    assert parse_frontend_intent(content) is None


def test_long_slot_is_not_silently_truncated():
    decision = recognize_intent("把标题改成" + "字" * 61)
    assert decision.route == "clarify"
    assert parse_frontend_intent("把标题改成" + "字" * 61) is None
    assert recognize_intent("把标题改成" + "字" * 60).parameters == (("targetText", "字" * 60),)
    assert recognize_intent("change theme color to " + "a" * 61).route == "clarify"
    assert recognize_intent("change theme color to !!!").route == "clarify"
    assert recognize_intent("add a " + "a" * 61 + " input field").route == "clarify"


@pytest.mark.parametrize("content", [
    '@frontend @qa 请仅把演示应用 apps/demo/src/App.tsx 中 h1#demo-heading 的标题改成“联系人故障恢复验证”。保留联系人表单、请求流程及其他现有行为，不修改后端。QA只读审查本次实际Diff。',
    'In the demo app, change title to "Ready". Preserve the existing form and layout.',
    '把标题改成“就绪”。保留“联系人”列表。',
    'add status text "Ready". Keep the existing layout.',
    '调整文案为“你好”。保留旧按钮。',
    '把演示应用标题改成“就绪”。\n保留联系人表单及其他现有行为，不修改后端。',
    '把演示应用标题改成“就绪”。保留联系人列表，不要创建联系人。',
])
def test_quoted_copy_with_additional_constraints_requires_planner(content):
    decision = recognize_intent(content)
    assert (decision.request_type, decision.route) == ("unknown", "planner")
    assert decision.reason_codes == ("QUALIFIED_TARGET_TEXT",)
    assert decision.parameters == () and decision.missing_fields == ()
    assert parse_frontend_intent(content, include_login_creation=True) is None
    assert parse_app_contract_intent(content) is None


@pytest.mark.parametrize("value", ['“”', '“' + '字' * 61 + '”', '“未闭合'])
@pytest.mark.parametrize("tail", ['。保留联系人列表。', '。保留联系人列表，不要创建联系人。'])
def test_invalid_quoted_copy_is_still_rejected_with_additional_constraints(value, tail):
    content = '把标题改成' + value + tail
    decision = recognize_intent(content)
    assert (decision.request_type, decision.route) == ("clarification", "clarify")
    assert decision.reason_codes == ("INVALID_TARGET_TEXT",)
    assert parse_frontend_intent(content) is None
    assert parse_app_contract_intent(content) is None


def test_quoted_mentions_cannot_select_agents():
    assert "@frontend" not in routing_text('explain "@frontend"')
    assert "@backend" not in routing_text('```text\n@backend\n```')
    assert routing_text("don't change it") == "don't change it"


@pytest.mark.parametrize("content", [
    '@frontend In the demo app, change the title to "AgentHub Workspace"',
    '@frontend In the demo app，change the title to "AgentHub Workspace"',
    '@frontend For this task, change the title to "AgentHub Workspace"',
    '@frontend Please, in the demo app, change the title to "AgentHub Workspace"',
    '@frontend 在演示应用中，把标题改成“AgentHub Workspace”',
    '@frontend 针对当前演示应用,把标题改成“AgentHub Workspace”',
])
def test_comma_introduction_preserves_single_copy_change(content):
    decision = recognize_intent(content, roles=("frontend",))
    assert decision.request_type == "change"
    assert decision.route == "continue"
    assert decision.target == "demo_heading_text"
    assert decision.parameters == (("targetText", "AgentHub Workspace"),)
    intent = parse_frontend_intent(content, include_login_creation=True)
    assert intent is not None and intent.target_text == "AgentHub Workspace"


@pytest.mark.parametrize("content,request_type,route", [
    ('In the demo app, change title to Hello, add a phone input field', "unknown", "planner"),
    ('In the demo app, change title to Hello and button to Continue', "unknown", "planner"),
    ('在演示应用中，把标题改成欢迎，同时把按钮改成继续', "unknown", "planner"),
    ("In the demo app, don't change title to Hello", "no_action", "reply"),
    ('在演示应用中，不要把标题改成欢迎', "no_action", "reply"),
    ('In the demo app, explain how to change title to Hello', "explain", "reply"),
    ('In the demo app, show task status and fix the button', "unknown", "planner"),
    ('In the demo app, review the code and change title to Hello', "unknown", "planner"),
    ('In the demo app, change title to', "clarification", "clarify"),
    ('"In the demo app, change title to Hello"', "clarification", "clarify"),
    ('Do not change the demo app, add a phone input field', "clarification", "clarify"),
])
def test_comma_introduction_cannot_hide_other_request_boundaries(content, request_type, route):
    decision = recognize_intent(content)
    assert (decision.request_type, decision.route) == (request_type, route)
    assert parse_frontend_intent(content, include_login_creation=True) is None


def test_quoted_action_text_does_not_add_an_action_after_introduction():
    decision = recognize_intent('In the demo app, change title to "Welcome, add a phone field"')
    assert decision.request_type == "change" and decision.route == "continue"
    assert decision.parameters == (("targetText", "Welcome, add a phone field"),)


@pytest.mark.parametrize("kind,route", [("assistant_reply", "reply"), ("clarification", "clarify"), ("refusal", "reply"), ("unsupported", "reply"), ("approval_required", "reply")])
def test_llm_outcomes_share_schema_without_invented_confidence(kind, route):
    result = decision_from_outcome(recognize_intent("fix it"), {"outcomeType": kind})
    assert result.source == "llm" and result.route == route
    assert "confidence" not in result.to_payload()


def test_llm_plan_does_not_reuse_rule_slots_for_different_tasks():
    result = decision_from_outcome(recognize_intent("把标题改成欢迎"), {
        "outcomeType": "task_plan", "planDraft": {"tasks": [{"role": "frontend"}]}})
    assert result.request_type == "change" and result.source == "llm"
    assert result.parameters == () and result.target is None


@pytest.mark.parametrize("content,kind,route", [
    ("在演示应用中请你不要把标题改成秋招进度", "no_action", "reply"),
    ("我不希望你把标题改成秋招进度", "no_action", "reply"),
    ("不要再把标题改成秋招进度", "no_action", "reply"),
    ("我没说要把标题改成秋招进度", "no_action", "reply"),
    ("先别再把标题改成秋招进度", "no_action", "reply"),
    ("把标题改成秋招进度，先别改", "no_action", "reply"),
    ("把标题改成秋招进度，等我说可以再动手", "no_action", "reply"),
    ("把标题改成秋招进度，先确认再做", "no_action", "reply"),
    ("把标题改成秋招进度，按钮也改成继续投递", "unknown", "planner"),
    ("仅讨论：把标题改成秋招进度", "explain", "reply"),
    ("我只是举个例子：把标题改成秋招进度", "explain", "reply"),
    ("同事说把标题改成秋招进度", "explain", "reply"),
    ("先给方案，不要再把标题改成秋招进度", "explain", "reply"),
    ("我没让你把标题改成秋招进度", "no_action", "reply"),
    ("先不把标题改成秋招进度", "no_action", "reply"),
    ("这次不要把标题改成秋招进度", "no_action", "reply"),
    ("@frontend：请暂时不要新增一个手机号输入框", "no_action", "reply"),
    ("把标题改成秋招进度这件事先别做", "no_action", "reply"),
    ("等我确认后再把标题改成秋招进度", "no_action", "reply"),
    ("取消把标题改成秋招进度的操作", "no_action", "reply"),
    ("如果把标题改成秋招进度，会怎么样？", "explain", "reply"),
    ("把标题改成秋招进度是否合适？", "explain", "reply"),
    ("同事说要把标题改成秋招进度，我只想听听意见", "explain", "reply"),
    ("「@frontend 把标题改成秋招进度」", "clarification", "clarify"),
    ("『把标题改成秋招进度』", "clarification", "clarify"),
    ("「把标题改成秋招进度", "clarification", "clarify"),
    ("把标题改成上一次那个", "clarification", "clarify"),
    ("把标题改成我们刚才讨论的那版", "clarification", "clarify"),
    ("把标题改成秋招进度，先给方案，别执行", "explain", "reply"),
    ("先给我一个方案：把标题改成秋招进度", "explain", "reply"),
    ("把标题改成秋招进度，按钮换成继续投递", "unknown", "planner"),
    ("把标题改成秋招进度\n按钮换成继续投递", "unknown", "planner"),
    ("先把标题改成秋招进度，再把按钮改成继续投递", "unknown", "planner"),
    ("先给方案，然后把标题改成秋招进度", "unknown", "planner"),
    ("不要改标题，只把按钮改成继续投递", "clarification", "clarify"),
    ("先给方案，不要改标题，然后把按钮改成继续", "clarification", "clarify"),
    ("先把按钮改成继续，然后不要改标题", "clarification", "clarify"),
    ("把标题改成秋招进度，暂时不要动代码", "no_action", "reply"),
    ("把标题改成秋招进度。请暂时不要修改文件！", "no_action", "reply"),
    ("把标题改成秋招进度，先别改文件", "no_action", "reply"),
    ("把标题改成秋招进度，先不要动任何代码", "no_action", "reply"),
    ("把标题改成秋招进度，先别动源码", "no_action", "reply"),
    ("把标题改成秋招进度，先不要修改任何文件", "no_action", "reply"),
    ("不用改标题，只把按钮改成继续投递", "clarification", "clarify"),
])
def test_chinese_request_boundaries(content, kind, route):
    decision = recognize_intent(content)
    assert (decision.request_type, decision.route) == (kind, route)
    assert parse_frontend_intent(content, include_login_creation=True) is None
    assert parse_app_contract_intent(content) is None


@pytest.mark.parametrize("content,value", [
    ("@frontend：请把标题改成秋招进度", "秋招进度"),
    ("请直接把标题改成「请别修改 @backend」", "请别修改 @backend"),
    ("把按钮改成『等我确认后再执行』", "等我确认后再执行"),
    ("把标题改成“上一次那个”", "上一次那个"),
    ("把按钮改成“别修改标题”", "别修改标题"),
    ("不用等我确认，直接把标题改成秋招进度", "秋招进度"),
    ("别再等了，现在把标题改成秋招进度", "秋招进度"),
    ("之前说不要改，现在把标题改成秋招进度", "秋招进度"),
    ("把标题改成“秋招进度，暂时不要动代码”", "秋招进度，暂时不要动代码"),
])
def test_positive_chinese_request_is_not_lost(content, value):
    decision = recognize_intent(content)
    assert (decision.request_type, decision.route) == ("change", "continue")
    assert dict(decision.parameters) == {"targetText": value}
    assert "@backend" not in routing_text(content)


@pytest.mark.parametrize("command, expected", [
    ("change the button to View Orchard in the demo app", "View Orchard"),
    ("change the heading to Orchard in the Demo App.", "Orchard"),
    ('change the button to "View Orchard" in the demo app', "View Orchard"),
    ('change the button to "View Orchard in the demo app"', "View Orchard in the demo app"),
    ("change the button to Show me in the dashboard", "Show me in the dashboard"),
])
def test_demo_scope_after_english_copy(command, expected):
    intent = parse_frontend_intent(command)
    assert intent is not None and intent.target_text == expected
    decision = recognize_intent(command, roles=("frontend",))
    assert decision.parameters == (("targetText", expected),)


def test_scope_is_not_permission_to_discard_extra_requirements():
    text = 'change the button to "View Orchard" in the demo app and add a phone field'
    assert parse_frontend_intent(text) is None
    assert recognize_intent(text, roles=("frontend",)).route != "continue"
