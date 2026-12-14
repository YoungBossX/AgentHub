import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { SessionGit } from "./session-git"

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const path = "apps/demo/src/App.tsx"
const status = { revision: "v1", head: "abc", branch: "feature", branches: { feature: "abc", other: "def" },
  files: [], hidden: 0, blockedIndex: false, history: [], remotes: { origin: "example/project" } }
const conflict = { status: "merge", head: "abc", branch: "codex/session/feature", source: "other", tip: "def",
  conflicts: [{ path, base: "base", ours: "local", theirs: "source" }], changes: [], incoming: [], ticket: "review" }

async function mount() {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(status))
  vi.stubGlobal("fetch", fetcher)
  render(<SessionGit sessionId="s" backendUrl="http://localhost:8000" />)
  await screen.findByText("预览合并")
  return fetcher
}

it("requires conflict choices and refreshes after a confirmed local merge without a push", async () => {
  const fetcher = await mount()
  fetcher.mockResolvedValueOnce(Response.json(conflict))
  fireEvent.click(screen.getByText("预览合并"))
  const apply = await screen.findByText("确认合并并提交") as HTMLButtonElement
  expect(apply.disabled).toBe(true)
  expect(screen.queryByText("查询并预览推送")).toBeNull()
  fireEvent.click(screen.getByLabelText("手工编辑完整文件"))
  fireEvent.change(screen.getByLabelText("合并结果 " + path), { target: { value: "<<<<<<< ours" } })
  expect(apply.disabled).toBe(true)
  expect(screen.getByText("请先移除冲突标记。")).toBeTruthy()
  fireEvent.change(screen.getByLabelText("合并结果 " + path), { target: { value: "resolved" } })
  expect(apply.disabled).toBe(false)
  fetcher.mockResolvedValueOnce(Response.json({ status: "applied", branch: conflict.branch, head: "1234" }))
    .mockResolvedValueOnce(Response.json({ ...status, revision: "v2", head: "1234" }))
  fireEvent.click(apply)
  await screen.findByText(/已在本地合并至 1234/)
  expect(fetcher.mock.calls[2][0]).toBe("http://localhost:8000/sessions/s/git/merge")
  expect(fetcher.mock.calls[2][1].headers["x-agenthub-control"]).toBe("local-workspace")
  expect(JSON.parse(fetcher.mock.calls[2][1].body)).toEqual({ action: "apply", confirm: true, source: "other",
    ticket: "review", revision: "v1", decisions: { [path]: { choice: "manual", text: "resolved" } } })
  expect(fetcher).toHaveBeenCalledTimes(4)
})

it("only pulls on request and cancels a reviewed fast-forward without a write", async () => {
  const fetcher = await mount()
  fireEvent.change(screen.getByLabelText("合并来源"), { target: { value: "remote/origin" } })
  expect(fetcher).toHaveBeenCalledTimes(1)
  fetcher.mockResolvedValueOnce(Response.json({ ...conflict, status: "advance", conflicts: [] }))
  fireEvent.click(screen.getByText("拉取并预览"))
  await screen.findByText("确认快进")
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({ action: "preview", confirm: true, remote: "origin",
    repository: "example/project", revision: "v1" })
  fireEvent.click(screen.getByText("取消合并"))
  expect(screen.queryByText("确认快进")).toBeNull()
  expect(fetcher).toHaveBeenCalledTimes(2)
})

it("labels file deletion and does not reuse a decision after a stale preview", async () => {
  const fetcher = await mount()
  fetcher.mockResolvedValueOnce(Response.json({ ...conflict, conflicts: [{ ...conflict.conflicts[0], theirs: null }] }))
    .mockResolvedValueOnce(Response.json({ detail: "预览已过期" }, { status: 409 }))
    .mockResolvedValueOnce(Response.json(conflict))
  fireEvent.click(screen.getByText("预览合并"))
  fireEvent.click(await screen.findByLabelText("采用来源（删除文件）"))
  fireEvent.click(screen.getByText("确认合并并提交"))
  expect((await screen.findByRole("alert")).textContent).toContain("预览已过期")
  fireEvent.click(screen.getByText("预览合并"))
  await waitFor(() => expect((screen.getByText("确认合并并提交") as HTMLButtonElement).disabled).toBe(true))
  expect(fetcher).toHaveBeenCalledTimes(4)
})

it("keeps a single merge and push panel across refreshes", async () => {
  const fetcher = await mount()
  fetcher.mockImplementation(async () => Response.json(status))
  for (let i = 0; i < 2; i++) {
    fireEvent.click(screen.getByText("刷新"))
    await screen.findByText("查询并预览推送")
    expect(screen.getAllByLabelText("合并来源")).toHaveLength(1)
  }
})
