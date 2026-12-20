import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { ConversationForks } from "./conversation-forks"

afterEach(() => { cleanup(); vi.unstubAllGlobals() })
const branch = { id: "fork-1", name: "搜索", members: ["b"], version: 2 }
const directory = { bots: [{ id: "b", alias: "helper", name: "审查员", adapter: "codex" }], forks: [branch] }
const history = { ...branch, posts: [{ id: "origin", kind: "origin", text: "改进搜索" }], snapshots: [] }
const props = { backendUrl: "http://local", sessionId: "s", onDraft: vi.fn(), onClose: vi.fn(), changed: vi.fn() }

it("creates locally from a message and only sends the reviewed text, returning the answer to a draft", async () => {
  let replied = false
  const request = vi.fn(async (url: string, options?: RequestInit) => {
    const data = JSON.parse(String(options?.body ?? "{}"))
    if (url.endsWith("/forks")) return Response.json(options?.body ? branch : directory)
    if (url.endsWith("/ask")) {
      if (!data.confirm) return Response.json({ ticket: "once", topic: { quote: "之前的消息", message: data.text }, bot: directory.bots[0] })
      replied = true
      return Response.json({})
    }
    return Response.json(replied ? { ...history, posts: [{ id: "reply", kind: "turn", text: "增加序列号" }] } : history)
  })
  vi.stubGlobal("fetch", request)
  render(<ConversationForks {...props} anchor={{ id: "a", contentMd: "问题" }} />)
  fireEvent.click(await screen.findByText("创建分叉"))
  const input = await screen.findByLabelText("分叉问题")
  expect(JSON.parse(String(request.mock.calls[1][1]?.body))).toEqual({ botId: "b", messageId: "a" })
  fireEvent.change(input, { target: { value: "检查搜索" } })
  fireEvent.click(screen.getByText("预览提问"))
  await screen.findByText(/之前的消息/)
  fireEvent.change(input, { target: { value: "检查并发" } })
  expect(screen.queryByText("确认发送一次")).toBeNull()
  expect(replied).toBe(false)
  fireEvent.click(screen.getByText("预览提问"))
  fireEvent.click(await screen.findByText("确认发送一次"))
  fireEvent.click(await screen.findByText("带回主线草稿"))
  expect(props.onDraft).toHaveBeenCalledWith("增加序列号")
  expect(request.mock.calls.filter(([, options]) => options?.body && JSON.parse(String(options.body)).confirm)).toHaveLength(1)
})

it("restores only the previewed snapshot and invalidates stale approval", async () => {
  const path = "src/query.ts"
  const request = vi.fn(async (url: string, options?: RequestInit) => {
    if (url.endsWith("/forks")) return Response.json(directory)
    if (url.endsWith("/restore")) return JSON.parse(String(options?.body)).confirm
      ? Response.json({ detail: "文件已变化" }, { status: 409 }) : Response.json({ ticket: "approved", patch: "+ new content" })
    return Response.json({ ...history, snapshots: [{ id: "broken", unavailable: true },
      { id: "snap", paths: [path], createdAt: "2026-01-01T00:00:00" }] })
  })
  vi.stubGlobal("fetch", request)
  render(<ConversationForks {...props} />)
  // jsdom has no showModal implementation.
  screen.getByLabelText("对话分叉").setAttribute("open", "")
  fireEvent.click(await screen.findByText("搜索"))
  fireEvent.click(await screen.findByText("预览恢复"))
  expect(screen.getByText("快照校验失败，已禁止恢复。")).toBeTruthy()
  await screen.findByText("+ new content")
  fireEvent.click(screen.getByText("确认恢复文件"))
  await waitFor(() => expect(screen.queryByText("确认恢复文件")).toBeNull())
  expect((await screen.findByRole("alert")).textContent).toContain("文件已变化")
  expect(JSON.parse(String(request.mock.calls.at(-1)?.[1]?.body))).toEqual({ confirm: true, ticket: "approved" })
  expect(props.changed).not.toHaveBeenCalled()
})
