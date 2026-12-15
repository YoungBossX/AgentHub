"""Bounded, atomic coordination for explicitly selected execution roles."""

import json

from sqlmodel import Session as DbSession

from app.agent_profiles import profile_for_draft
from app.agent_selection_policy import AgentSelectionError, validate_agent_selection
from app.custom_agents import CustomAgentError, require_custom_agent
from app.group_planner import apply_native_group_plan
from app.llm_planner import LLMPlannerError
from app.models import Message, Task
from app.plan_validator import PlanValidationError, validate_task_graph
from app.planning_intents import (
    MentionParseError, ParsedMentions, _demo_backend_target_exists,
    _is_explicit_platform_mode_request, _is_safe_demo_frontend_request,
    _primary_allowed_path, _session_for_message,
    parse_frontend_intent,
)
from app.planning_tasks import _create_direct_assignment_tasks, _enabled_agent_or_raise
from app.repositories import create_session_message
from app.target_registry import (
    DEMO_BACKEND_TARGET_ID, DEMO_FRONTEND_TARGET_ID, TargetRegistryError,
    get_target_for_workspace,
)
from app.task_graph_builder import TaskGraphTaskSpec, task_graph_metadata, task_key


GROUP_PLANNER = "explicit_group_v1"


class GroupPlanUnavailableError(ValueError):
    """A required native plan was unavailable; detached tasks must not persist."""


def create_explicit_group_tasks(
    db: DbSession,
    message: Message,
    parsed: ParsedMentions,
    *,
    existing_tasks: list[Task],
    require_native_plan: bool = False,
) -> list[Task]:
    session = _session_for_message(db, message)
    coordinator = _enabled_agent_or_raise(db, "orchestrator")
    context = json.loads(message.context_json)
    execution = context.get("groupExecution", "automatic")
    if not isinstance(execution, str) or execution not in {"automatic", "manual"}:
        raise MentionParseError("groupExecution must be automatic or manual.")
    if _is_explicit_platform_mode_request(message.content_md):
        raise MentionParseError("Group assignments do not allow platform maintenance; use a separate approved task.")

    writers = [r for r in parsed.recipients if r[0] in {"frontend", "backend"}]
    reviewers = [r for r in parsed.recipients if r[0] in {"qa", "review"}]
    targets = {}
    writer_targets = {}
    try:
        # Resolve every target before calling factories which may emit boundary replies.
        project = None
        if session.session_type == "project":
            from app.managed_projects import project_target

            try:
                project = project_target(db, session)
            except ValueError as exc:
                raise MentionParseError("当前项目目录已失效，请重新选择项目。") from exc
        for role, _ in writers:
            if project and project.type != role:
                raise MentionParseError("本组只能使用已绑定当前项目的编码 Bot。")
            target_id = (
                session.active_frontend_target_id or DEMO_FRONTEND_TARGET_ID
                if role == "frontend" else
                session.active_backend_target_id or DEMO_BACKEND_TARGET_ID
            )
            target = get_target_for_workspace(db, session.workspace_id, target_id)
            if target.requires_platform_mode or target.requires_approval or not target.allows_agent(role):
                raise MentionParseError(f"Group Agent {role} cannot use target {target_id}.")
            if role == "frontend" and target_id == DEMO_FRONTEND_TARGET_ID and not _is_safe_demo_frontend_request(message.content_md):
                raise MentionParseError("Bound the group frontend assignment to the demo app UI.")
            if role == "backend" and target_id == DEMO_BACKEND_TARGET_ID and not _demo_backend_target_exists():
                raise MentionParseError("Group backend assignment needs a safe demo backend target.")
            writer_targets[role] = target
            targets[target_id] = target
        review_targets = list(writer_targets.values())
        if reviewers and not review_targets:
            target_id = session.active_frontend_target_id or session.active_backend_target_id or DEMO_FRONTEND_TARGET_ID
            review_targets = [get_target_for_workspace(db, session.workspace_id, target_id)]
        for target in review_targets:
            if target.requires_platform_mode or target.requires_approval:
                raise MentionParseError("Group review cannot use an unapproved platform target.")
            targets[target.target_id] = target

        profiles = {
            pid: require_custom_agent(db, session.workspace_id, pid)
            for _, pid in parsed.recipients if pid
        }
        interactive = context.get("interactiveGroup") is True
        if interactive and (execution != "automatic" or not any(
            pid and profiles[pid].adapter_type in ("codex", "claude_code") for _, pid in writers
        )):
            raise MentionParseError("动态协作需要自动执行和至少一个自定义编码 Bot。")
        parallel = context.get("parallelGroup") is True
        if parallel:
            from app.execution_worktrees import BUILTIN_WRITE_TARGETS, parallel_baseline
            if execution != "automatic" or len(writers) < 2 or any(
                not pid or profiles[pid].adapter_type not in {"codex", "claude_code"}
                or writer_targets[role].target_id not in BUILTIN_WRITE_TARGETS for role, pid in writers
            ):
                raise MentionParseError("并行开发需要自动执行和至少两个内置 Demo 编码 Bot。")
            from app.validation_policy import resolve_backend_settings

            if resolve_backend_settings()["backend"] != "native":
                raise MentionParseError("并行开发暂仅支持原生联合验证，请先检查验证后端。")
            base = parallel_baseline(session)
        tasks = []
        write_ids = []
        previous = existing_tasks[-1].id if existing_tasks else None
        upstream = previous
        assignments = [(role, pid, writer_targets[role]) for role, pid in writers]
        assignments.extend((role, pid, target) for role, pid in reviewers for target in review_targets)
        if len(assignments) > 6:
            raise MentionParseError("一次协作最多生成 6 个任务，请减少成员或拆分请求。")
        for role, pid, target in assignments:
            is_writer = role in writer_targets
            if not target.allows_agent(role):
                raise MentionParseError(f"Group Agent {role} cannot use target {target.target_id}.")
            task = _create_direct_assignment_tasks(
                db, message, role, existing_tasks=[*existing_tasks, *tasks], persist=False,
            )[0]
            plan = json.loads(task.plan_json)
            if is_writer and plan.get("targetId") != target.target_id:
                raise MentionParseError("Group task factory did not preserve the selected target.")
            if is_writer and target.target_id.startswith("external-"):
                # Factory file hints include manifests even for src-only targets.
                # Keep only permitted hints; execution retains the target policy.
                plan["files"] = [path for path in plan.get("files", []) if target.permits_path(path)]
            if role == "frontend" and target.target_id == DEMO_FRONTEND_TARGET_ID:
                intent = parse_frontend_intent(message.content_md, include_login_creation=True)
                if intent is not None:
                    plan.update({"target": intent.target, "targetText": intent.target_text})
            if not is_writer:
                plan.update({
                    "targetId": target.target_id, "safeTarget": _primary_allowed_path(target),
                    "target": "explicit_group_review", "readOnly": True,
                    "allowedPaths": list(target.allowed_paths), "deniedPaths": list(target.denied_paths),
                    "files": [],
                })
                task.title += f" [{target.name}]"
            plan.update({"planner": GROUP_PLANNER, "plannerSource": "deterministic", "routing": "multiple_mentions", "autoStart": execution == "automatic"})
            profile = profiles.get(pid)
            if profile is not None:
                plan.update({"agentProfileId": profile.id, "agentProfileDisplayName": profile.display_name, "agentMentionAlias": profile.mention_alias})
            task.plan_json = json.dumps(plan, separators=(",", ":"))
            dependencies = list(write_ids) if not is_writer else []
            predecessor = upstream if parallel and is_writer else previous
            if predecessor and predecessor not in dependencies:
                dependencies.append(predecessor)
            task.depends_on_task_ids = json.dumps(dependencies, separators=(",", ":"))
            agent = _enabled_agent_or_raise(db, "qa" if role == "review" else role)
            validate_agent_selection(db, task, agent, selected_profile=profile_for_draft(profile) if profile else None)
            tasks.append(task)
            previous = task.id
            if is_writer:
                write_ids.append(task.id)

        try:
            native = apply_native_group_plan(db, message, session, tasks, targets)
        except LLMPlannerError as exc:
            if require_native_plan:
                raise GroupPlanUnavailableError("A valid group Planner result is required.") from exc
            raise
        if require_native_plan and native is None:
            raise GroupPlanUnavailableError("A group Planner must resolve this request before task creation.")
        from app.group_summaries import STATE_KEY, SUMMARY_SCHEMA, deterministic_summary_policy

        summary_policy = native.pop("_summaryPolicy") if native else deterministic_summary_policy(db, session, coordinator)
        summary_policy.update({"agentId": coordinator.id, "workspaceId": session.workspace_id,
                               "displayName": (summary_policy.get("selection") or {}).get("displayName") or coordinator.name})
        # Revalidate all execution selections and target bindings after the call.
        db.expire_all()
        db.refresh(coordinator)
        if not coordinator.enabled:
            raise MentionParseError("Group coordinator was disabled during planning.")
        for profile in profiles.values():
            db.refresh(profile)
            require_custom_agent(db, session.workspace_id, profile.id)
        for task in tasks:
            plan = json.loads(task.plan_json)
            role = plan["assignedRole"]
            target = get_target_for_workspace(db, session.workspace_id, plan["targetId"])
            if target != targets[target.target_id]:
                raise MentionParseError("Group target policy changed during planning.")
            agent = _enabled_agent_or_raise(db, "qa" if role == "review" else role)
            db.refresh(agent)
            if not agent.enabled:
                raise MentionParseError("Group execution Agent was disabled during planning.")
            profile = profiles.get(plan.get("agentProfileId"))
            if profile and (role not in profile_for_draft(profile).supported_roles or profile.mention_alias != plan["agentMentionAlias"]):
                raise MentionParseError("Bot 配置在规划期间发生了变化，请重新发送。")
            validate_agent_selection(db, task, agent, selected_profile=profile_for_draft(profile) if profile else None)

        if parallel and any(set(json.loads(t.depends_on_task_ids)).intersection(write_ids)
                            for t in tasks if t.id in write_ids):
            raise MentionParseError("规划器要求写任务按依赖执行，请关闭并行开发后重试。")
        specs = []
        keys = {}
        for index, task in enumerate(tasks):
            plan = json.loads(task.plan_json)
            role = plan["assignedRole"]
            spec = TaskGraphTaskSpec(
                title=task.title, intent_type=task.intent_type, role="qa" if role == "review" else role,
                priority=task.priority, plan={**plan, "dependsOn": [keys[dep] for dep in json.loads(task.depends_on_task_ids) if dep in keys]},
                expected_artifact_types=plan["expectedArtifactTypes"],
            )
            keys[task.id] = task_key(index, spec)
            specs.append(spec)
        validate_task_graph(specs, allowed_targets=targets, max_tasks=6)
        graph = task_graph_metadata(goal=message.content_md, intent="explicit_group", planner=GROUP_PLANNER, task_specs=specs)
        for node, task in zip(graph["tasks"], tasks):
            plan = json.loads(task.plan_json)
            node["assignedAgentRole"] = plan["assignedRole"]
            if plan.get("agentProfileId"):
                node.update(agentProfileId=plan["agentProfileId"], agentMentionAlias=plan["agentMentionAlias"])
        participants = [
            {"role": role, "profileId": pid,
             "mentionAlias": profiles[pid].mention_alias if pid else role,
             "displayName": profiles[pid].display_name if pid else _enabled_agent_or_raise(db, "qa" if role == "review" else role).name}
            for role, pid in parsed.recipients
        ]
        group = {"id": message.id, "participants": participants, "coordinationSource": native["plannerSource"] if native else "deterministic", "execution": execution}
        reply_id = Message(session_id=message.session_id, sender_type="orchestrator", content_md="").id
        dialogue = {}
        if parallel:
            group["parallel"] = {"writers": write_ids, "base": base, "joinId": write_ids[-1]}
        if interactive:
            from app.worker_dialogue import KEY

            group["dialogue"] = True
            dialogue[KEY] = {"revision": 0, "messages": [], "waiting": {}, "stopped": False}
        group["coordinatorMessageId"] = reply_id
        if native:
            group["plannerEvidence"] = native
        for index, task in enumerate(tasks):
            plan = json.loads(task.plan_json)
            if parallel and task.id in write_ids:
                plan.update(executionMode="isolated_write", parallelGroup=message.id)
            plan.update({"taskGraph": graph, "taskKey": task_key(index, specs[index]), "groupAssignment": group})
            task.plan_json = json.dumps(plan, separators=(",", ":"))
            db.add(task)
        labels = "、".join(f"{item['displayName']} (@{item['mentionAlias']})" for item in participants if item["role"] != "orchestrator")
        coordination = f"原生 Planner 已完成规划：{native['rationale']}" if native else "使用确定性协调"
        execution_hint = (
            "就绪任务将自动启动；失败、中断或审批阻塞时暂停后续任务，重试成功后继续。"
            if execution == "automatic" else "请依次启动就绪任务。"
        )
        arrangement = "写任务依次执行，评审等待全部写任务完成，并分别绑定对应目标。"
        if parallel:
            arrangement = "独立工作树并行开发，受执行容量限制。合并验证通过后才启动评审。"
        reply = Message(
            id=reply_id,
            session_id=message.session_id, sender_type="orchestrator", sender_id=coordinator.id,
            message_kind="plan", parent_message_id=message.id,
            content_md=f"已为 {labels} 创建 {len(tasks)} 个任务。{coordination}。{arrangement}{execution_hint}",
            context_json=json.dumps({**dialogue, STATE_KEY: {"schemaVersion": SUMMARY_SCHEMA, "taskIds": [task.id for task in tasks],
                "policy": summary_policy, "execution": execution, "status": "waiting"}}, ensure_ascii=False),
        )
        # The repository commits tasks and coordinator reply in the same transaction.
        create_session_message(db, session, reply)
        for task in tasks:
            db.refresh(task)
        return tasks
    except (CustomAgentError, AgentSelectionError, TargetRegistryError, PlanValidationError, LLMPlannerError) as exc:
        db.rollback()
        raise MentionParseError(str(exc)) from exc
    except Exception:
        db.rollback()
        raise
