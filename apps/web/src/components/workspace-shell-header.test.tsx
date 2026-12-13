import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { WorkspaceHeader } from "./workspace-shell-header"

afterEach(cleanup)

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
