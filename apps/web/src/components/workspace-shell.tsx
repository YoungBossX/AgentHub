"use client"
import { WorkspaceActivity } from "./workspace-activity"
import { BotHome } from "./bot-home"
import { ContinuousTurns } from "./continuous-turns"
import { ConversationForks } from "./conversation-forks"
import { BotRooms } from "./bot-rooms"
import { WorkspaceCommands } from "./workspace-commands"

import { CodeEditProvider } from "./user-code-edit-context"
import { CodeQuoteContext, MAX_QUOTED_CODE_CHARS, type CodeQuote } from "./code-quote-context"

import { WorkerDialogue } from "./worker-dialogue"
import { indexedGroups } from "./group-history"
import { BotRecipients, botContext, type NativeChoice } from "./bot-recipients"
import { clearComposerRecipients, selectComposerMention } from "./composer-mentions"
import { useWorkbenchViewport } from "./use-workbench-viewport"
import { useMessageAttachments } from "./use-message-attachments"
import { useMessageHistory } from "./use-message-history"
import { listMessagePage } from "@/lib/message-history-api"
import { useMessageRegeneration } from "./use-message-regeneration"
import { SkillSelector } from "./skill-selector"
import { ReviewRepairContext } from "./review-repair"
import { GitHubTaskDraft } from "./github-delivery"
import type { RepairDraft } from "@/lib/review-repair-api"

import { usePathname, useRouter, useSearchParams } from "next/navigation"
import {
  type FormEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useTransition,
} from "react"

import { ArtifactPanel } from "@/components/artifact-panel"
import { SessionFiles } from "./session-files"
import { currentDemoPreview } from "./preview-design"
import { BotMonitor } from "./bot-monitor"
import { SessionGit } from "./session-git"
import { SessionSourceArchive } from "./session-source-archive"
import { SessionProgress, SessionResults } from "./session-overview"
import { SessionGuidance } from "./session-guidance"
import { LazyTab, WorkspacePanes, useWorkspacePanes } from "./workspace-panes"
import { sessionStages } from "./session-workbench-state"
import { SessionEventTimeline, type SessionVisualEvent } from "./session-event-timeline"
import { WorkspaceHeader } from "@/components/workspace-shell-header"
import { WorkbenchLayout } from "@/components/workbench-layout"
import { useInspectorState } from "./use-inspector-state"
import { ConversationScroll } from "./conversation-scroll"
import {
  artifactSelectionAfterRefresh,
  appendContextItem,
  contextIntentDraft,
  mergeArtifactPanelItems,
  moveContextItem,
  removeContextItem,
} from "@/components/workspace-shell-state"
import { useSessionEventRefresh } from "@/components/use-session-event-refresh"
import { useTaskArtifactActions } from "@/components/use-task-artifact-actions"
import { ChatThread } from "@/components/chat-thread"
import {
  buildComposerMessageContext,
  contextItemFromArtifact,
  contextItemFromCode,
  contextItemFromMessage,
  type ComposerContextItem,
  MessageComposer,
} from "@/components/message-composer"
import { type ArtifactPanelItem } from "@/components/preview-card"
import { SessionDeleteDialog } from "./session-delete-dialog"
import { sidebarContacts } from "@/lib/agent-contact-labels"
import { SessionSidebar } from "@/components/session-sidebar"
import { type ArtifactContextIntent, TaskCardList } from "@/components/task-card-list"
import {
  createSessionMessage,
  createWorkspaceSession,
  getSessionArtifactWorkbench,
  listSessionTasks,
  retryGroupSummary,
  organizeSession,
  pinSessionMessage,
  ApiRequestError,
  type ArtifactWorkbenchArtifact,
  type AgentContact,
  type ChatMessage,
  type SessionTask,
  type Workspace,
  type WorkspaceSession,
} from "@/lib/api"
type WorkspaceShellProps = {
  backendUrl: string
  healthSlot?: ReactNode
  workspace: Workspace | null
  initialAgents: AgentContact[]
  initialSessions: WorkspaceSession[]
}

export function WorkspaceShell({
  backendUrl,
  healthSlot,
  workspace,
  initialAgents,
  initialSessions,
}: WorkspaceShellProps) {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const [isPending, startTransition] = useTransition()
  const [sessions, setSessions] = useState(initialSessions)
  const [deleteTarget, setDeleteTarget] = useState<WorkspaceSession | null>(null)
  const [deletedIds, setDeletedIds] = useState<Set<string>>(() => new Set())
  const requestedId = searchParams.get("session") ?? sessions[0]?.id ?? null
  const selectedSessionId = requestedId && deletedIds.has(requestedId) ? null : requestedId
  const [syncError, setSyncError] = useState<string | null>(null)
  const reportSyncError = useCallback(
    (action: string, error: unknown) => {
      const detail = error instanceof ApiRequestError ? error.message : null
      setSyncError(detail && detail.trim().length > 0 ? `${action}：${detail}` : `${action}。请确认 FastAPI 后端可访问：${backendUrl}。`)
    }, [backendUrl],
  )
  const messageRevisionRef = useRef(0)
  const history = useMessageHistory(backendUrl, selectedSessionId, messageRevisionRef,
    error => reportSyncError("无法加载会话消息", error), () => setSyncError(null))
  const { messages, setMessages } = history
  const [tasks, setTasks] = useState<SessionTask[]>([])
  const [drafts, setDrafts] = useState<Map<string, string>>(() => new Map())
  const [fork, setFork] = useState<{ sessionId: string; anchor?: ChatMessage }>()
  const [invitation, setInvitation] = useState<{ sessionId: string; text: string }>()
  const draft = drafts.get(selectedSessionId ?? "") ?? ""
  function setDraft(update: string | ((current: string) => string)) {
    const key = selectedSessionId ?? ""
    setDrafts(previous => {
      const value = typeof update === "string" ? update : update(previous.get(key) ?? "")
      const next = new Map(previous)
      if (value) next.set(key, value)
      else next.delete(key)
      return next
    })
  }
  const [botScopes, setBotScopes] = useState<{ session: string; modes: Record<string, string> }>({ session: "", modes: {} })
  const [repairDraft, setRepairDraft] = useState<{ sessionId: string; draft: RepairDraft } | null>(null)
  const [artifactRefreshVersion, setArtifactRefreshVersion] = useState(0)
  const [evidenceArtifactItems, setEvidenceArtifactItems] = useState<ArtifactPanelItem[]>([])
  const [workbenchArtifacts, setWorkbenchArtifacts] = useState<ArtifactWorkbenchArtifact[]>([])
  const [workbenchSessionId, setWorkbenchSessionId] = useState<string | null>(null)
  const [selectedArtifactId, setSelectedArtifactId] = useState<string | null>(null)
  const composerRef = useRef<HTMLTextAreaElement>(null)
  const viewportRef = useWorkbenchViewport()
  const [contextSessionId, setContextSessionId] = useState<string | null>(null)
  const [contextItems, setContextItems] = useState<ComposerContextItem[]>([])
  const [skillOverride, setSkillOverride] = useState<{ sessionId: string | null; ids: string[] | null }>({ sessionId: null, ids: null })
  const [codingSelection, setCodingSelection] = useState<{ sessionId: string; scope: string } | null>(null)
  const codingScope = codingSelection?.sessionId === selectedSessionId ? codingSelection.scope : "auto"
  const [groupSessions, setGroupSessions] = useState<Set<string>>(() => new Set())
  const [autoSession, setAutoSession] = useState<string | null>(null)
  const conversationMode = selectedSessionId && groupSessions.has(selectedSessionId) ? "group" : "direct"
  function setConversationMode(mode: "direct" | "group") {
    if (!selectedSessionId) return
    setGroupSessions(previous => {
      const next = new Set(previous)
      if (mode === "group") next.add(selectedSessionId)
      else next.delete(selectedSessionId)
      return next
    })
  }
  const [previewFrameKey, setPreviewFrameKey] = useState(0)

  const panes = useWorkspacePanes(workspace?.id ?? "none", selectedSessionId)
  const { activate: setView, visible } = panes
  const lead = visible.includes("conversation") ? "conversation" : visible.find(v => v === "process" || v === "results")
  const [jump, setJump] = useState<{session: string; task: string} | null>(() => {
    const task = searchParams.get("focusTask")
    return task && selectedSessionId ? { session: selectedSessionId, task } : null
  })
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [eventsBySession, setEventsBySession] = useState<Record<string, SessionVisualEvent[]>>({})
  const onVisualEvent = useCallback((event: SessionVisualEvent) => {
    setEventsBySession((current) => {
      const previous = current[event.sessionId] ?? []
      if (previous.some((item) => item.id === event.id)) return current
      return { ...current, [event.sessionId]: [...previous, event].slice(-60) }
    })
  }, [])

  const [nativeSelection, setNativeSelection] = useState<{ sessionId: string; choice: NativeChoice } | null>(null)
  const nativeChoice = conversationMode === "direct" && nativeSelection?.sessionId === selectedSessionId ? nativeSelection.choice : null
  const [parallelSession, setParallelSession] = useState<string | null>(null)
  const [dialogueSession, setDialogueSession] = useState<string | null>(null)
  const botModes = botScopes.session === selectedSessionId ? botScopes.modes : {}
  const visibleDraft = repairDraft && repairDraft.sessionId !== selectedSessionId ? "" : draft
  const codingRoles = initialAgents.filter(agent => agent.contactType === "agent" && agent.status === "available"
    && ["frontend", "backend", "qa"].includes(agent.role)).map(agent => agent.role)
  const showCodingAssistant = conversationMode === "direct" && codingRoles.length > 0
  const defaultAssistantActive = showCodingAssistant && !/^\s*@[A-Za-z]/.test(visibleDraft)
  const attachments = useMessageAttachments(backendUrl, selectedSessionId)
  const selectedSessionIdRef = useRef(selectedSessionId)
  const regeneration = useMessageRegeneration(backendUrl, selectedSessionId, (sessionId, nextMessages, nextTasks, created, page) => {
    setSessions((current) => current.map((session) => session.id === sessionId ? { ...session, lastMessageAt: created.createdAt, updatedAt: created.createdAt } : session))
    if (selectedSessionIdRef.current !== sessionId) return
    messageRevisionRef.current += 1
    if (page) history.showLatestPage(page)
    else history.showLatestMessages(nextMessages)
    setTasks(nextTasks)
    setSyncError(null)
  })
  useEffect(() => { selectedSessionIdRef.current = selectedSessionId }, [selectedSessionId])
  const selectedSession = useMemo(
    () => sessions.find((session) => session.id === selectedSessionId) ?? null,
    [selectedSessionId, sessions],
  )
  const hasExternalTarget = [selectedSession?.activeFrontendTargetId, selectedSession?.activeBackendTargetId]
    .some(target => target?.startsWith("external-"))
  const visibleTasks = useMemo(() => tasks.filter((task) => task.sessionId === selectedSessionId), [tasks, selectedSessionId])
  const dialogueGroups = useMemo(() => Array.from(indexedGroups(visibleTasks).values()).filter(group => group.dialogue), [visibleTasks])
  const artifactItems = useMemo(() => {
    const runIds = new Set(visibleTasks.flatMap((task) => task.taskRuns.map((run) => run.id)))
    return mergeArtifactPanelItems(evidenceArtifactItems.filter((item) => runIds.has(item.taskRunId)), workbenchSessionId === selectedSessionId ? workbenchArtifacts : [])
  }, [evidenceArtifactItems, workbenchArtifacts, visibleTasks, workbenchSessionId, selectedSessionId])
  const activeContextItems = contextSessionId === selectedSessionId ? contextItems : []
  const selectedArtifact = artifactItems.find((artifact) => artifact.id === selectedArtifactId) ?? null
  const reviewDiff = [selectedArtifact, ...artifactItems.slice().reverse()].find(
    (item) => item?.kind === "diff" && item.artifact.status === "ready" && item.artifact.patchText.trim(),
  )
  const inspector = useInspectorState(selectedSessionId, Boolean(selectedArtifact))
  const { collapsed: inspectorCollapsed, overlay: inspectorOpen, expanded: inspectorExpanded } = inspector
  const selectedPreview = selectedArtifact?.kind === "preview" ? selectedArtifact.artifact : null
  const visibleMessages = messages.filter((message) => message.sessionId === selectedSessionId)
  const stages = sessionStages(visibleTasks, artifactItems, visibleMessages.some((message) => message.senderType === "user"))
  function selectArtifact(id: string) {
    setSelectedArtifactId(id)
    inspector.reveal()
  }

  const reportArtifactError = useCallback((error: unknown) => reportSyncError("无法加载执行成果", error), [reportSyncError])

  const runClientAction = useCallback(
    (action: () => Promise<void>, failureMessage: string) => {
      startTransition(async () => {
        try { await action() } catch (error) { reportSyncError(failureMessage, error) }
      })
    },
    [reportSyncError, startTransition],
  )

  useEffect(() => {
    if (!selectedSessionId) {
      return
    }

    let cancelled = false
    getSessionArtifactWorkbench(backendUrl, selectedSessionId)
      .then((workbench) => {
        if (!cancelled) {
          setWorkbenchArtifacts(workbench.artifacts)
          setWorkbenchSessionId(workbench.sessionId)
          setSyncError(null)
        }
      })
      .catch((error) => {
        if (!cancelled) {
          reportSyncError("无法加载产物工作台", error)
        }
      })

    return () => {
      cancelled = true
    }
  }, [artifactRefreshVersion, backendUrl, reportSyncError, selectedSessionId])

  useEffect(() => {
    if (!selectedSessionId) {
      return
    }

    let cancelled = false
    listSessionTasks(backendUrl, selectedSessionId)
      .then((nextTasks) => {
        if (!cancelled) {
          setTasks(nextTasks)
          setSyncError(null)
          if (nextTasks.length === 0) {
            setEvidenceArtifactItems([])
            setWorkbenchArtifacts([])
            setSelectedArtifactId(null)
          }
        }
      })
      .catch((error) => {
        if (!cancelled) {
          reportSyncError("无法加载会话任务", error)
        }
      })

    return () => {
      cancelled = true
    }
  }, [backendUrl, reportSyncError, selectedSessionId])

  useSessionEventRefresh({
    backendUrl,
    reportSyncError,
    selectedSessionId,
    setArtifactRefreshVersion,
    setSyncError,
    setTasks,
    messageRevisionRef,
    refreshHistory: history.refresh,
    onVisualEvent,
    summaryPending: messages.some((message) => message.sessionId === selectedSessionId && (message.regeneration?.state === "preparing" || message.groupSummary?.state === "pending" || message.groupSummary?.state === "calling")),
  })

  function selectSession(sessionId: string) {
    setInvitation(undefined)
    setFork(undefined)
    if (sessionId === selectedSessionId) {
      setSidebarOpen(false)
      return
    }
    setContextItems([])
    if (repairDraft) { setRepairDraft(null); setDraft("") }
    setSidebarOpen(false)
    setSyncError(null)
    setEvidenceArtifactItems([])
    setWorkbenchArtifacts([])
    setSelectedArtifactId(null)
    const params = new URLSearchParams(searchParams.toString())
    params.delete("focusTask")
    params.set("session", sessionId)
    router.replace(`${pathname}?${params.toString()}`)
  }

  function openTask(session: string, task: string) {
    if (!sessions.some(item => item.id === session)) {
      router.push("/?" + new URLSearchParams({ session, focusTask: task }))
      return
    }
    setJump({ session, task })
    selectSession(session)
  }

  function handleSessionDeleted(deleted: WorkspaceSession) {
    setDeleteTarget(null)
    setDeletedIds(previous => new Set(previous).add(deleted.id))
    setSessions(current => current.filter(session => session.id !== deleted.id))
    setDrafts(current => {
      const next = new Map(current)
      next.delete(deleted.id)
      return next
    })
    if (selectedSessionIdRef.current !== deleted.id) return
    const next = sessions.find(session => session.id !== deleted.id && !!session.archivedAt === !!deleted.archivedAt)
    if (next) selectSession(next.id)
    else router.replace("/")
  }

  function handleOrganizeSession(sessionId: string, changes: { pinned?: boolean; archived?: boolean }) {
    runClientAction(async () => {
      const updated = await organizeSession(backendUrl, sessionId, changes)
      setSessions((current) => current.map((session) => session.id === updated.id ? updated : session))
      setSyncError(null)
    }, "无法整理会话")
  }

  function handlePinMessage(message: ChatMessage, pinned: boolean) {
    runClientAction(async () => {
      const updated = await pinSessionMessage(backendUrl, message.sessionId, message.id, pinned)
      if (selectedSessionIdRef.current === message.sessionId) {
        messageRevisionRef.current += 1
        setMessages((current) => current.map((item) => item.id === updated.id ? { ...item, pinnedAt: updated.pinnedAt } : item))
        setSyncError(null)
      }
    }, "无法置顶消息")
  }

  function handleRetryGroupSummary(groupId: string) {
    if (!selectedSessionId) return
    const sessionId = selectedSessionId
    runClientAction(async () => {
      await retryGroupSummary(backendUrl, sessionId, groupId)
      const page = await listMessagePage(backendUrl, sessionId)
      if (selectedSessionIdRef.current === sessionId) history.showLatestPage(page)
    }, "无法重试任务组汇总")
  }

  function handleCreateSession() {
    if (!workspace) {
      return
    }

    const title = `会话 ${sessions.length + 1}`
    runClientAction(async () => {
      const created = await createWorkspaceSession(backendUrl, workspace.id, title)
      setSessions((current) => [created, ...current])
      setSidebarOpen(false)
      setContextItems([])
      setEvidenceArtifactItems([])
      setWorkbenchArtifacts([])
      setSelectedArtifactId(null)
      setView("conversation")
      const params = new URLSearchParams(searchParams.toString())
      params.set("session", created.id)
      router.replace(`${pathname}?${params.toString()}`)
      setSyncError(null)
    }, "无法创建会话")
  }

  async function refreshSelectedTasks() {
    if (!selectedSessionId) {
      return
    }
    try {
      const nextTasks = await listSessionTasks(backendUrl, selectedSessionId)
      setTasks(nextTasks)
      setSyncError(null)
      if (nextTasks.length === 0) {
        setEvidenceArtifactItems([])
        setWorkbenchArtifacts([])
        setSelectedArtifactId(null)
      }
    } catch (error) {
      reportSyncError("无法刷新任务时间线", error)
    }
  }

  function refreshArtifacts() {
    setArtifactRefreshVersion((current) => current + 1)
  }

  const {
    handleCreateTaskRun,
    handleForceCodexFailure,
    handleInterruptTaskRun,
    handleRetryTaskRun,
    handleRetryTaskRunWithFallback,
    handleApproveTaskRun,
    handleApprovePlan,
    handleRejectPlan,
    handleRequestPlanClarification,
    handleDenyTaskRun,
    handleOpenPreview,
    handleRefreshPreviews,
    handleStartPreview,
    handleCreateReview,
    handleCreateDeployment,
    handleStopPreview,
    handleSaveArtifactEdit,
  } = useTaskArtifactActions({
    backendUrl,
    refreshArtifacts,
    refreshSelectedTasks,
    runClientAction,
    selectedPreview,
    setPreviewFrameKey,
    setSelectedArtifactId,
    setSyncError,
  })

  const handleArtifactsChange = useCallback((artifacts: ArtifactPanelItem[]) => {
    setEvidenceArtifactItems(artifacts)
    setSelectedArtifactId((current) => artifactSelectionAfterRefresh(current, artifacts))
    setContextItems((current) =>
      current.filter(
        (item) => !item.artifact || item.artifact.kind === "workbench" || artifacts.some((artifact) => artifact.id === item.artifact?.id),
      ),
    )
  }, [setSelectedArtifactId])

  function handleUseArtifactContext(
    artifact: ArtifactPanelItem,
    intent?: ArtifactContextIntent,
  ) {
    setContextItems((current) => appendContextItem(contextSessionId === selectedSessionId ? current : [], contextItemFromArtifact(artifact)))
    setContextSessionId(selectedSessionId)
    setSelectedArtifactId(artifact.id)
    if (intent) {
      setRepairDraft(null)
      setDraft(contextIntentDraft(intent))
    }
  }

  function handleQuoteMessage(message: ChatMessage) {
    setContextItems((current) => appendContextItem(contextSessionId === selectedSessionId ? current : [], contextItemFromMessage(message)))
    setContextSessionId(selectedSessionId)
  }

  const canDesign = selectedSession?.sessionType === "demo" && !selectedSession.archivedAt
    && (selectedSession.activeFrontendTargetId ?? "demo-frontend") === "demo-frontend"
    && currentDemoPreview(visibleTasks, selectedPreview) && !repairDraft && !inspectorCollapsed
  function addDesignDraft(text: string) {
    if (!canDesign || !selectedSessionId || selectedSessionIdRef.current !== selectedSessionId) return
    setDraft(current => current.trim() ? current + "\n\n" + text : text)
    setView("conversation")
    inspector.dismissOverlay()
    requestAnimationFrame(() => composerRef.current?.focus())
  }

  function handleQuoteCode(quote: CodeQuote) {
    const artifact = artifactItems.find(item => item.artifact.artifactId === quote.artifactId)
    if (!artifact || !quote.text.trim() || Array.from(quote.text).length > MAX_QUOTED_CODE_CHARS) return
    if (activeContextItems.length >= 8) {
      setSyncError("每条消息最多包含 8 项上下文，请先移除不需要的内容再引用。")
      return
    }
    setContextItems(current => appendContextItem(contextSessionId === selectedSessionId ? current : [], contextItemFromCode(artifact, quote.path, quote.text)))
    setContextSessionId(selectedSessionId)
    setView("conversation")
    inspector.dismissOverlay()
    requestAnimationFrame(() => composerRef.current?.focus())
  }

  function handleSendMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedSessionId || isPending || attachments.blocked || visibleDraft.trim().length === 0) {
      return
    }

    const content = visibleDraft.trim()
    if (/^@[A-Za-z][A-Za-z0-9_-]*$/.test(content)) return
    const sessionId = selectedSessionId
    const recipients = botContext(initialAgents, content, botModes, conversationMode === "group" && dialogueSession === sessionId, conversationMode === "group" && parallelSession === sessionId, nativeChoice)
    const follow = nativeChoice?.continuous && "nativeSession" in recipients ? nativeChoice : null
    const attachmentIds = attachments.ids
    runClientAction(async () => {
      let created: ChatMessage
      try { created = await createSessionMessage(
        backendUrl,
        selectedSessionId,
        content,
        fetch,
        { ...buildComposerMessageContext(activeContextItems),
          ...(defaultAssistantActive ? { codingAssistant: codingScope } : {}),
          ...recipients, ...(repairDraft?.sessionId === sessionId ? { reviewRepair: repairDraft.draft.selection } : {}) },
        attachmentIds,
        skillOverride.sessionId === sessionId ? skillOverride.ids : null,
        conversationMode === "direct" ? "direct" : "coordinated",
        conversationMode === "direct" && autoSession === sessionId,
      ) } catch (error) {
        // Planning can fail after persistence; recover the immutable binding.
        if (attachmentIds.length) {
          const savedPage = await listMessagePage(backendUrl, sessionId).catch(() => null)
          const saved = savedPage?.messages ?? []
          if (saved.some((message) => message.contentMd === content && attachmentIds.every((id) => message.attachments?.some((item) => item.id === id)))) {
            attachments.sent(sessionId, attachmentIds)
            if (selectedSessionIdRef.current === sessionId) {
              if (savedPage) history.showLatestPage(savedPage)
              setDraft((current) => current.trim() === content ? "" : current)
            }
            throw new ApiRequestError(`消息及附件已保存，但规划未完成：${error instanceof Error ? error.message : "请求失败"}`)
          }
        }
        throw error
      }
      attachments.sent(sessionId, attachmentIds)
      setCodingSelection(current => current?.sessionId === sessionId ? null : current)
      if (selectedSessionIdRef.current === sessionId) setRepairDraft(current => current === repairDraft ? null : current)
      if (selectedSessionIdRef.current === sessionId) setSkillOverride({ sessionId, ids: null })
      setNativeSelection(current => current?.sessionId !== sessionId ? current : follow
        ? { sessionId, choice: { ...follow, mode: "resume" } } : null)
      setParallelSession(current => current === sessionId ? null : current)
      setDialogueSession(current => current === sessionId ? null : current)
      if (selectedSessionIdRef.current === sessionId && !follow) setBotScopes({ session: sessionId, modes: {} })
      if (selectedSessionIdRef.current === sessionId) setDraft((current) => current.trim() === content
        ? follow ? content.split(/\s+/)[0] + " " : "" : current)
      const [page, nextTasks] = await Promise.all([
        listMessagePage(backendUrl, selectedSessionId),
        listSessionTasks(backendUrl, selectedSessionId),
      ])
      if (selectedSessionIdRef.current !== sessionId) return
      history.showLatestPage(page.messages.length ? page : { ...page, messages: [...messages, created] })
      setTasks(nextTasks)
      setSessions((current) =>
        current.map((session) =>
          session.id === selectedSessionId
            ? { ...session, lastMessageAt: created.createdAt, updatedAt: created.createdAt }
            : session,
        ),
      )
      setContextItems([])
      setSyncError(null)
    }, "无法发送消息")
  }

  useEffect(() => {
    if (!jump || jump.session !== selectedSessionId || !visibleTasks.some(t => t.id === jump.task)) return
    const timer = requestAnimationFrame(() => {
      setView("process")
      setJump(null)
      requestAnimationFrame(() => document.getElementById("task-" + jump.task)?.scrollIntoView?.({ block: "center" }))
    })
    return () => cancelAnimationFrame(timer)
  }, [jump, selectedSessionId, visibleTasks, setView])

  if (!workspace) {
    return (
      <section className="m-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm">
        <h2 className="text-lg font-semibold">工作区不可用</h2>
        <p className="mt-3 text-sm leading-6 text-[var(--muted-foreground)]">
          请先启动 API 并初始化 SQLite 数据库，然后刷新 AgentHub。
        </p>
      </section>
    )
  }

  function revealTask(taskId: string) {
    setView("process")
    requestAnimationFrame(() => document.getElementById("task-" + taskId)?.scrollIntoView({ block: "start", behavior: "smooth" }))
  }
  const guidance = selectedSession && <div className="mx-auto max-w-4xl">
    <SessionGuidance tasks={visibleTasks} artifacts={artifactItems} messages={history.latestMessages}
      onNavigate={(next, taskId) => {
        if (taskId && next === "process") return revealTask(taskId)
        setView(next)
        if (next === "conversation") requestAnimationFrame(() => composerRef.current?.focus())
      }} />
  </div>
  const jumpToDialogue = dialogueGroups.length > 0 && <button type="button"
    className="mb-3 text-xs font-semibold text-[var(--primary)]" onClick={() => setView("conversation")}>查看协作消息</button>

  return (
    <CodeEditProvider backendUrl={backendUrl} sessionId={selectedSessionId}>
    {deleteTarget && <SessionDeleteDialog backendUrl={backendUrl} session={deleteTarget}
      onCancel={() => setDeleteTarget(null)} onDeleted={handleSessionDeleted} />}
    <ReviewRepairContext.Provider value={{ backendUrl, sessionId: selectedSessionId, revision: artifactRefreshVersion,
      onDraft: (sessionId, value) => {
        if (selectedSessionIdRef.current !== sessionId) return
        setRepairDraft({ sessionId, draft: value }); setDraft(value.contentMd); setView("conversation")
        inspector.dismissOverlay()
        requestAnimationFrame(() => composerRef.current?.focus())
      }, onOpenArtifact: id => {
        const item = artifactItems.find(item => item.artifact.artifactId === id)
        if (item) selectArtifact(item.id)
        else setSyncError("该产物暂未载入，请刷新会话的执行过程。")
      } }}>
    <CodeQuoteContext.Provider key={selectedSessionId} value={handleQuoteCode}>
    <section ref={viewportRef} className="workspace-viewport h-dvh overflow-hidden bg-white" data-region="app-shell">
      <WorkbenchLayout onCollapseInspector={inspector.close} inspectorCollapsed={inspectorCollapsed} inspectorExpanded={inspectorExpanded} className={`workbench-layout h-full min-h-0 ${inspectorExpanded ? "inspector-expanded" : ""} ${inspectorOpen ? "inspector-open" : ""} ${sidebarOpen ? "sidebar-open" : ""} ${inspectorCollapsed ? "inspector-collapsed" : ""}`}>
        <div className="workbench-sidebar min-h-0" hidden={inspectorExpanded}>
          <SessionSidebar onClose={() => setSidebarOpen(false)} agents={sidebarContacts(initialAgents, conversationMode)} isPending={isPending} onCreateSession={handleCreateSession} onSelectSession={selectSession}
            onOrganizeSession={handleOrganizeSession} onDeleteSession={setDeleteTarget}
            codingAssistant={showCodingAssistant ? { active: defaultAssistantActive, select: () => {
              if (!defaultAssistantActive) {
                setRepairDraft(null)
                setNativeSelection(null)
                setCodingSelection(null)
                setDraft(clearComposerRecipients(visibleDraft))
              }
              setView("conversation")
              setSidebarOpen(false)
              composerRef.current?.focus()
            } } : undefined}
            onMentionAgent={(alias) => {
              const fromAnotherSession = repairDraft && repairDraft.sessionId !== selectedSessionId
              if (fromAnotherSession) setRepairDraft(null)
              setCodingSelection(null)
              setDraft((current) => selectComposerMention(fromAnotherSession ? "" : current, alias, conversationMode))
              setView("conversation")
              setSidebarOpen(false)
              composerRef.current?.focus()
            }}
            selectedSessionId={selectedSessionId} sessions={sessions} taskCount={visibleTasks.length} workspace={workspace} />
        </div>
        <main className="workbench-main flex min-h-0 min-w-0 flex-col overflow-hidden bg-white" hidden={inspectorExpanded}>
          {selectedSession && !selectedSession.archivedAt && fork?.sessionId === selectedSession.id &&
            <ConversationForks key={selectedSession.id} backendUrl={backendUrl} sessionId={selectedSession.id}
              anchor={fork.anchor} onClose={() => setFork(undefined)}
              changed={() => { void refreshSelectedTasks() }}
              onDraft={repairDraft ? undefined : text => {
                if (selectedSessionIdRef.current !== selectedSession.id) return
                const quote = "分叉建议「" + text.replaceAll("」", "』") + "」"
                setDraft(current => current.trim() ? current + "\n\n" + quote : quote)
                setView("conversation")
                requestAnimationFrame(() => composerRef.current?.focus())
              }} />}
          <WorkspaceHeader conversationMode={conversationMode} healthSlot={healthSlot} onModeChange={setConversationMode}
            rooms={selectedSession && <BotRooms key={selectedSession.id} backendUrl={backendUrl} sessionId={selectedSession.id}
              invitation={invitation?.sessionId === selectedSession.id ? invitation.text : undefined}
              onDismiss={() => setInvitation(undefined)}
              onChange={(updatedAt, transferred) => {
                setSessions(current => current.map(item => item.id === selectedSession.id ? { ...item, updatedAt } : item))
                if (transferred && selectedSessionIdRef.current === selectedSession.id) void refreshSelectedTasks()
              }} />}
            activity={<><WorkspaceCommands key={selectedSessionId} workspaceId={workspace.id} sessions={sessions}
              current={selectedSessionId} tasks={visibleTasks} go={selectSession}
              jump={task => { if (selectedSessionId) setJump({ session: selectedSessionId, task }) }}
              apply={({ first, second, split }) => {
                if (!second || !split) { setView(first); return }
                const tabs = Array.from(new Set([...panes.layout.tabs, first, second]))
                panes.update({ tabs, active: first, tree: { axis: split, first, second, ratio: 0.5 } })
              }} />
              <BotHome key={"home-" + workspace.id} backendUrl={backendUrl} workspaceId={workspace.id} agents={initialAgents}
                sessionId={selectedSession?.id} go={openTask} />
              <WorkspaceActivity key={workspace.id} backendUrl={backendUrl} workspaceId={workspace.id}
                go={openTask} /></>}
            selectedSessionTitle={selectedSession?.title ?? "未选择会话"} taskCount={visibleTasks.length} stages={stages}
            panes={panes} artifactCount={artifactItems.length}
            onReviewDiff={reviewDiff ? () => {
              setSidebarOpen(false)
              setView("conversation")
              selectArtifact(reviewDiff.id)
            } : undefined}
            onToggleSidebar={() => setSidebarOpen((open) => !open)} onToggleInspector={() => { if (window.matchMedia("(min-width: 1200px)").matches) inspector.toggleDesktop(); else inspector.toggleMobile() }} />
          {syncError ? <div className="mx-5 mt-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900" role="alert">{syncError}</div> : null}
          <WorkspacePanes controller={panes}>
            {{
              conversation: (
                <ConversationScroll sessionId={selectedSessionId} active={visible.includes("conversation")} historical={history.historical} loading={history.loading} messages={visibleMessages}>
                  {lead === "conversation" && guidance}
                  {dialogueGroups.map(group => <WorkerDialogue key={group.groupId} backendUrl={backendUrl}
                    sessionId={group.sessionId} groupId={group.groupId} title={group.members.values().next().value ?? "动态协作"}
                    onChange={refreshSelectedTasks} />)}
                  <div className="mx-auto max-w-3xl">
                    {selectedSession?.archivedAt ? <div className="mb-3 flex items-center justify-between gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] p-3 text-xs"><span>会话已归档 · 历史保留，不中断任务</span><button type="button" disabled={isPending} onClick={() => handleOrganizeSession(selectedSession.id, { archived: false })} className="rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-1">恢复会话</button></div> : null}
                    <ChatThread backendUrl={backendUrl} agents={initialAgents} messages={visibleMessages} history={history} onQuoteMessage={handleQuoteMessage} onRetryGroupSummary={handleRetryGroupSummary} onPinMessage={handlePinMessage} onRegenerateMessage={regeneration.run} actionsPending={isPending || regeneration.pending} selectedSession={selectedSession} taskCount={visibleTasks.length}
                      onForkMessage={selectedSession && !selectedSession.archivedAt
                        ? anchor => setFork({ sessionId: selectedSession.id, anchor }) : undefined}
                      taskListSlot={<><SessionProgress tasks={visibleTasks} agents={initialAgents} onOpenProcess={() => setView("process")} />{artifactItems.length ? <SessionResults compact artifacts={artifactItems} tasks={visibleTasks} onSelect={selectArtifact} /> : null}</>} />
                  </div>
                </ConversationScroll>
              ),
              process: (
                <div className="min-h-0 flex-1 overflow-auto p-5">
                  {lead === "process" && <>{guidance}{jumpToDialogue}</>}
                  <div className="mx-auto max-w-4xl space-y-5">
                    {selectedSession && visibleTasks.length ? (
                      <TaskCardList
                            onIntegrationChange={refreshSelectedTasks}
                            showGroupHistory={visible.includes("process")}
                            compact
                            agents={initialAgents}
                            key={selectedSessionId}
                            artifactRefreshKey={artifactRefreshVersion}
                            backendUrl={backendUrl}
                            busy={isPending}
                            onApproveRun={handleApproveTaskRun}
                            onArtifactsChange={handleArtifactsChange}
                            onArtifactError={reportArtifactError}
                            onCreateDeploy={handleCreateDeployment}
                            onCreateReview={handleCreateReview}
                            onCreateRun={handleCreateTaskRun}
                            onDenyRun={handleDenyTaskRun}
                            onForceCodexFailure={handleForceCodexFailure}
                            onInterruptRun={handleInterruptTaskRun}
                            onOpenPreview={handleOpenPreview}
                            onApprovePlan={handleApprovePlan}
                            onRejectPlan={handleRejectPlan}
                            onRequestClarification={handleRequestPlanClarification}
                            onRetryRun={handleRetryTaskRun}
                            onRetryWithFallback={handleRetryTaskRunWithFallback}
                            onSelectArtifact={selectArtifact}
                            onStartPreview={handleStartPreview}
                            onUseArtifactContext={handleUseArtifactContext}
                            selectedArtifactId={selectedArtifactId}
                            tasks={visibleTasks}
                          />
                    ) : <div className="rounded-xl border border-dashed border-slate-200 p-10 text-center text-sm text-slate-400">发送需求后，这里会展示任务依赖与执行过程。</div>}
                    <SessionEventTimeline events={selectedSessionId ? eventsBySession[selectedSessionId] ?? [] : []} tasks={visibleTasks} />
                  </div>
                </div>
              ),
              results: (
                <div className="min-h-0 flex-1 overflow-auto p-5">
                  {lead === "results" && <>{guidance}{jumpToDialogue}</>}
                  <div className="mx-auto max-w-3xl">
                    {selectedSession && visible.includes("results") && <SessionSourceArchive key={selectedSession.id} backendUrl={backendUrl} sessionId={selectedSession.id} />}
                    <SessionResults artifacts={artifactItems} tasks={visibleTasks} onSelect={selectArtifact} />
                  </div>
                </div>
              ),
              files: selectedSession && panes.layout.tabs.includes("files") && (
                <LazyTab key={selectedSession.id} visible={visible.includes("files")}>
                  <SessionFiles backendUrl={backendUrl} sessionId={selectedSession.id} />
                </LazyTab>
              ),
              monitor: panes.layout.tabs.includes("monitor") && selectedSession && (
                <BotMonitor key={selectedSession.id} visible={visible.includes("monitor")} sessionId={selectedSession.id} tasks={visibleTasks}
                  agents={initialAgents} events={eventsBySession[selectedSession.id] ?? []} artifacts={artifactItems}
                  onTask={revealTask} onDiff={selectArtifact} />
              ),
              git: (
                <div className="min-h-0 flex-1 overflow-auto p-5">
                  {selectedSession ? (panes.layout.tabs.includes("git") && <LazyTab visible={visible.includes("git")}>
                    <GitHubTaskDraft.Provider value={selectedSession.archivedAt || repairDraft ? null : text => {
                      if (selectedSession.id !== selectedSessionIdRef.current) return
                      setDraft(previous => previous.trim() ? previous + "\n\n" + text : text)
                      setView("conversation")
                      requestAnimationFrame(() => composerRef.current?.focus())
                    }}>
                      <SessionGit key={selectedSession.id} sessionId={selectedSession.id} backendUrl={backendUrl} archived={!!selectedSession.archivedAt} />
                    </GitHubTaskDraft.Provider>
                  </LazyTab>) : <p className="text-sm">请先选择会话。</p>}
                </div>
              ),
            }}
          </WorkspacePanes>
          {panes.layout.tree !== "git" && !(panes.size.width < 560 && panes.layout.active === "git") && selectedSession ? <div className="composer-dock shrink-0 px-5 pb-4 pt-2">
              {repairDraft?.sessionId === selectedSessionId ? <div className="mx-auto mb-2 flex max-w-3xl flex-wrap items-center justify-between gap-2 rounded border border-[var(--border)] bg-[var(--surface-muted)] p-2 text-xs"><span>修复草稿 · 评审 {repairDraft.draft.selection.reviewArtifactId.slice(0, 8)} · {repairDraft.draft.selection.issueIds.length} 个问题 · 版本 {repairDraft.draft.selection.expectedFingerprint.slice(0, 12)} · 发送时核对源码</span><button type="button" onClick={() => setRepairDraft(null)}>取消修复绑定</button></div> : null}
              <BotRecipients key={workspace.id + selectedSession.id} workspaceId={workspace.id} agents={initialAgents}
                schedule={!repairDraft && !selectedSession.archivedAt && !isPending ? {
                  backendUrl, sessionId: selectedSession.id, onMode: setConversationMode,
                } : undefined}
                draft={visibleDraft} group={conversationMode === "group"} modes={botModes}
                native={nativeChoice} onNative={choice => setNativeSelection(choice ? { sessionId: selectedSession.id, choice } : null)}
                dialogue={dialogueSession === selectedSession.id}
                onDialogue={enabled => setDialogueSession(enabled ? selectedSession.id : null)}
                parallel={parallelSession === selectedSession.id}
                onParallel={selectedSession.sessionType === "project" ? undefined :
                  enabled => setParallelSession(enabled ? selectedSession.id : null)}
                setModes={modes => setBotScopes({ session: selectedSession.id, modes })} onDraft={setDraft} />
              <MessageComposer
                inputRef={composerRef}
                placeholder={conversationMode === "group" ? "交给主控，或 @ 指定参与的 Bot…" :
                  defaultAssistantActive ? "直接描述编程需求，或 @ 自建助手…" : "输入要交给助手的任务…"}
                skillSelector={workspace ? <SkillSelector backendUrl={backendUrl} workspaceId={workspace.id}
                  selected={skillOverride.sessionId === selectedSessionId ? skillOverride.ids : null} disabled={isPending}
                  onChange={ids => setSkillOverride({ sessionId: selectedSessionId, ids })} /> : null}
                key={selectedSessionId}
                attachments={attachments.items}
                attachmentsBlocked={attachments.blocked}
                onAttach={attachments.add}
                onRemoveAttachment={attachments.remove}
                contextItems={activeContextItems}
                draft={visibleDraft}
                isPending={isPending}
                onClearContext={() => setContextItems([])}
                onDraftChange={value => { if (repairDraft && repairDraft.sessionId !== selectedSessionId) setRepairDraft(null); setDraft(value) }}
                onMoveContextItem={(itemId, direction) =>
                  setContextItems((current) => moveContextItem(current, itemId, direction))
                }
                onRemoveContextItem={(itemId) =>
                  setContextItems((current) => removeContextItem(current, itemId))
                }
                onSubmit={handleSendMessage}
              />
              <div className="mx-auto mt-2 flex max-w-3xl flex-wrap items-center gap-x-2 text-xs text-[var(--text-muted)]">
                {defaultAssistantActive ? <label className="inline-flex items-center gap-2">编程助手
                  <select aria-label="本次执行范围" value={codingScope} disabled={isPending}
                    onChange={event => setCodingSelection({ sessionId: selectedSession.id, scope: event.target.value })}
                    className="rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-[var(--foreground)]">
                    <option value="auto">自动判断</option>
                    {codingRoles.includes("frontend") && (!hasExternalTarget || selectedSession.activeFrontendTargetId) && <option value="frontend">{selectedSession.activeFrontendTargetId?.startsWith("external-") ? "项目前端" : "演示前端"}</option>}
                    {codingRoles.includes("backend") && (!hasExternalTarget || selectedSession.activeBackendTargetId) && <option value="backend">{selectedSession.activeBackendTargetId?.startsWith("external-") ? "项目后端" : "演示后端"}</option>}
                    {codingRoles.includes("qa") && <option value="qa">代码检查</option>}
                  </select>
                </label> : conversationMode === "direct" ? "单 Bot · 指派一位助手" : "主控协作 · 主控负责规划与调度，可 @ 指定参与的 Bot"}
                {conversationMode === "direct" && <label className="inline-flex items-center gap-1">
                  <input type="checkbox" disabled={isPending} checked={autoSession === selectedSession.id}
                    onChange={event => setAutoSession(event.target.checked ? selectedSession.id : null)} />
                  发送后自动执行
                </label>}
                {conversationMode === "direct" && !selectedSession.archivedAt &&
                  <ContinuousTurns key={selectedSession.id} backendUrl={backendUrl} sessionId={selectedSession.id}
                    onInvite={text => setInvitation({ sessionId: selectedSession.id, text })}
                    changed={() => { void refreshSelectedTasks() }} />}
                {!selectedSession.archivedAt && <button type="button" className="text-[var(--primary)]"
                  onClick={() => setFork({ sessionId: selectedSession.id })}>对话分叉</button>}
                {conversationMode === "direct" && autoSession === selectedSession.id &&
                  <span>仅本会话符合条件的编码任务，可能消耗模型额度。审批照常。</span>}
                <span className="ml-auto hidden text-[10px] sm:inline">Enter 发送 · Shift + Enter 换行</span>
              </div></div> : null}
        </main>
        <div className="workbench-inspector flex min-h-0 min-w-0 flex-col">
          <ArtifactPanel onDesignDraft={canDesign ? addDesignDraft : undefined} artifactItems={artifactItems} busy={isPending} frameKey={previewFrameKey}
            expanded={inspectorExpanded} onToggleExpand={inspector.toggleExpanded}
            onClose={() => { setSelectedArtifactId(null); inspector.close() }}
            onCreateDeploy={handleCreateDeployment} onOpenPreview={handleOpenPreview} onRefresh={handleRefreshPreviews}
            onSaveArtifactEdit={handleSaveArtifactEdit} onSelectArtifact={selectArtifact} onStopPreview={handleStopPreview} selectedArtifactId={selectedArtifactId} />
        </div>
      </WorkbenchLayout>
    </section>
    </CodeQuoteContext.Provider>
    </ReviewRepairContext.Provider>
    </CodeEditProvider>
  )
}
