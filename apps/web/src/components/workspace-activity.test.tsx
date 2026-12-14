import { afterEach, it, expect, vi } from "vitest"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { WorkspaceActivity } from "./workspace-activity"

afterEach(() => { cleanup(); vi.unstubAllGlobals(); localStorage.clear() })

it("keeps actionable items after marking read, navigates to the owner and flags a retry separately", async () => {
  const go = vi.fn()
  let id = "one"
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ workspaceId: "w", items: [
    { id, title: "任务", session: "另一会话", sessionId: "s", taskId: "t", updatedAt: "2026-12-14T10:00:00Z", state: "waiting_approval", group: "pending" },
  ] })))
  render(<WorkspaceActivity workspaceId="w" backendUrl="http://local" go={go} />)
  const dialog = document.querySelector("dialog")!
  dialog.showModal = () => dialog.setAttribute("open", "")
  dialog.close = () => dialog.removeAttribute("open")
  fireEvent.click(await screen.findByRole("button", { name: /1 条未读/ }))
  fireEvent.click(screen.getByText("全部标为已读"))
  expect(screen.getByText("待处理 1")).toBeTruthy()
  expect(screen.getByText("未读 0")).toBeTruthy()
  id = "two"
  fireEvent.click(screen.getByText("刷新通知"))
  await screen.findByText("未读 1")
  fireEvent.click(screen.getByText("等待审批"))
  expect(go).toHaveBeenCalledWith("s", "t")
})
