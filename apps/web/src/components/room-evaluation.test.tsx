import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { RoomEvaluation, type Evaluation } from "./room-evaluation"

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const candidates = [{ runId: "a", bot: { alias: "alpha" } }, { runId: "b", bot: { alias: "bravo" } }]
const props = { url: "/coding/b", enabled: true, busy: false, comparing: false, candidates,
  run: (fn: () => Promise<void>) => fn(), reload: vi.fn() }

it("selects baseline project cases without sending paths, examples or commands", async () => {
  const request = vi.fn(async () => Response.json({}))
  vi.stubGlobal("fetch", request)
  render(<RoomEvaluation {...props} />)
  const select = screen.getByLabelText("验收范围") as HTMLSelectElement
  expect(select.value).toBe("source")
  fireEvent.change(select, { target: { value: "project" } })
  expect(screen.getByText(/基线中的 agenthub.tests.json/)).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: "验收合并结果" }))
  await waitFor(() => expect(props.reload).toHaveBeenCalled())
  expect(request).toHaveBeenCalledWith("/coding/b/evaluate", expect.objectContaining({
    body: JSON.stringify({ profile: "project", runIds: ["a", "b"] }),
  }))
})

it("keeps Docker execution opt-in and submits only a newly reviewed ticket", async () => {
  const review = {
    ticket: "one-use", tests: ["src/limits.test.mjs"], runner: "Node.js · node:test", fileCount: 74,
    base: "0".repeat(40), imageId: "sha256:" + "a".repeat(64), testDigest: "c".repeat(64),
    limits: { seconds: 20, memoryMiB: 384, cpus: 1, pids: 64 },
    inputs: [{ runIds: ["a", "b"], changed: ["src/limit.mjs"], snapshotDigest: "b".repeat(64), bytes: 2100 }],
  }
  const request = vi.fn(async () => Response.json(review))
  vi.stubGlobal("fetch", request)
  const {rerender} = render(<RoomEvaluation {...props} />)
  expect(screen.queryByRole("option", {name:/隔离项目测试/})).toBeNull()
  rerender(<RoomEvaluation {...props} projectTestsEnabled />)
  fireEvent.change(screen.getByLabelText("验收范围"), {target: {value:"isolated"}})
  expect(request).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText("核对隔离测试"))
  expect(await screen.findByText("src/limits.test.mjs")).toBeTruthy()
  expect(screen.getByText(/20 秒/)).toBeTruthy()
  expect(screen.getByText(/禁网/)).toBeTruthy()
  expect(screen.getByText(/@alpha \+ @bravo/)).toBeTruthy()
  expect(request).toHaveBeenCalledWith("/coding/b/project-tests", expect.objectContaining({
    body: JSON.stringify({runIds:["a", "b"]}),
  }))
  fireEvent.click(screen.getByText("取消测试"))
  expect(screen.queryByText("确认运行隔离测试")).toBeNull()
  expect(request).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByText("核对隔离测试"))
  fireEvent.click(await screen.findByText("确认运行隔离测试"))
  await waitFor(() => expect(request).toHaveBeenCalledTimes(3))
  expect(request).toHaveBeenLastCalledWith("/coding/b/project-tests", expect.objectContaining({
    body: JSON.stringify({runIds:["a","b"],confirm:true,ticket:"one-use"}),
  }))
})

it("puts the real test outcome ahead of the static scope without hiding incomplete checks", () => {
  const report: Evaluation = { profile: "isolated", recommendation: null, reason: "请核对", fingerprint: "a".repeat(64),
    policy: "test", results: [{ runIds: ["a","b"], status: "partial", checks: [
      {kind: "types", status: "skipped", detail: "未配置类型", files: []},
      {kind: "projectTests", status: "passed", detail: "通过 3/3", files: []},
    ], scopes: [{language: "js", mode: "incremental", checkedBytes: 100, totalFiles: 72, affectedFiles: 3, files: [],
      batches: 1, completedBatches: 1, limitations: ["未解析的导入"]}] }],
  }
  render(<RoomEvaluation {...props} enabled={false} report={report} />)
  const article = screen.getByRole("article").textContent!
  expect(article.indexOf("通过 3/3")).toBeLessThan(article.indexOf("增量检查"))
  expect(article).toContain("部分完成")
  expect(article).toContain("未配置类型")
})

it("separates the known type subset from all compiled files", () => {
  const report: Evaluation = {
    profile: "source", recommendation: null, reason: "人工核对", fingerprint: "a".repeat(64), policy: "v2",
    results: [{ runIds: ["a", "b"], status: "partial",
      checks: [{kind: "types", status: "skipped", detail: "依赖不完整，仅核对了 1/2 个文件的类型", files: []}],
      scopes: [{ language: "js", mode: "incremental", totalFiles: 300, affectedFiles: 2, checkedBytes: 2100,
        files: ["src/limit.ts", "src/limit.test.ts"], partialTypeFiles: ["src/limit.ts"],
        batches: 1, completedBatches: 1, limitations: ["涉及未解析的导入或动态依赖"] }],
    }],
  }
  render(<RoomEvaluation {...props} enabled={false} report={report} />)
  expect(screen.getByText("类型 · 未完成")).toBeTruthy()
  const details = screen.getByText("已核对类型的文件（1/2）").closest("details")!
  expect(details.textContent).toContain("src/limit.ts")
  expect(details.textContent).not.toContain("src/limit.test.ts")
})

it("shows the sealed manifest and case counts in a delivered report", () => {
  const report: Evaluation = {
    profile: "project", recommendation: null, reason: "人工核对", fingerprint: "c".repeat(64), policy: "v2",
    results: [{ runIds: ["a","b"], status: "passed", checks: [],
      projectCases: { path: "tests/agenthub.tests.json", total: 8, digest: "b".repeat(64), targets: ["src/id.ts"] } }],
  }
  render(<RoomEvaluation {...props} enabled={false} report={report} />)
  expect(screen.getByText(/tests\/agenthub.tests.json/)).toBeTruthy()
  expect(screen.getByText(/8 个项目用例/)).toBeTruthy()
  expect(screen.getByTitle("b".repeat(64))).toBeTruthy()
  expect(screen.queryByRole("button")).toBeNull()
})
