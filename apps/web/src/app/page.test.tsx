import { cleanup, render, screen } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"

import Home from "./page"
import { listWorkspaceAgents, listWorkspaceSessions, type AgentContact, type WorkspaceSession } from "@/lib/api"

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
    expect(screen.getByText("Old preview").closest("details")).not.toBeNull()
    expect(screen.getByRole("link", { name: "新建任务工作区" }).getAttribute("href")).toBe("/?entry=conversation")
    expect(screen.queryByTestId("workspace-shell")).toBeNull()
    expect(listWorkspaceAgents).not.toHaveBeenCalled()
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
