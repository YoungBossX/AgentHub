import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { WorkspaceHeader } from "./workspace-shell-header"

afterEach(cleanup)

it("labels the execution modes and allows choosing a coordinator", () => {
  const onModeChange = vi.fn()
  render(<WorkspaceHeader conversationMode="direct" onModeChange={onModeChange}
    selectedSessionTitle="Task" taskCount={0} stages={[]} view="conversation"
    onViewChange={vi.fn()} artifactCount={0} onToggleSidebar={vi.fn()} onToggleInspector={vi.fn()} />)
  expect(screen.getByRole("button", { name: "单 Bot" }).getAttribute("aria-pressed")).toBe("true")
  fireEvent.click(screen.getByRole("button", { name: "主控协作" }))
  expect(onModeChange).toHaveBeenCalledWith("group")
})

it("offers a dedicated Diff review shortcut only when its current session has a Diff", () => {
  const review = vi.fn()
  const props = {
    conversationMode: "direct" as const, onModeChange: vi.fn(),
    selectedSessionTitle: "Task", taskCount: 1, stages: [], view: "process" as const,
    onViewChange: vi.fn(), artifactCount: 1, onToggleSidebar: vi.fn(), onToggleInspector: vi.fn(),
  }
  const view = render(<WorkspaceHeader {...props} />)
  expect(screen.queryByRole("button", { name: "审阅 Diff" })).toBeNull()
  view.rerender(<WorkspaceHeader {...props} onReviewDiff={review} />)
  fireEvent.click(screen.getByRole("button", { name: "审阅 Diff" }))
  expect(review).toHaveBeenCalledOnce()
})
