import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import type { SessionTask, TaskRun } from "@/lib/api"
import type { ArtifactPanelItem } from "./preview-card"
import { BotMonitor } from "./bot-monitor"
import { observeTasks } from "./bot-observation"
import { visualEvent } from "./session-event-timeline"

afterEach(cleanup)
const stamp = "2026-12-14T11:04:00Z"

function run(taskId: string, id: string, state = "streaming"): TaskRun {
  return { id, taskId, state, sessionId: "s", agentId: "shared", adapterType: "codex",
    adapterRunId: null, startedAt: stamp, endedAt: null, createdAt: stamp, updatedAt: stamp,
    baseRef: null, headRef: null, worktreePath: "PRIVATE_WORKTREE", errorCode: null, errorMessage: "PRIVATE_ERROR",
    metricsJson: { agentSelection: { targetId: "demo-frontend" }, private: "PRIVATE_METRICS" } }
}
function task(id: string, alias: string, runs: TaskRun[] = []): SessionTask {
  return {
    id, sessionId: "s", title: "任务 " + id, priority: 1, assignedAgentId: "shared", assignedAgentRole: "frontend",
    status: "pending", taskRuns: runs, createdByMessageId: "req1", createdAt: stamp, updatedAt: stamp,
    intentType: "frontend_change", dependsOnTaskIds: [], planJson: {
      agentProfileId: "profile-" + alias, agentProfileDisplayName: "开发", agentMentionAlias: alias,
    },
  }
}
function diff(id: string): ArtifactPanelItem {
  return { taskRunId: id, id: "item-" + id, kind: "diff", taskTitle: "任务",
    artifact: { id, artifactId: id, taskRunId: id, status: "ready", title: "代码", artifactType: "diff",
      patchText: "PRIVATE_PATCH", changedFiles: ["component.tsx"], baseRef: "old", headRef: "new",
      stats: { filesChanged: 1, additions: 1, deletions: 0, files: [] } } }
}
function event(taskRunId: string, eventType: string, sessionId = "s", second = 0) {
  return visualEvent({ id: taskRunId + eventType, eventType, taskRunId, payload: { value: "PRIVATE_DELTA" },
    createdAt: stamp.replace("00Z", "0" + second + "Z") }, sessionId)!
}
function props(tasks: SessionTask[]) {
  return { tasks, sessionId: "s", agents: [], artifacts: [], events: [], onTask: vi.fn(), onDiff: vi.fn() }
}

it("keeps same-name profiles apart, groups repeated assignments and follows the frozen profile over a changed plan", () => {
  const a = run("a", "run-a")
  a.metricsJson = { agentSelection: { customProfile: { id: "profile-alpha", displayName: "开发", mentionAlias: "alpha" } } }
  const p = props([task("a", "beta", [a]), task("b", "beta"), task("c", "alpha")])
  render(<BotMonitor {...p} />)
  expect(screen.getAllByRole("article")).toHaveLength(2)
  const alpha = within(screen.getByRole("article", { name: "开发 @alpha" }))
  expect(alpha.getByText("任务 a")).toBeTruthy()
  expect(alpha.getByText("任务 c")).toBeTruthy()
  expect(alpha.queryByText("任务 b")).toBeNull()
  fireEvent.click(alpha.getAllByRole("button", { name: "查看任务" })[0])
  expect(p.onTask).toHaveBeenCalledWith("a")
})

it("drops stale attempt and other session evidence, scopes ready Diffs and never renders raw output", () => {
  const old = run("a", "old", "completed")
  const fresh = run("a", "new", "queued")
  const p = props([task("a", "alpha", [old]), { ...task("other", "hidden"), sessionId: "elsewhere" }])
  const events = [event("old", "completed"), event("new", "error", "elsewhere"), event("new", "message.delta")]
  const view = render(<BotMonitor {...p} artifacts={[diff("old")]} events={events} />)
  expect(screen.getByText("运行完成")).toBeTruthy()
  const next = { ...p, tasks: [{ ...task("a", "alpha", [old, fresh]), planJson: { scheduler: { state: "ready" } } }], events }
  view.rerender(<BotMonitor {...next} artifacts={[diff("old")]} />)
  expect(screen.queryByText("运行完成")).toBeNull()
  expect(screen.queryByText("运行错误")).toBeNull()
  expect(screen.getByText("排队中")).toBeTruthy()
  expect(screen.getByText("Agent 输出更新")).toBeTruthy()
  expect(screen.queryByText("查看 Diff")).toBeNull()
  view.rerender(<BotMonitor {...next} artifacts={[diff("old"), diff("new")]} />)
  fireEvent.click(screen.getByText("查看 Diff"))
  expect(p.onDiff).toHaveBeenCalledWith("item-new")
  expect(view.container.textContent).not.toContain("PRIVATE")
  expect(visualEvent({ ...events[0], sessionId: "other" }, "s")).toBeNull()
})

it("limits events per current run, deduplicates replay and orders by event time", () => {
  const update = event("r", "message.delta", "s", 3)
  render(<BotMonitor {...props([task("a", "alpha", [run("a", "r")])])} events={[
    update, event("r", "task.heartbeat", "s", 2), update, event("r", "queued"), event("r", "run.claimed", "s", 1),
  ]} />)
  const list = screen.getByRole("list", { name: "本次运行最近事件" })
  expect(within(list).getAllByRole("listitem").map(li => li.querySelector("span")?.textContent))
    .toEqual(["Agent 输出更新", "执行心跳", "任务已派发"])
})

it("separates approval, dependency wait, worker pause, invalid attribution and scripted fallback", () => {
  const pause = { ...run("d", "paused", "interrupted"), errorCode: "WORKER_WAITING" }
  const fake = { ...run("e", "mock", "completed"), adapterType: "scripted_mock", metricsJson: { fallbackFromRunId: "before" } }
  const rows = observeTasks("s", [
    task("a", "one", [run("a", "approval", "waiting_approval")]),
    { ...task("b", "two"), planJson: { scheduler: { state: "waiting_dependency" } } },
    task("c", "three", [run("alien", "bad")]), task("d", "four", [pause]), task("e", "five", [fake]),
    { ...task("hidden", "alien"), sessionId: "other" },
  ], [], [diff("bad")])
  expect(rows.map(r => r.label)).toEqual(["等待审批", "等待依赖", "运行归属异常", "协作暂停", "已完成"])
  expect(rows[2].diff).toBeUndefined()
  expect(rows[4].adapter).toBe("脚本兜底")
})

it("distinguishes plan decisions before a run and prioritizes active work over older tasks", async () => {
  const plans = ["pending_review", "clarification_needed", "rejected"].map((state, index) => {
    const t = task(String(index), "alpha")
    return { ...t, status: index ? "blocked" : "pending", planJson: { ...t.planJson, pmoDecision: { state } } }
  })
  render(<BotMonitor {...props([...plans, task("a", "alpha", [run("a", "r")])])} />)
  expect(screen.getByText("输出中")).toBeTruthy()
  expect(screen.getByText("计划待审")).toBeTruthy()
  expect(screen.getByText("待澄清")).toBeTruthy()
  expect(screen.queryByText("计划已拒绝")).toBeNull()
  fireEvent.click(screen.getByText("其余 1 项任务"))
  expect(await screen.findByText("计划已拒绝")).toBeTruthy()
})

it("combines request, status and focus filters and preserves them while switching tabs", () => {
  const p = props([task("a", "alpha", [run("a", "r")]), { ...task("b", "beta"), createdByMessageId: "req2" }])
  const view = render(<BotMonitor {...p} />)
  fireEvent.click(screen.getByRole("button", { name: "关注 开发 @beta" }))
  fireEvent.click(screen.getByLabelText("只看关注"))
  expect(screen.queryByText("任务 a")).toBeNull()
  view.rerender(<BotMonitor {...p} visible={false} />)
  view.rerender(<BotMonitor {...p} />)
  expect(screen.getAllByRole("article")).toHaveLength(1)
  fireEvent.change(screen.getByLabelText("按请求筛选"), { target: { value: "req1" } })
  fireEvent.click(screen.getByText("清除筛选"))
  fireEvent.click(screen.getByRole("button", { name: "执行中 1" }))
  expect(screen.getByText("任务 a")).toBeTruthy()
  expect(screen.queryByText("任务 b")).toBeNull()
})
