import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { ContinuousTurns } from "./continuous-turns"

afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })
it("refreshes live capability while composing without redirecting the draft to a different run", async () => {
  const state = { runId: "preparing", version: 4, active: true, alias: "alpha",
    target: "external-session-7dc39bfc-fa93-4c1e-bc7a-499c9507a3b3", items: [], canInject: false }
  const send = vi.fn(async () => Response.json(state))
  vi.stubGlobal("fetch", send)
  render(<ContinuousTurns backendUrl="http://local" sessionId="s" />)
  const dialog = screen.getByLabelText("连续追问") as HTMLDialogElement
  dialog.showModal = () => { dialog.open = true }
  fireEvent.click(screen.getByText("连续追问"))
  const input = await screen.findByLabelText("追问内容") as HTMLTextAreaElement
  vi.useFakeTimers()
  fireEvent.change(input, { target: { value: "保留缩进" } })
  state.canInject = true
  await act(async () => { await vi.advanceTimersByTimeAsync(3500) })
  expect(screen.getByText("补充到当前轮")).toBeTruthy()
  expect(screen.getByText(/受管项目/).textContent).not.toContain("external-session-")
  state.runId = "different"
  await act(async () => { await vi.advanceTimersByTimeAsync(3500) })
  expect(screen.queryByText("补充到当前轮")).toBeNull()
  expect(screen.getByRole("alert").textContent).toContain("刷新")
  expect(input.value).toBe("保留缩进")
})
it("hands the latest completed managed task to the local room composer without another call", async () => {
  const invite = vi.fn()
  const send = vi.fn(async () => Response.json({ runId: "r", version: 1, items: [],
    teamRequest: "修复搜索", active: false, alias: "alpha" }))
  vi.stubGlobal("fetch", send)
  render(<ContinuousTurns backendUrl="http://local" sessionId="s" onInvite={invite} />)
  fireEvent.click(screen.getByText("连续追问"))
  fireEvent.click(await screen.findByText("邀请团队"))
  expect(invite).toHaveBeenCalledWith("修复搜索")
  expect(send).toHaveBeenCalledTimes(1)
})
it("sends a live correction without queuing or assuming the CLI acknowledged it", async () => {
  const state = { runId: "live", version: 4, active: true, alias: "alpha", items: [], canInject: true }
  const send = vi.fn(async (_url: string, request?: RequestInit) =>
    Response.json(request?.body ? { ...state, version: 5, steers: [{ id: "a", status: "pending" }] } : state))
  vi.stubGlobal("fetch", send)
  render(<ContinuousTurns backendUrl="http://local" sessionId="s" />)
  fireEvent.click(screen.getByText("连续追问"))
  fireEvent.change(await screen.findByLabelText("追问内容"), { target: { value: "保留缩进" } })
  fireEvent.click(screen.getByText("补充到当前轮"))
  expect(await screen.findByText(/等待 CLI 确认/)).toBeTruthy()
  expect(JSON.parse(String(send.mock.calls.at(-1)?.[1]?.body))).toEqual({
    action: "steer", runId: "live", version: 4, text: "保留缩进",
  })
})
it("previews an explicit handoff and invalidates it when the request changes", async () => {
  const send = vi.fn(async (url: string) => Response.json(url.endsWith("handoff")
    ? { ticket: "preview", report: { patch: "+ enabled", request: "修复搜索", status: "completed", files: ["src/a.ts"] } }
    : { runId: "r", alias: "alpha", items: [], recipients: [{ id: "b", alias: "beta", adapter: "claude_code" }] }))
  vi.stubGlobal("fetch", send)
  render(<ContinuousTurns backendUrl="http://local" sessionId="s" />)
  fireEvent.click(screen.getByText("连续追问"))
  const input = await screen.findByLabelText("追问内容")
  fireEvent.change(input, { target: { value: "修复搜索" } })
  fireEvent.click(screen.getByText("预览交接"))
  expect(await screen.findByText("确认交接并执行")).toBeTruthy()
  fireEvent.change(input, { target: { value: "修改接口" } })
  expect(screen.queryByText("确认交接并执行")).toBeNull()
  expect(send).toHaveBeenCalledTimes(2)
})
it("queues only on submit and retains a draft after a stale edit", async () => {
  const first = { runId: "r", version: 4, active: true, alias: "alpha", items: [] }
  const send = vi.fn(async (_url: string, options?: RequestInit) => {
    if (!options?.body) return Response.json(first)
    const data = JSON.parse(String(options.body))
    return data.action === "edit" ? Response.json({ detail: "版本过期" }, { status: 409 }) :
      Response.json({ ...first, version: 5, items: [{ id: "i", text: data.text }] })
  })
  vi.stubGlobal("fetch", send)
  render(<ContinuousTurns backendUrl="http://local" sessionId="s" />)
  const dialog = screen.getByLabelText("连续追问") as HTMLDialogElement
  dialog.showModal = () => { dialog.open = true }
  expect(send).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText("连续追问"))
  const input = await screen.findByLabelText("追问内容") as HTMLTextAreaElement
  fireEvent.change(input, { target: { value: "增加防抖" } })
  fireEvent.click(screen.getByText("加入队列"))
  fireEvent.click(await screen.findByText("编辑"))
  expect(input.value).toBe("增加防抖")
  fireEvent.change(input, { target: { value: "改为取消旧请求" } })
  fireEvent.click(screen.getByText("保存修改"))
  await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy())
  expect(input.value).toBe("改为取消旧请求")
  expect(JSON.parse(String(send.mock.calls.at(-1)?.[1]?.body))).toMatchObject({
    action: "edit", id: "i", version: 5, runId: "r", text: "改为取消旧请求",
  })
})
