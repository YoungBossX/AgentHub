"""Conservative request boundaries; recognition evidence grants no permissions."""
from dataclasses import dataclass, replace
import re
import unicodedata
from typing import Literal


RequestType = Literal["change", "review", "explain", "status", "chat", "no_action", "clarification", "unknown"]
Route = Literal["continue", "planner", "reply", "clarify"]
Source = Literal["rule", "llm"]


@dataclass(frozen=True)
class IntentDecision:
    request_type: RequestType
    route: Route
    source: Source = "rule"
    action: str | None = None
    target: str | None = None
    parameters: tuple[tuple[str, str], ...] = ()
    reason_codes: tuple[str, ...] = ()
    missing_fields: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()

    @property
    def allows_rule_fallback(self) -> bool:
        return self.route == "continue"

    @property
    def allows_rule_mutation(self) -> bool:
        return self.allows_rule_fallback and self.request_type in {"unknown", "change"}

    def to_payload(self) -> dict:
        return {"schemaVersion": 1, "requestType": self.request_type,
                "route": self.route, "source": self.source, "action": self.action,
                "target": self.target, "parameters": dict(self.parameters),
                "reasonCodes": list(self.reason_codes), "missingFields": list(self.missing_fields),
                "roles": list(self.roles)}


# Only matched quote pairs are removed. Apostrophes in don't/it's are prose.
QUOTED = re.compile(r"```[\s\S]*?```|`[^`\n]*`|\"[^\"\n]*\"|「[^」]*」|『[^』]*』|“[^”\n]*”|‘[^’\n]*’|(?<!\w)'[^'\n]*'(?!\w)")
# An ASCII mailbox/local token is data. Chinese prose may directly precede
# an alias, so a blanket Unicode word boundary would break "请@frontend".
# Unicode mailbox tails, including combining marks, need a category check.
# Bare unknown aliases still reach the existing fail-closed role validation.
_MENTION = re.compile(r"(?<![A-Za-z0-9._%+\-])@([A-Za-z][A-Za-z0-9_-]*)")
_DOMAIN_SUFFIX = re.compile(r"\.[A-Za-z0-9]")


def _is_agent_mention(match: re.Match) -> bool:
    if match.start() == 0:
        return True
    previous = match.string[match.start() - 1]
    mailbox_tail = previous.isalnum() or unicodedata.category(previous).startswith("M")
    return not (mailbox_tail and _DOMAIN_SUFFIX.match(match.string, match.end()))


def mention_aliases(content: str) -> list[str]:
    return [match.group(1) for match in _MENTION.finditer(content) if _is_agent_mention(match)]


def remove_agent_mentions(content: str) -> str:
    return _MENTION.sub(lambda match: "" if _is_agent_mention(match) else match.group(), content)


# Strip only explicit neutral scope/politeness clauses. Arbitrary prose before
# a comma may contain another action, negation or a question and must stay.
INTRODUCTION = re.compile(
    r"^(?:(?:(?:in|on|inside|within|for)\s+(?:(?:the|this|current|a)\s+)*"
    r"(?:demo(?:\s+(?:app|application|frontend))?|apps/demo|page|login\s+page|task)|"
    r"(?:在|针对|对于|为)(?:当前|本次|这个)?(?:演示应用|demo(?:\s+app)?|apps/demo|页面|登录页|任务)(?:中|里)?|"
    r"please|请)\s*[,，]\s*)+", re.I,
)
NEGATION = re.compile(
    r"^(?:(?:在|针对)(?:当前|这个)?(?:演示应用|页面|登录页)(?:中|里)?)?"
    r"(?:please\s+|请你?\s*)?(?:这次|这回|目前|现在|今天|本次)?\s*(?:先|暂时)?\s*"
    r"(?:do\s+not\b|don't\b|never\b|别|禁止|我?(?:没|没有)(?:让你|说要)|"
    r"不(?:把|要|用|必|准|许|需要|修改|改动|改|做|执行|添加|新增|创建|动)|"
    r"取消(?:把|将|本次|这次|刚才的|修改)|我不想|我不需要|我不希望|我不是要)(?:再)?", re.I,
)
EXPLAIN = re.compile(r"^(?:(?:please|could you|would you|can you)\s+|请\s*|帮我\s*|先\s*|(?:你能|能否|可以)(?:不能)?\s*)?(?:explain\b|describe\b|tell me\b|how\s+(?:to|do|can)\b|what\s+(?:is|does|are)\b|why\b|解释|说明|讲解|介绍|为什么|如何|怎么|请问|我想知道|想了解)", re.I)
STATUS = re.compile(r"^(?:(?:please\s+)?(?:show|check)\s+(?:the\s+)?(?:task|run|execution)\s+status\b|(?:查看|查询)(?:一下)?(?:任务|运行|执行)(?:的)?(?:状态|进度)|(?:任务|运行|执行)(?:完成了吗|到哪了|的进度))", re.I)
REVIEW = re.compile(r"^(?:please\s+|请\s*|帮我\s*)?(?:review\b|audit\b|审查|评审|检查(?:一下)?(?:代码|改动|diff))", re.I)
REFERENCE = re.compile(r"^(?:example\b|quoted?\b|documentation\b|write documentation\b|示例|例子|引用|这句话|下面(?:这段|的)?(?:代码|文本)|文档(?:中|里|写))", re.I)
ACTION = r"(?:change\b|add\b|build\b|create\b|implement\b|fix\b|update\b|改成|修改|添加|新增|创建|实现|修复|构建|接入|对接)"
SECOND_ACTION = re.compile(r"(?:\b(?:and|then|also)\s+|同时|然后|并且|并|再|[;；，,\n]\s*)(?:只|现在|直接|仅|改为|而是)?(?:please\s+|请\s*|把[^，,;；]{0,20}?)?" + ACTION, re.I)
SECOND_COPY = re.compile(
    r"(?:\band\s+|[;；，,\n]\s*|同时|然后|并且|并)(?:the\s+|把|将)?"
    r"(?:button(?:\s+text)?|title|heading|(?:首页的?)?主?按钮(?:文案|文字)?|标题(?:文案)?)"
    r"(?:也|再)?(?:\s+to\b|改成|改为|换成|换为|设为)", re.I,
)


# These patterns see unquoted prose only. A request to defer action is not a
# compound imperative, even when its second clause describes the eventual edit.
RESUME = re.compile(
    r"^(?:(?:不用等(?:我确认)?|不必等(?:我确认)?|别再等了)[，,。]\s*(?:现在|直接|立即)?|"
    r"(?:之前|刚才)说(?:不要改|先别改)[，,。]\s*现在(?=把|请把|直接把))"
)
WAIT_FOR_USER = re.compile(
    r"(?:等|待|经)(?:我|用户)(?:先)?(?:确认|同意|批准|审批|允许|说可以)|"
    r"(?:我|用户|等|先)(?:确认|同意|批准)(?:后再|后|再做|再执行)|(?:[，,。；;\n]\s*请?先确认)$"
)
PLAN_ONLY = re.compile(r"(?:先|只|仅)(?:给(?:我)?|出|提供|列|说说|看)(?:一份|一个|下|一下)?(?:修改|实现|设计|改动)?(?:方案|计划|思路|建议)")
SEQUENCED_WRITE = re.compile(r"(?:然后|接着|再|之后|随后)\s*(?:请|直接|把[^，,;；\n]{0,20}?)?(?:" + ACTION + r"|执行|动手)")
DEFER = re.compile(
    r"(?:先|暂时|暂|这次|现在)?(?:别|不要|不用|不必|不许|禁止|不)(?:再)?"
    r"(?:做|改|动|修改|执行|动手|实施|操作|落地|写|更改|改动|编辑)"
    r"(?:任何|现有|项目|实际的?)?(?:代码|文件|源码|源代码|源文件)?(?:了|吧)?\s*(?:$|[，,。；;！!\n])"
)
# A validated plan can still edit a forbidden element of the same file. A
# positive clause cannot cancel an exclusion; require a clean new request.
EXCLUDED_COPY = re.compile(
    r"(?:不要|别|不用|不许|不)(?:再)?(?:把|将)?(?:改动?|修改|动)?(?:标题|按钮|文案|输入框|主题色)|"
    r"(?:标题|按钮|文案|输入框|主题色)(?:先)?(?:不要|别|不用|不许|不)(?:再)?(?:改|修改|动)"
)
REPORTED = re.compile(r"^(?:请?(?:只|仅)(?:讨论|解释|分析)|(?:我只是)?举个例子|(?:同事|别人|他|她)(?:说|建议|提到))")
ADVICE = re.compile(r"(?:我只想听|你觉得|是否合适|是否可行|会怎么样|有什么影响|会有问题吗|合适吗|可行吗|有什么建议|怎么评价)")
COPY_REFERENCE = re.compile(r"(?:改成|换成|改为)\s*(?:我们)?(?:上一次|上次|刚才|之前|前面|刚刚|原来)(?:讨论|说|提到|确认|选)?的?(?:那[个版种条项]|这[个版种条项]|一样|内容|文案|样子|版本|方案)?\s*$")


def routing_text(content: str) -> str:
    """Quoted mentions must not select recipients or produce unknown-role errors."""
    return QUOTED.sub(" ", content)


def strip_mentions(content: str) -> str:
    parts = []
    start = 0
    for match in QUOTED.finditer(content):
        parts.extend((remove_agent_mentions(content[start:match.start()]), match.group()))
        start = match.end()
    return "".join((*parts, remove_agent_mentions(content[start:])))


def command_match(pattern: re.Pattern, text: str):
    quoted = [(match.start(), match.end()) for match in QUOTED.finditer(text)]
    return next((match for match in pattern.finditer(text)
                 if not any(start <= match.start() < end for start, end in quoted)), None)


def request_boundary(content: str) -> IntentDecision:
    if content.count("```") % 2:
        return IntentDecision("clarification", "clarify", reason_codes=("UNCLOSED_CODE_REFERENCE",))
    text = remove_agent_mentions(routing_text(content)).strip().strip(".!。！ ")
    text = INTRODUCTION.sub("", text.lstrip("：:，, \t"))
    text = RESUME.sub("", text)
    if re.search(r"[「」『』]", text):
        return IntentDecision("clarification", "clarify", reason_codes=("UNPAIRED_QUOTE",))
    if not text:
        return IntentDecision("clarification", "clarify", reason_codes=("NO_ACTION_OUTSIDE_REFERENCE",), missing_fields=("request",))
    if WAIT_FOR_USER.search(text):
        return IntentDecision("no_action", "reply", reason_codes=("AWAITING_USER_CONFIRMATION",))
    if excluded := EXCLUDED_COPY.search(text):
        if (re.search(ACTION, text[:excluded.start()]) or SECOND_ACTION.search(text[excluded.end():])
                or SECOND_COPY.search(text[excluded.end():])):
            return IntentDecision("clarification", "clarify", reason_codes=("NEGATED_MIXED_REQUEST",))
        if PLAN_ONLY.search(text):
            return IntentDecision("explain", "reply", reason_codes=("PLAN_ONLY",))
        return IntentDecision("no_action", "reply", reason_codes=("NEGATED_REQUEST",))
    if plan := PLAN_ONLY.search(text):
        after = text[plan.end():]
        if (plan.group().startswith("先") and SEQUENCED_WRITE.search(after)
                and not DEFER.search(text) and not NEGATION.search(after.lstrip("：:，,。 \n"))):
            return IntentDecision("unknown", "planner", reason_codes=("MIXED_REQUEST",))
        return IntentDecision("explain", "reply", reason_codes=("PLAN_ONLY",))
    if hold := DEFER.search(text):
        if re.match(r"\s*(?:现在|改为|而是|但现在|但请|只把)", text[hold.end():]) and SECOND_ACTION.search(text):
            return IntentDecision("clarification", "clarify", reason_codes=("NEGATED_MIXED_REQUEST",))
        return IntentDecision("no_action", "reply", reason_codes=("NEGATED_REQUEST",))
    if REPORTED.search(text) or ADVICE.search(text) or re.match(r"^(?:如果|假设|假如).*[？?]$", text):
        return IntentDecision("explain", "reply", reason_codes=("INFORMATIONAL_REQUEST",))
    if COPY_REFERENCE.search(text):
        return IntentDecision("clarification", "clarify", reason_codes=("UNRESOLVED_COPY_REFERENCE",),
                              missing_fields=("targetText",))
    if negation := NEGATION.search(text):
        # "不要再把…" has a single negated verb; "不要改标题，再把按钮…"
        # has a second potentially positive action. Never infer a partial task.
        remainder = text[negation.end():]
        if SECOND_ACTION.search(remainder) or SECOND_COPY.search(remainder):
            return IntentDecision("clarification", "clarify", reason_codes=("NEGATED_MIXED_REQUEST",))
        return IntentDecision("no_action", "reply", reason_codes=("NEGATED_REQUEST",))
    if EXPLAIN.search(text) or REFERENCE.search(text):
        # An explanation plus a separate imperative needs full semantic planning.
        if SECOND_ACTION.search(text):
            return IntentDecision("unknown", "planner", reason_codes=("MIXED_REQUEST",))
        return IntentDecision("explain", "reply", reason_codes=("INFORMATIONAL_REQUEST",))
    if STATUS.search(text):
        if SECOND_ACTION.search(text):
            return IntentDecision("unknown", "planner", reason_codes=("MIXED_STATUS_WRITE",))
        return IntentDecision("status", "reply", reason_codes=("STATUS_REQUEST",))
    if REVIEW.search(text):
        if SECOND_ACTION.search(text):
            return IntentDecision("unknown", "planner", reason_codes=("MIXED_REVIEW_WRITE",))
        return IntentDecision("review", "continue", reason_codes=("REVIEW_REQUEST",))
    if text.lower().strip(" ?？") in {"你好", "您好", "hello", "hi", "hey", "你能做什么", "你可以做什么", "what can you do", "what can agenthub do"}:
        return IntentDecision("chat", "reply", reason_codes=("FIXED_CHAT",))
    # Process notes supported by the old login template do not add product actions.
    product_text = re.sub(r"(?:代码改动必须)?更新\s+docs/change-log\.md(?:\s+并运行项目验证)?", "", text)
    if SECOND_ACTION.search(product_text) or SECOND_COPY.search(product_text):
        return IntentDecision("unknown", "planner", reason_codes=("MULTIPLE_ACTIONS",))
    if re.search(r"(?:那个|这个|它)(?:改|修)|(?:改|修)(?:一下|好)?(?:那个|这个|它)|\b(?:change|fix)\s+(?:it|that|this)\b", text, re.I):
        return IntentDecision("clarification", "planner", reason_codes=("UNRESOLVED_REFERENCE",), missing_fields=("target",))
    return IntentDecision("unknown", "continue", reason_codes=("NO_BOUNDED_RULE",))


def decision_from_outcome(prior: IntentDecision, outcome: dict) -> IntentDecision:
    """Map validated existing Planner outcomes; never trust an LLM confidence number."""
    kind = outcome["outcomeType"]
    if kind == "task_plan":
        tasks = outcome.get("planDraft", {}).get("tasks", [])
        review_only = bool(tasks) and all(item.get("role") in {"qa", "review"} for item in tasks)
        return replace(prior, source="llm", request_type="review" if review_only else "change",
                       route="continue", action=None, target=None, parameters=(), missing_fields=(),
                       reason_codes=("LLM_TASK_PLAN",))
    request_type = "clarification" if kind == "clarification" else (
        prior.request_type if prior.request_type in {"explain", "status", "chat", "no_action"} else "unknown")
    return replace(prior, source="llm", request_type=request_type,
                   route="clarify" if kind == "clarification" else "reply", action=None,
                   target=None, parameters=(), reason_codes=("LLM_" + kind.upper(),))


def boundary_reply(decision: IntentDecision) -> str:
    if "LLM_ACTION_CONFLICT" in decision.reason_codes:
        return "Planner 返回的写任务与本条解释、查询或审查请求不符，未创建任务。请明确是否需要修改代码。"
    if "NEGATED_MIXED_REQUEST" in decision.reason_codes:
        return "这条消息同时包含禁止和要求修改的内容。为避免改错，本次未创建任务。请单独说明允许修改的对象和具体内容。"
    if "AWAITING_USER_CONFIRMATION" in decision.reason_codes:
        return "这条消息不会启动任务。确认后，请重新发送完整的执行要求。"
    if "UNRESOLVED_COPY_REFERENCE" in decision.reason_codes:
        return "请给出要替换的确切文案，或用引号标出需要原样显示的文字。本次未创建任务。"
    if decision.request_type == "no_action":
        return "已识别到不要执行修改的要求，本条消息未创建修改任务。"
    if decision.request_type in {"explain", "status", "chat"}:
        return "这是一条解释、查询或对话请求，未创建修改任务。需要结合项目回答时，请使用可用的 @orchestrator Planner；查看进度也可使用执行过程面板。"
    if decision.request_type == "review":
        return "已识别为审查请求，未创建写任务。请使用 @review 或 @qa 指定审查角色。"
    return "当前无法安全地把这条消息转换为单一规则任务，未创建修改任务。请明确操作对象和完整参数，或启用 Planner 处理多项需求与上下文指代。"
