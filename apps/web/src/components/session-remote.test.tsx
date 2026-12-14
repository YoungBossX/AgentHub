import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { SessionGit } from "./session-git"

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const ready = { revision: "version", head: "abcd", branch: "feature", branches: { feature: "abcd" },
  files: [], hidden: 0, blockedIndex: false, history: [], remotes: { origin: "example/demo", backup: "example/backup" } }
const plan = { status: "create", remote: "origin", repository: "example/demo", branch: "codex/session-id/feature",
  head: "abcd", ticket: "review", base: "1234", commits: [{ oid: "abcd", message: "sample change",
    author: "Demo", committer: "Demo", files: [{ path: "apps/demo/src/App.tsx", change: "M", diff: "+new text" }] }] }

async function mount(state: object = ready) {
  const requests = vi.fn().mockResolvedValueOnce(Response.json(state))
  vi.stubGlobal("fetch", requests)
  render(<SessionGit sessionId="s" backendUrl="http://localhost:8000" />)
  await screen.findByText("远程仓库")
  return requests
}

it("never contacts GitHub on load and requires a second, reviewed action before publishing", async () => {
  const requests = await mount()
  expect(requests).toHaveBeenCalledTimes(1)
  requests.mockResolvedValueOnce(Response.json(plan))
  fireEvent.click(screen.getByText("查询并预览推送"))
  expect(await screen.findByText("+new text")).toBeTruthy()
  const push = screen.getByRole("button", { name: "确认推送" }) as HTMLButtonElement
  expect(push.disabled).toBe(true)
  expect(requests).toHaveBeenCalledTimes(2)
  fireEvent.click(screen.getByRole("checkbox"))
  requests.mockResolvedValueOnce(Response.json({ ...plan, status: "verified", ticket: undefined }))
  fireEvent.click(push)
  await screen.findByText(/推送成功/)
  expect(requests).toHaveBeenCalledTimes(3)
  const [path, init] = requests.mock.calls[2]
  expect(path).toBe("http://localhost:8000/sessions/s/git/remote")
  expect(init.headers["x-agenthub-control"]).toBe("local-workspace")
  expect(JSON.parse(init.body)).toEqual({ action: "push", remote: "origin", repository: "example/demo",
    revision: "version", ticket: "review", confirm: true })
})

it("discards a preview on cancellation and on remote change", async () => {
  const requests = await mount()
  requests.mockImplementation(async () => Response.json(plan))
  fireEvent.click(screen.getByText("查询并预览推送"))
  fireEvent.click(await screen.findByText("取消推送"))
  expect(screen.queryByRole("checkbox")).toBeNull()
  fireEvent.click(screen.getByText("查询并预览推送"))
  fireEvent.click(await screen.findByRole("checkbox"))
  fireEvent.change(screen.getByLabelText("选择远程仓库"), { target: { value: "backup" } })
  expect(screen.queryByText("确认推送")).toBeNull()
  expect(requests).toHaveBeenCalledTimes(3)
})

it("does not retry an uncertain push and removes the used review", async () => {
  const requests = await mount()
  requests.mockResolvedValueOnce(Response.json(plan)).mockRejectedValueOnce(new Error("private error"))
  fireEvent.click(screen.getByText("查询并预览推送"))
  fireEvent.click(await screen.findByRole("checkbox"))
  fireEvent.click(screen.getByText("确认推送"))
  expect((await screen.findByRole("alert")).textContent).toContain("重新查询")
  expect(screen.queryByText("确认推送")).toBeNull()
  await waitFor(() => expect(requests).toHaveBeenCalledTimes(3))
})

it("does not preview a detached or dirty worktree", async () => {
  await mount({ ...ready, branch: null, hidden: 1 })
  expect((screen.getByText("查询并预览推送") as HTMLButtonElement).disabled).toBe(true)
})
