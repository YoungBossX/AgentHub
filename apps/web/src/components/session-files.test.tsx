import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { SessionFiles } from "./session-files"

vi.mock("./local-code-editor", () => ({ LocalCodeEditor: ({ value, onChange }: { value: string; onChange: (value: string) => void }) =>
  <textarea aria-label="完整源码" value={value} onChange={event => onChange(event.target.value)} /> }))

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const path = "apps/demo/src/App.tsx"
const other = "apps/demo/src/styles.css"
const head = "a".repeat(40)
const index = { head, files: [path, other].map((name, i) => ({
  path: name, editable: true, bytes: 10, tracked: !i, targetId: "demo-frontend",
})), sources: { "demo-frontend": "evidence" } }
const source = { head, path, sha256: "b".repeat(64), content: "first\r\nsecond\r\n" }
const operation = { id: "op", state: "prepared", patch: "-first", files: [{ path, beforeSha256: source.sha256 }] }
const view = (sessionId = "one") => <SessionFiles sessionId={sessionId} backendUrl="http://local" />

it("keeps managed static markup in a sandbox without using the original source as HTML", async () => {
  const entry = { ...index.files[0], path: "index.html", targetId: "external-session-1", editable: false }
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({ ...index, files: [entry], sources: {} }))
    .mockResolvedValueOnce(Response.json({ ...source, path: entry.path, content: "<script>bad()</script>", staticPreview: "<h1>Safe</h1>" })))
  render(view())
  fireEvent.click(await screen.findByText("index.html"))
  fireEvent.click(await screen.findByText("静态预览"))
  const frame = screen.getByTitle("项目静态预览")
  expect(frame.getAttribute("sandbox")).toEqual("")
  expect(frame.getAttribute("srcdoc")).toEqual("<h1>Safe</h1>")
})
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }))
const change = (name: string, value: string) => fireEvent.change(screen.getByLabelText(name), { target: { value } })
function server() {
  const fetch = vi.fn(async (url: string, options: RequestInit) => {
    const body = JSON.parse(String(options.body))
    if (url.endsWith("/prepare")) return Response.json(operation)
    if (url.endsWith("/apply")) return Response.json({ ...operation, state: "applied" })
    return Response.json(body.path ? { ...source, path: body.path } : index)
  })
  vi.stubGlobal("fetch", fetch)
  return fetch
}

it("browses a read-only tree, filters untracked paths, searches lines and explicitly copies only the relative path", async () => {
  const fetch = server().mockResolvedValueOnce(Response.json({ ...index, sources: {} }))
  const writeText = vi.fn()
  vi.stubGlobal("navigator", { clipboard: { writeText } })
  render(view())
  await screen.findByText("App.tsx")
  expect(fetch).toHaveBeenCalledTimes(1)
  click("折叠全部")
  expect(screen.queryByRole("button", { name: "App.tsx" })).toBeNull()
  change("搜索文件路径", "STYLES")
  fireEvent.click(screen.getByText(other))
  await screen.findByLabelText("当前文件内容")
  expect(screen.queryByText("编辑")).toBeNull()
  change("文件内查找", "Second")
  expect(screen.getByLabelText("当前文件内容").textContent).toContain("2  second")
  expect(writeText).not.toHaveBeenCalled()
  click("复制相对路径")
  await screen.findByText("已复制路径")
  expect(writeText).toHaveBeenCalledWith(other)
  expect(fetch.mock.calls[1][1].headers).toMatchObject({ "x-agenthub-control": "local-workspace" })
})

it("ignores late reads for another file, changes of HEAD and other Sessions", async () => {
  const fetch = server()
  const ui = render(view())
  await screen.findByText("App.tsx")
  let finish!: (response: Response) => void
  fetch.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  click("App.tsx")
  fireEvent.click(screen.getByText("styles.css"))
  await screen.findByLabelText("当前文件内容")
  await act(async () => finish(Response.json({ ...source, content: "old" })))
  expect(screen.queryByText("old")).toBeNull()
  fetch.mockResolvedValueOnce(Response.json({ ...source, head: "changed" }))
  click("App.tsx")
  expect((await screen.findByRole("alert")).textContent).toContain("分支已变化")
  fetch.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  fireEvent.click(screen.getByText("styles.css"))
  ui.rerender(view("two"))
  await act(async () => finish(Response.json({ ...source, path: other, content: "foreign" })))
  await screen.findByText("App.tsx")
  expect(screen.queryByLabelText("当前文件内容")).toBeNull()
  expect(fetch.mock.calls.at(-1)?.[0]).toContain("/two/files")
})

it("requires separate review and confirmation for a destructive operation, then refreshes", async () => {
  const fetch = server()
  render(view())
  fireEvent.click(await screen.findByText("App.tsx"))
  await screen.findByLabelText("当前文件内容")
  click("移动或重命名")
  change("目标路径", "next.tsx")
  click("检查并生成差异")
  await screen.findByLabelText("拟应用差异")
  expect(fetch).toHaveBeenCalledTimes(3)
  expect(JSON.parse(String(fetch.mock.calls[2][1].body))).toMatchObject({
    path, head, sha256: source.sha256, action: "move", destination: "apps/demo/src/next.tsx", sourceArtifactId: "evidence",
  })
  change("目标路径", "renamed.tsx")
  expect(screen.queryByLabelText("拟应用差异")).toBeNull()
  click("检查并生成差异")
  await screen.findByLabelText("拟应用差异")
  click("确认移动或重命名并应用差异")
  await screen.findByText(/用户修改已应用/)
  expect(fetch.mock.calls.filter(([url]) => url.endsWith("/apply"))).toHaveLength(1)
  await waitFor(() => expect(fetch.mock.calls.at(-1)?.[0]).toContain("/one/files"))
})

it("preserves CRLF and the draft operation ID after a failed preparation", async () => {
  const fetch = server()
  render(view())
  fireEvent.click(await screen.findByText("App.tsx"))
  await screen.findByLabelText("当前文件内容")
  click("编辑")
  change("完整源码", "another\nline\n")
  fetch.mockRejectedValueOnce(new Error("offline"))
  click("检查并生成差异")
  await screen.findByRole("alert")
  click("检查并生成差异")
  await screen.findByLabelText("拟应用差异")
  expect(fetch.mock.calls[2][1].body).toEqual(fetch.mock.calls[3][1].body)
  expect(JSON.parse(String(fetch.mock.calls[3][1].body)).content).toEqual("another\r\nline\r\n")
})
