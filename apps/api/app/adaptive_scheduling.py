"""Local scheduling advice only. The message planner still owns every assignment."""
import json
import re
from statistics import median
from typing import Literal

from pydantic import BaseModel, Field
from sqlmodel import select

from app.agent_profile_drafts import supported_targets_for_draft
from app.custom_agents import require_custom_agent
from app.execution_worktrees import parallel_baseline
from app.intent_decisions import mention_aliases, routing_text
from app.models import Task, TaskRun
from app.planning_intents import (
    MentionParseError, parse_mentions, recognize_intent,
    _is_explicit_platform_mode_request, _is_unsupported_broad_request,
)
from app.validation_policy import resolve_backend_settings


class Binding(BaseModel):
    profileId: str
    mode: Literal["frontend", "backend", "qa", "review"]


class SchedulePreview(BaseModel):
    contentMd: str = Field(min_length=1, max_length=16000)
    botBindings: dict[str, Binding] = Field(min_length=1, max_length=6)


PREFIX = re.compile(r"^(?:@[A-Za-z][A-Za-z0-9_-]*\s+)+")
FILE = re.compile(r"(?<![a-z0-9_.-])([a-z0-9_.-]+\.(?:[cm]?[jt]sx?|css|scss|html|vue|py|json|sql|md))(?![a-z0-9_.-])")
RISK = re.compile(r"鉴权|权限|认证|支付|密钥|密码|数据迁移|数据库迁移|删除数据|安全策略|审查|评审|"
                  r"\b(?:auth\w*|permission\w*|payment\w*|password\w*|secrets?|migrat\w*|drop table|review)\b")
CONSULT = re.compile(r"不明确|不确定|咨询|讨论|交叉判断|征求意见|需要确认|澄清|\b(?:consult|clarify|discuss|unclear)\b")
ORDER = re.compile(r"先.{1,120}?(?:再|后)|依赖|基于|依次|串行|之后|然后|共用|共享|同一文件|"
                   r"\b(?:then|depends? on|after|before|sequentially|shared|same file)\b", re.S)
DIVIDE = re.compile(r"分别|独立|分工|并行|\b(?:separately|independently|parallel)\b")
SMALL = re.compile(r"文案|样式|标题|圆角|配色|字体|间距|颜色|按钮文字|\b(?:copy|label|heading|text|color|spacing|styles?|css)\b")
COMPLEX = re.compile(r"重构|架构|模块|新增|实现|接口|逻辑|成员|负责|分配|各自|第[一二三四五六1-6]位|"
                     r"\b(?:refactor|implement|api|logic|module|bot|agent|assigned)\b")


def _object(value):
    return value if isinstance(value, dict) else {}


def _history(db, session, writers):
    """Use bounded, paired timing/usage receipts. Never infer missing usage from elapsed time."""
    samples = {bot.id: [] for bot, _, _ in writers}
    keys = {(bot.id, target, role + "_change", bot.adapter_type): bot.updated_at for bot, role, target in writers}
    rows = db.exec(select(Task.created_at, Task.intent_type, Task.plan_json, TaskRun.metrics_json)
                   .join(TaskRun, TaskRun.task_id == Task.id)
                   .where(Task.session_id == session.id, TaskRun.state == "completed")
                   .order_by(TaskRun.created_at.desc(), TaskRun.id.desc()).limit(100))
    for created, intent, raw_plan, raw_metrics in rows:
        try:
            plan, metrics = _object(json.loads(raw_plan)), _object(json.loads(raw_metrics))
        except (ValueError, RecursionError):
            continue
        pid = plan.get("agentProfileId")
        key = (pid, plan.get("targetId"), intent, metrics.get("adapterType"))
        if not all(isinstance(v, str) for v in key) or key not in keys or created < keys[key]:
            continue
        receipt = _object(metrics.get("providerUsage"))
        tokens = receipt.get("tokenTotal")
        ms = _object(metrics.get("executionTiming")).get("adapterWallMs")
        if (receipt.get("status") == "reported" and type(tokens) is int and 0 < tokens < 2**53
                and type(ms) in (float, int) and 0 < ms < 2**53):
            samples[pid].append((tokens, ms))
    result = []
    for bot, _, _ in writers:
        pairs = samples[bot.id]
        result.append({"alias": bot.mention_alias, "samples": len(pairs),
                       "tokens": round(median(t for t, _ in pairs)) if pairs else None,
                       "wallMs": round(median(ms for _, ms in pairs)) if pairs else None})
    return result


def _choose(history):
    # Only switch from the first choice if neither median gets worse.
    first = history[0]
    if any(h["samples"] < 3 for h in history):
        return first, "可比记录不足，按选择顺序。"
    candidates = [h for h in history if h["tokens"] <= first["tokens"] and h["wallMs"] <= first["wallMs"]]
    return min(candidates, key=lambda h: (h["tokens"], h["wallMs"])), "在耗时不增加的候选中优先选择历史 Token 中位数较低的成员。"


def recommend(db, session, request):
    content = request.contentMd.strip()
    prefix = PREFIX.match(content)
    body = content[prefix.end():].strip() if prefix else ""
    if not body or mention_aliases(routing_text(body)):
        raise MentionParseError("请将所有候选 Bot 放在开头，并填写任务内容。")
    bindings = {k: v.model_dump() for k, v in request.botBindings.items()}
    aliases = [alias.lower() for alias in mention_aliases(prefix.group())]
    if not 2 <= len(aliases) <= 6 or len(set(aliases)) != len(aliases):
        raise MentionParseError("请选择 2 至 6 个不同成员。")
    parsed = parse_mentions(db, content, session.workspace_id, bindings)
    writers = []
    reviews = []
    for alias, (role, pid) in zip(aliases, parsed.recipients, strict=True):
        if pid and alias not in bindings:
            raise MentionParseError("请重新选择候选 Bot。")
        if role in ("qa", "review"):
            reviews.append(require_custom_agent(db, session.workspace_id, pid) if pid else None)
            continue
        if not pid or role not in ("frontend", "backend"):
            raise MentionParseError("仅支持自定义编码 Bot 和审查成员。")
        bot = require_custom_agent(db, session.workspace_id, pid)
        target = getattr(session, f"active_{role}_target_id") or "demo-" + role
        if not bot.safe_for_write or target not in supported_targets_for_draft(bot):
            raise MentionParseError("候选 Bot 不支持当前目标。")
        writers.append((bot, role, target))
    targets = {target for _, _, target in writers}
    if not writers or len(writers) + len(reviews) * len(targets) > 6:
        raise MentionParseError("需要编码 Bot，且含审查最多生成 6 个任务。")
    if any(not bot.safe_for_review or not targets.issubset(supported_targets_for_draft(bot))
           for bot in reviews if bot):
        raise MentionParseError("审查成员必须支持所有选定目标。")
    history = _history(db, session, writers)
    decision = recognize_intent(content, roles=tuple(parsed.roles))

    def result(mode, reason, members=None):
        if decision.route == "planner" and mode != "blocked":
            reason += " 复合需求须通过规划器校验，未配置或校验失败时不会创建任务。"
        selected = aliases if members is None else members
        costs = [h for h in history if h["alias"] in selected]
        estimate = None
        if mode not in {"blocked", "dynamic"} and costs and all(h["samples"] >= 3 for h in costs):
            estimate = sum(h["tokens"] for h in costs)
        return {"mode": mode, "reason": reason, "aliases": selected,
                "history": history, "estimatedWriterTokens": estimate}

    text = body.lower()
    if _is_explicit_platform_mode_request(content):
        return result("blocked", "平台维护请走原审批流程。")
    if decision.route in {"reply", "clarify"} or decision.request_type == "review":
        return result("blocked", "未识别到明确的编码任务。仅需审查时请直接选择审查成员。")
    if "demo-frontend" in targets and _is_unsupported_broad_request(text):
        return result("blocked", "需求超出内置演示应用的修改范围。")
    if reviews:
        return result("review", "按顺序编码，全部写入完成后由所选审查成员只读复核。")
    if RISK.search(text):
        return result("blocked", "涉及敏感操作或需要审查，请在开头加入独立审查成员（如 @qa）后重新评估。")
    adapters = {bot.adapter_type for bot, _, _ in writers}
    if CONSULT.search(text) and adapters & {"codex", "claude_code"}:
        return result("dynamic", "需要交叉判断，允许成员提问、咨询或委派，可能产生额外调用。")
    files = FILE.findall(text)
    if ORDER.search(text) or len(files) != len(set(files)):
        return result("serial", "存在前后依赖或重复文件名，按成员顺序执行。")
    if DIVIDE.search(text):
        if len(files) != len(writers):
            return result("serial", "无法为每个成员确认独立文件，请明确分工。")
        if session.session_type != "demo" or not targets <= {"demo-frontend", "demo-backend"}:
            return result("serial", "独立项目或外部目标保留串行写入。")
        if len(adapters) != len(writers) or not adapters <= {"codex", "claude_code"}:
            return result("serial", "共享 CLI 或不支持隔离写入，按顺序执行。")
        if resolve_backend_settings()["backend"] != "native":
            return result("serial", "并行开发需要原生联合验证。")
        try:
            parallel_baseline(session)
        except MentionParseError as exc:
            return result("serial", str(exc))
        return result("parallel", "已声明独立分工且文件名不同，请核对各成员负责的文件。合并后联合验证。")
    named = any(re.search(r"(?<![a-z0-9_-])" + re.escape(a) + r"(?![a-z0-9_-])", text) for a in aliases)
    if (decision.allows_rule_fallback and len(targets) == 1 and len(text) <= 200 and len(files) <= 2 and not named
            and SMALL.search(text) and not COMPLEX.search(text)):
        chosen, reason = _choose(history)
        return result("single", "同一目标的小改动，只保留一个编码成员。" + reason, [chosen["alias"]])
    return result("serial", "保留全部成员，未确认各自独立的修改范围。")
