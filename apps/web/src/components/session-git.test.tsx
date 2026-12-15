import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { SessionGit } from "./session-git"

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const file = { path: "apps/demo/src/App.tsx", index: "M", worktree: "M", stagedDiff: "+first", workingDiff: "+second" }
const snapshot = {
  revision: "r1", branch: "ui", branches: { ui: "abc", base: "def" }, head: "abc",
  files: [file], hidden: 0, blockedIndex: false,
  history: [{ oid: "abc", subject: "update", parents: ["def"] }, { oid: "def", subject: "seed", parents: [] }],
}

function mount(data = snapshot, archived = false) {
  const request = vi.fn().mockImplementation(async () => Response.json(data))
  vi.stubGlobal("fetch", request)
  render(<SessionGit sessionId="s" backendUrl="http://localhost:8000" archived={archived} />)
  return request
}

it("offers offline export instead of remote commands in managed projects", async () => {
  const data = { ...snapshot, project: { base: "def", source: "abcdef0123456789" }, remotes: { origin: "test" } }
  const request = mount(data)
  const download = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
  try {
    fireEvent.click(await screen.findByRole("button", { name: "导出已提交补丁" }))
    await waitFor(() => expect(download).toHaveBeenCalledOnce())
    expect(request).toHaveBeenCalledWith("http://localhost:8000/sessions/s/project-patch",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ head: "abc" }) }))
    expect(screen.queryByText("推送到远程")).toBeNull()
  } finally {
    download.mockRestore()
  }
})

it("separates staged content and sends only the reviewed revision after confirmation", async () => {
  const request = mount()
  expect(await screen.findByText("+first")).toBeTruthy()
  expect(screen.getByText("+second")).toBeTruthy()
  expect((screen.getByRole("combobox") as HTMLSelectElement).disabled).toBe(true)
  fireEvent.click(screen.getByText("按文件名填写"))
  fireEvent.click(screen.getByText(/提交到本地/))
  fireEvent.click(screen.getByText("取消"))
  expect(request).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByText(/提交到本地/))
  fireEvent.click(screen.getByText("确认操作"))
  await screen.findByText("已提交到会话本地分支。")
  expect(request.mock.calls[1][0]).toBe("http://localhost:8000/sessions/s/git")
  expect(request.mock.calls[1][1].headers["x-agenthub-control"]).toBe("local-workspace")
  expect(JSON.parse(request.mock.calls[1][1].body)).toEqual({ action: "commit", revision: "r1", confirm: true, value: "更新 App.tsx" })
  expect(request).toHaveBeenCalledTimes(3)
})

it("does not replay a stale action and refreshes explicitly", async () => {
  const request = mount()
  const stage = await screen.findByText("暂存")
  request.mockResolvedValueOnce(Response.json({ detail: "版本已变化" }, { status: 409 }))
  fireEvent.click(stage)
  expect((await screen.findByRole("alert")).textContent).toContain("版本已变化")
  fireEvent.click(screen.getByText("刷新"))
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull())
  expect(request.mock.calls.map(([, init]) => init.method ?? "GET")).toEqual(["GET", "POST", "GET"])
})

it("blocks committing invisible index entries", async () => {
  mount({ ...snapshot, hidden: 1, blockedIndex: true })
  fireEvent.click(await screen.findByText("按文件名填写"))
  expect(screen.getByText(/已阻止提交/)).toBeTruthy()
  expect(screen.queryByText("AI 生成说明")).toBeNull()
  expect((screen.getByText(/提交到本地/) as HTMLButtonElement).disabled).toBe(true)
})

it("allows a clean switch only with explicit confirmation", async () => {
  const request = mount({ ...snapshot, files: [] })
  fireEvent.change(await screen.findByLabelText("切换分支"), { target: { value: "base" } })
  expect(request).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByText("确认操作"))
  await waitFor(() => expect(request).toHaveBeenCalledTimes(3))
  expect(JSON.parse(request.mock.calls[1][1].body)).toMatchObject({ action: "switch", value: "base" })
})

const review = { provider: "test-provider", ticket: "single-use", paths: [file.path] }

it("previews the destination and requires adoption and a separate commit confirmation", async () => {
  const request = mount()
  const input = await screen.findByLabelText("提交说明") as HTMLInputElement
  fireEvent.change(input, { target: { value: "手写草稿" } })
  request.mockResolvedValueOnce(Response.json(review))
  fireEvent.click(screen.getByText("AI 生成说明"))
  await screen.findByText(/发送给 test-provider/)
  fireEvent.click(screen.getByText("取消生成"))
  expect(request).toHaveBeenCalledTimes(2)
  request.mockResolvedValueOnce(Response.json(review)).mockResolvedValueOnce(Response.json({ message: "修改按钮" }))
  fireEvent.click(screen.getByText("AI 生成说明"))
  fireEvent.click(await screen.findByText("确认生成"))
  await screen.findByText(/修改按钮/)
  expect(input.value).toBe("手写草稿")
  expect(request.mock.calls[2][0]).toBe("http://localhost:8000/sessions/s/git/commit-message")
  expect(JSON.parse(request.mock.calls[2][1].body)).toEqual({ action: "preview", revision: "r1", confirm: false })
  expect(request.mock.calls[3][1].headers["x-agenthub-control"]).toBe("local-workspace")
  expect(JSON.parse(request.mock.calls[3][1].body)).toEqual({ action: "generate", revision: "r1", confirm: true, ticket: review.ticket })
  fireEvent.click(screen.getByText("采用并编辑"))
  expect(input.value).toBe("修改按钮")
  fireEvent.change(input, { target: { value: "调整按钮状态" } })
  fireEvent.click(screen.getByText(/提交到本地/))
  expect(screen.getByText("调整按钮状态")).toBeTruthy()
  expect(request).toHaveBeenCalledTimes(4)
})

it("preserves manual text on failure and discards an unedited suggestion after a version change", async () => {
  const request = mount()
  const input = await screen.findByLabelText("提交说明") as HTMLInputElement
  fireEvent.change(input, { target: { value: "保留草稿" } })
  request.mockResolvedValueOnce(Response.json(review))
    .mockResolvedValueOnce(Response.json({ detail: "规划失败" }, { status: 502 }))
  fireEvent.click(screen.getByText("AI 生成说明"))
  fireEvent.click(await screen.findByText("确认生成"))
  expect((await screen.findByRole("alert")).textContent).toContain("规划失败")
  expect(input.value).toBe("保留草稿")
  request.mockResolvedValueOnce(Response.json(review)).mockResolvedValueOnce(Response.json({ message: "修改按钮" }))
  fireEvent.click(screen.getByText("AI 生成说明"))
  fireEvent.click(await screen.findByText("确认生成"))
  fireEvent.click(await screen.findByText("采用并编辑"))
  expect(input.value).toBe("修改按钮")
  request.mockResolvedValueOnce(Response.json({ ...snapshot, revision: "r2" }))
  fireEvent.click(screen.getByText("刷新"))
  await waitFor(() => expect(input.value).toBe(""))
})

it("aborts a late generation when refreshing and hides the action in archived sessions", async () => {
  const request = mount()
  await screen.findByText("AI 生成说明")
  request.mockResolvedValueOnce(Response.json(review)).mockImplementationOnce(() => new Promise(() => {}))
  fireEvent.click(screen.getByText("AI 生成说明"))
  fireEvent.click(await screen.findByText("确认生成"))
  await screen.findByText("正在生成说明…")
  fireEvent.click(screen.getByText("刷新"))
  await screen.findByText("AI 生成说明")
  expect(request.mock.calls[2][1].signal.aborted).toBe(true)
  cleanup()
  mount(snapshot, true)
  await screen.findByLabelText("提交说明")
  expect(screen.queryByText("AI 生成说明")).toBeNull()
})
