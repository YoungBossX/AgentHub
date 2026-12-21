import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from sqlmodel import Session as DbSession
from sqlmodel import select

from app.models import Agent, Message
from app.models import Session as AgentHubSession
from app.repositories import list_session_tasks
from app.intent_decisions import IntentDecision, QUOTED, command_match, mention_aliases, remove_agent_mentions, request_boundary, routing_text, strip_mentions
from app.target_registry import (
    DEMO_BACKEND_TARGET_ID,
    TargetProject,
    TargetRegistryError,
    get_target,
    get_target_for_workspace,
    list_targets_for_workspace,
)


SUPPORTED_MENTION_ROLES = {"orchestrator", "frontend", "backend", "qa", "review"}
MENTION_AGENT_ROLE = {"review": "qa"}
CHANGE_TO_PATTERN = re.compile(
    r"(?:change\s+(?:the\s+)?(?:primary\s+)?(?:login\s+page\s+)?"
    r"(?P<english_target>button|button text|primary button text|title|heading)"
    r"(?:\s+(?:text|copy))?\s+to\s+|"
    r"^(?:请)?(?:把|将)(?P<button_label>(?:首页的?)?主?按钮文字)(?:改为|改成)[ \t]*|"
    r"(?:把|再把)?(?:登录页)?(?P<chinese_target>按钮文案|按钮|标题|标题文案)"
    r"改成\s*)"
    r"(?P<value>.+)",
    re.IGNORECASE,
)
THEME_COLOR_PATTERN = re.compile(
    r"(?:change\s+(?:the\s+)?(?:theme|accent|primary|brand)\s+color\s+to\s+|"
    r"(?:把|将)?(?:主题色|主色|强调色|品牌色)改成\s+)"
    r"(?P<value>#[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9\s-]*)",
    re.IGNORECASE,
)
INPUT_FIELD_PATTERN = re.compile(
    r"(?:add\s+(?:a\s+)?(?P<english_label>[A-Za-z][A-Za-z0-9\s-]{1,40}?)\s+"
    r"(?:input\s+)?field|"
    r"(?:添加|新增)(?:一个)?(?P<chinese_label>[\u4e00-\u9fffA-Za-z0-9\s-]{1,40})(?:输入框|字段))",
    re.IGNORECASE,
)
STATUS_TEXT_PATTERN = re.compile(
    r"(?:add\s+(?:a\s+)?(?:status|help|helper)\s+(?:text|copy|message)\s*(?:[:：]|to)?\s*|"
    r"(?:添加|新增)(?:状态|帮助|提示)(?:文本|文案)?\s*)"
    r"(?P<value>.+)",
    re.IGNORECASE,
)
LAYOUT_COPY_PATTERN = re.compile(
    r"(?:adjust\s+(?:the\s+)?(?:layout\s+)?copy\s+to\s+|"
    r"(?:update|change)\s+(?:the\s+)?lede\s+copy\s+to\s+|"
    r"(?:调整|更新)(?:布局)?文案(?:为|成)\s*)"
    r"(?P<value>.+)",
    re.IGNORECASE,
)
DEMO_LOGIN_CREATION_PATTERN = re.compile(
    r"(?:please\s+)?(?:build|create|implement|make|add)\s+"
    r"(?:(?:a|the|simple|demo)\s+)*(?:login|sign[- ]in)\s+(?:page|form)\s+"
    r"(?:for|in)\s+(?:the\s+)?(?:demo app|current demo|apps/demo)|"
    r"(?:请)?(?:为|在)(?:当前\s*demo|演示应用|apps/demo)\s*(?:中|里)?\s*"
    r"(?:构建|创建|实现|添加|新增|做)(?:一个|一张)?(?:登录页面?|登录表单)|"
    r"(?:请)?(?:构建|创建|实现|添加|新增|做)(?:一个|一张)?(?:登录页面?|登录表单)"
    r"(?:用于|为)(?:当前\s*demo|演示应用|apps/demo)",
    re.IGNORECASE,
)
DEMO_LOGIN_PROCESS_NOTE_PATTERN = re.compile(
    r"(?:请)?用(?:简洁)?中文总结|"
    r"(?:代码改动必须)?更新\s+docs/change-log\.md(?:\s+并运行项目验证)?|"
    r"(?:请)?运行项目验证|"
    r"(?:please\s+)?summarize\s+in\s+(?:concise\s+)?Chinese|"
    r"(?:please\s+)?run\s+project\s+checks",
    re.IGNORECASE,
)


class MentionParseError(ValueError):
    pass


@dataclass(frozen=True)


class ParsedMentions:
    # Ordered execution capability and optional workspace profile ID.
    recipients: list[tuple[str, str | None]]

    @property
    def roles(self) -> list[str]:
        return [role for role, _ in self.recipients]


@dataclass(frozen=True)


class FollowupChange:
    target: str
    target_text: str


@dataclass(frozen=True)


class FrontendIntent:
    intent: str
    target: str
    target_text: str
    files: list[str]
    summary: str


@dataclass(frozen=True)


class AppContractIntent:
    app_type: str
    app_name: str
    summary: str


def parse_mentions(db: DbSession, content: str, workspace_id: str | None = None,
                   bindings: dict | None = None) -> ParsedMentions:
    from app.custom_agents import CustomAgentError, custom_agent_mentions

    content = routing_text(content)
    recipients: list[tuple[str, str | None]] = []
    try:
        custom = custom_agent_mentions(db, workspace_id, content) if workspace_id else {}
    except CustomAgentError as exc:
        raise MentionParseError(str(exc)) from exc
    aliases = {profile.mention_alias: profile for profile in custom.values()}
    if bindings is not None:
        if not isinstance(bindings, dict) or not bindings.keys() <= aliases.keys():
            raise MentionParseError("Bot 名单已变更，请刷新后重新选择。")
        for alias, binding in bindings.items():
            if not isinstance(binding, dict) or binding.get("profileId") != aliases[alias].id:
                raise MentionParseError("Bot 身份已变更，请刷新后重新选择。")
    for raw_role in mention_aliases(content):
        role = raw_role.lower()
        profile = aliases.get(role)
        if profile is not None:
            from app.agent_profiles import profile_for_draft

            role = (bindings or {}).get(role, {}).get("mode", profile.role)
            if role not in profile_for_draft(profile).supported_roles:
                raise MentionParseError("Bot 不支持选定的执行范围。")
        recipient = (role, profile.id if profile else None)
        if recipient in recipients:
            continue
        if role == "orchestrator" and any(r == role for r, _ in recipients):
            raise MentionParseError("一次协作只能选择一个主控 Bot。")
        mention = f"@{raw_role}"
        if role not in SUPPORTED_MENTION_ROLES:
            raise MentionParseError(f"Unknown mention {mention}. Supported mentions are @orchestrator, @frontend, @backend, @qa, and @review.")

        agent_role = MENTION_AGENT_ROLE.get(role, role)
        agent = db.exec(select(Agent).where(Agent.role == agent_role)).first()
        if agent is None or not agent.enabled:
            raise MentionParseError(f"Mention {mention} is disabled or unavailable.")

        recipients.append(recipient)

    return ParsedMentions(recipients)


def parse_frontend_intent(
    content: str, *, include_login_creation: bool = False,
) -> Optional[FrontendIntent]:
    if not request_boundary(content).allows_rule_mutation or _target_text_route(content) is not None:
        return None
    followup = parse_followup_change(content)
    if followup is not None:
        target_label = (
            "primary button text"
            if followup.target == "primary_action_button_text"
            else "demo heading text"
        )
        return FrontendIntent(
            intent="copy_change",
            target=followup.target,
            target_text=followup.target_text,
            # Existing styled login output stays dirty in the Session worktree.
            # Include its stylesheet as context; copy mutations still edit App only.
            files=["apps/demo/src/App.tsx", "apps/demo/src/styles.css"],
            summary=f"Change only the {target_label}.",
        )

    normalized = strip_mentions(content).strip()

    color_match = command_match(THEME_COLOR_PATTERN, normalized)
    if color_match is not None:
        value = _clean_target_text(color_match.group("value"))
        remainder = normalized[color_match.end():].strip(" .!。！")
        if value and not remainder:
            return FrontendIntent(
                intent="theme_accent_color_change",
                target="theme_accent_color",
                target_text=value,
                files=["apps/demo/src/styles.css"],
                summary="Change only the demo app accent color tokens.",
            )

    input_match = command_match(INPUT_FIELD_PATTERN, normalized)
    if input_match is not None:
        label = _clean_target_text(
            input_match.group("english_label") or input_match.group("chinese_label") or ""
        )
        if label:
            return FrontendIntent(
                intent="simple_input_field_addition",
                target="simple_input_field",
                target_text=label,
                files=["apps/demo/src/App.tsx"],
                summary="Add one simple input field inside the demo mutation area.",
            )

    status_match = command_match(STATUS_TEXT_PATTERN, normalized)
    if status_match is not None:
        value = _clean_target_text(status_match.group("value"))
        if value:
            return FrontendIntent(
                intent="status_help_text_addition",
                target="status_help_text",
                target_text=value,
                files=["apps/demo/src/App.tsx"],
                summary="Add one short status or help text line to the demo app.",
            )

    layout_match = command_match(LAYOUT_COPY_PATTERN, normalized)
    if layout_match is not None:
        value = _clean_target_text(layout_match.group("value"))
        if value:
            return FrontendIntent(
                intent="layout_copy_adjustment",
                target="layout_copy",
                target_text=value,
                files=["apps/demo/src/App.tsx"],
                summary="Adjust a small layout copy block without broader layout changes.",
            )

    # Direct/group assignments opt in; Orchestrator retains its existing
    # three-step creation plan and active/external-target routing.
    creation_clauses = re.split(r"[;；,，]", normalized.rstrip(".!。！ ").strip())
    if (
        include_login_creation
        and DEMO_LOGIN_CREATION_PATTERN.fullmatch(creation_clauses[0].strip())
        and all(DEMO_LOGIN_PROCESS_NOTE_PATTERN.fullmatch(clause.strip()) for clause in creation_clauses[1:])
    ):
        return FrontendIntent(
            intent="login_page_creation",
            target="login_page",
            target_text="",
            files=["apps/demo/src/App.tsx", "apps/demo/src/styles.css"],
            summary="Create the built-in demo login form.",
        )

    return None


def parse_app_contract_intent(content: str) -> Optional[AppContractIntent]:
    if not request_boundary(content).allows_rule_mutation:
        return None
    if _target_text_match(strip_mentions(content).strip()) is not None:
        return None  # A copy command cannot grant a later creation rule permission.
    normalized = routing_text(strip_mentions(content)).lower()
    creation = re.search(
        r"(?:\b(?:build|create|implement|make|develop)\s+(?:(?:a|an|the|simple|demo|mini)\s+)*|"
        r"(?:做|创建|构建|实现|开发)(?:一个|个)?\s*(?:mini\s+)?)"
        r"(?P<kind>todo\b|to-do\b|待办|任务清单|notes\b|note\b|笔记|备注|crm\b|contacts\b|联系人)",
        normalized, re.I,
    )
    if creation is None:
        return None
    requested_kind = creation.group("kind")
    if _is_unsupported_broad_request(normalized):
        return None
    if requested_kind in {"crm", "联系人", "contacts"}:
        return AppContractIntent(
            app_type="mini_crm_contacts",
            app_name="Mini CRM Contacts",
            summary="Mini CRM contacts app with contacts and notes.",
        )
    if requested_kind in {"todo", "to-do", "待办", "任务清单"}:
        return AppContractIntent(
            app_type="todo",
            app_name="Todo App",
            summary="Todo app with items, completion state, and simple filtering.",
        )
    if requested_kind in {"notes", "note", "笔记", "备注"}:
        return AppContractIntent(
            app_type="notes",
            app_name="Notes App",
            summary="Notes app with note title, body, and timestamps.",
        )
    return None


def _copy_value(match: re.Match, value: str) -> str:
    # A terminal scope is outside the literal. Quoted copy ending in the same
    # words keeps its closing quote, and additional clauses stay visible.
    if match.re is CHANGE_TO_PATTERN and match.group("english_target"):
        return re.sub(r"[ \t]+in[ \t]+the[ \t]+demo[ \t]+app[.!?。！？]*\Z", "", value.rstrip(), flags=re.I)
    return value


def parse_followup_change(content: str) -> Optional[FollowupChange]:
    if not request_boundary(content).allows_rule_mutation or _target_text_route(content) is not None:
        return None
    normalized = strip_mentions(content).strip()
    match = command_match(CHANGE_TO_PATTERN, normalized)
    if match is None:
        return None

    raw_target = (match.group("english_target") or match.group("chinese_target") or "").lower()
    target_text = _clean_target_text(_copy_value(match, match.group("value")))
    if not target_text:
        return None

    if "title" in raw_target or "heading" in raw_target or "标题" in raw_target:
        return FollowupChange(target="demo_heading_text", target_text=target_text)
    return FollowupChange(target="primary_action_button_text", target_text=target_text)


def _clean_target_text(value: str) -> str:
    cleaned = value.strip()
    pairs = {'"': '"', "'": "'", '“': '”', '‘': '’', '「': '」', '『': '』'}
    if cleaned and cleaned[0] in pairs:
        # Sentence punctuation after a closed quote is not part of the value.
        cleaned = re.sub(r"[。.!?]+$", "", cleaned).rstrip()
        if len(cleaned) < 2 or QUOTED.fullmatch(cleaned) is None:
            return ""
        cleaned = cleaned[1:-1]
    else:
        cleaned = re.sub(r"[。.!?]+$", "", cleaned).strip()
    return cleaned if len(cleaned) <= 60 else ""


def _target_text_match(normalized: str):
    return (command_match(CHANGE_TO_PATTERN, normalized)
            or command_match(THEME_COLOR_PATTERN, normalized)
            or command_match(STATUS_TEXT_PATTERN, normalized)
            or command_match(LAYOUT_COPY_PATTERN, normalized))


def _target_text_route(content: str) -> str | None:
    normalized = strip_mentions(content).strip()
    match = _target_text_match(normalized)
    if match is None:
        return None
    # Inspect the complete remaining request, including newline constraints
    # which the single-line rule match deliberately does not consume.
    value = _copy_value(match, normalized[match.start("value"):].strip())
    if not value.startswith(('"', "'", '“', '‘', '「', '『')):
        # A bare quick-start label must stand alone. Preserve any extra clause
        # for planning rather than rendering it as part of the button.
        if match.re is CHANGE_TO_PATTERN and match.group("button_label"):
            label = value.rstrip("。.!")
            if not re.fullmatch(r"[\w-]+", label) or re.search(
                r"(?<=\w)(?:(?<!合)并|且|再|别|不要)|并且|然后|同时|还要|另外|以及|[吗呢]$", label
            ):
                return "planner"
        return None
    quoted = QUOTED.match(value)
    if quoted is None or not _clean_target_text(quoted.group()):
        return "clarify"
    return "planner" if value[quoted.end():].strip(" .!?。！？") else None


def recognize_intent(content: str, *, roles: tuple[str, ...] = ()) -> IntentDecision:
    """Pure offline rule decision; unknown is not a claim of semantic certainty."""
    from dataclasses import replace

    boundary = replace(request_boundary(content), roles=roles)
    if not boundary.allows_rule_fallback or boundary.request_type == "review":
        return boundary
    target_route = _target_text_route(content)
    if target_route == "clarify":
        return replace(boundary, request_type="clarification", route="clarify",
                       reason_codes=("INVALID_TARGET_TEXT",), missing_fields=("targetText",))
    if target_route == "planner":
        # Preserve all constraints for semantic planning before any rule can
        # interpret a later clause as a separate literal or creation request.
        return replace(boundary, route="planner", reason_codes=("QUALIFIED_TARGET_TEXT",))
    frontend = parse_frontend_intent(content, include_login_creation=True)
    if frontend is not None:
        return replace(boundary, request_type="change", action=frontend.intent,
                       target=frontend.target,
                       parameters=(("targetText", frontend.target_text),) if frontend.target_text else (),
                       reason_codes=("BOUNDED_FRONTEND_RULE",))
    # An incomplete or oversized supported slot must not enter generic fallback.
    normalized = strip_mentions(content).strip().rstrip(".!?。！？")
    slot_match = _target_text_match(normalized)
    empty_copy = re.search(r"(?:改成|按钮文字改为|\b(?:title|heading|button)(?:\s+text)?\s+to)\s*[\"'“”‘’]*\s*$", normalized, re.I)
    malformed_field = re.search(r"(?:\badd\s+(?:a\s+)?[^;；\n]*\bfield|(?:添加|新增)[^;；\n]*输入框)\s*$", normalized, re.I)
    empty_color = re.search(r"(?:\bchange\s+(?:the\s+)?(?:theme|accent|primary|brand)\s+color\s+to|(?:主题色|主色|强调色|品牌色)改成)\s*$", normalized, re.I)
    if slot_match is not None or empty_copy or malformed_field or empty_color:
        return replace(boundary, request_type="clarification", route="clarify",
                       reason_codes=("INVALID_TARGET_TEXT",), missing_fields=("targetText",))
    contract = parse_app_contract_intent(content)
    if contract is not None:
        return replace(boundary, request_type="change", action="create_app",
                       target=contract.app_type, reason_codes=("BOUNDED_APP_RULE",))
    if roles and all(role in {"qa", "review", "orchestrator"} for role in roles) and any(role in {"qa", "review"} for role in roles):
        return replace(boundary, request_type="review", reason_codes=("EXPLICIT_REVIEW_ROLE",))
    if not _is_explicit_platform_mode_request(content) and not re.search(
        r"\b(?:build|create|implement|make|develop|change|add|fix|update|adjust|remove|delete|rename|refactor|improve|replace)\b|"
        r"构建|创建|实现|开发|改成|修改|添加|新增|修复|更新|调整|删除|移除|重命名|重构|优化|做一个|做成",
        routing_text(normalized), re.I,
    ):
        return replace(boundary, route="planner", reason_codes=("UNRESOLVED_REQUEST_TYPE",), missing_fields=("requestType",))
    return boundary


def _is_safe_demo_frontend_request(content: str, *, demo_selected: bool = False) -> bool:
    normalized = remove_agent_mentions(content).lower()
    if _is_unsupported_broad_request(normalized):
        return False
    safe_signals = [
        "demo app",
        "apps/demo",
        "current demo",
        "当前 demo",
        "演示应用",
        "frontend",
        "前端",
        "dashboard",
        "统计卡片",
        "最近活动",
        "hero",
    ]
    # The fixed demo selector is also an explicit scope, including in follow-ups.
    # A quoted replacement value or a longer identifier cannot establish scope.
    demo_heading = re.search(
        r"(?<![a-z0-9_#.-])h1#demo-heading(?![a-z0-9_#-]|\.[a-z0-9_#.-])", routing_text(normalized),
    )
    return demo_selected or any(signal in normalized for signal in safe_signals) or demo_heading is not None


def _is_passthrough_frontend_request(content: str) -> bool:
    normalized = remove_agent_mentions(content).lower()
    implementation_signals = [
        "implement",
        "build",
        "create",
        "make",
        "add",
        "实现",
        "构建",
        "创建",
        "做一个",
        "做成",
        "添加",
        "新增",
    ]
    frontend_scope_signals = [
        "current frontend",
        "frontend project",
        "当前前端",
        "前端项目",
        "当前项目",
        "demo app",
        "apps/demo",
        "dashboard",
        "game",
        "游戏",
        "页面",
    ]
    demo_template_signals = [
        "login page",
        "登录页",
        "button text",
        "按钮文案",
    ]
    return (
        any(signal in normalized for signal in implementation_signals)
        and any(signal in normalized for signal in frontend_scope_signals)
        and not any(signal in normalized for signal in demo_template_signals)
    )


def _is_safe_external_frontend_request(content: str) -> bool:
    normalized = remove_agent_mentions(content).lower()
    if _is_unsupported_broad_request(normalized):
        return False
    safe_signals = [
        "frontend",
        "ui",
        "page",
        "dashboard",
        "hero",
        "copy",
        "button",
        "layout",
        "app",
        "application",
        "system",
        "login",
        "management",
        "前端",
        "页面",
        "系统",
        "应用",
        "软件",
        "登录",
        "管理",
        "登记",
        "健康",
        "仪表盘",
        "按钮",
        "文案",
    ]
    return any(signal in normalized for signal in safe_signals)


def coding_assistant_role(content: str, scope: str) -> str:
    """Resolve one built-in policy without changing message text or authorizing execution."""
    if _is_explicit_platform_mode_request(content) or _is_unsupported_broad_request(routing_text(content).lower()):
        raise MentionParseError("当前需求超出编程助手范围，请明确单个应用目标或切换到主控协作。")
    if scope != "auto":
        return scope

    decision = recognize_intent(content)
    text = routing_text(content).lower()
    if decision.request_type == "review" or re.match(
        r"^\s*(?:请|帮我)?\s*(?:测试|验收|检查|验证|test\b|verify\b)", text
    ):
        return "qa"
    # A quoted replacement value such as “后端 API” cannot choose the target.
    backend = bool(re.search(r"后端|服务端|接口|数据库|(?<![a-z0-9_])(?:api|backend|server|database|fastapi|sql)(?![a-z0-9_])", text))
    frontend = bool(re.search(
        r"前端|前后端|页面|登录页|按钮|标题|样式|布局|表单|界面|组件|输入框|主题色|"
        r"(?<![a-z0-9_])(?:frontend|page|button|heading|layout|css|html|react|ui|dashboard)(?![a-z0-9_])", text))
    if frontend and backend:
        raise MentionParseError("需求同时涉及前端和后端，请选择本次范围或切换到主控协作。")
    if backend:
        return "backend"
    if frontend or decision.action or _is_safe_demo_frontend_request(text):
        return "frontend"
    if decision.route in ("reply", "clarify"):
        # Preserve the existing non-writing response boundary for questions and negations.
        return "qa"
    raise MentionParseError("无法确定执行范围，请选择前端、后端或检查，或切换到主控协作。")


def _requires_backend_target(content: str) -> bool:
    normalized = remove_agent_mentions(content).lower()
    return any(
        signal in normalized
        for signal in (
            "backend",
            "api",
            "database",
            "server",
            "后端",
            "前后端",
            "数据库",
            "服务端",
            "接口",
        )
    )


def _active_external_target_for_role(
    db: DbSession,
    message: Message,
    role: str,
) -> Optional[TargetProject]:
    session = _session_for_message(db, message)
    target_id = (
        session.active_frontend_target_id
        if role == "frontend"
        else session.active_backend_target_id
    )
    if not target_id:
        return None
    try:
        target = get_target_for_workspace(db, session.workspace_id, target_id)
    except TargetRegistryError:
        return None
    if not target.target_id.startswith("external-"):
        return None
    if role == "frontend" and target.type != "frontend":
        return None
    if role == "backend" and target.type != "backend":
        return None
    return target


def _fallback_external_target_for_role(
    db: DbSession,
    message: Message,
    role: str,
) -> Optional[TargetProject]:
    active = _active_external_target_for_role(db, message, role)
    if active is not None:
        return active
    session = _session_for_message(db, message)
    expected_type = "frontend" if role == "frontend" else "backend"
    targets = [
        target
        for target in list_targets_for_workspace(db, session.workspace_id)
        if target.target_id.startswith("external-")
        and target.type == expected_type
        and target.allows_agent(role)
        and not target.requires_platform_mode
        and not target.requires_approval
    ]
    preferred_ids = (
        ["external-agenthub-rehearsals", "external-frontend-agenthub-rehearsals"]
        if role == "frontend"
        else ["external-backend-agenthub-rehearsals"]
    )
    for preferred in preferred_ids:
        match = next((target for target in targets if target.target_id == preferred), None)
        if match is not None:
            return match
    return next(
        (
            target
            for target in targets
            if "agenthub-rehearsals" in target.target_id
            or "agenthub-rehearsals" in target.root
        ),
        targets[0] if targets else None,
    )


def _has_active_external_targets(
    db: DbSession,
    message: Message,
) -> bool:
    return (
        _active_external_target_for_role(db, message, "frontend") is not None
        or _active_external_target_for_role(db, message, "backend") is not None
    )


def _external_task_files(target: TargetProject) -> list[str]:
    root = Path(target.root)
    files: list[str] = []
    for allowed_path in target.allowed_paths:
        if allowed_path == "*":
            wildcard_files = _wildcard_external_task_files(target)
            files.extend(wildcard_files)
            continue
        allowed_root = root / allowed_path
        if allowed_root.is_file():
            files.append(allowed_path)
            continue
        for candidate in ("App.tsx", "App.jsx", "main.tsx", "main.jsx", "main.py", "server.ts"):
            if (allowed_root / candidate).exists():
                files.append(f"{allowed_path}/{candidate}")
                break
        else:
            files.append(allowed_path)
    return files[:4]


def _wildcard_external_task_files(target: TargetProject) -> list[str]:
    root = Path(target.root)
    candidates = (
        ("src/App.tsx", "src/main.tsx", "src/App.jsx", "src/main.jsx", "package.json")
        if target.type == "frontend"
        else ("app/main.py", "main.py", "requirements.txt", "pyproject.toml")
    )
    files = [path for path in candidates if (root / path).exists()]
    return files or ["*"]


def _demo_frontend_task_files(target: TargetProject, content: str) -> list[str]:
    safe_root = _primary_allowed_path(target)
    files = [
        f"{safe_root}/App.tsx",
        f"{safe_root}/styles.css",
    ]
    for match in re.finditer(r"apps/demo/src/[A-Za-z0-9_./-]+", content):
        path = match.group(0).rstrip(".,，。:：;；)")
        if target.allows_path(path) and not target.denies_path(path) and path not in files:
            files.append(path)
    return files[:6]


def _is_unsupported_broad_request(content: str) -> bool:
    blocked_signals = [
        "whole app",
        "entire app",
        "full app",
        "agenthub platform",
        "apps/api",
        "production deploy",
        "payment",
        "multi-tenant",
        "多租户",
        "生产部署",
    ]
    return any(signal in content for signal in blocked_signals)


def _is_pure_chat_request(content: str) -> bool:
    normalized = remove_agent_mentions(content).strip().lower()
    normalized = normalized.strip(" ?!。！？")
    greetings = {"你好", "您好", "hello", "hi", "hey"}
    capability_questions = {
        "你能做什么",
        "你可以做什么",
        "what can you do",
        "what can agenthub do",
    }
    return normalized in greetings or normalized in capability_questions


def _friendly_chat_fallback_reply(llm_fallback: Optional[dict] = None) -> str:
    if llm_fallback and llm_fallback.get("reason") == "provider_failed":
        detail = _planner_fallback_detail(llm_fallback)
        return f"抱歉，{detail}。你可以通过 @frontend 或 @backend 直接指派编码 Agent。"
    if llm_fallback and llm_fallback.get("reason") == "invalid_provider":
        return "抱歉，LLM 路由配置无效。你可以通过 @frontend 或 @backend 直接指派编码 Agent。"
    return "你好，有什么我可以帮你的？你可以提出具体的代码需求，或通过 @frontend 直接让 Agent 开始工作。"


def _unsupported_or_unregistered_target_reply(llm_fallback: Optional[dict] = None) -> str:
    prefix = ""
    if llm_fallback and llm_fallback.get("reason") in {"provider_failed", "invalid_provider"}:
        prefix = f"Planner LLM 未能完成本次路由：{_planner_fallback_detail(llm_fallback)}\n\n"
    elif llm_fallback:
        prefix = "当前 LLM 路由不可用。\n\n"
    return (
        f"{prefix}"
        "我还不能安全地把这条消息直接变成可执行任务。"
        "如果要写入桌面或其他本地目录，请先把对应目录注册为外部工作区/目标；"
        "如果只是想改当前 demo，请提出一个限定在 demo app 内的前端/后端变更，"
        "或显式使用 @frontend / @backend 指派。"
    )


def _planner_fallback_detail(llm_fallback: dict) -> str:
    summary = llm_fallback.get("errorSummary")
    code = llm_fallback.get("errorCode")
    provider = llm_fallback.get("providerId") or llm_fallback.get("providerType")
    parts = []
    if provider:
        parts.append(f"provider={provider}")
    if code:
        parts.append(f"code={code}")
    if isinstance(summary, str) and summary.strip():
        parts.append(_safe_error_excerpt(summary))
    return "；".join(parts) if parts else "请检查 Planner 配置、模型名、baseUrl 和后端环境变量。"


def _safe_error_excerpt(value: str) -> str:
    redacted = value.replace("\n", " ").strip()
    return redacted[:240] + ("..." if len(redacted) > 240 else "")


def _safe_planner_error_summary(value: str) -> str:
    redacted = re.sub(
        r"(?i)(secret|token|password|api[_-]?key)\s*[:=]\s*[^\s;]+",
        "[protected]",
        value,
    )
    redacted = re.sub(
        r"/[^\s]*?(?:\.env|/\.git|/node_modules|/\.venv|/secrets)(?:[^\s]*)?",
        "[protected]",
        redacted,
    )
    return _safe_error_excerpt(redacted)


def _is_explicit_platform_mode_request(content: str) -> bool:
    normalized = remove_agent_mentions(content).lower()
    return (
        "platform mode" in normalized
        or "platform maintenance" in normalized
        or "平台维护模式" in normalized
        or "平台维护" in normalized
    )


def _demo_backend_target_exists() -> bool:
    backend_target = get_target(DEMO_BACKEND_TARGET_ID)
    return (_repo_root() / backend_target.root / "app/main.py").exists()


def _primary_allowed_path(target: TargetProject) -> str:
    return target.allowed_paths[0] if target.allowed_paths else target.root


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _session_for_message(db: DbSession, message: Message):
    from app.models import Session

    session = db.get(Session, message.session_id)
    if session is None:
        raise MentionParseError("Session is unavailable for planning.")
    return session
