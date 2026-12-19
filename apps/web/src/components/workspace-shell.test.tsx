import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ApiRequestError, type ChatMessage } from "@/lib/api"

import { samplePreviewArtifact } from "./__fixtures__/sample-preview"
import { WorkspaceShell } from "./workspace-shell"

const navigationMocks = vi.hoisted(() => ({
  replace: vi.fn(),
  search: "session=session-1",
}))

const apiMocks = vi.hoisted(() => ({
  approveTaskRun: vi.fn(),
  createPreviewDeployment: vi.fn(),
  createSessionMessage: vi.fn(),
  createTaskRun: vi.fn(),
  createTaskRunReview: vi.fn(),
  createWorkspaceSession: vi.fn(),
  deleteSession: vi.fn(),
  denyTaskRun: vi.fn(),
  forceCodexFailure: vi.fn(),
  getAgentRuntimeConfig: vi.fn(),
  getSessionArtifactWorkbench: vi.fn(),
  interruptTaskRun: vi.fn(),
  listSessionMessages: vi.fn(),
  pinSessionMessage: vi.fn(),
  listSessionTasks: vi.fn(),
  listTaskRunPreviews: vi.fn(),
  retryTaskRun: vi.fn(),
  retryTaskRunWithFallback: vi.fn(),
  saveArtifactWorkbenchEdit: vi.fn(),
  sessionEventsUrl: vi.fn(),
  startTaskRunPreview: vi.fn(),
  stopPreview: vi.fn(),
  updateAgentRuntimeConfig: vi.fn(),
}))

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ replace: navigationMocks.replace }),
  useSearchParams: () => new URLSearchParams(navigationMocks.search),
}))
vi.mock("@/lib/message-history-api", async original => ({
  ...await original<typeof import("@/lib/message-history-api")>(),
  listMessagePage: async (url: string, sessionId: string) => {
    const messages = await apiMocks.listSessionMessages(url, sessionId)
    return { messages, pinnedMessages: messages.filter((row: ChatMessage) => row.pinnedAt).slice(0, 16),
      pinnedTotal: messages.filter((row: ChatMessage) => row.pinnedAt).length, total: messages.length,
      hasOlder: false, hasNewer: false, olderCursor: messages[0]?.id ?? null, newerCursor: messages.at(-1)?.id ?? null,
      latestMessageId: messages.at(-1)?.id ?? null, previewCharacterLimit: 12000 }
  },
}))

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  approveTaskRun: apiMocks.approveTaskRun,
  createPreviewDeployment: apiMocks.createPreviewDeployment,
  createSessionMessage: apiMocks.createSessionMessage,
  createTaskRun: apiMocks.createTaskRun,
  createTaskRunReview: apiMocks.createTaskRunReview,
  createWorkspaceSession: apiMocks.createWorkspaceSession,
  deleteSession: apiMocks.deleteSession,
  denyTaskRun: apiMocks.denyTaskRun,
  forceCodexFailure: apiMocks.forceCodexFailure,
  getAgentRuntimeConfig: apiMocks.getAgentRuntimeConfig,
  getSessionArtifactWorkbench: apiMocks.getSessionArtifactWorkbench,
  interruptTaskRun: apiMocks.interruptTaskRun,
  listSessionMessages: apiMocks.listSessionMessages,
  pinSessionMessage: apiMocks.pinSessionMessage,
  listSessionTasks: apiMocks.listSessionTasks,
  listTaskRunPreviews: apiMocks.listTaskRunPreviews,
  retryTaskRun: apiMocks.retryTaskRun,
  retryTaskRunWithFallback: apiMocks.retryTaskRunWithFallback,
  saveArtifactWorkbenchEdit: apiMocks.saveArtifactWorkbenchEdit,
  sessionEventsUrl: apiMocks.sessionEventsUrl,
  startTaskRunPreview: apiMocks.startTaskRunPreview,
  stopPreview: apiMocks.stopPreview,
  updateAgentRuntimeConfig: apiMocks.updateAgentRuntimeConfig,
}))

const workspace = {
  createdAt: "2026-05-16T00:00:00Z",
  defaultBranch: "main",
  id: "workspace-1",
  name: "AgentHub Demo",
  repoUrl: "local://apps/demo",
  rootPath: "apps/demo",
}

const initialSessions = [
  {
    activeBackendTargetId: "demo-backend",
    activeFrontendTargetId: "demo-frontend",
    boundBranch: "main",
    createdAt: "2026-05-16T00:00:00Z",
    id: "session-1",
    lastMessageAt: "2026-05-16T00:00:00Z",
    memorySnapshotId: "memory-snapshot-123456789",
    sessionType: "demo",
    status: "active",
    title: "Session 1",
    updatedAt: "2026-05-16T00:00:00Z",
    workspaceId: "workspace-1",
    worktreePath: "/repo/.worktrees/session-1",
  },
]

const searchableSessions = [
  initialSessions[0],
  {
    activeBackendTargetId: null,
    activeFrontendTargetId: "external-library-app",
    boundBranch: "main",
    createdAt: "2026-05-16T01:00:00Z",
    id: "session-2",
    lastMessageAt: "2026-05-17T00:00:00Z",
    memorySnapshotId: null,
    sessionType: "demo",
    status: "active",
    title: "Library app rehearsal",
    updatedAt: "2026-05-17T00:00:00Z",
    workspaceId: "workspace-1",
    worktreePath: "/repo/.worktrees/session-2",
  },
  {
    activeBackendTargetId: "external-backend-api",
    activeFrontendTargetId: null,
    boundBranch: "main",
    createdAt: "2026-05-16T02:00:00Z",
    id: "session-3",
    lastMessageAt: null,
    memorySnapshotId: null,
    sessionType: "demo",
    status: "active",
    title: "Backend API cleanup",
    updatedAt: "2026-05-16T02:00:00Z",
    workspaceId: "workspace-1",
    worktreePath: "/repo/.worktrees/session-3",
  },
]

const initialAgents = [
  {
    adapterType: "scripted_mock",
    avatarInitials: "MO",
    capabilityTags: ["planning", "task assignment", "coordination"],
    contactType: "agent",
    description: "Plans the local demo workflow.",
    displayName: "任务协调员",
    id: "agent-orchestrator",
    providerId: "local-scripted-mock",
    role: "orchestrator",
    safeForReview: true,
    safeForWrite: false,
    status: "available",
    supportedModes: ["read_only"],
    supportedTargets: ["demo-frontend", "demo-backend"],
  },
  {
    adapterType: "codex",
    avatarInitials: "FE",
    capabilityTags: ["code_write", "diff_analysis", "preview"],
    contactType: "agent",
    description: "负责页面布局、样式和交互，在指定的前端项目中修改代码。",
    displayName: "前端开发",
    id: "agent-frontend",
    providerId: "local-codex-cli",
    role: "frontend",
    safeForReview: false,
    safeForWrite: true,
    status: "available",
    supportedModes: ["frontend"],
    supportedTargets: ["demo-frontend", "external-frontend"],
  },
  {
    adapterType: "claude_code",
    avatarInitials: "RV",
    capabilityTags: ["planned", "read-only", "non-blocking review"],
    contactType: "placeholder",
    description: "检查代码改动中的问题和风险，提供审查建议。",
    displayName: "代码审查",
    id: "virtual-review-agent",
    providerId: "local-claude-code-cli",
    role: "review",
    safeForReview: true,
    safeForWrite: false,
    status: "planned",
    supportedModes: ["review", "read_only"],
    supportedTargets: ["demo-frontend", "demo-backend"],
  },
]

const runtimeConfig = {
  availableProfiles: [
    {
      adapterType: "scripted_mock",
      avatarInitials: "MO",
      capabilityTags: ["diff_analysis", "code_review"],
      description: "Plans the local workflow.",
      displayName: "任务协调员",
      id: "agent-orchestrator",
      providerId: "local-scripted-mock",
      role: "orchestrator",
      safeForReview: true,
      safeForWrite: false,
      status: "available",
      supportedModes: ["read_only"],
      supportedRoles: ["orchestrator", "manager"],
      supportedTargets: ["demo-frontend", "demo-backend"],
    },
    {
      adapterType: "codex",
      avatarInitials: "FE",
      capabilityTags: ["code_write", "preview"],
      description: "负责页面布局、样式和交互，在指定的前端项目中修改代码。",
      displayName: "前端开发",
      id: "agent-frontend",
      providerId: "local-codex-cli",
      role: "frontend",
      safeForReview: false,
      safeForWrite: true,
      status: "available",
      supportedModes: ["frontend"],
      supportedRoles: ["frontend"],
      supportedTargets: ["demo-frontend", "external-frontend"],
    },
    {
      adapterType: "codex",
      avatarInitials: "BE",
      capabilityTags: ["code_write", "test_run"],
      description: "Executes bounded backend changes.",
      displayName: "后端开发",
      id: "agent-backend",
      providerId: "local-codex-cli",
      role: "backend",
      safeForReview: false,
      safeForWrite: true,
      status: "available",
      supportedModes: ["backend"],
      supportedRoles: ["backend"],
      supportedTargets: ["demo-backend", "external-backend"],
    },
  ],
  availableProviders: [
    {
      adapterType: "claude_cli",
      authStatus: "unchecked",
      available: true,
      defaultForRoles: ["planner"],
      displayName: "Claude CLI Planner",
      providerId: "claude-cli-planner",
      supportedModes: ["read_only"],
    },
    {
      adapterType: "claude_code",
      authStatus: "unchecked",
      available: true,
      defaultForRoles: ["frontend", "backend"],
      displayName: "Claude Code CLI",
      providerId: "local-claude-code-cli",
      supportedModes: ["frontend", "backend", "review", "debug"],
    },
    {
      adapterType: "codex",
      authStatus: "unchecked",
      available: true,
      defaultForRoles: ["frontend", "backend"],
      displayName: "Codex CLI",
      providerId: "local-codex-cli",
      supportedModes: ["frontend", "backend", "debug"],
    },
  ],
  configSource: "default",
  roles: {
    backend: {
      adapterType: null,
      agentProfileId: null,
      enabled: false,
      fallbackPolicy: "environment_default",
      mode: "backend",
      providerId: null,
      role: "backend",
    },
    frontend: {
      adapterType: null,
      agentProfileId: null,
      enabled: false,
      fallbackPolicy: "environment_default",
      mode: "frontend",
      providerId: null,
      role: "frontend",
    },
    planner: {
      adapterType: null,
      agentProfileId: null,
      apiKeyEnv: "DEEPSEEK_API_KEY",
      availability: "missing_key",
      baseUrl: "https://api.deepseek.com",
      enabled: false,
      fallbackPolicy: "environment_default",
      mode: "read_only",
      model: "deepseek-chat",
      protocol: "openai_compatible_chat",
      providerId: null,
      providerPresetId: "deepseek_api",
      role: "planner",
      timeoutSeconds: null,
    },
    review: {
      adapterType: null,
      agentProfileId: null,
      enabled: false,
      fallbackPolicy: "environment_default",
      mode: "read_only",
      providerId: null,
      role: "review",
    },
  },
  validation: { errors: [], valid: true, warnings: [] },
  workspaceId: "workspace-1",
}

class MockEventSource {
  static instances: MockEventSource[] = []

  onerror: (() => void) | null = null
  onmessage: ((event: MessageEvent) => void) | null = null

  constructor(readonly url: string) {
    MockEventSource.instances.push(this)
  }

  close = vi.fn()
}

function deferred<T>() {
  let reject!: (error: unknown) => void
  let resolve!: (value: T) => void
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise
    reject = rejectPromise
  })
  return { promise, reject, resolve }
}

describe("WorkspaceShell", () => {
  beforeEach(() => {
    localStorage.clear()
    vi.resetAllMocks()
    MockEventSource.instances = []
    navigationMocks.search = "session=session-1"
    vi.stubGlobal("EventSource", MockEventSource)
    apiMocks.sessionEventsUrl.mockReturnValue(
      "http://127.0.0.1:8000/sessions/session-1/events?stream=true",
    )
    apiMocks.getSessionArtifactWorkbench.mockResolvedValue({
      artifacts: [],
      sessionId: "session-1",
    })
    apiMocks.getAgentRuntimeConfig.mockResolvedValue(runtimeConfig)
    apiMocks.updateAgentRuntimeConfig.mockResolvedValue({
      ...runtimeConfig,
      configSource: "workspace",
    })
  })

  afterEach(() => {
    vi.useRealTimers()
    cleanup()
    vi.unstubAllGlobals()
  })

  describe("permanent session deletion", () => {
    const { showModal, close } = HTMLDialogElement.prototype
    beforeEach(() => {
      apiMocks.listSessionMessages.mockResolvedValue([])
      apiMocks.listSessionTasks.mockResolvedValue([])
      apiMocks.deleteSession.mockResolvedValue(undefined)
      HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", "") }
      HTMLDialogElement.prototype.close = function () { this.removeAttribute("open") }
    })
    afterEach(() => {
      // The outer cleanup runs later. Unmount while dialog.close still exists.
      try {
        cleanup()
      } finally {
        HTMLDialogElement.prototype.showModal = showModal
        HTMLDialogElement.prototype.close = close
      }
    })

    it("requires confirmation and moves to the next session only after success", async () => {
      render(<WorkspaceShell backendUrl="http://api" initialAgents={initialAgents}
        initialSessions={searchableSessions} workspace={workspace} />)
      const button = screen.getByRole("button", { name: "删除会话：Session 1" })
      fireEvent.click(button)
      expect(within(screen.getByRole("dialog")).getByText("Session 1")).toBeTruthy()
      expect(screen.getByText(/无法恢复/)).toBeTruthy()
      fireEvent.click(screen.getByRole("button", { name: "取消" }))
      expect(apiMocks.deleteSession).not.toHaveBeenCalled()
      expect(navigationMocks.replace).not.toHaveBeenCalled()
      fireEvent.click(button)
      fireEvent.click(screen.getByRole("button", { name: "永久删除" }))
      await waitFor(() => expect(navigationMocks.replace).toHaveBeenCalledWith("/?session=session-2"))
      expect(apiMocks.deleteSession).toHaveBeenCalledWith("http://api", initialSessions[0])
      expect(screen.queryByLabelText("删除会话：Session 1")).toBeNull()
    })

    it("keeps the last session on failure and returns home after confirmed deletion", async () => {
      apiMocks.deleteSession.mockRejectedValueOnce(new ApiRequestError("请先停止预览"))
      render(<WorkspaceShell backendUrl="http://api" initialAgents={initialAgents}
        initialSessions={initialSessions} workspace={workspace} />)
      const button = screen.getByRole("button", { name: "删除会话：Session 1" })
      fireEvent.click(button)
      fireEvent.click(screen.getByRole("button", { name: "永久删除" }))
      expect(await screen.findByText("请先停止预览")).toBeTruthy()
      expect(navigationMocks.replace).not.toHaveBeenCalled()
      fireEvent.click(screen.getByRole("button", { name: "取消" }))
      fireEvent.click(button)
      fireEvent.click(screen.getByRole("button", { name: "永久删除" }))
      await waitFor(() => expect(navigationMocks.replace).toHaveBeenCalledWith("/"))
      expect(apiMocks.createWorkspaceSession).not.toHaveBeenCalled()
    })

    it("can unmount with an unconfirmed delete dialog still open", () => {
      render(<WorkspaceShell backendUrl="http://api" initialAgents={initialAgents}
        initialSessions={initialSessions} workspace={workspace} />)
      fireEvent.click(screen.getByRole("button", { name: "删除会话：Session 1" }))
      expect(screen.getByRole("dialog")).toBeTruthy()
      expect(apiMocks.deleteSession).not.toHaveBeenCalled()
      // Leave the dialog mounted so teardown exercises its effect cleanup.
    })

    it("deletes a different archived session without navigating away", async () => {
      const archived = { ...searchableSessions[1], archivedAt: "2026-12-14" }
      const deletion = deferred<void>()
      apiMocks.deleteSession.mockReturnValueOnce(deletion.promise)
      render(<WorkspaceShell backendUrl="http://api" initialAgents={initialAgents}
        initialSessions={[initialSessions[0], archived]} workspace={workspace} />)
      fireEvent.click(screen.getByRole("button", { name: "已归档" }))
      fireEvent.click(screen.getByRole("button", { name: "删除会话：Library app rehearsal" }))
      fireEvent.click(screen.getByRole("button", { name: "永久删除" }))
      expect(apiMocks.deleteSession).toHaveBeenCalledWith("http://api", archived)
      expect(screen.getByRole("dialog")).toBeTruthy()
      await act(async () => {
        deletion.resolve()
        await deletion.promise
      })
      expect(screen.queryByRole("dialog")).toBeNull()
      expect(screen.queryByLabelText("删除会话：Library app rehearsal")).toBeNull()
      expect(navigationMocks.replace).not.toHaveBeenCalled()
    })
  })

  it("keeps a single composer, event stream and task list when splitting the workbench", async () => {
    vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} unobserve() {} })
    const width = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(960)
    const height = vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(540)
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    try {
      render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={initialAgents}
        initialSessions={searchableSessions} workspace={workspace} />)
      const input = screen.getByRole("textbox", { name: "消息" }) as HTMLTextAreaElement
      fireEvent.change(input, { target: { value: "未发送草稿" } })
      await waitFor(() => expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(1))
      fireEvent.click(screen.getByRole("button", { name: "向右分屏" }))
      expect(screen.getByRole("region", { name: "会话执行事件" })).toBeTruthy()
      expect(screen.getByRole("region", { name: "对话消息" })).toBeTruthy()
      fireEvent.click(screen.getByRole("button", { name: "向下分屏" }))
      expect(screen.getByRole("region", { name: "会话成果" })).toBeTruthy()
      expect(screen.getByRole("textbox", { name: "消息" })).toBe(input)
      expect(input.value).toBe("未发送草稿")
      expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(1)
      expect(MockEventSource.instances).toHaveLength(1)
      expect(apiMocks.createSessionMessage).not.toHaveBeenCalled()
    } finally {
      width.mockRestore()
      height.mockRestore()
    }
  })

  it("reuses the Session stream in Bot observation and reveals the existing task without starting a run", async () => {
    const now = "2026-12-14T10:10:00Z"
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listTaskRunPreviews.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([{
      id: "watch", title: "观察任务", sessionId: "session-1", intentType: "frontend_change",
      assignedAgentId: "agent-frontend", assignedAgentRole: "frontend", priority: 1, dependsOnTaskIds: [],
      createdAt: now, updatedAt: now, status: "active", planJson: {},
      taskRuns: [{ id: "watch-run", taskId: "watch", sessionId: "session-1", agentId: "agent-frontend",
        adapterType: "codex", state: "streaming", createdAt: now, updatedAt: now, startedAt: now, metricsJson: {} }],
    }])
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={initialAgents}
      initialSessions={searchableSessions} workspace={workspace} />)
    fireEvent.click(screen.getByRole("button", { name: "Bot 观察" }))
    const monitor = within(screen.getByRole("region", { name: "多 Bot 同屏观察" }))
    expect(await monitor.findByText("观察任务")).toBeTruthy()
    const data = JSON.stringify({ id: "evt", taskRunId: "watch-run", eventType: "message.delta",
      createdAt: now, cursor: "evt", payload: { text: "PRIVATE_DELTA" } })
    await act(async () => MockEventSource.instances[0].onmessage?.(new MessageEvent("message", { data })))
    expect(monitor.getByText("Agent 输出更新")).toBeTruthy()
    expect(monitor.queryByText(/PRIVATE_DELTA/)).toBeNull()
    const target = document.getElementById("task-watch")!
    target.scrollIntoView = vi.fn()
    fireEvent.click(monitor.getByRole("button", { name: "查看任务" }))
    await waitFor(() => expect(target.scrollIntoView).toHaveBeenCalledOnce())
    expect(screen.getByRole("region", { name: "会话执行事件" })).toBeTruthy()
    expect(MockEventSource.instances).toHaveLength(1)
    expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(1)
    expect(apiMocks.createTaskRun).not.toHaveBeenCalled()
  })

  it("appends a design request without sending or carrying the draft to another Session", async () => {
    const now = "2026-12-14T12:00:00Z"
    const port = { onmessage: null as null | ((event: { data: unknown }) => void), postMessage: vi.fn(), close: vi.fn() }
    vi.stubGlobal("MessageChannel", class { port1 = port; port2 = {} })
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async () => Response.json([])))
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listTaskRunPreviews.mockResolvedValue([samplePreviewArtifact])
    apiMocks.listSessionTasks.mockResolvedValue([{
      id: "design", title: "Demo 预览", sessionId: "session-1", intentType: "frontend_change", priority: 1,
      assignedAgentId: "agent-frontend", assignedAgentRole: "frontend", dependsOnTaskIds: [], createdAt: now, updatedAt: now,
      status: "completed", planJson: { targetId: "demo-frontend" },
      taskRuns: [{ id: "run-1", taskId: "design", sessionId: "session-1", agentId: "agent-frontend",
        adapterType: "scripted_mock", state: "completed", createdAt: now, updatedAt: now, startedAt: now, endedAt: now, metricsJson: {} }],
    }])
    const shell = () => <WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={initialAgents}
      initialSessions={searchableSessions} workspace={workspace} />
    const view = render(shell())
    const input = () => screen.getByRole("textbox", { name: "消息" }) as HTMLTextAreaElement
    fireEvent.change(input(), { target: { value: "@frontend 原草稿" } })
    fireEvent.click(screen.getByRole("button", { name: /执行过程/ }))
    fireEvent.click(await screen.findByText("预览健康"))
    const trigger = await screen.findByText("点选修改")
    const frame = screen.getByTitle("Vite React 预览") as HTMLIFrameElement
    vi.spyOn(frame.contentWindow!, "postMessage").mockImplementation(() => {})
    fireEvent.click(trigger)
    act(() => {
      port.onmessage?.({ data: { type: "ready" } })
      port.onmessage?.({ data: { type: "picked", steps: [1], tag: "button", font: 14, radius: 4, width: 30, height: 10 } })
    })
    fireEvent.change(screen.getByLabelText("元素修改要求"), { target: { value: "按钮居中" } })
    fireEvent.click(screen.getByText("加入对话草稿"))
    expect(input().value).toMatch(/^@frontend 原草稿[\s\S]*button:nth-child\(1\)[\s\S]*按钮居中$/)
    expect(apiMocks.createSessionMessage).not.toHaveBeenCalled()
    expect(apiMocks.createTaskRun).not.toHaveBeenCalled()
    navigationMocks.search = "session=session-2"
    view.rerender(shell())
    expect(input().value).toBe("")
    expect(screen.queryByText("点选修改")).toBeNull()
  })

  it("sends the first message only to the explicit new session even when another is listed first", async () => {
    navigationMocks.search = "session=session-2"
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    apiMocks.createSessionMessage.mockResolvedValue({ id: "sent", sessionId: "session-2", contentMd: "New task" })
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={initialAgents} initialSessions={searchableSessions} workspace={workspace} />)
    fireEvent.change(screen.getByRole("textbox", { name: "消息" }), { target: { value: "New task" } })
    fireEvent.click(screen.getByRole("button", { name: "发送" }))
    await waitFor(() => expect(apiMocks.createSessionMessage).toHaveBeenCalledTimes(1))
    expect(apiMocks.createSessionMessage.mock.calls[0][1]).toBe("session-2")
    expect(apiMocks.listSessionMessages.mock.calls.every(([, id]) => id === "session-2")).toBe(true)
  })

  it("does not expose the old composer if the session list has not caught up with creation", async () => {
    navigationMocks.search = "session=session-2"
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={initialAgents} initialSessions={initialSessions} workspace={workspace} />)
    await waitFor(() => expect(apiMocks.listSessionMessages).toHaveBeenCalledWith("http://127.0.0.1:8000", "session-2"))
    expect(screen.queryByRole("textbox", { name: "消息" })).toBeNull()
    expect(apiMocks.createSessionMessage).not.toHaveBeenCalled()
  })

  it("keeps one EventSource after a message and resumes each session from its own cursor", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    const view = render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={searchableSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1)
    })
    const firstSessionSource = MockEventSource.instances[0]

    firstSessionSource.onmessage?.(
      new MessageEvent("message", {
        data: JSON.stringify({
          createdAt: "2026-07-14T10:30:00Z",
          cursor: "cursor/session-1?event=1",
          eventType: "task.updated",
          id: "event-1",
          payload: {},
          sequence: 1,
          taskRunId: "run-1",
        }),
      }),
    )

    await waitFor(() => {
      expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(2)
    })
    expect(MockEventSource.instances).toHaveLength(1)

    navigationMocks.search = "session=session-2"
    view.rerender(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={searchableSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(2)
    })
    expect(firstSessionSource.close).toHaveBeenCalledTimes(1)
    expect(apiMocks.sessionEventsUrl).toHaveBeenLastCalledWith(
      "http://127.0.0.1:8000",
      "session-2",
      undefined,
    )

    navigationMocks.search = "session=session-1"
    view.rerender(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={searchableSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(3)
    })
    expect(apiMocks.sessionEventsUrl).toHaveBeenLastCalledWith(
      "http://127.0.0.1:8000",
      "session-1",
      "cursor/session-1?event=1",
    )
  })

  it("ignores stale SSE task refresh results after changing sessions", async () => {
    const staleEmptyTasks = deferred<never[]>()
    const sessionTwoTask = {
      assignedAgentId: "agent-frontend",
      assignedAgentName: "Frontend Agent",
      assignedAgentRole: "frontend",
      createdAt: "2026-07-14T10:30:00Z",
      dependsOnTaskIds: [],
      id: "task-session-2",
      intentType: "frontend_change",
      planJson: {},
      priority: 1,
      sessionId: "session-2",
      status: "pending",
      taskRuns: [],
      title: "Current session task",
      updatedAt: "2026-07-14T10:30:00Z",
    }
    const sessionTwoArtifact = {
      artifactId: "artifact-session-2",
      artifactType: "document",
      contentHash: "content-hash",
      createdAt: "2026-07-14T10:30:00Z",
      editable: false,
      rendererKind: "markdown_document",
      safeMeta: {},
      status: "ready",
      taskRunId: "run-session-2",
      title: "Session two workbench artifact",
      updatedAt: "2026-07-14T10:30:00Z",
      version: 1,
      versions: [],
    }
    apiMocks.getSessionArtifactWorkbench.mockImplementation(async (_backendUrl, sessionId) => ({
      artifacts: sessionId === "session-2" ? [sessionTwoArtifact] : [],
      sessionId,
    }))
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks
      .mockResolvedValueOnce([])
      .mockImplementationOnce(() => staleEmptyTasks.promise)
      .mockResolvedValueOnce([sessionTwoTask])

    const view = render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={searchableSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1)
      expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(1)
    })
    const source = MockEventSource.instances[0]

    await act(async () => {
      source.onmessage?.(new MessageEvent("message", { data: "{}" }))
    })
    await waitFor(() => {
      expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(2)
    })

    navigationMocks.search = "session=session-2"
    view.rerender(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={searchableSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(3)
      expect(screen.getAllByText("Current session task").length).toBeGreaterThan(0)
      expect(screen.getByRole("button", { name: /文档/ })).toBeTruthy()
    })
    fireEvent.click(screen.getByRole("button", { name: /文档/ }))
    expect(screen.getAllByText("Session two workbench artifact").length).toBeGreaterThan(0)

    await act(async () => {
      staleEmptyTasks.resolve([])
      await Promise.resolve()
    })

    expect(screen.getAllByText("Current session task").length).toBeGreaterThan(0)
    expect(screen.getAllByText("Session two workbench artifact").length).toBeGreaterThan(0)
    expect(screen.queryByRole("alert")).toBeNull()
    // Re-selecting the current session must not discard artifacts: there is no
    // changed route ID to trigger loading them again.
    fireEvent.click(screen.getByRole("button", { name: /^Library app rehearsal/ }))
    expect(screen.getAllByText("Session two workbench artifact").length).toBeGreaterThan(0)
    expect(navigationMocks.replace).not.toHaveBeenCalled()
  })

  it("ignores a stale SSE task refresh failure after changing sessions", async () => {
    const staleFailure = deferred<never[]>()
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks
      .mockResolvedValueOnce([])
      .mockImplementationOnce(() => staleFailure.promise)
      .mockResolvedValueOnce([])

    const view = render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={searchableSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1)
      expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(1)
    })
    const source = MockEventSource.instances[0]
    source.onmessage?.(new MessageEvent("message", { data: "{}" }))
    await waitFor(() => {
      expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(2)
    })

    navigationMocks.search = "session=session-2"
    view.rerender(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={searchableSessions}
        workspace={workspace}
      />,
    )
    await waitFor(() => {
      expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(3)
    })

    await act(async () => {
      staleFailure.reject(new Error("stale session refresh failed"))
      await Promise.resolve()
    })

    expect(screen.queryByRole("alert")).toBeNull()
  })

  it("allows EventSource to reconnect after an error and closes it during cleanup", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    const view = render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={initialSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1)
    })
    const source = MockEventSource.instances[0]

    source.onerror?.()
    expect(source.close).not.toHaveBeenCalled()

    view.unmount()
    expect(source.close).toHaveBeenCalledTimes(1)
  })

  it("retries a transient SSE task refresh without waiting for another event", async () => {
    const recoveredTask = {
      assignedAgentId: "agent-frontend",
      assignedAgentName: "Frontend Agent",
      assignedAgentRole: "frontend",
      createdAt: "2026-08-30T12:00:00Z",
      dependsOnTaskIds: [],
      id: "task-after-retry",
      intentType: "frontend_change",
      planJson: {},
      priority: 1,
      sessionId: "session-1",
      status: "completed",
      taskRuns: [],
      title: "Recovered after transient refresh failure",
      updatedAt: "2026-08-30T12:00:00Z",
    }
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks
      .mockResolvedValueOnce([])
      .mockRejectedValueOnce(new TypeError("temporary refresh failure"))
      .mockResolvedValueOnce([recoveredTask])

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={initialSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1)
      expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(1)
    })
    vi.useFakeTimers()
    const source = MockEventSource.instances[0]

    await act(async () => {
      source.onmessage?.(
        new MessageEvent("message", {
          data: JSON.stringify({ cursor: "session-1-retry-cursor" }),
        }),
      )
      await Promise.resolve()
      await Promise.resolve()
    })
    expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(2)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })

    await act(async () => {
      await vi.advanceTimersByTimeAsync(250)
    })
    vi.useRealTimers()

    await waitFor(() => {
      expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(3)
      expect(screen.getAllByText("Recovered after transient refresh failure").length).toBeGreaterThan(0)
      expect(screen.queryByRole("alert")).toBeNull()
    })
  })

  it("shows a backend sync warning instead of leaking rejected session fetches", async () => {
    apiMocks.listSessionMessages.mockRejectedValue(new TypeError("Failed to fetch"))
    apiMocks.listSessionTasks.mockRejectedValue(new TypeError("Failed to fetch"))

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={initialSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain(
        "请确认 FastAPI 后端可访问：http://127.0.0.1:8000。",
      )
    })
  })

  it("shows concrete task run API errors instead of a generic backend warning", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([
      {
        assignedAgentId: "agent-frontend",
        assignedAgentName: "Frontend Agent",
        assignedAgentRole: "frontend",
        createdAt: "2026-05-16T00:00:00Z",
        dependsOnTaskIds: [],
        id: "task-locked",
        intentType: "frontend_change",
        planJson: {
          targetId: "external-agenthub-rehearsals",
        },
        priority: 1,
        sessionId: "session-1",
        status: "pending",
        taskRuns: [],
        title: "Frontend locked target",
        updatedAt: "2026-05-16T00:00:00Z",
      },
    ])
    apiMocks.createTaskRun.mockRejectedValue(
      new ApiRequestError("Waiting for target write lock: external-agenthub-rehearsals."),
    )

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={initialSessions}
        workspace={workspace}
      />,
    )

    fireEvent.click(screen.getByRole("button", { name: /执行过程/ }))
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "开始运行" })).toBeTruthy()
    })

    fireEvent.click(screen.getByRole("button", { name: "开始运行" }))

    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain(
        "Waiting for target write lock: external-agenthub-rehearsals.",
      )
    })
    expect(screen.getByRole("alert").textContent).not.toContain(
      "请确认 FastAPI 后端可访问",
    )
  })

  it("renders settings navigation and the collaborating Agent directory", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={initialSessions}
        workspace={workspace}
      />,
    )

    expect(screen.getByText("协作助手 设置").closest("a")?.getAttribute("href")).toBe(
      "/settings/contacts?session=session-1",
    )
    expect(screen.getByText("Agent 目录").closest("a")?.getAttribute("href")).toBe(
      "/settings/agents?session=session-1",
    )
    expect(screen.getByText("运行设置").closest("a")?.getAttribute("href")).toBe(
      "/settings/runtime?session=session-1",
    )
    expect(screen.getByText("记忆设置").closest("a")?.getAttribute("href")).toBe(
      "/settings/memory?session=session-1",
    )
    expect(screen.getByText("其他设置").closest("a")?.getAttribute("href")).toBe(
      "/settings/other?session=session-1",
    )
    expect(screen.getByText("新建会话")).toBeTruthy()
    expect(screen.getByText("协作助手")).toBeTruthy()
    expect(screen.queryByText("Direct chat")).toBeNull()
  })

  it("keeps detailed runtime settings out of the chat sidebar", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={initialSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(screen.getByText("最近会话")).toBeTruthy()
    })

    expect(screen.getByText("运行设置").closest("a")?.getAttribute("href")).toBe(
      "/settings/runtime?session=session-1",
    )
    expect(screen.queryByLabelText("规划 API")).toBeNull()
    expect(screen.queryByText("Save runtime config")).toBeNull()
    expect(apiMocks.getAgentRuntimeConfig).not.toHaveBeenCalled()
    expect(apiMocks.updateAgentRuntimeConfig).not.toHaveBeenCalled()
  })

  it("opens contact details before staging its mention in the active draft", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={[...initialAgents, { ...initialAgents[1], id: "ui", contactType: "custom", mentionAlias: "designer" }]}
      initialSessions={initialSessions} workspace={workspace} />)

    const composer = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "消息" })
    fireEvent.change(composer, { target: { value: "调整登录页间距" } })
    const contact = screen.getByRole("button", { name: /前端开发/ })
    fireEvent.click(contact)
    expect(screen.getByText(/修改代码 · 分析改动 · 预览页面/)).toBeTruthy()

    expect(await screen.findByText("负责页面布局、样式和交互，在指定的前端项目中修改代码。")).toBeTruthy()
    expect(composer.value).toBe("调整登录页间距")
    expect(screen.getByRole("link", { name: "打开配置" }).getAttribute("href")).toBe("/settings/agents?session=session-1#agent-ui")

    fireEvent.click(screen.getByRole("button", { name: "在本会话指派" }))
    expect(composer.value).toBe("@designer 调整登录页间距")
    expect(screen.queryByRole("combobox", { name: "本次执行范围" })).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: /编程助手/ }))
    expect(composer.value).toBe("调整登录页间距")
    expect(screen.getByRole("combobox", { name: "本次执行范围" })).toBeTruthy()
    expect(document.activeElement).toBe(composer)
    expect(contact.getAttribute("aria-expanded")).toBe("false")
    expect(apiMocks.createSessionMessage).not.toHaveBeenCalled()
  })

  it("hides system scripts and keeps custom assistants assignable alongside built-ins", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    const custom = { ...initialAgents[1], id: "custom", contactType: "custom" as const, displayName: "小林", mentionAlias: "lin" }
    const service = { ...initialAgents[1], id: "fallback", contactType: "service" as const, displayName: "备用演示脚本", role: "fallback" }
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={[...initialAgents, custom, service]}
      initialSessions={initialSessions} workspace={workspace} />)
    const contacts = within(screen.getByRole("region", { name: "协作助手" }))
    expect(contacts.queryByRole("button", { name: /备用演示脚本/ })).toBeNull()
    expect(contacts.queryByText("在本会话指派")).toBeNull()
    fireEvent.click(contacts.getByRole("button", { name: /小林.*@lin/ }))
    fireEvent.click(contacts.getByText("在本会话指派"))
    expect(screen.getByRole<HTMLTextAreaElement>("textbox", { name: "消息" }).value.trim()).toBe("@lin")
  })

  it("shows a single coding assistant or the coordinator and keeps creation available", () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    const workers = [
      { ...initialAgents[1], id: "backend", role: "backend", displayName: "后端开发" },
      { ...initialAgents[1], id: "qa", role: "qa", displayName: "测试验收" },
      { ...initialAgents[1], id: "disabled", status: "disabled", displayName: "已禁用" },
      { ...initialAgents[1], id: "fallback", role: "fallback", contactType: "service", displayName: "备用演示脚本" },
    ]
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={[...initialAgents, ...workers]}
      initialSessions={initialSessions} workspace={workspace} />)
    const contacts = within(screen.getByRole("region", { name: "协作助手" }))
    const rows = () => contacts.getAllByRole("button").map(button => button.textContent)
    const direct = ["编程助手开发与代码检查"]
    expect(rows()).toEqual(direct)
    expect(contacts.getByRole("link", { name: "创建助手" }).getAttribute("href"))
      .toBe("/settings/agents?session=session-1#create-agent")
    fireEvent.click(screen.getByRole("button", { name: "主控协作" }))
    expect(rows()).toEqual(["任务协调员@orchestrator"])
    fireEvent.click(screen.getByRole("button", { name: "单 Bot" }))
    expect(rows()).toEqual(direct)
  })

  it("shows the same distinctive portrait on a contact and its chat reply", async () => {
    apiMocks.listSessionTasks.mockResolvedValue([])
    apiMocks.listSessionMessages.mockResolvedValue([{
      id: "portrait-message", sessionId: "session-1", senderType: "agent", senderId: "custom-ui",
      contentMd: "已更新前端。", messageKind: "chat", parentMessageId: null, streamState: "complete",
      createdAt: "2026-10-07T00:00:00Z",
    }])
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={[...initialAgents, { ...initialAgents[1], id: "custom-ui", contactType: "custom", mentionAlias: "designer" }]}
      initialSessions={initialSessions} workspace={workspace} />)

    const contacts = within(screen.getByRole("region", { name: "协作助手" }))
    const frontPortrait = contacts.getByRole("button", { name: /前端开发/ }).querySelector("[data-agent-avatar]")
    fireEvent.click(screen.getByRole("button", { name: "主控协作" }))
    const managerPortrait = contacts.getByRole("button", { name: /任务协调员/ }).querySelector("[data-agent-avatar]")
    const reply = (await screen.findByText("已更新前端。")).closest("article")

    expect(frontPortrait?.getAttribute("aria-hidden")).toBe("true")
    expect(managerPortrait?.innerHTML).not.toBe(frontPortrait?.innerHTML)
    expect(reply?.querySelector("[data-agent-avatar]")?.innerHTML).toBe(frontPortrait?.innerHTML)
  })

  it("defaults to single Bot and switches to coordination without creating tasks", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={initialSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "单 Bot" }).getAttribute("aria-pressed")).toBe("true")
      expect(screen.getByRole("button", { name: "主控协作" }).getAttribute("aria-pressed")).toBe("false")
      expect(screen.queryByText("对话模式")).toBeNull()
    })

    expect(
      screen.getByPlaceholderText("直接描述编程需求，或 @ 自建助手…"),
    ).toBeTruthy()
    expect(apiMocks.createSessionMessage).not.toHaveBeenCalled()
    expect(apiMocks.createTaskRun).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole("button", { name: "主控协作" }))

    expect(
      screen.getByPlaceholderText("交给主控，或 @ 指定参与的 Bot…"),
    ).toBeTruthy()
    expect(apiMocks.createTaskRun).not.toHaveBeenCalled()
  })

  it("only opts the current session into coordination", () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    const props = { backendUrl: "http://api", initialAgents, initialSessions: searchableSessions, workspace }
    const { rerender } = render(<WorkspaceShell {...props} />)
    fireEvent.click(screen.getByRole("button", { name: "主控协作" }))
    navigationMocks.search = "session=session-2"
    rerender(<WorkspaceShell {...props} />)
    expect(screen.getByRole("button", { name: "单 Bot" }).getAttribute("aria-pressed")).toBe("true")
    navigationMocks.search = "session=session-1"
    rerender(<WorkspaceShell {...props} />)
    expect(screen.getByRole("button", { name: "主控协作" }).getAttribute("aria-pressed")).toBe("true")
  })

  it("offers only the bound writer when an external project has one side", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    const agents = [...initialAgents, { ...initialAgents[1], id: "backend", role: "backend" }]
    const sessions = [{ ...initialSessions[0], activeFrontendTargetId: "external-library-app", activeBackendTargetId: null }]
    render(<WorkspaceShell backendUrl="http://api" initialAgents={agents} initialSessions={sessions} workspace={workspace} />)
    expect(screen.getByRole("option", { name: "项目前端" })).toBeTruthy()
    expect(screen.queryByRole("option", { name: "演示后端" })).toBeNull()
  })

  it.each(["auto", "frontend", "backend", "qa"])("sends the original text with a one-shot %s scope", async scope => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    const text = "优化加载速度"
    apiMocks.createSessionMessage.mockResolvedValue({ id: "sent", createdAt: "2026-12-14T00:00:00Z", senderType: "user", contentMd: text })
    const agents = [...initialAgents, ...["backend", "qa"].map(role => ({ ...initialAgents[1], id: role, role }))]
    render(<WorkspaceShell backendUrl="http://api" initialAgents={agents} initialSessions={initialSessions} workspace={workspace} />)
    const selector = screen.getByRole<HTMLSelectElement>("combobox", { name: "本次执行范围" })
    expect(selector.value).toBe("auto")
    fireEvent.change(selector, { target: { value: scope } })
    fireEvent.change(screen.getByRole("textbox", { name: "消息" }), { target: { value: text } })
    fireEvent.click(screen.getByRole("button", { name: "发送" }))
    await waitFor(() => expect(apiMocks.createSessionMessage).toHaveBeenCalledTimes(1))
    const call = apiMocks.createSessionMessage.mock.calls[0]
    expect(call[2]).toBe(text)
    expect(call[4].codingAssistant).toBe(scope)
    expect(call[7]).toBe("direct")
    await waitFor(() => expect(selector.value).toBe("auto"))
  })

  it.each(["direct", "coordinated"])("submits the selected %s Bot mode with the unchanged request", async (mode) => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    apiMocks.createSessionMessage.mockResolvedValue({ id: "sent", createdAt: "2026-12-13T00:00:00Z", senderType: "user", contentMd: "@frontend 更新 demo 按钮" })
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={initialAgents} initialSessions={initialSessions} workspace={workspace} />)
    if (mode === "coordinated") fireEvent.click(screen.getByRole("button", { name: "主控协作" }))
    fireEvent.change(screen.getByRole("textbox", { name: "消息" }), { target: { value: "@frontend 更新 demo 按钮" } })
    fireEvent.click(screen.getByRole("button", { name: "发送" }))
    await waitFor(() => expect(apiMocks.createSessionMessage).toHaveBeenCalled())
    const call = apiMocks.createSessionMessage.mock.calls[0]
    expect(call[2]).toBe("@frontend 更新 demo 按钮")
    expect(call[7]).toBe(mode)
    expect(call[8]).toBe(false)
    expect(call[4]).not.toHaveProperty("codingAssistant")
  })

  it("keeps an opted-in direct conversation bound to the same Bot and requests resume next", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    apiMocks.createSessionMessage.mockResolvedValue({ id: "sent", createdAt: "2026-12-13T00:00:00Z", senderType: "user", contentMd: "更新 demo 按钮" })
    const custom = { ...initialAgents[1], id: "alpha", contactType: "custom" as const, mentionAlias: "alpha" }
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={[...initialAgents, custom]}
      initialSessions={initialSessions} workspace={workspace} />)
    const input = screen.getByRole("textbox", { name: "消息" }) as HTMLTextAreaElement
    fireEvent.change(input, { target: { value: "@alpha 更新 demo 按钮" } })
    fireEvent.change(screen.getByLabelText("原生会话"), { target: { value: "continuous" } })
    fireEvent.click(screen.getByLabelText("发送后自动执行"))
    fireEvent.click(screen.getByRole("button", { name: "发送" }))
    await waitFor(() => expect(input.value).toBe("@alpha "))
    expect(apiMocks.createSessionMessage.mock.calls[0][4]).toMatchObject({ nativeSession: "new" })
    expect(apiMocks.createSessionMessage.mock.calls[0][8]).toBe(true)
    fireEvent.change(input, { target: { value: input.value + "再更新标题" } })
    fireEvent.click(screen.getByRole("button", { name: "发送" }))
    await waitFor(() => expect(apiMocks.createSessionMessage.mock.calls[1]?.[4]).toMatchObject({ nativeSession: "resume" }))
  })

  it("stages quoted messages as composer context and clears them", async () => {
    const existingMessage = {
      contentMd: "请实现一个图书管理系统",
      createdAt: "2026-06-07T00:00:00Z",
      id: "message-existing",
      messageKind: "chat",
      parentMessageId: null,
      senderId: null,
      senderType: "user",
      sessionId: "session-1",
      streamState: "complete",
    }
    apiMocks.listSessionMessages.mockResolvedValue([existingMessage])
    apiMocks.listSessionTasks.mockResolvedValue([])

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={initialSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(screen.getByText("请实现一个图书管理系统")).toBeTruthy()
    })

    fireEvent.click(screen.getByRole("button", { name: "Quote as context" }))

    expect(screen.getByText("待发送上下文")).toBeTruthy()
    expect(screen.getByText("引用消息 · 用户")).toBeTruthy()

    fireEvent.click(screen.getByRole("button", { name: "清除上下文" }))

    expect(screen.queryByText("待发送上下文")).toBeNull()
    expect(apiMocks.createSessionMessage).not.toHaveBeenCalled()
  })

  it("filters sessions from the sidebar without clearing the selected session", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={searchableSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(screen.getAllByText("Session 1").length).toBeGreaterThan(0)
      expect(screen.getByText("Library app rehearsal")).toBeTruthy()
      expect(screen.getByText("Backend API cleanup")).toBeTruthy()
    })

    fireEvent.change(screen.getByLabelText("搜索会话"), {
      target: { value: "library" },
    })

    expect(screen.getByText("Library app rehearsal")).toBeTruthy()
    expect(screen.queryByText("Backend API cleanup")).toBeNull()
    expect(screen.getByRole("navigation", { name: "工作台视图" })).toBeTruthy()
    expect(screen.getByRole("heading", { name: "Session 1" })).toBeTruthy()
    expect(apiMocks.createTaskRun).not.toHaveBeenCalled()
  })

  it("shows an empty search state while preserving session focus", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={searchableSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(screen.getByLabelText("搜索会话")).toBeTruthy()
    })

    fireEvent.change(screen.getByLabelText("搜索会话"), {
      target: { value: "no such session" },
    })

    expect(screen.getByText("没有匹配的会话。")).toBeTruthy()
    expect(screen.getByText("当前聚焦 0 个任务")).toBeTruthy()
    expect(screen.getByRole("heading", { name: "Session 1" })).toBeTruthy()
    expect(apiMocks.createSessionMessage).not.toHaveBeenCalled()
  })

  it("does not render the workspace context ledger in the chat column", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={initialSessions}
        workspace={workspace}
      />,
    )

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Session 1" })).toBeTruthy()
      expect(screen.queryByText("等待用户需求")).toBeNull()
      expect(screen.queryByText("最新证据")).toBeNull()
      expect(screen.queryByText("PMO 状态")).toBeNull()
      expect(screen.queryByText("Deploy ready")).toBeNull()
      expect(screen.queryByText("scripted_mock")).toBeNull()
      expect(screen.queryByText("apps/demo/src/App.tsx")).toBeNull()
      expect(screen.queryByText("memory-s")).toBeNull()
    })
  })

  it("refreshes messages after send so backend-created replies appear immediately", async () => {
    const createdMessage = {
      contentMd: "你好",
      createdAt: "2026-05-29T08:13:55Z",
      id: "message-user",
      messageKind: "chat",
      parentMessageId: null,
      senderId: null,
      senderType: "user",
      sessionId: "session-1",
      streamState: "complete",
    }
    const orchestratorReply = {
      contentMd:
        "我还不能安全地把这条消息直接变成可执行任务。如果要写入桌面或其他本地目录，请先把对应目录注册为外部工作区/目标；如果只是想改当前 demo，请提出一个限定在 demo app 内的前端/后端变更，或显式使用 @frontend / @backend 指派。",
      createdAt: "2026-05-29T08:13:56Z",
      id: "message-orchestrator",
      messageKind: "chat",
      parentMessageId: "message-user",
      senderId: "agent-orchestrator",
      senderType: "orchestrator",
      sessionId: "session-1",
      streamState: "complete",
    }
    apiMocks.listSessionMessages
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([createdMessage, orchestratorReply])
    apiMocks.listSessionTasks.mockResolvedValue([])
    apiMocks.createSessionMessage.mockResolvedValue(createdMessage)

    render(
      <WorkspaceShell
        backendUrl="http://127.0.0.1:8000"
        initialAgents={initialAgents}
        initialSessions={initialSessions}
        workspace={workspace}
      />,
    )

    const input = screen.getByRole("textbox", { name: "消息" })
    fireEvent.change(input, { target: { value: "你好" } })
    fireEvent.submit(input.closest("form")!)

    await waitFor(() => {
      expect(
        screen.getByText(
          "我还不能安全地把这条消息直接变成可执行任务。如果要写入桌面或其他本地目录，请先把对应目录注册为外部工作区/目标；如果只是想改当前 demo，请提出一个限定在 demo app 内的前端/后端变更，或显式使用 @frontend / @backend 指派。",
        ),
      ).toBeTruthy()
    })
    expect(apiMocks.listSessionMessages).toHaveBeenLastCalledWith(
      "http://127.0.0.1:8000",
      "session-1",
    )
  })
  it("uses custom contact names with stable mentions and switches views without execution", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={[...initialAgents, { ...initialAgents[1], id: "designer-ui", contactType: "custom", mentionAlias: "designer", displayName: "界面搭建师" }]} initialSessions={initialSessions} workspace={workspace} />)
    fireEvent.click(screen.getByRole("button", { name: /界面搭建师/ }))
    fireEvent.click(screen.getByRole("button", { name: "在本会话指派" }))
    expect((screen.getByRole("textbox", { name: "消息" }) as HTMLTextAreaElement).value).toBe("@designer ")
    fireEvent.click(screen.getByRole("button", { name: /执行过程/ }))
    expect(screen.getByRole("region", { name: "会话执行事件" })).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: /^成果/ }))
    expect(screen.getByRole("region", { name: "会话成果" })).toBeTruthy()
    expect(apiMocks.createTaskRun).not.toHaveBeenCalled()
    expect(apiMocks.createSessionMessage).not.toHaveBeenCalled()
  })

  it("posts distinct IDs and target choices for two same-duty group members", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    const text = "@alpha @beta 更新 demo 按钮"
    apiMocks.createSessionMessage.mockResolvedValue({ id: "sent", createdAt: "2026-12-14T00:00:00Z", senderType: "user", contentMd: text })
    const contacts = ["alpha", "beta"].map(alias => ({ ...initialAgents[1], id: "profile-" + alias,
      contactType: "custom", mentionAlias: alias, displayName: "同名设计师", supportedModes: ["frontend", "backend"] }))
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={[...initialAgents, ...contacts]} initialSessions={initialSessions} workspace={workspace} />)
    fireEvent.change(screen.getByRole("textbox", { name: "消息" }), { target: { value: "更新 demo 按钮" } })
    fireEvent.click(screen.getByRole("button", { name: "主控协作" }))
    fireEvent.click(screen.getByRole("button", { name: "常用群组" }))
    for (const alias of ["alpha", "beta"]) fireEvent.click(screen.getByRole("button", { name: "@" + alias }))
    fireEvent.change(screen.getAllByRole("combobox", { name: /本次执行范围/ })[1], { target: { value: "backend" } })
    fireEvent.click(screen.getByRole("button", { name: "发送" }))
    await waitFor(() => expect(apiMocks.createSessionMessage).toHaveBeenCalledOnce())
    const call = apiMocks.createSessionMessage.mock.calls[0]
    expect(call[2]).toBe(text)
    expect(call[4].botBindings).toEqual({
      alpha: { profileId: "profile-alpha", mode: "frontend" },
      beta: { profileId: "profile-beta", mode: "backend" },
    })
    expect(call[7]).toBe("coordinated")
  })

  it("selects several group contacts without losing text and replaces them in direct mode", () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    const contacts = [...initialAgents,
      { ...initialAgents[1], id: "designer", contactType: "custom", mentionAlias: "designer" },
      { ...initialAgents[1], id: "tester", contactType: "custom", mentionAlias: "tester", role: "review", displayName: "测试验收" },
      { ...initialAgents[1], id: "server", contactType: "custom", mentionAlias: "server", role: "backend", displayName: "后端开发" },
    ]
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={contacts} initialSessions={initialSessions} workspace={workspace} />)
    const input = screen.getByRole("textbox", { name: "消息" }) as HTMLTextAreaElement
    fireEvent.click(screen.getByRole("button", { name: "主控协作" }))
    fireEvent.change(input, { target: { value: "更新 demo 按钮" } })
    fireEvent.click(screen.getByRole("button", { name: /前端开发/ }))
    fireEvent.click(screen.getByRole("button", { name: "在本会话指派" }))
    fireEvent.click(screen.getByRole("button", { name: /测试验收/ }))
    fireEvent.click(screen.getByRole("button", { name: "在本会话指派" }))
    fireEvent.click(screen.getByRole("button", { name: /前端开发/ }))
    fireEvent.click(screen.getByRole("button", { name: "在本会话指派" }))
    expect(input.value).toBe("@designer @tester 更新 demo 按钮")
    fireEvent.click(screen.getByRole("button", { name: "单 Bot" }))
    fireEvent.click(screen.getByRole("button", { name: /后端开发/ }))
    fireEvent.click(screen.getByRole("button", { name: "在本会话指派" }))
    expect(input.value).toBe("@server 更新 demo 按钮")
    expect(apiMocks.createSessionMessage).not.toHaveBeenCalled()
    expect(apiMocks.createTaskRun).not.toHaveBeenCalled()
  })

  it("keeps routine output in the timeline without refreshing snapshots, then refreshes only affected data", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={initialAgents} initialSessions={initialSessions} workspace={workspace} />)
    await waitFor(() => expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(1))
    await act(async () => {})
    apiMocks.listSessionTasks.mockClear()
    apiMocks.listSessionMessages.mockClear()
    apiMocks.getSessionArtifactWorkbench.mockClear()

    async function receive(index: number, eventType: string, state?: string) {
      const data = JSON.stringify({ id: `event-${index}`, taskRunId: "run-1", eventType, payload: { state }, createdAt: "2026-10-07T00:00:00Z", cursor: `cursor-${index}` })
      await act(async () => MockEventSource.instances[0].onmessage?.(new MessageEvent("message", { data })))
    }

    for (let index = 1; index <= 12; index++) await receive(index, index % 2 ? "message.delta" : "task.heartbeat")
    expect(apiMocks.listSessionTasks).not.toHaveBeenCalled()
    expect(apiMocks.listSessionMessages).not.toHaveBeenCalled()
    expect(apiMocks.getSessionArtifactWorkbench).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("button", { name: /执行过程/ }))
    expect(screen.getByText("最近 12 条 / 最多 60 条")).toBeTruthy()

    await receive(13, "task.state", "streaming")
    expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(1)
    expect(apiMocks.listSessionMessages).not.toHaveBeenCalled()
    expect(apiMocks.getSessionArtifactWorkbench).not.toHaveBeenCalled()

    await receive(14, "artifact.diff.ready")
    await receive(14, "artifact.diff.ready")
    expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(2)
    expect(apiMocks.listSessionMessages).not.toHaveBeenCalled()
    expect(apiMocks.getSessionArtifactWorkbench).toHaveBeenCalledTimes(1)

    await receive(15, "approval.requested", "waiting_approval")
    await receive(16, "task.state", "interrupted")
    expect(apiMocks.listSessionTasks).toHaveBeenCalledTimes(4)
    expect(apiMocks.listSessionMessages).toHaveBeenCalledTimes(2)
    expect(apiMocks.getSessionArtifactWorkbench).toHaveBeenCalledTimes(3)
  })

  it("deduplicates replayed events, refreshes agent messages and preserves the SSE connection", async () => {
    apiMocks.listSessionMessages.mockResolvedValue([])
    apiMocks.listSessionTasks.mockResolvedValue([])
    render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={initialAgents} initialSessions={initialSessions} workspace={workspace} />)
    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1))
    apiMocks.listSessionMessages.mockResolvedValue([{ id: "agent-message", sessionId: "session-1", senderType: "agent", senderId: "agent-frontend", contentMd: "文件输出已生成", messageKind: "chat", parentMessageId: null, streamState: "complete", createdAt: "2026-10-07T00:00:00Z" }])
    const data = JSON.stringify({ id: "event-1", taskRunId: "run-1", eventType: "task.state", payload: { state: "completed", secret: "hidden provider payload" }, createdAt: "2026-10-07T00:00:00Z", cursor: "cursor-1" })
    await act(async () => { MockEventSource.instances[0].onmessage?.(new MessageEvent("message", { data })); MockEventSource.instances[0].onmessage?.(new MessageEvent("message", { data })) })
    await waitFor(() => expect(screen.getByText("文件输出已生成")).toBeTruthy())
    fireEvent.click(screen.getByRole("button", { name: /执行过程/ }))
    expect(screen.getByText("最近 1 条 / 最多 60 条")).toBeTruthy()
    expect(screen.queryByText("hidden provider payload")).toBeNull()
    expect(MockEventSource.instances).toHaveLength(1)
    await act(async () => {
      for (let index = 2; index < 67; index++) MockEventSource.instances[0].onmessage?.(new MessageEvent("message", { data: JSON.stringify({ id: `event-${index}`, taskRunId: "run-1", eventType: "task.state", payload: { state: "completed" }, createdAt: "2026-10-07T00:00:00Z" }) }))
    })
    expect(screen.getByText("最近 60 条 / 最多 60 条")).toBeTruthy()
  })

  it("keeps the new session's initial messages when an old session pin finishes late", async () => {
    const pin = deferred<ChatMessage>()
    const loading = deferred<ChatMessage[]>()
    const old: ChatMessage = { id: "old", sessionId: "session-1", senderType: "user", senderId: null, contentMd: "旧会话待置顶", messageKind: "chat", parentMessageId: null, streamState: "complete", createdAt: "2026-10-08T00:00:00Z" }
    const next: ChatMessage = { ...old, id: "new", sessionId: "session-2", contentMd: "新会话完整历史" }
    apiMocks.listSessionMessages.mockResolvedValueOnce([old]).mockImplementationOnce(() => loading.promise)
    apiMocks.listSessionTasks.mockResolvedValue([])
    apiMocks.pinSessionMessage.mockImplementation(() => pin.promise)
    const props = { backendUrl: "http://127.0.0.1:8000", initialAgents, initialSessions: searchableSessions, workspace }
    const view = render(<WorkspaceShell {...props} />)
    await waitFor(() => expect(screen.getByText(old.contentMd)).toBeTruthy())
    fireEvent.click(screen.getByRole("button", { name: "置顶消息" }))
    await waitFor(() => expect(apiMocks.pinSessionMessage).toHaveBeenCalledWith(props.backendUrl, old.sessionId, old.id, true))
    navigationMocks.search = "session=session-2"
    view.rerender(<WorkspaceShell {...props} />)
    await waitFor(() => expect(apiMocks.listSessionMessages).toHaveBeenCalledWith(props.backendUrl, "session-2"))
    await act(async () => pin.resolve({ ...old, pinnedAt: "2026-10-08T01:00:00Z" }))
    await act(async () => loading.resolve([next]))
    expect(screen.getByText(next.contentMd)).toBeTruthy()
    expect(screen.queryByText(old.contentMd)).toBeNull()
    expect(screen.queryByLabelText("关键消息")).toBeNull()
  })

  it("hides old-session messages immediately while the next session is loading", async () => {
    const waiting = deferred<never[]>()
    apiMocks.listSessionMessages.mockResolvedValueOnce([{ id: "old", sessionId: "session-1", senderType: "user", senderId: null, contentMd: "旧会话专属消息", messageKind: "chat", parentMessageId: null, streamState: "complete", createdAt: "2026-10-07T00:00:00Z" }]).mockImplementationOnce(() => waiting.promise)
    apiMocks.listSessionTasks.mockResolvedValue([])
    const view = render(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={initialAgents} initialSessions={searchableSessions} workspace={workspace} />)
    await waitFor(() => expect(screen.getByText("旧会话专属消息")).toBeTruthy())
    fireEvent.click(screen.getByRole("button", { name: "Quote as context" }))
    expect(screen.getByText("待发送上下文")).toBeTruthy()
    navigationMocks.search = "session=session-2"
    view.rerender(<WorkspaceShell backendUrl="http://127.0.0.1:8000" initialAgents={initialAgents} initialSessions={searchableSessions} workspace={workspace} />)
    expect(screen.queryByText("旧会话专属消息")).toBeNull()
    expect(screen.queryByText("待发送上下文")).toBeNull()
    await act(async () => waiting.resolve([]))
  })

})
