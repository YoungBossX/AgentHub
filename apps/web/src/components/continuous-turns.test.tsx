import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { ContinuousTurns } from "./continuous-turns"

afterEach(() => { cleanup(); vi.unstubAllGlobals() })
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
