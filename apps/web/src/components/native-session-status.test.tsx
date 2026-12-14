import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import type { SessionTask } from "@/lib/api"
import { NativeSessionStatus } from "./native-session-status"

afterEach(cleanup)

it("starts a fresh thread only on explicit recovery of the displayed attempt", async () => {
  const task = { id: "t", planJson: { nativeSession: "resume" }, taskRuns: [
    { id: "r", state: "failed", metricsJson: { nativeSession: { mode: "resume", confirmed: false } } },
  ] } as unknown as SessionTask
  const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response("{}"))
  const view = render(<NativeSessionStatus task={task} backendUrl="http://127.0.0.1:8000" fetcher={fetcher} />)
  expect(fetcher).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText("新建原生会话并运行"))
  await screen.findByText("已请求新建原生会话")
  const [url, init] = fetcher.mock.calls[0]
  expect(String(url)).toContain("/tasks/t/native-session/new")
  expect(JSON.parse(String(init?.body))).toEqual({ previousRunId: "r" })
  expect(new Headers(init?.headers).get("x-agenthub-control")).toBe("local-workspace")
  task.taskRuns[0].state = "completed"
  task.taskRuns[0].metricsJson.nativeSession = { mode: "new", confirmed: true }
  view.rerender(<NativeSessionStatus task={task} backendUrl="http://127.0.0.1:8000" fetcher={fetcher} />)
  expect(screen.getByText(/已核对会话标识/)).toBeTruthy()
  expect(screen.queryByRole("button")).toBeNull()
})
