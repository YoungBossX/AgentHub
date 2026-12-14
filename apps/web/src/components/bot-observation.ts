import type { AgentContact, SessionTask, TaskRun } from "@/lib/api"
import { compareApiTimestamps } from "@/lib/date-format"
import type { ArtifactPanelItem } from "./preview-card"
import type { SessionVisualEvent } from "./session-event-timeline"
import { pmoDecisionFromPlan, schedulerMeta } from "./task-card-data"

export const filters = { all: "全部任务", live: "执行中", waiting: "等待中", attention: "需处理", ended: "已结束" }
export type Filter = keyof typeof filters
type Phase = Exclude<Filter, "all">
type Status = { phase: Phase; label: string }
const running = new Map(Object.entries({
  active: "运行中", running: "运行中", streaming: "输出中", applying_changes: "应用变更",
  collecting_diff: "收集 Diff", starting_preview: "启动预览",
}))
const waiting = new Map(Object.entries({
  created: "已创建", queued: "排队中", pending: "待执行", ready: "准备就绪",
  waiting_dependency: "等待依赖", waiting_target_lock: "等待目标锁", waiting_lock: "等待锁",
}))
const attention = new Map(Object.entries({
  blocked: "受阻", interrupted: "已中断", failed: "失败", retryable: "可重试", fallback_available: "可兜底",
}))
const adapters = new Map(Object.entries({ codex: "Codex", claude_code: "Claude Code", scripted_mock: "脚本模拟" }))
const text = (value: unknown) => typeof value === "string" && value.trim() ? value.trim() : undefined
const object = (value: unknown) => value && typeof value === "object" ? value as Record<string, unknown> : {}

function taskStatus(task: SessionTask, run: TaskRun | undefined): Status {
  if (run?.state === "interrupted" && run.errorCode === "WORKER_WAITING") return { phase: "attention", label: "协作暂停" }
  const state = run?.state ?? task.status
  if (state === "completed" || state === "cancelled") return { phase: "ended", label: state === "completed" ? "已完成" : "已取消" }
  if (!run) {
    const decision = pmoDecisionFromPlan(task)?.state
    if (decision === "pending_review") return { phase: "attention", label: "计划待审" }
    if (decision === "clarification_needed") return { phase: "attention", label: "待澄清" }
    if (decision === "rejected") return { phase: "attention", label: "计划已拒绝" }
  }
  if (attention.has(state)) return { phase: "attention", label: attention.get(state)! }
  if (state === "waiting_approval") {
    return { phase: "attention", label: "等待审批" }
  }
  if (run && running.has(state)) return { phase: "live", label: running.get(state)! }
  const scheduler = text(schedulerMeta(task)?.state) ?? ""
  if (scheduler === "blocked") return { phase: "attention", label: "受阻" }
  const reason = scheduler.startsWith("waiting_") || !run ? waiting.get(scheduler) : undefined
  return { phase: "waiting", label: reason ?? waiting.get(state) ?? "等待状态更新" }
}

export function observeTasks(sessionId: string, tasks: SessionTask[], agents: AgentContact[], artifacts: ArtifactPanelItem[]) {
  const contacts = new Map(agents.map(a => [a.id, a]))
  const diffs = new Map<string, string>()
  for (const item of artifacts) {
    if (item.kind === "diff" && item.taskRunId === item.artifact.taskRunId &&
        item.artifact.status === "ready" && item.artifact.patchText.trim() && item.artifact.changedFiles.length) {
      diffs.set(item.taskRunId, item.id)
    }
  }
  return tasks.filter(t => t.sessionId === sessionId).map(task => {
    // Never walk back to a prior success if the newest attempt cannot be attributed.
    const last = task.taskRuns.at(-1)
    const run = last?.sessionId === sessionId && last.taskId === task.id ? last : undefined
    const selection = object(run?.metricsJson.agentSelection)
    const profile = object(selection.customProfile)
    const planned = text(task.planJson.agentProfileId)
    const profileId = text(profile.id) ?? planned
    const executor = run?.agentId ?? task.assignedAgentId
    const id = profileId ?? executor
    const contact = id ? contacts.get(id) : undefined
    const usePlan = profileId === planned
    const name = !id ? "未分配" : text(profile.displayName) ?? (usePlan ? text(task.planJson.agentProfileDisplayName) : undefined)
      ?? contact?.displayName ?? (profileId ? "自定义 Bot" : task.assignedAgentRole ?? "未分配")
    const alias = text(profile.mentionAlias) ?? (usePlan ? text(task.planJson.agentMentionAlias) : undefined) ?? contact?.mentionAlias
    const target = text(selection.targetId) ?? text(task.planJson.targetId) ?? task.planReviewMetadata?.targetId
      ?? text(task.planJson.frontendTargetId) ?? text(task.planJson.backendTargetId)
    const adapter = run?.adapterType === "scripted_mock" && run.metricsJson.fallbackFromRunId
      ? "脚本兜底" : run ? adapters.get(run.adapterType) ?? "其他执行器" : null
    const isolation = object(run?.metricsJson.executionWorktree).mode === "isolated_write" ? "隔离写入"
      : object(run?.metricsJson.executionIsolationFallback).reason ? "回退串行" : null
    const status: Status = last && !run ? { phase: "attention", label: "运行归属异常" } : taskStatus(task, run)
    return {
      bot: { key: profileId ? "profile:" + profileId : executor ? "agent:" + executor : "unassigned",
        id, name, alias },
      taskId: task.id, title: task.title, request: task.createdByMessageId, target, adapter, isolation,
      ...status, attempt: task.taskRuns.length, runId: run?.id, updated: run?.updatedAt ?? task.updatedAt,
      diff: run ? diffs.get(run.id) : undefined,
    }
  })
}

export type Observation = ReturnType<typeof observeTasks>[number]

export function recentEvents(sessionId: string, events: SessionVisualEvent[]) {
  const byRun = new Map<string, SessionVisualEvent[]>()
  const seen = new Set<string>()
  for (const event of events) {
    if (event.sessionId !== sessionId || seen.has(event.id)) continue
    seen.add(event.id)
    const list = byRun.get(event.taskRunId) ?? []
    list.push(event)
    byRun.set(event.taskRunId, list)
  }
  for (const list of byRun.values()) list.sort((a, b) => compareApiTimestamps(b.createdAt, a.createdAt))
  return byRun
}
