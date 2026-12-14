import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import type { SessionTask } from "@/lib/api"
import { TaskCardList } from "./task-card-list"

afterEach(cleanup)

const task: SessionTask = {
  id: "task-a", sessionId: "session-a", createdByMessageId: "group-a", title: "改善菜单",
  intentType: "frontend_change", priority: 1, status: "pending", taskRuns: [],
  planJson: { planner: "explicit_group_v1", groupAssignment: { execution: "automatic", id: "group-a", coordinatorMessageId: "plan-a" } },
  dependsOnTaskIds: [], assignedAgentId: null, assignedAgentRole: "frontend",
  createdAt: "2026-12-13T10:00:00Z", updatedAt: "2026-12-13T10:00:00Z",
}
const event = { taskId: task.id, runId: "run-1", eventId: "evt-2", sequence: 2,
  eventType: "run.claimed", createdAt: task.createdAt, state: null }
const page = {
  sessionId: "session-a", groupId: "group-a", coordinatorMessageId: "plan-a", execution: "automatic",
  tasks: [{ taskId: task.id, role: "frontend", status: "running", latestRunId: "run-1",
    latestRunState: "waiting_approval", attention: "approval" }],
  events: [event], nextBefore: "evt-2",
}
const button = (name: string) => screen.getByRole("button", { name })
const open = () => fireEvent.click(button("协作记录"))
const url = "http://localhost:8000"

it("opens one timeline per bound group and never requests ordinary or hidden cards", () => {
  const fetcher = vi.fn()
  const props = { backendUrl: url, fetcher, tasks: [task, { ...task, id: "task-b" }] }
  const view = render(<TaskCardList {...props} showGroupHistory={false} />)
  expect(screen.queryByText("协作记录")).toBeNull()
  view.rerender(<TaskCardList {...props} tasks={[{ ...task, createdByMessageId: "not-bound" }]} />)
  expect(screen.queryByText("协作记录")).toBeNull()
  view.rerender(<TaskCardList {...props} tasks={[{ ...task, planJson: {
    planner: "explicit_group_v1", groupAssignment: { id: "group-a", coordinatorMessageId: "plan-a" },
  } }]} />)
  expect(screen.queryByText("协作记录")).toBeNull()
  view.rerender(<TaskCardList {...props} tasks={[{ ...task, planJson: {} }]} />)
  expect(screen.queryByText("协作记录")).toBeNull()
  view.rerender(<TaskCardList {...props} />)
  expect(button("协作记录")).toBeTruthy()
  expect(fetcher).not.toHaveBeenCalled()
})

it("never infers worker acceptance from a claim alone", async () => {
  const receipt = { ...event, eventId: "evt-3", sequence: 3, eventType: "run.dispatch_received" }
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(page))
    .mockResolvedValueOnce(Response.json({ ...page, events: [receipt, event], nextBefore: null }))
  render(<TaskCardList backendUrl={url} tasks={[task]} fetcher={fetcher} />)
  open()
  expect(await screen.findByText("任务已派发")).toBeTruthy()
  expect(screen.queryByText("执行器已接单")).toBeNull()
  fireEvent.click(button("刷新记录"))
  expect(await screen.findByText("执行器已接单")).toBeTruthy()
  expect(screen.getByText("任务已派发")).toBeTruthy()
})

it("loads read-only history on demand, paginates and refreshes back to the latest", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(page))
    .mockResolvedValueOnce(Response.json({ ...page, nextBefore: null,
      events: [{ ...event, eventId: "evt-1", sequence: 1, eventType: "run.claim_released" }] }))
    .mockResolvedValueOnce(Response.json({ ...page, nextBefore: null, events: [] }))
  render(<TaskCardList backendUrl={url} tasks={[task]} fetcher={fetcher} />)
  open()
  expect(await screen.findByText("任务已派发")).toBeTruthy()
  expect(screen.getByText(/待审批/)).toBeTruthy()
  expect(fetcher.mock.calls[0][0]).toBe(url + "/sessions/session-a/groups/group-a/timeline?limit=30")
  fireEvent.click(button("加载更早记录"))
  expect(await screen.findByText("执行器释放任务")).toBeTruthy()
  expect(screen.getByText("任务已派发")).toBeTruthy()
  expect(fetcher.mock.calls[1][0]).toContain("?limit=30&before=evt-2")
  fireEvent.click(button("刷新记录"))
  expect(await screen.findByText("暂无协作事件。")).toBeTruthy()
  expect(screen.queryByText("任务已派发")).toBeNull()
  expect(fetcher.mock.calls[2][0]).toBe(fetcher.mock.calls[0][0])
})

it.each([{ execution: "manual" }, { sessionId: "foreign" }, { groupId: "foreign" }, { coordinatorMessageId: "foreign" },
  { events: [{ ...event, taskId: "unknown" }] }])("rejects mismatched ownership %j", async (broken) => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json({ ...page, ...broken }))
    .mockResolvedValueOnce(Response.json(page))
  render(<TaskCardList backendUrl={url} tasks={[task]} fetcher={fetcher} />)
  open()
  expect(await screen.findByRole("alert")).toBeTruthy()
  expect(screen.queryByText("任务已派发")).toBeNull()
  fireEvent.click(button("刷新记录"))
  expect(await screen.findByText("任务已派发")).toBeTruthy()
})

it("aborts a stale request on group replacement even if the old response eventually arrives", async () => {
  let finish!: (response: Response) => void
  const fetcher = vi.fn().mockReturnValueOnce(new Promise<Response>((resolve) => { finish = resolve }))
  const view = render(<TaskCardList backendUrl={url} tasks={[task]} fetcher={fetcher} />)
  open()
  expect(screen.getByText("正在加载协作记录…")).toBeTruthy()
  view.rerender(<TaskCardList backendUrl={url} tasks={[{ ...task, sessionId: "session-b" }]} fetcher={fetcher} />)
  expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true)
  await act(async () => { finish(Response.json(page)) })
  expect(screen.queryByText("任务已派发")).toBeNull()
  expect(fetcher).toHaveBeenCalledTimes(1)
})
