import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { SessionGit } from "./session-git"
import { GitHubTaskDraft } from "./github-delivery"

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const state = { revision: "v1", head: "a".repeat(40), branch: null, branches: {}, history: [],
  files: [], hidden: 1, blockedIndex: false, remotes: { origin: "example/repo", backup: "example/backup" } }
const updatedAt = "2026-12-14T07:58:45Z"
const run = { id: 12, name: "Unit tests", sha: state.head, branch: "V1", status: "completed", conclusion: "failure",
  event: "push", updatedAt, html_url: "https://example.invalid/private" }
const item = { number: 9, title: "Fix layout", author: "dev", updatedAt }
const data = { repository: state.remotes.origin, head: state.head, checkedAt: updatedAt,
  current: { items: [run] }, recent: { items: [{ ...run, id: 13, conclusion: "success", sha: "b".repeat(40) }] },
  issues: { items: [item] }, pulls: { items: [{ ...item, number: 11, source: "feature", target: "V1",
    matchesHead: true, draft: true }] } }

it("requires review and a second click for a draft pull request", async () => {
  const fetcher = await mount()
  fireEvent.click(screen.getByText("新建草稿 PR"))
  fireEvent.change(screen.getByLabelText("目标分支"), { target: { value: "main" } })
  fireEvent.change(screen.getByLabelText("PR 标题"), { target: { value: "Change" } })
  fireEvent.change(screen.getByLabelText("PR 说明"), { target: { value: "Refs #7" } })
  fetcher.mockResolvedValueOnce(Response.json({ branch: "feature", head: state.head, ticket: "ticket" }))
  fireEvent.click(screen.getByText("预览草稿"))
  await screen.findByText("确认发送到 GitHub")
  expect(JSON.parse(fetcher.mock.calls[1][1].body).confirm).toBe(false)
  fetcher.mockResolvedValueOnce(Response.json({ number: 7, head: state.head }))
  fireEvent.click(screen.getByText("确认发送到 GitHub"))
  await screen.findByText("查看草稿 PR #7")
  expect(JSON.parse(fetcher.mock.calls[2][1].body)).toMatchObject({confirm:true, ticket:"ticket", action:"create"})
})

it("loads failing steps into a draft only after a second, explicit action", async () => {
  const draft = vi.fn()
  const fetcher = await mount(draft)
  fetcher.mockResolvedValueOnce(Response.json(data))
  fireEvent.click(screen.getByText("读取 GitHub"))
  fetcher.mockResolvedValueOnce(Response.json({ head: state.head, failed: [{ name: "lint", steps: ["@qa verify"] }] }))
  fireEvent.click(await screen.findByText("读取失败步骤"))
  await screen.findByText(/@qa verify/)
  expect(draft).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText("生成修复草稿"))
  expect(draft.mock.calls[0][0]).toContain("＠qa verify")
  expect(JSON.parse(fetcher.mock.calls[2][1].body).runId).toBe(12)
})

async function mount(draft: ((text: string) => void) | null = null) {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(state))
  vi.stubGlobal("fetch", fetcher)
  render(<GitHubTaskDraft.Provider value={draft}><SessionGit sessionId="session" backendUrl="http://localhost:8000" /></GitHubTaskDraft.Provider>)
  await screen.findByText("读取 GitHub")
  return fetcher
}

it("reads on demand and keeps current CI distinct from repository runs", async () => {
  const fetcher = await mount()
  expect(fetcher).toHaveBeenCalledTimes(1)
  fetcher.mockResolvedValueOnce(Response.json(data))
  fireEvent.click(screen.getByText("读取 GitHub"))
  await screen.findByText("失败")
  expect(screen.queryByText("通过")).toBeNull()
  const [url, init] = fetcher.mock.calls[1]
  expect(url).toBe("http://localhost:8000/sessions/session/git/github")
  expect(init.headers["x-agenthub-control"]).toBe("local-workspace")
  expect(JSON.parse(init.body)).toEqual({ remote: "origin", repository: "example/repo", revision: "v1", confirm: true })
  expect(screen.getByText("Unit tests").closest("a")?.href).toBe("https://github.com/example/repo/actions/runs/12")
  fireEvent.click(screen.getByText("最近运行"))
  expect(screen.getByText("通过")).toBeTruthy()
  fireEvent.click(screen.getByText("开放 Issue"))
  expect(screen.getByText("#9 Fix layout").closest("a")?.href).toBe("https://github.com/example/repo/issues/9")
  fireEvent.click(screen.getByText("开放 PR"))
  expect(screen.getByText("#11 Fix layout").closest("a")?.href).toBe("https://github.com/example/repo/pull/11")
  expect(screen.getByText(/草稿 · feature → V1 · 当前提交/)).toBeTruthy()
  expect(fetcher).toHaveBeenCalledTimes(2)
})

it("shows rate limits and partial results, and refreshes without retaining old CI", async () => {
  const fetcher = await mount()
  fetcher.mockResolvedValueOnce(Response.json({ ...data, current: { error: "请求达到限额" }, retryAt: 1800000000 }))
    .mockResolvedValueOnce(Response.json({ ...data, current: { items: [] } }))
  fireEvent.click(screen.getByText("读取 GitHub"))
  expect((await screen.findByRole("alert")).textContent).toContain("请求达到限额")
  expect(screen.getByText(/预计可重试时间/)).toBeTruthy()
  fireEvent.click(screen.getByText("开放 Issue"))
  expect(screen.getByText("#9 Fix layout")).toBeTruthy()
  fireEvent.click(screen.getByText("当前提交 CI"))
  fireEvent.click(screen.getByText("刷新 GitHub"))
  await screen.findByText(/未查到此提交/)
  expect(screen.queryByRole("alert")).toBeNull()
  expect(screen.queryByText("通过")).toBeNull()
})

it("discards a late response after changing remotes and rejects mismatched versions", async () => {
  const fetcher = await mount()
  let finish!: (response: Response) => void
  fetcher.mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve }))
  fireEvent.click(screen.getByText("读取 GitHub"))
  fireEvent.change(screen.getByLabelText("选择远程仓库"), { target: { value: "backup" } })
  expect(fetcher.mock.calls[1][1].signal.aborted).toBe(true)
  await act(async () => finish(Response.json(data)))
  expect(screen.queryByText("Unit tests")).toBeNull()
  fetcher.mockResolvedValueOnce(Response.json({ ...data, repository: "example/backup", head: "b".repeat(40) }))
  fireEvent.click(screen.getByText("读取 GitHub"))
  await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("仓库或提交已变化"))
  expect(screen.queryByText("Unit tests")).toBeNull()
})
