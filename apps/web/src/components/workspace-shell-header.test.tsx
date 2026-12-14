import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { useWorkspacePanes } from "./workspace-panes"
import { WorkspaceHeader } from "./workspace-shell-header"

function Header(props: Omit<Parameters<typeof WorkspaceHeader>[0], "panes">) {
  const panes = useWorkspacePanes("workspace", "test-header")
  return <WorkspaceHeader {...props} panes={panes} />
}

afterEach(cleanup)

it("labels the execution modes and allows choosing a coordinator", () => {
  const onModeChange = vi.fn()
  render(<Header conversationMode="direct" onModeChange={onModeChange}
    selectedSessionTitle="Task" taskCount={0} stages={[]}
    artifactCount={0} onToggleSidebar={vi.fn()} onToggleInspector={vi.fn()} />)
  expect(screen.getByRole("button", { name: "单 Bot" }).getAttribute("aria-pressed")).toBe("true")
  fireEvent.click(screen.getByRole("button", { name: "主控协作" }))
  expect(onModeChange).toHaveBeenCalledWith("group")
})

it("offers a dedicated Diff review shortcut only when its current session has a Diff", () => {
  const review = vi.fn()
  const props = {
    conversationMode: "direct" as const, onModeChange: vi.fn(),
    selectedSessionTitle: "Task", taskCount: 1, stages: [],
    artifactCount: 1, onToggleSidebar: vi.fn(), onToggleInspector: vi.fn(),
  }
  const view = render(<Header {...props} />)
  expect(screen.queryByRole("button", { name: "审阅 Diff" })).toBeNull()
  view.rerender(<Header {...props} onReviewDiff={review} />)
  fireEvent.click(screen.getByRole("button", { name: "审阅 Diff" }))
  expect(review).toHaveBeenCalledOnce()
})
