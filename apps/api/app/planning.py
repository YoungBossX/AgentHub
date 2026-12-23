import json
from dataclasses import replace
from typing import Any

from sqlmodel import Session as DbSession

from app.agent_runtime_config import resolve_runtime_role_config
from app.custom_agents import CustomAgentError, mentioned_planner, custom_runtime_resolution, require_custom_agent, selected_custom_planner
from app.config import get_settings
from app.context_items import normalize_context_items
from app.llm_planner import (
    LLMPlannerError,
    create_llm_conversation_outcome,
    create_llm_plan_tasks_from_outcome,
    llm_planner_fallback_metadata,
    require_automatic_dispatch,
)
from app.memory_usage import planner_memory_evidence

from app.memory_snapshots import (
    ensure_session_memory_snapshot,
    memory_snapshot_metadata,
)
from app.models import AgentProfileDraft, Message, Task
from app.models import Session as AgentHubSession
from app.planner_providers import PlannerProviderError, resolve_planner_provider
from app.intent_decisions import IntentDecision, boundary_reply, decision_from_outcome, mention_aliases, routing_text
from app.repositories import list_session_tasks
from app.target_registry import DEMO_BACKEND_TARGET_ID, DEMO_FRONTEND_TARGET_ID
from app.planning_intents import (
    MentionParseError,
    ParsedMentions,
    coding_assistant_role,
    parse_app_contract_intent,
    parse_followup_change,
    parse_frontend_intent,
    parse_mentions,
    recognize_intent,
    _active_external_target_for_role,
    _friendly_chat_fallback_reply,
    _has_active_external_targets,
    _is_explicit_platform_mode_request,
    _is_passthrough_frontend_request,
    _is_pure_chat_request,
    _is_safe_demo_frontend_request,
    _is_safe_external_frontend_request,
    _is_unsupported_broad_request,
    _primary_allowed_path,
    _safe_planner_error_summary,
    _session_for_message,
    _unsupported_or_unregistered_target_reply,
)

from app.planning_tasks import (
    _active_planning_tasks,
    _create_contract_first_plan,
    _create_conversation_outcome_message,
    _create_direct_assignment_tasks,
    _create_dynamic_frontend_tasks,
    _create_external_fallback_tasks_for_request,
    _create_login_page_plan,
    _create_orchestrator_boundary_message,
    _create_orchestrator_demo_frontend_task,
    _create_platform_maintenance_task,
    _enabled_agent_or_raise,
    _fallback_tasks_for_non_task_llm_outcome,
    _maybe_handle_explicit_memory_write,
    _should_request_target_setup_for_non_task_llm_outcome,
)


def _planner_runtime_resolution(db: DbSession, message: Message):
    session = db.get(AgentHubSession, message.session_id)
    if session is None:
        return None
    try:
        selected_custom_planner(db, session.workspace_id, routing_text(message.content_md))
        profile = mentioned_planner(db, session.workspace_id, routing_text(message.content_md))
    except CustomAgentError as exc:
        raise MentionParseError(str(exc)) from exc
    if profile is not None:
        return custom_runtime_resolution(profile)
    return resolve_runtime_role_config(db, session.workspace_id, "planner")


def _attach_planner_runtime_evidence(
    db: DbSession,
    tasks: list[Task],
    runtime_resolution,
) -> None:
    if not tasks:
        return
    runtime_metadata = (
        runtime_resolution.to_metadata()
        if runtime_resolution is not None
        else None
    )
    for task in tasks:
        try:
            plan = json.loads(task.plan_json)
        except json.JSONDecodeError:
            plan = {}
        if not isinstance(plan, dict):
            plan = {}
        planner_evidence = plan.get("plannerEvidence")
        if not isinstance(planner_evidence, dict):
            planner_evidence = {}
        if runtime_metadata is not None:
            planner_evidence["runtimeConfigResolution"] = runtime_metadata
            plan["runtimeConfigResolution"] = runtime_metadata
        if "memorySnapshot" not in planner_evidence:
            session = db.get(AgentHubSession, task.session_id)
            snapshot = ensure_session_memory_snapshot(db, session) if session is not None else None
            planner_evidence["memorySnapshot"] = memory_snapshot_metadata(snapshot)
        plan["memorySnapshot"] = planner_evidence["memorySnapshot"]
        context_handoff = _context_handoff_for_task(db, task)
        if context_handoff["itemCount"] > 0:
            planner_evidence["contextHandoff"] = context_handoff
            plan["contextHandoff"] = context_handoff
        plan["plannerEvidence"] = planner_evidence
        task.plan_json = json.dumps(plan, separators=(",", ":"))
        db.add(task)
    db.commit()
    for task in tasks:
        db.refresh(task)


def _context_handoff_for_task(db: DbSession, task: Task) -> dict[str, Any]:
    if task.created_by_message_id is None:
        return {"itemCount": 0, "items": [], "redacted": False}
    message = db.get(Message, task.created_by_message_id)
    if message is None:
        return {"itemCount": 0, "items": [], "redacted": False}
    try:
        context = json.loads(message.context_json)
    except json.JSONDecodeError:
        context = {}
    if not isinstance(context, dict):
        context = {}
    items = normalize_context_items(context)
    evidence_items = [
        {
            "id": item.get("id"),
            "kind": item.get("kind"),
            "valid": item.get("valid"),
            "artifactId": item.get("artifactId"),
            "artifactVersionId": item.get("artifactVersionId"),
            "messageId": item.get("messageId"),
            "deploymentId": item.get("deploymentId"),
            "redacted": item.get("redacted"),
            "source": item.get("source"),
        }
        for item in items
    ]
    return {
        "itemCount": len(items),
        "itemKinds": [str(item.get("kind")) for item in items],
        "items": evidence_items,
        "redacted": any(bool(item.get("redacted")) for item in items),
    }


def parse_bot_recipients(
    db: DbSession, content: str, workspace_id: str | None, mode: str | None,
    bindings: dict | None = None, *, assistant_role: str | None = None,
) -> ParsedMentions:
    parsed = parse_mentions(db, content, workspace_id, bindings)
    if assistant_role is not None:
        if mode != "direct" or parsed.roles or assistant_role not in ("frontend", "backend", "qa"):
            raise MentionParseError("编程助手仅支持单一执行范围。")
        # Re-check the enabled built-in on every dispatch, including regeneration.
        _enabled_agent_or_raise(db, assistant_role)
        parsed = ParsedMentions([(assistant_role, None)])
    if mode == "direct":
        if len(parsed.roles) != 1 or parsed.roles[0] == "orchestrator":
            raise MentionParseError("单 Bot 模式需要且只能 @ 一个执行 Bot；如需调度，请切换到主控协作。")
        if _is_explicit_platform_mode_request(content):
            raise MentionParseError("平台维护必须通过原有审批流程，请切换到主控协作。")
    elif mode == "coordinated":
        if "orchestrator" not in parsed.roles:
            _enabled_agent_or_raise(db, "orchestrator")
        coordinator = next((r for r in parsed.recipients if r[0] == "orchestrator"), ("orchestrator", None))
        return ParsedMentions([coordinator, *(r for r in parsed.recipients if r[0] != "orchestrator")])
    return parsed


def _review_requested_from_writer(parsed: ParsedMentions, decision: IntentDecision) -> bool:
    return decision.request_type == "review" and any(role in {"frontend", "backend"} for role in parsed.roles)


def _resolve_direct_custom_assignment(
    db: DbSession, message: Message, content: str, parsed: ParsedMentions,
) -> tuple[AgentProfileDraft, str] | None:
    from app.agent_profile_drafts import supported_targets_for_draft

    role, custom_id = parsed.recipients[0]
    if not custom_id:
        return None
    session = _session_for_message(db, message)
    try:
        profile = require_custom_agent(db, session.workspace_id, custom_id)
    except CustomAgentError as exc:
        raise MentionParseError(str(exc)) from exc
    active = _active_external_target_for_role(db, message, "backend" if role == "backend" else "frontend")
    if role == "review" and active is None:
        active = _active_external_target_for_role(db, message, "backend")
    default_id = DEMO_BACKEND_TARGET_ID if role == "backend" else DEMO_FRONTEND_TARGET_ID
    target_id = active.target_id if active else default_id
    if target_id not in supported_targets_for_draft(profile) or _is_explicit_platform_mode_request(content):
        raise MentionParseError("Custom Agent does not support the selected task target.")
    return profile, target_id


def _coding_target(db: DbSession, message: Message, role: str) -> str:
    session = _session_for_message(db, message)
    targets = {"frontend": session.active_frontend_target_id, "backend": session.active_backend_target_id}
    # Review follows the same frontend-first selection as direct QA planning.
    for side in (targets if role == "qa" else (role,)):
        selected = targets[side]
        if selected and selected != "demo-" + side:
            target = _active_external_target_for_role(db, message, side)
            if not target:
                raise MentionParseError("当前项目目标不可用，请重新选择。")
            return target.target_id
    if role == "qa":
        return "session"
    if session.session_type != "demo" or (
        not targets[role] and any((target or "").startswith("external-") for target in targets.values())
    ):
        raise MentionParseError("请先为该范围选择项目目标。")
    return "demo-" + role


def preflight_bot_message(db: DbSession, message: Message, workspace_id: str, mode: str) -> tuple[dict, dict | None]:
    """Reject invalid assignments before binding uploads; planning still rechecks live policy."""
    context = json.loads(message.context_json)
    assistant_role = None
    if "codingAssistant" in context:
        if mode != "direct" or context["codingAssistant"] not in ("auto", "frontend", "backend", "qa"):
            raise MentionParseError("编程助手需要单 Bot 模式和有效的执行范围。")
        # Explicit mentions always go through normal identity and binding checks.
        if not mention_aliases(routing_text(message.content_md)):
            assistant_role = coding_assistant_role(message.content_md, context["codingAssistant"])
    parsed = parse_bot_recipients(db, message.content_md, workspace_id, mode, context.get("botBindings"),
                                  assistant_role=assistant_role)
    if "nativeSession" in context:
        if context.get("liveInput") and parsed.recipients[0][1]:
            from app.custom_agents import require_custom_agent

            if require_custom_agent(db, workspace_id, parsed.recipients[0][1]).tool_policy != "claude_file_edit":
                raise MentionParseError("当前助手不支持运行中补充，请改用追问队列。")
        if (mode != "direct" or context["nativeSession"] not in ("new", "resume")
                or parsed.recipients[0][0] not in ("frontend", "backend") or not parsed.recipients[0][1]
                or context.get("parallelGroup") or context.get("interactiveGroup")):
            raise MentionParseError("原生会话仅支持单个自定义编码 Bot 直聊，请选择新建或续接。")
        _, target_id = _resolve_direct_custom_assignment(db, message, message.content_md, parsed)
        from app.managed_projects import project_target
        session = _session_for_message(db, message)
        if session.session_type == "project":
            try:
                if project_target(db, session).target_id != target_id:
                    raise ValueError("Different target")
            except ValueError as exc:
                raise MentionParseError("请核对独立项目与 Bot 的目标范围。") from exc
        elif target_id not in {"demo-frontend", "demo-backend"}:
            raise MentionParseError("原生会话仅支持内置 Demo 或独立项目。")
    elif mode == "direct" and parsed.recipients[0][1]:
        decision = recognize_intent(message.content_md, roles=tuple(parsed.roles))
        if decision.allows_rule_fallback and not _review_requested_from_writer(parsed, decision):
            _resolve_direct_custom_assignment(db, message, message.content_md, parsed)
    # Pin resolved aliases even for clients that only sent text. Regeneration
    # must fail closed if an alias is later reassigned to another profile.
    return {
        db.get(AgentProfileDraft, pid).mention_alias: {"profileId": pid, "mode": role}
        for role, pid in parsed.recipients if pid
    }, ({"role": assistant_role, "targetId": _coding_target(db, message, assistant_role)} if assistant_role else None)


def plan_for_message(
    db: DbSession,
    message: Message,
    content: str,
) -> list[Task]:
    session = db.get(AgentHubSession, message.session_id)
    context = json.loads(message.context_json)
    mode = context.get("_botMode")
    assistant = context.get("_codingAssistant") if mode == "direct" else None
    if assistant is not None and (
        not isinstance(assistant, dict) or assistant.get("role") not in ("frontend", "backend", "qa")
        or not isinstance(assistant.get("targetId"), str)
    ):
        raise MentionParseError("编程助手的执行范围无效，请重新选择。")
    parsed = parse_bot_recipients(db, content, session.workspace_id if session else None, mode,
                                  context.get("botBindings"), assistant_role=assistant["role"] if assistant else None)
    if assistant and _coding_target(db, message, assistant["role"]) != assistant["targetId"]:
        raise MentionParseError("编程助手的项目目标已变更，请重新确认。")
    decision = recognize_intent(content, roles=tuple(parsed.roles))
    _record_intent_decision(db, message, decision)
    from app.bot_usage import BudgetExceeded
    try:
        tasks = _plan_for_message(
            db, message, content, parsed=parsed, decision=decision,
            demo_selected=assistant == {"role": "frontend", "targetId": DEMO_FRONTEND_TARGET_ID},
        )
    except BudgetExceeded as exc:
        _create_orchestrator_boundary_message(
            db, message, f"{exc}未启动模型规划，请在「用量与预算」核对后重新发送。"
        )
        return []
    if tasks:
        first_plan = json.loads(tasks[0].plan_json)
        group = first_plan.get("groupAssignment", {})
        if group.get("coordinationSource") not in {None, "deterministic"}:
            group_outcome = {"outcomeType": "task_plan", "planDraft": {
                "tasks": [{"role": json.loads(task.plan_json)["assignedRole"]} for task in tasks]}}
            _record_intent_decision(db, message, decision_from_outcome(decision, group_outcome))
    # Attach the actual final server decision, including the validated LLM path.
    evidence = json.loads(message.context_json)["_intentDecision"]
    for task in tasks:
        plan = json.loads(task.plan_json)
        plan["intentDecision"] = evidence
        if mode in ("direct", "coordinated"):
            plan["botMode"] = mode
        if assistant:
            plan["codingAssistant"] = assistant["role"]
            plan["routing"] = "coding_assistant"
        task.plan_json = json.dumps(plan, separators=(",", ":"))
        db.add(task)
    if tasks:
        db.commit()
        for task in tasks:
            db.refresh(task)
    return tasks


def _record_intent_decision(db: DbSession, message: Message, decision: IntentDecision) -> None:
    context = json.loads(message.context_json)
    context["_intentDecision"] = decision.to_payload()
    message.context_json = json.dumps(context, separators=(",", ":"))
    db.add(message)
    db.commit()


def _plan_for_message(
    db: DbSession, message: Message, content: str, *,
    parsed: ParsedMentions, decision: IntentDecision, demo_selected: bool = False,
) -> list[Task]:
    # Room experiments have no automatic integration. Never use one candidate
    # as a dependency for a later regular assignment on the canonical tree.
    from app.run_pipeline import plan_json_for_task
    existing_tasks = [task for task in list_session_tasks(db, message.session_id)
                      if plan_json_for_task(task).get("planner") != "room_candidates_v1"]
    active_tasks = _active_planning_tasks(existing_tasks)
    routed_role = parsed.roles[0] if parsed.roles else "orchestrator"
    if routed_role == "orchestrator":
        memory_write = _maybe_handle_explicit_memory_write(db, message, content)
        if memory_write:
            return []
    session = db.get(AgentHubSession, message.session_id)
    if session is not None:
        # Reject invalid memory before persisting any direct or fallback tasks.
        ensure_session_memory_snapshot(db, session)
    if decision.request_type == "no_action" or decision.route == "clarify":
        _create_orchestrator_boundary_message(db, message, boundary_reply(decision))
        return []
    if (decision.route == "reply" and routed_role != "orchestrator") or _review_requested_from_writer(parsed, decision):
        _create_orchestrator_boundary_message(db, message, boundary_reply(decision))
        return []
    if len(parsed.roles) > 1:
        require_native_plan = decision.route == "planner"
        if not decision.allows_rule_fallback and not require_native_plan:
            _create_orchestrator_boundary_message(db, message, boundary_reply(decision))
            return []
        from app.group_planning import GroupPlanUnavailableError, create_explicit_group_tasks

        try:
            return create_explicit_group_tasks(db, message, parsed, existing_tasks=existing_tasks,
                                               require_native_plan=require_native_plan)
        except GroupPlanUnavailableError:
            unresolved = replace(decision, route="clarify", reason_codes=(*decision.reason_codes, "GROUP_PLANNER_REQUIRED"))
            _record_intent_decision(db, message, unresolved)
            _create_orchestrator_boundary_message(db, message, boundary_reply(unresolved))
            return []
    llm_fallback = None
    if routed_role == "orchestrator":
        try:
            planner_runtime = _planner_runtime_resolution(db, message)
            planner_provider = resolve_planner_provider(
                get_settings(),
                provider_id=(
                    planner_runtime.role_config.provider_id
                    if planner_runtime is not None
                    else None
                ),
                adapter_type=(
                    planner_runtime.role_config.adapter_type
                    if planner_runtime is not None
                    else None
                ),
                provider_preset_id=(
                    planner_runtime.role_config.provider_preset_id
                    if planner_runtime is not None
                    else None
                ),
                model=(
                    planner_runtime.role_config.model
                    if planner_runtime is not None
                    else None
                ),
                base_url=(
                    planner_runtime.role_config.base_url
                    if planner_runtime is not None
                    else None
                ),
                api_key_env=(
                    planner_runtime.role_config.api_key_env
                    if planner_runtime is not None
                    else None
                ),
                timeout_seconds=(
                    planner_runtime.role_config.timeout_seconds
                    if planner_runtime is not None
                    else None
                ),
            )
            if planner_provider.planner_source != "disabled":
                conversation = None
                try:
                    conversation = create_llm_conversation_outcome(
                        db,
                        message,
                        provider=planner_provider,
                    )
                    kind = conversation.outcome["outcomeType"]
                    # Check before either task validation or a rule-based substitute.
                    require_automatic_dispatch(conversation.outcome)
                    if kind == "task_plan" and (decision.route == "reply" or (
                        decision.request_type == "review" and any(
                            task.get("role") not in {"qa", "review"}
                            for task in conversation.outcome.get("planDraft", {}).get("tasks", [])
                        )
                    )):
                        conflict = replace(decision, route="clarify", reason_codes=(*decision.reason_codes, "LLM_ACTION_CONFLICT"))
                        _record_intent_decision(db, message, conflict)
                        _create_orchestrator_boundary_message(db, message, boundary_reply(conflict))
                        return []
                    if conversation.outcome["outcomeType"] != "task_plan":
                        fallback_tasks = _fallback_tasks_for_non_task_llm_outcome(
                            db,
                            message,
                            content,
                            conversation.outcome,
                            planner_provider,
                            planner_memory_evidence=conversation.planner_input,
                        ) if decision.allows_rule_fallback and decision.request_type != "review" else []
                        if fallback_tasks:
                            _record_intent_decision(db, message, replace(decision, reason_codes=("NON_TASK_RULE_FALLBACK",)))
                            _attach_planner_runtime_evidence(db, fallback_tasks, planner_runtime)
                            return fallback_tasks
                        _record_intent_decision(db, message, decision_from_outcome(decision, conversation.outcome))
                        if _should_request_target_setup_for_non_task_llm_outcome(
                            db,
                            message,
                            content,
                            conversation.outcome,
                        ):
                            _create_orchestrator_boundary_message(
                                db,
                                message,
                                _unsupported_or_unregistered_target_reply(),
                            )
                            return []
                        _create_conversation_outcome_message(
                            db,
                            message,
                            conversation.outcome,
                            context_budget=conversation.provider_result.context_budget,
                        )
                        return []
                    llm_outcome = create_llm_plan_tasks_from_outcome(
                        db,
                        message,
                        conversation=conversation,
                    )
                    llm_tasks = llm_outcome.tasks
                    if llm_tasks:
                        _record_intent_decision(db, message, decision_from_outcome(decision, conversation.outcome))
                        _attach_planner_runtime_evidence(
                            db,
                            llm_tasks,
                            planner_runtime,
                        )
                        return llm_tasks
                except LLMPlannerError as exc:
                    if exc.error_code in {"LLM_APPROVAL_REQUIRED", "LLM_INVALID_OUTPUT"}:
                        blocked = replace(decision, route="clarify", reason_codes=(exc.error_code,))
                        _record_intent_decision(db, message, blocked)
                        reply = (
                            "规划结果涉及高风险或需要单独审批，未创建任务。请缩小操作范围或使用对应的审批流程。"
                            if exc.error_code == "LLM_APPROVAL_REQUIRED"
                            else "规划结果格式无效或存在歧义，未创建任务。请检查规划器输出后重试。"
                        )
                        _create_orchestrator_boundary_message(db, message, reply)
                        return []
                    if exc.error_code == "CONTEXT_BUDGET_EXCEEDED":
                        _create_orchestrator_boundary_message(db, message, str(exc), context_budget=exc.memory_evidence.get("contextBudget"))
                        return []
                    outcome = conversation.outcome if conversation is not None else {}
                    is_task_plan_validation_failure = outcome.get("outcomeType") == "task_plan"
                    llm_fallback = llm_planner_fallback_metadata(
                        (
                            "task_plan_validation_failed"
                            if is_task_plan_validation_failure
                            else "provider_failed"
                        ),
                        provider_result=(
                            conversation.provider_result
                            if conversation is not None
                            else None
                        ),
                        provider=None if conversation is not None else planner_provider,
                    )
                    memory_evidence = (
                        planner_memory_evidence(conversation.planner_input)
                        if conversation is not None
                        else exc.memory_evidence
                    )
                    llm_fallback.update(memory_evidence)
                    if is_task_plan_validation_failure:
                        llm_fallback["originalOutcomeType"] = "task_plan"
                        llm_fallback["validationResult"] = "failed"
                        llm_fallback["errorCode"] = "LLM_TASK_PLAN_VALIDATION_FAILED"
                    else:
                        llm_fallback["errorCode"] = "LLM_PLANNER_FAILED"
                    llm_fallback["errorSummary"] = _safe_planner_error_summary(str(exc))
            else:
                llm_fallback = llm_planner_fallback_metadata(
                    "provider_unavailable" if get_settings().llm_planner_enabled else "disabled",
                    provider=planner_provider,
                )
        except PlannerProviderError as exc:
            llm_fallback = {
                "attemptedPlanner": "llm_v1",
                "reason": "invalid_provider",
                "providerId": exc.provider_id or "unknown",
                "plannerSource": "fallback",
                "status": "failed",
                "errorCode": exc.code,
                "errorSummary": exc.summary,
            }

    if not decision.allows_rule_fallback:
        reply = _friendly_chat_fallback_reply(llm_fallback) if _is_pure_chat_request(content) else boundary_reply(decision)
        _create_orchestrator_boundary_message(db, message, reply)
        return []
    if decision.request_type == "review" and routed_role == "orchestrator":
        return _create_direct_assignment_tasks(db, message, "review", existing_tasks=existing_tasks)

    if routed_role in {"frontend", "backend", "qa", "review"}:
        assignment = _resolve_direct_custom_assignment(db, message, content, parsed)
        tasks = _create_direct_assignment_tasks(
            db,
            message,
            routed_role,
            existing_tasks=existing_tasks,
            demo_selected=demo_selected,
        )
        if assignment is not None:
            profile, target_id = assignment
            for task in tasks:
                plan = json.loads(task.plan_json)
                plan.update({"agentProfileId": profile.id, "agentProfileDisplayName": profile.display_name, "agentMentionAlias": profile.mention_alias})
                context = json.loads(message.context_json)
                if context.get("_botMode") == "direct" and "nativeSession" in context:
                    plan["nativeSession"] = context["nativeSession"]
                    if context.get("liveInput") is True:
                        plan["liveInput"] = True
                if profile.tool_policy == "claude_read_only":
                    from app.target_registry import get_target_for_workspace

                    selected_target = get_target_for_workspace(db, session.workspace_id, target_id)
                    plan.update({"targetId": selected_target.target_id,
                                 "safeTarget": _primary_allowed_path(selected_target), "readOnly": True})
                task.plan_json = json.dumps(plan)
                db.add(task)
            db.commit()
        return tasks

    if routed_role == "orchestrator" and llm_fallback is not None and _is_pure_chat_request(content):
        _create_orchestrator_boundary_message(
            db,
            message,
            _friendly_chat_fallback_reply(llm_fallback),
        )
        return []

    contract_intent = parse_app_contract_intent(content)
    bounded_intent = parse_frontend_intent(content)
    if (
        not active_tasks
        and _has_active_external_targets(db, message)
        and bounded_intent is None
    ):
        external_fallback_tasks = _create_external_fallback_tasks_for_request(
            db,
            message,
            content,
            llm_fallback=llm_fallback,
        )
        if external_fallback_tasks:
            return external_fallback_tasks

    if contract_intent is not None and not active_tasks:
        return _create_contract_first_plan(
            db,
            message,
            contract_intent,
            llm_fallback=llm_fallback,
        )
    if contract_intent is not None and active_tasks:
        return []

    if _is_explicit_platform_mode_request(content) and not active_tasks:
        return _create_platform_maintenance_task(
            db,
            message,
            llm_fallback=llm_fallback,
        )

    if bounded_intent is not None and active_tasks:
        return _create_dynamic_frontend_tasks(
            db,
            message,
            bounded_intent,
            existing_tasks=active_tasks,
            auto_start=True,
        )

    if active_tasks:
        return []

    login_creation = parse_frontend_intent(content, include_login_creation=True)
    if login_creation is None or login_creation.target != "login_page":
        if bounded_intent is None:
            external_fallback_tasks = _create_external_fallback_tasks_for_request(
                db,
                message,
                content,
                llm_fallback=llm_fallback,
            )
            if external_fallback_tasks:
                return external_fallback_tasks
            if _is_safe_demo_frontend_request(content):
                return _create_orchestrator_demo_frontend_task(
                    db,
                    message,
                    llm_fallback=llm_fallback,
                )
            _create_orchestrator_boundary_message(
                db,
                message,
                _unsupported_or_unregistered_target_reply(llm_fallback),
            )
            return []
        return _create_dynamic_frontend_tasks(
            db,
            message,
            bounded_intent,
            auto_start=True,
            llm_fallback=llm_fallback,
        )

    return _create_login_page_plan(db, message, llm_fallback=llm_fallback)
