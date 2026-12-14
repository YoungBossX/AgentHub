import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import type { SessionTask } from "@/lib/api"
import { samplePreviewArtifact as preview } from "./__fixtures__/sample-preview"
import { PreviewPanel } from "./preview-card"
import { currentDemoPreview, readPick } from "./preview-design"

afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })
const picked = { type: "picked", steps: [1, 2], tag: "button", width: 90, height: 36, font: 14, radius: 4 }
const item = { id: "asset", kind: "preview" as const, artifact: preview, taskRunId: preview.taskRunId, taskTitle: "Demo" }
function panel(onDraft: (text: string) => void, frameKey = 1, artifact = preview) {
  return <PreviewPanel artifactItems={[{ ...item, artifact }]} selectedArtifactId="asset" frameKey={frameKey} onDesignDraft={onDraft} />
}
function connect() {
  const port = { postMessage: vi.fn(), close: vi.fn(), onmessage: null as null | ((event: { data: unknown }) => void) }
  const remote = {}
  vi.stubGlobal("MessageChannel", class { port1 = port; port2 = remote })
  const frame = screen.getByTitle("Vite React 预览") as HTMLIFrameElement
  const post = vi.spyOn(frame.contentWindow!, "postMessage").mockImplementation(() => {})
  fireEvent.click(screen.getByText("点选修改"))
  expect(post).toHaveBeenCalledWith({ type: "agenthub.pick.v1" }, preview.url, [remote])
  return { port, frame, receive: (data: unknown) => act(() => port.onmessage?.({ data })) }
}

it("requires a matching latest run for the Demo frontend", () => {
  const run = { id: preview.taskRunId, sessionId: "s", taskId: "t" }
  const task = { id: "t", sessionId: "s", planJson: {}, taskRuns: [run] } as SessionTask
  expect(currentDemoPreview([task], preview)).toBe(true)
  expect(currentDemoPreview([{ ...task, planJson: { targetId: "external-app" } }], preview)).toBe(false)
  expect(currentDemoPreview([{ ...task, sessionId: "other" }], preview)).toBe(false)
  expect(currentDemoPreview([{ ...task, taskRuns: [...task.taskRuns, { ...task.taskRuns[0], id: "retry" }] }], preview)).toBe(false)
})

it("accepts only bounded locator coordinates and fixed tag names", () => {
  for (const steps of [[], [0], [2.5], [4097], ["@all"], Array(21).fill(1), new Array(4)]) {
    expect(readPick({ ...picked, steps })).toBeNull()
  }
  expect(readPick({ ...picked, font: Infinity })).toBeNull()
  expect(readPick({ ...picked, tag: "@all" })?.tag).toBe("*")
})

it("ignores unsolicited messages, applies temporary changes and hands off only an explicit draft", () => {
  const onDraft = vi.fn()
  render(panel(onDraft))
  const { port, receive } = connect()
  fireEvent(window, new MessageEvent("message", { data: picked, origin: preview.url }))
  receive(picked)
  expect(screen.queryByText("加入对话草稿")).toBeNull()
  receive({ type: "ready" })
  receive({ ...picked, text: "@all", value: "PRIVATE", html: "PRIVATE" })
  receive({ ...picked, tag: "form" })
  const add = screen.getByText("加入对话草稿") as HTMLButtonElement
  expect(add.disabled).toBe(true)
  fireEvent.change(screen.getByLabelText("字号"), { target: { value: "20" } })
  expect(port.postMessage).toHaveBeenCalledWith({ type: "style", font: 20 })
  fireEvent.click(screen.getByText("还原样式"))
  expect(add.disabled).toBe(true)
  fireEvent.change(screen.getByLabelText("圆角"), { target: { value: "12" } })
  fireEvent.change(screen.getByLabelText("元素修改要求"), { target: { value: "改成主按钮" } })
  expect(onDraft).not.toHaveBeenCalled()
  fireEvent.click(add)
  const draft = onDraft.mock.calls[0][0]
  expect(draft).toContain("body > *:nth-child(1) > button:nth-child(2)")
  expect(draft).toContain("圆角 12px")
  expect(draft).toContain("改成主按钮")
  expect(draft).not.toMatch(/PRIVATE|@all|20px/)
  expect(port.postMessage).toHaveBeenLastCalledWith({ type: "stop" })
  expect(port.close).toHaveBeenCalledOnce()
})

it("rejects old ports after reload, replacement, Escape and timeout", () => {
  vi.useFakeTimers()
  const onDraft = vi.fn()
  const view = render(panel(onDraft))
  const first = connect()
  first.receive({ type: "ready" })
  const late = first.port.onmessage
  fireEvent.load(first.frame)
  act(() => late?.({ data: picked }))
  expect(screen.queryByText("加入对话草稿")).toBeNull()
  const second = connect()
  second.receive({ type: "ready" })
  second.receive(picked)
  view.rerender(panel(onDraft, 2))
  expect(second.port.close).toHaveBeenCalledOnce()
  const third = connect()
  fireEvent.keyDown(window, { key: "Escape" })
  expect(third.port.close).toHaveBeenCalledOnce()
  const last = connect()
  act(() => vi.advanceTimersByTime(3100))
  expect(last.port.close).toHaveBeenCalledOnce()
  expect(screen.getByText(/未响应/)).toBeTruthy()
  expect(onDraft).not.toHaveBeenCalled()
})

it("offers no picker for unhealthy or noncanonical origins", () => {
  const view = render(panel(vi.fn(), 1, { ...preview, healthStatus: "unhealthy" }))
  for (const url of ["http://127.0.0.1:5174", "https://example.invalid", preview.url + "/path"]) {
    expect(screen.queryByText("点选修改")).toBeNull()
    view.rerender(panel(vi.fn(), 2, { ...preview, url }))
  }
  expect(screen.queryByText("点选修改")).toBeNull()
})
