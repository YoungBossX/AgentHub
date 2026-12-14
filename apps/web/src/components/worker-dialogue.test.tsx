import { afterEach, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { WorkerDialogue } from "./worker-dialogue"

afterEach(cleanup)
const base = {
  revision: 2, stopped: false,
  tasks: [{ id: "first", runId: "one", writer: true, state: "interrupted", alias: "alpha", title: "修改标题" }],
  messages: [{ kind: "ask", from: "first", to: "user", text: "使用哪个标题？" }],
  waiting: { first: { kind: "question", runId: "one" } },
}
const props = { backendUrl: "http://localhost", sessionId: "session", groupId: "group", title: "任务", onChange: vi.fn() }
function fixture(next: unknown, status = 200) {
  const fetcher = vi.fn<typeof fetch>(async (_path, init) => init?.method === "POST"
    ? Response.json(next, { status }) : Response.json(base))
  render(<WorkerDialogue {...props} fetcher={fetcher} />)
  return fetcher
}

it("binds answers to the question run and revision with local request controls", async () => {
  const fetcher = fixture({ ...base, revision: 3, stopped: true })
  fireEvent.change(await screen.findByRole("textbox"), { target: { value: "欢迎" } })
  fireEvent.click(screen.getByText("答复并继续"))
  await screen.findByText("已停止派发")
  const [url, init] = fetcher.mock.calls.find(call => call[1]?.method === "POST")!
  expect(url).toBe("http://localhost/sessions/session/groups/group/dialogue")
  expect(new Headers(init?.headers).get("x-agenthub-control")).toBe("local-workspace")
  expect(JSON.parse(String(init?.body))).toEqual({ kind: "answer", taskId: "first", runId: "one", revision: 2, text: "欢迎" })
  expect(screen.queryByRole("textbox")).toBeNull()
})

it("keeps the draft on conflict and confirms a stop", async () => {
  const fetcher = fixture({ detail: "问题已失效" }, 409)
  const input = await screen.findByRole("textbox") as HTMLInputElement
  fireEvent.change(input, { target: { value: "Hello" } })
  fireEvent.click(screen.getByText("答复并继续"))
  expect((await screen.findByRole("alert")).textContent).toContain("问题已失效")
  expect(input.value).toBe("Hello")
  fireEvent.click(screen.getByText("停止本组"))
  expect(fetcher.mock.calls.filter(c => c[1]?.method === "POST")).toHaveLength(1)
  fireEvent.click(screen.getByText("确认停止"))
  await waitFor(() => expect(fetcher.mock.calls.some(c => String(c[1]?.body).includes('"kind":"stop"'))).toBe(true))
})
