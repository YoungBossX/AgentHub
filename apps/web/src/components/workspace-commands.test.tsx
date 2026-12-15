import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterAll, afterEach, beforeAll, expect, it, vi } from "vitest"
import { createElement } from "react"
import { WorkspaceCommands, parseExtensions } from "./workspace-commands"

beforeAll(() => {
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true },
    close(this: HTMLDialogElement) { this.open = false },
  })
})
afterEach(() => { cleanup(); localStorage.clear() })
afterAll(() => {
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal")
  Reflect.deleteProperty(HTMLDialogElement.prototype, "close")
})

const shortcut = { name: "核对并提交", first: "results", second: "git", split: "x" }
it("accepts only bounded declarative layouts", () => {
  expect(parseExtensions(JSON.stringify([shortcut]))).toEqual([shortcut])
  for (const item of [{ ...shortcut, command: "shell" }, { ...shortcut, first: "terminal" },
    { ...shortcut, first: "git" }, { ...shortcut, split: "z" }, { ...shortcut, name: "" }]) {
    expect(() => parseExtensions(JSON.stringify([item]))).toThrow()
  }
  expect(() => parseExtensions(JSON.stringify([shortcut, shortcut]))).toThrow()
})

const session = { id: "s", workspaceId: "w", title: "原型", boundBranch: "feature/contact",
  sessionType: "demo", worktreePath: "worktree", status: "active", lastMessageAt: null,
  createdAt: "", updatedAt: "", activeFrontendTargetId: "external-portal" }
it("finds only workspace sessions by project and branch and restores a saved layout", () => {
  const go = vi.fn(), apply = vi.fn()
  render(createElement(WorkspaceCommands, {
    workspaceId: "w", sessions: [session, { ...session, id: "peer", workspaceId: "peer", title: "other" }],
    go, apply, tasks: [], current: "s", jump: vi.fn(),
  }))
  fireEvent.keyDown(window, { key: "k", ctrlKey: true })
  const search = screen.getByRole("searchbox")
  fireEvent.change(search, { target: { value: "external-portal" } })
  expect(screen.queryByText("other")).toBeNull()
  fireEvent.keyDown(search, { key: "Enter" })
  expect(go).toHaveBeenCalledWith("s")
  fireEvent.click(screen.getByLabelText("命令面板"))
  fireEvent.click(screen.getByText("布局扩展"))
  fireEvent.change(screen.getByLabelText("扩展清单"), { target: { value: JSON.stringify([shortcut]) } })
  fireEvent.click(screen.getByText("保存扩展"))
  fireEvent.click(screen.getByText("核对并提交"))
  expect(apply).toHaveBeenCalledWith(expect.objectContaining({ first: "results", second: "git", split: "x" }))
  expect(localStorage.getItem("agenthub.extensions.v1.w")).toContain(shortcut.name)
  fireEvent.click(screen.getByLabelText("命令面板"))
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "feature/contact" } })
  expect(screen.getByText("原型")).toBeTruthy()
  expect(screen.queryByText("核对并提交")).toBeNull()
})

it("resumes only the last active session in this workspace and keeps navigation explicit", () => {
  const go = vi.fn()
  localStorage.setItem("agenthub.recent-session.v1.w", "s")
  render(createElement(WorkspaceCommands, {
    workspaceId: "w", sessions: [{ ...session, id: "other", title: "其他" }, session], go,
  }))
  fireEvent.click(screen.getByLabelText("命令面板"))
  expect(screen.getByText(/继续上次工作/)).toBeTruthy()
  expect(go).not.toHaveBeenCalled()
  const input = screen.getByRole("searchbox")
  fireEvent.keyDown(input, { key: "Enter", isComposing: true })
  expect(go).not.toHaveBeenCalled()
  fireEvent.keyDown(input, { key: "Enter" })
  expect(go).toHaveBeenCalledWith("s")
})
