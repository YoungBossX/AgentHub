import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"

import Home from "./page"
import { createWorkspaceSession, listWorkspaceAgents, listWorkspaceSessions, type AgentContact, type WorkspaceSession } from "@/lib/api"

const push = vi.hoisted(() => vi.fn())
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }))

vi.mock("@/components/health-card", () => ({
  HealthCard: () => <aside data-testid="health-card">Backend health</aside>,
}))

vi.mock("@/components/workspace-shell", () => ({
  WorkspaceShell: ({
    healthSlot,
    initialAgents,
  }: {
    healthSlot?: ReactNode
    initialAgents: AgentContact[]
  }) => (
    <section data-testid="workspace-shell">
      Workspace shell
      <span data-testid="agent-count">{initialAgents.length}</span>
      {healthSlot ? <div data-testid="health-slot">{healthSlot}</div> : null}
    </section>
  ),
}))

vi.mock("@/lib/api", () => ({
  createWorkspaceSession: vi.fn(),
  getBackendHealth: vi.fn(async () => ({
    database: "ready",
    service: "agenthub-api",
    status: "ok",
  })),
  getDemoWorkspace: vi.fn(async () => ({
    createdAt: "2026-05-16T00:00:00Z",
    defaultBranch: "main",
    id: "workspace-1",
    name: "AgentHub Demo",
    repoUrl: "local://apps/demo",
    rootPath: "apps/demo",
  })),
  listWorkspaceAgents: vi.fn(async () => [
    {
      adapterType: "scripted_mock",
      avatarInitials: "MO",
      capabilityTags: ["planning"],
      contactType: "agent",
      description: "Plans the workflow.",
      displayName: "Manager / Orchestrator",
      id: "agent-orchestrator",
      providerId: "local-scripted-mock",
      role: "orchestrator",
      safeForReview: true,
      safeForWrite: false,
      status: "available",
      supportedModes: ["read_only"],
      supportedTargets: ["demo-frontend"],
    },
  ]),
  listWorkspaceSessions: vi.fn(async () => []),
}))

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const params = (value: Record<string, string | string[]> = {}) => ({
  searchParams: Promise.resolve(value),
})

function session(id: string, title: string, archivedAt: string | null = null): WorkspaceSession {
  return {
    id, title, archivedAt, workspaceId: "workspace-1", sessionType: "group",
    status: "active", boundBranch: "main", worktreePath: "fixture",
    createdAt: "2026-05-16T00:00:00Z", updatedAt: "2026-05-16T00:00:00Z", lastMessageAt: null,
  }
}

describe("Home", () => {
  it("starts with repository task workspaces without preloading agent contacts", async () => {
    vi.mocked(listWorkspaceSessions).mockResolvedValueOnce([
      session("s-one", "Adjust layout"),
      session("s-archived", "Old preview", "2026-05-17T00:00:00Z"),
    ])
    render(await Home(params()))

    expect(screen.getByRole("heading", { name: "AgentHub Demo" })).toBeTruthy()
    expect(screen.getByRole("link", { name: "Adjust layout" }).getAttribute("href")).toBe("/?session=s-one")
    expect(screen.queryByRole("link", { name: "Old preview" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: /已归档/ }))
    expect(screen.getByRole("link", { name: "Old preview" }).getAttribute("href")).toBe("/?session=s-archived")
    expect(screen.getByRole("button", { name: "新建任务工作区" })).toBeTruthy()
    expect(createWorkspaceSession).not.toHaveBeenCalled()
    expect(screen.queryByTestId("workspace-shell")).toBeNull()
    expect(listWorkspaceAgents).not.toHaveBeenCalled()
  })

  it("creates once before navigating to the returned session, never to the first existing task", async () => {
    vi.mocked(listWorkspaceSessions).mockResolvedValueOnce([session("old", "Existing task")])
    let finish!: (created: WorkspaceSession) => void
    vi.mocked(createWorkspaceSession).mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    render(await Home(params()))

    const button = screen.getByRole("button", { name: "新建任务工作区" })
    fireEvent.click(button)
    fireEvent.click(button)
    expect(button.hasAttribute("disabled")).toBe(true)
    expect(createWorkspaceSession).toHaveBeenCalledTimes(1)
    expect(createWorkspaceSession).toHaveBeenCalledWith(process.env.BACKEND_URL ?? "http://127.0.0.1:8000", "workspace-1", "会话 2")
    expect(push).not.toHaveBeenCalled()
    expect(screen.queryByTestId("workspace-shell")).toBeNull()

    finish(session("new&task", "会话 2"))
    await waitFor(() => expect(push).toHaveBeenCalledWith("/?session=new%26task"))
    expect(push).toHaveBeenCalledTimes(1)
  })

  it("keeps the overview available after failure and rejects a reused session ID", async () => {
    const old = session("old", "Existing task")
    vi.mocked(listWorkspaceSessions).mockResolvedValueOnce([old])
    vi.mocked(createWorkspaceSession).mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(old)
    render(await Home(params()))
    const button = screen.getByRole("button", { name: "新建任务工作区" })
    for (let attempt = 1; attempt <= 2; attempt++) {
      fireEvent.click(button)
      expect(await screen.findByRole("alert")).toBeTruthy()
      expect(button.hasAttribute("disabled")).toBe(false)
      expect(createWorkspaceSession).toHaveBeenCalledTimes(attempt)
      expect(push).not.toHaveBeenCalled()
    }
  })

  it("surfaces pinned and recent tasks without flooding the first view with smoke sessions", async () => {
    vi.mocked(listWorkspaceSessions).mockResolvedValueOnce([
      ...Array.from({ length: 70 }, (_, i) => session(`smoke-${i}`, "Smoke session")),
      ...Array.from({ length: 12 }, (_, i) => ({ ...session(`recent-${i}`, `Recent ${i}`), updatedAt: new Date(Date.UTC(2026, 10, i + 1)).toISOString() })),
      { ...session("important", "Keep this visible"), pinnedAt: "2026-05-18T00:00:00Z" },
    ])
    render(await Home(params()))

    const pinned = screen.getByRole("region", { name: "置顶任务" })
    expect(within(pinned).getByRole("link", { name: "Keep this visible" })).toBeTruthy()
    const recent = screen.getByRole("region", { name: "最近任务" })
    expect(within(recent).getAllByRole("link").map((link) => link.getAttribute("aria-label"))).toEqual(
      ["Recent 11", "Recent 10", "Recent 9", "Recent 8", "Recent 7", "Recent 6", "Recent 5", "Recent 4"],
    )
    expect(screen.queryByRole("link", { name: "Smoke session" })).toBeNull()
    fireEvent.click(within(recent).getByRole("button", { name: /其余 4 个任务/ }))
    expect(within(recent).getAllByRole("link")).toHaveLength(12)
    fireEvent.click(screen.getByRole("button", { name: /测试会话/ }))
    expect(screen.getAllByRole("link", { name: "Smoke session" })).toHaveLength(8)
  })

  it("searches collapsed groups by title or branch", async () => {
    vi.mocked(listWorkspaceSessions).mockResolvedValueOnce([
      session("visible", "Normal task"),
      { ...session("archived", "Archived experiment", "2026-05-17T00:00:00Z"), boundBranch: "experiment/a" },
      session("smoke", "Smoke session"),
    ])
    render(await Home(params()))
    const search = screen.getByRole("searchbox", { name: "搜索任务" })
    fireEvent.change(search, { target: { value: " EXperiment/A " } })
    expect(screen.getByRole("link", { name: "Archived experiment" }).getAttribute("href")).toBe("/?session=archived")
    expect(screen.queryByRole("link", { name: "Normal task" })).toBeNull()
    fireEvent.change(search, { target: { value: "Smoke session" } })
    expect(screen.getByRole("link", { name: "Smoke session" })).toBeTruthy()
    fireEvent.change(search, { target: { value: "no-matching-task" } })
    expect(screen.getByText("没有匹配的任务")).toBeTruthy()
  })

  it("keeps existing session deep links in the command-center", async () => {
    render(await Home(params({ session: "s-one" })))

    const workspaceShell = screen.getByTestId("workspace-shell")

    expect(workspaceShell.parentElement?.className).toContain("h-screen")
    expect(workspaceShell.parentElement?.className).toContain("overflow-hidden")
    expect(workspaceShell.parentElement?.className).not.toContain("max-w-[1440px]")
    expect(screen.getByTestId("health-card")).toBeTruthy()
    expect(screen.getByTestId("health-slot")).toBeTruthy()
    expect(screen.getByTestId("agent-count").textContent).toBe("1")
  })

  it("keeps an explicit path to the existing conversation and session creator", async () => {
    render(await Home(params({ entry: "conversation" })))
    expect(screen.getByTestId("workspace-shell")).toBeTruthy()
  })
})
