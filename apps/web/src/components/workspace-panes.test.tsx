import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { LazyTab, useWorkspacePanes, WorkspacePanes, WorkspaceTabs } from "./workspace-panes"

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  localStorage.clear()
})

function Example({ session = "one" }: { session?: string }) {
  const controller = useWorkspacePanes("work", session)
  return <>
    <WorkspaceTabs controller={controller} tasks={0} results={0} />
    <WorkspacePanes controller={controller}>
      {{
        conversation: <input aria-label="草稿" />,
        process: <p>任务明细</p>,
        monitor: <p>观察明细</p>,
        files: <p>文件明细</p>,
        results: <p>成果明细</p>,
        git: controller.layout.tabs.includes("git") && <LazyTab visible={controller.visible.includes("git")}>
          <input aria-label="提交内容" />
        </LazyTab>,
      }}
    </WorkspacePanes>
  </>
}
const button = (name: string | RegExp) => screen.getByRole("button", { name })

function desktop() {
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} })
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1000)
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(500)
}

it("persists only layout metadata per session and restores split sizes on return", () => {
  desktop()
  const { rerender } = render(<Example />)
  const draft = screen.getByLabelText("草稿")
  fireEvent.change(draft, { target: { value: "不应写入布局" } })
  fireEvent.click(button("向右分屏"))
  const divider = screen.getByRole("separator", { name: "调整左右窗格" })
  fireEvent.keyDown(divider, { key: "ArrowRight" })
  expect(divider.getAttribute("aria-valuenow")).toBe("55")
  expect(screen.getByLabelText("草稿")).toBe(draft)
  expect(localStorage.getItem("agenthub.tabs.v3.work.one")).not.toContain("不应写入布局")
  rerender(<Example session="two" />)
  expect(screen.queryByRole("separator")).toBeNull()
  rerender(<Example />)
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe("55")
  fireEvent.doubleClick(screen.getByRole("separator"))
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe("50")
  fireEvent.click(button("向下分屏"))
  expect(screen.getAllByRole("separator")).toHaveLength(2)
  fireEvent.click(button("合并分屏"))
  expect(screen.queryByRole("separator")).toBeNull()
})

it("opens Git lazily, preserves its draft on switching and closes only on explicit removal", () => {
  render(<Example />)
  expect(screen.queryByLabelText("提交内容")).toBeNull()
  fireEvent.click(button("Git"))
  const subject = screen.getByLabelText("提交内容")
  fireEvent.change(subject, { target: { value: "保留说明" } })
  fireEvent.click(button("对话"))
  fireEvent.click(button("Git"))
  expect(screen.getByLabelText("提交内容")).toBe(subject)
  fireEvent.click(button("关闭当前标签"))
  expect(screen.queryByLabelText("提交内容")).toBeNull()
  fireEvent.change(screen.getByLabelText("重新打开标签"), { target: { value: "git" } })
  expect((screen.getByLabelText("提交内容") as HTMLInputElement).value).toBe("")
})

it("supports keyboard tab order and works when browser storage is blocked", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw Error() })
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw Error() })
  render(<Example />)
  fireEvent.keyDown(button(/执行过程/), { altKey: true, key: "ArrowLeft" })
  expect(screen.getAllByRole("button")[0].textContent).toContain("执行过程")
  fireEvent.keyDown(button("对话"), { key: "Delete" })
  expect(screen.queryByRole("button", { name: "对话" })).toBeNull()
  fireEvent.click(button("恢复默认布局"))
  expect(screen.getAllByRole("button")[0]).toBe(button("对话"))
})

it("keeps a legacy split and adds the monitor once, respecting a subsequent explicit close", () => {
  desktop()
  localStorage.setItem("agenthub.tabs.v1.work.one", JSON.stringify({
    tabs: ["process", "conversation"], active: "process",
    tree: { axis: "x", first: "conversation", second: "process", ratio: .6 },
  }))
  const first = render(<Example />)
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe("60")
  expect(screen.queryByRole("button", { name: "Git" })).toBeNull()
  fireEvent.click(button("Bot 观察"))
  expect(screen.getByText("观察明细").closest("[data-pane]")?.hasAttribute("hidden")).toBe(false)
  expect(screen.getByLabelText("草稿").closest("[data-pane]")?.hasAttribute("hidden")).toBe(false)
  fireEvent.click(button("关闭当前标签"))
  first.unmount()
  render(<Example />)
  expect(screen.queryByRole("button", { name: "Bot 观察" })).toBeNull()
  fireEvent.change(screen.getByLabelText("重新打开标签"), { target: { value: "monitor" } })
  expect(button("Bot 观察").getAttribute("aria-pressed")).toBe("true")
})

it("upgrades monitor-era layouts without reopening closed tabs", () => {
  localStorage.setItem("agenthub.tabs.v2.work.one", JSON.stringify({
    tabs: ["conversation", "process"], active: "process", tree: "process",
  }))
  const first = render(<Example />)
  expect(screen.queryByRole("button", { name: "Bot 观察" })).toBeNull()
  fireEvent.click(button("文件"))
  fireEvent.click(button("关闭当前标签"))
  first.unmount()
  render(<Example />)
  expect(screen.queryByRole("button", { name: "文件" })).toBeNull()
})
