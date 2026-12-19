import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import type { AgentContact } from "@/lib/api"
import { BotHome } from "./bot-home"

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

it("preserves the selected assistant and both unsaved drafts when switching to the usage panel", async () => {
  const measure = { known: 0, unknown: 0, sum: null }
  const fetcher = vi.fn(async (url: string) => Response.json(url.endsWith("/bot-usage")
    ? { version: 1, limits: {}, tokens: measure, usd: measure, bots: [], recent: [], dispatches: 0, active: 0 }
    : { memory: "", history: [], pending: [] }))
  vi.stubGlobal("fetch", fetcher)
  render(<BotHome workspaceId="w" sessionId="s" backendUrl="http://local" go={vi.fn()}
    agents={[{ id: "anna", displayName: "安", mentionAlias: "anna", status: "available", contactType: "custom" } as AgentContact]} />)
  const dialog = screen.getByLabelText("助手主页", { selector: "dialog" }) as HTMLDialogElement
  dialog.showModal = () => { dialog.open = true }
  fireEvent.click(screen.getByLabelText("助手主页", { selector: "button" }))
  fireEvent.change(screen.getByLabelText("选择助手"), { target: { value: "anna" } })
  fireEvent.click(await screen.findByText(/个人记忆 ·/))
  fireEvent.change(screen.getByLabelText("个人记忆"), { target: { value: "待保存的偏好" } })
  expect(fetcher.mock.calls.some(([url]) => url.endsWith("bot-usage"))).toBe(false)
  fireEvent.click(screen.getByText("用量与预算"))
  await screen.findByText("本会话暂无派发记录。")
  fireEvent.click(screen.getByText("设置预算"))
  fireEvent.change(screen.getByLabelText("派发次数上限"), { target: { value: "12" } })
  fireEvent.click(screen.getByText("助手与待办"))
  expect((screen.getByLabelText("选择助手") as HTMLSelectElement).value).toBe("anna")
  expect((screen.getByLabelText("个人记忆") as HTMLTextAreaElement).value).toBe("待保存的偏好")
  fireEvent.click(screen.getByText("用量与预算"))
  expect((screen.getByLabelText("派发次数上限") as HTMLInputElement).value).toBe("12")
  expect(fetcher).toHaveBeenCalledTimes(3)
})

it("opens a specific Bot, saves personal memory and navigates to its pending work", async () => {
  const go = vi.fn()
  const fetcher = vi.fn(async (url: string, options?: RequestInit) => {
    if (options?.method === "PUT") return Response.json({ memory: "习惯" })
    return Response.json({ memory: "", history: [], pending: url.includes("/anna/") ?
      [{ taskId: "t", task: "检查搜索", sessionId: "s", session: "编辑器", status: "pending" }] : [] })
  })
  vi.stubGlobal("fetch", fetcher)
  render(<BotHome workspaceId="w" backendUrl="http://local" go={go}
    agents={[{ id: "anna", displayName: "安", mentionAlias: "anna", status: "available", contactType: "custom" } as AgentContact]} />)
  const dialog = screen.getByLabelText("助手主页", { selector: "dialog" }) as HTMLDialogElement
  dialog.showModal = () => { dialog.open = true }
  dialog.close = () => { dialog.open = false }
  fireEvent.click(screen.getByLabelText("助手主页", { selector: "button" }))
  fireEvent.change(screen.getByLabelText("选择助手"), { target: { value: "anna" } })
  await screen.findByText("检查搜索")
  fireEvent.click(screen.getByText(/个人记忆 ·/))
  fireEvent.change(screen.getByLabelText("个人记忆"), { target: { value: "习惯" } })
  fireEvent.click(screen.getByText("保存记忆"))
  await waitFor(() => expect(screen.getByText("个人记忆 · 已保存")).toBeTruthy())
  expect(fetcher).toHaveBeenLastCalledWith("http://local/workspaces/w/bots/anna/memory",
    expect.objectContaining({ method: "PUT", body: JSON.stringify({ previous: "", memory: "习惯" }) }))
  fireEvent.click(screen.getByText("检查搜索"))
  expect(go).toHaveBeenCalledWith("s", "t")
})
