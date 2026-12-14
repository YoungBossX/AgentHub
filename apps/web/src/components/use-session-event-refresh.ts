"use client"

import {
  type Dispatch,
  type SetStateAction,
  type RefObject,
  useEffect,
  useRef,
} from "react"

import {
  listSessionTasks,
  sessionEventsUrl,
  type SessionTask,
} from "@/lib/api"

import { visualEvent, type SessionVisualEvent } from "./session-event-timeline"

const SSE_TASK_REFRESH_MAX_RETRIES = 3
const SSE_TASK_REFRESH_INITIAL_DELAY_MS = 250
const ACTIVE_RUN_STATES = new Set(["created", "queued", "streaming", "applying_changes", "collecting_diff", "starting_preview"])

type RefreshScope = { history?: boolean; artifacts?: boolean }

type SessionEventRefreshOptions = {
  refreshHistory: () => Promise<void>
  summaryPending?: boolean
  onVisualEvent?: (event: SessionVisualEvent) => void
  messageRevisionRef: RefObject<number>
  backendUrl: string
  reportSyncError: (action: string, error: unknown) => void
  selectedSessionId: string | null
  setArtifactRefreshVersion: Dispatch<SetStateAction<number>>
  setSyncError: Dispatch<SetStateAction<string | null>>
  setTasks: Dispatch<SetStateAction<SessionTask[]>>
}

export function useSessionEventRefresh({
  refreshHistory,
  backendUrl,
  reportSyncError,
  selectedSessionId,
  setArtifactRefreshVersion,
  setSyncError,
  setTasks,
  onVisualEvent,
  summaryPending = false,
  messageRevisionRef,
}: SessionEventRefreshOptions) {
  const sessionEventCursorsRef = useRef(new Map<string, string>())
  const summaryPendingRef = useRef(summaryPending)
  const historyRefreshRef = useRef(refreshHistory)
  useEffect(() => { historyRefreshRef.current = refreshHistory }, [refreshHistory])
  useEffect(() => { summaryPendingRef.current = summaryPending }, [summaryPending])

  useEffect(() => {
    if (!selectedSessionId) {
      return
    }

    const sessionId = selectedSessionId
    let active = true
    let refreshInFlight = false
    let refreshRequested: RefreshScope | null = null
    let retryAttempt = 0
    let retryTimer: number | null = null
    const source = new EventSource(
      sessionEventsUrl(
        backendUrl,
        sessionId,
        sessionEventCursorsRef.current.get(sessionId),
      ),
    )
    source.onmessage = (event) => {
      if (!active) {
        return
      }
      try {
        const payload = JSON.parse(event.data) as { cursor?: unknown; eventType?: unknown }
        if (typeof payload.cursor === "string" && payload.cursor.length > 0) {
          if (sessionEventCursorsRef.current.get(sessionId) === payload.cursor) return
          sessionEventCursorsRef.current.set(sessionId, payload.cursor)
        }
        const record = visualEvent(payload, sessionId)
        if (record) onVisualEvent?.(record)
        const { eventType } = payload
        if (eventType === "message.delta" || eventType === "task.heartbeat") return
        if (eventType === "task.state" && record?.state && ACTIVE_RUN_STATES.has(record.state)) {
          requestTaskRefresh()
        } else if (typeof eventType === "string" && eventType.startsWith("artifact.")) {
          requestTaskRefresh({ artifacts: true })
        } else {
          requestTaskRefresh({ history: true, artifacts: true })
        }
      } catch (error) {
        reportSyncError("无法解析会话事件", error)
      }
    }

    function queueTaskRefresh(scope: RefreshScope) {
      refreshRequested = {
        history: refreshRequested?.history || scope.history,
        artifacts: refreshRequested?.artifacts || scope.artifacts,
      }
    }

    function requestTaskRefresh(scope: RefreshScope = {}) {
      if (!active) {
        return
      }
      queueTaskRefresh(scope)
      retryAttempt = 0
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer)
        retryTimer = null
      }
      void runTaskRefresh()
    }

    async function runTaskRefresh() {
      if (!active || refreshInFlight || !refreshRequested) {
        return
      }
      const scope = refreshRequested
      refreshRequested = null
      refreshInFlight = true
      if (scope.artifacts) setArtifactRefreshVersion((current) => current + 1)
      const messageRevision = messageRevisionRef.current
      try {
        const [nextTasks] = await Promise.all([
          listSessionTasks(backendUrl, sessionId),
          scope.history ? historyRefreshRef.current() : undefined,
        ])
        if (!active) {
          return
        }
        retryAttempt = 0
        setTasks(nextTasks)
        if (scope.history && messageRevision !== messageRevisionRef.current) {
          queueTaskRefresh({ history: true })
        }
        setSyncError(null)
      } catch (error) {
        if (!active) {
          return
        }
        reportSyncError("无法刷新任务时间线", error)
        if (retryAttempt < SSE_TASK_REFRESH_MAX_RETRIES) {
          const retryDelayMs =
            SSE_TASK_REFRESH_INITIAL_DELAY_MS * 2 ** retryAttempt
          retryAttempt += 1
          queueTaskRefresh({ history: scope.history })
          retryTimer = window.setTimeout(() => {
            retryTimer = null
            void runTaskRefresh()
          }, retryDelayMs)
        }
      } finally {
        refreshInFlight = false
        if (active && retryTimer === null && refreshRequested) {
          void runTaskRefresh()
        }
      }
    }

    // Preparations rejected before the first run have no TaskRunEvent stream.
    const summaryTimer = window.setInterval(() => {
      if (summaryPendingRef.current) requestTaskRefresh({ history: true })
    }, 2000)
    return () => {
      active = false
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer)
      }
      source.close()
      window.clearInterval(summaryTimer)
    }
  }, [
    backendUrl,
    reportSyncError,
    selectedSessionId,
    setArtifactRefreshVersion,
    setSyncError,
    setTasks,
    onVisualEvent,
    messageRevisionRef,
  ])
}
