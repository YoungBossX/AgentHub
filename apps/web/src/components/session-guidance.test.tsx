import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import type { ChatMessage, SessionTask, TaskRun } from "@/lib/api"
import { SessionGuidance, sessionGuidance } from "./session-guidance"
import { sampleDiffArtifact } from "./__fixtures__/sample-diff"
import { samplePreviewArtifact } from "./__fixtures__/sample-preview"
import { sampleReviewArtifact } from "./__fixtures__/sample-review"

afterEach(cleanup)
const message = { id: "m", senderType: "user" } as ChatMessage
const task = (state: string, planJson = {}): SessionTask => ({ id: "t", createdByMessageId: "m", title: "修复表单", createdAt: "2026-10-15T00:00:00Z", status: state, planJson, taskRuns: [], dependsOnTaskIds: [] } as unknown as SessionTask)
const run = (state: string, sessionQueue?: TaskRun["sessionQueue"]): TaskRun => ({
  id: "r", taskId: "t", sessionId: "s", agentId: "frontend", adapterType: "scripted_mock",
  adapterRunId: null, state, startedAt: null, endedAt: null, worktreePath: "demo",
  baseRef: null, headRef: null, errorCode: null, errorMessage: null, metricsJson: {}, sessionQueue,
  createdAt: "2026-10-15T00:00:00Z", updatedAt: "2026-10-15T00:00:00Z",
})
it.each(["queued", "pending", "waiting_approval", "blocked", "failed", "interrupted", "collecting_diff", "streaming"])("routes %s to existing task controls without executing", state => {
  const onNavigate = vi.fn()
  const current = { ...task(state), taskRuns: [{ ...run(state), errorMessage: "需要处理的实际原因" }] }
  render(<SessionGuidance tasks={[current]} artifacts={[]} messages={[message]} onNavigate={onNavigate} />)
  expect(onNavigate).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole("button", { name: sessionGuidance([current], [], [message]).action }))
  expect(onNavigate).toHaveBeenCalledWith("process", "t")
  if (state === "queued") expect(screen.getByText(/排队中/)).toBeTruthy()
  if (state === "waiting_approval") expect(screen.getByText(/等待确认/)).toBeTruthy()
})
it.each([
  ["running", "正在准备执行"],
  ["waiting_lock", "等待目标写锁"],
  ["queued", "排队中"],
])("uses queue state %s while the adapter has not started", (state, phase) => {
  const current = { ...task("queued"), taskRuns: [run("queued", { state, waitReason: "等待工作树" })] }
  const guide = sessionGuidance([current], [], [message])
  expect(guide.phase).toBe(phase)
  expect(guide.next).not.toContain("开始运行")
  if (state !== "running") expect(guide.detail).toBe("等待工作树")
})
it("points to the preview control only for the current built-in demo diff", () => {
  const current = { ...task("completed"), taskRuns: [run("completed", { targetId: "demo-frontend" })] }
  const diff = { id: "diff", kind: "diff", taskRunId: "r", taskTitle: current.title, artifact: sampleDiffArtifact } as const
  const preview = { id: "preview", kind: "preview", taskRunId: "r", taskTitle: current.title, artifact: samplePreviewArtifact } as const
  expect(sessionGuidance([current], [diff], [message]).next).toContain("启动预览")
  expect(sessionGuidance([current], [diff, preview], [message]).next).not.toContain("启动预览")
  expect(sessionGuidance([current], [{ ...diff, taskRunId: "old" }], [message]).next).not.toContain("启动预览")
  expect(sessionGuidance([current], [], [message]).next).not.toContain("启动预览")
})
it("separates execution completion from acceptance and ignores historical report success", () => {
  const current = { ...task("completed"), taskRuns: [run("completed")] }
  const guide = sessionGuidance([current], [{ kind: "review", id: "review:old", artifact: sampleReviewArtifact, taskRunId: "old", taskTitle: "old" }], [message])
  expect(guide.phase).toContain("待核对结果")
  expect(guide.detail).toContain("不等于功能验收通过")
})
it("shows actual dependency blocking and focuses the current message group", () => {
  const old = { ...task("failed"), id: "old", createdByMessageId: "old-message" }
  const current = task("waiting_dependency", { scheduler: { state: "waiting_dependency", reason: "等待后端接口完成" } })
  const guide = sessionGuidance([old, current], [], [message])
  expect(guide.phase).toBe("等待前置任务")
  expect(guide.detail).toBe("等待后端接口完成")
})
it("explains a rejected planning budget without claiming a plan or execution", () => {
  const guide = sessionGuidance([], [], [message, { id: "reply", senderType: "orchestrator", contextBudget: { status: "rejected" } } as ChatMessage])
  expect(guide.phase).toBe("上下文超限")
  expect(guide.view).toBe("conversation")
})
