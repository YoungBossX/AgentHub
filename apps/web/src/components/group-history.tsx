import { useEffect, useRef, useState } from "react"
import type { SessionTask } from "@/lib/api"
import { apiUrl } from "@/lib/api-core"
import { parseApiTimestamp } from "@/lib/date-format"
import { Disclosure } from "./disclosure"
import { LocalTime } from "./local-time"
import { statusLabel } from "./task-card"

type Group = { dialogue?: boolean; execution: "manual" | "automatic"; sessionId: string; groupId: string; coordinatorMessageId: string; members: Map<string, string> }
type Member = { mentionAlias?: string | null; taskId: string; role: string; status: string; latestRunState: string | null; attention: "approval" | "retry" | "blocked" | null }
type Event = { eventId: string; taskId: string; runId: string; eventType: string; createdAt: string; state: string | null }
type Timeline = Omit<Group, "members"> & { tasks: Member[]; events: Event[]; nextBefore: string | null }
const attention = { approval: "待审批", retry: "需重试", blocked: "受阻" }
const labels = new Map(Object.entries({
  "run.claimed": "任务已派发", "run.dispatch_received": "执行器已接单", "run.claim_released": "执行器释放任务", "task.stale": "执行超时",
  "approval.requested": "请求审批", "approval.resolved": "审批已处理", "task.state": "运行状态更新",
  "group.summary.started": "主控开始汇总", "group.summary.completed": "主控已汇总",
  "group.summary.failed": "主控汇总失败", "group.summary.superseded": "主控汇总已被替代",
  "artifact.diff.ready": "代码变更已生成", "artifact.review.ready": "评审记录已生成",
  "artifact.review.failed": "评审失败",
}))

// One disclosure per explicit group, anchored to its first visible task.
export function indexedGroups(tasks: SessionTask[]) {
  const first = new Map<string, Group>()
  const groups = new Map<string, Group>()
  for (const task of tasks) {
    const groupId = task.createdByMessageId
    const binding = task.planJson.groupAssignment as { dialogue?: unknown; id?: unknown; execution?: unknown; coordinatorMessageId?: unknown } | undefined
    if (task.planJson.planner !== "explicit_group_v1" || !groupId || binding?.id !== groupId ||
        (binding.execution !== "manual" && binding.execution !== "automatic") ||
        typeof binding.coordinatorMessageId !== "string" || !binding.coordinatorMessageId) continue
    const key = JSON.stringify([task.sessionId, groupId, binding.coordinatorMessageId, binding.execution])
    let group = groups.get(key)
    if (!group) {
      group = { dialogue: binding.dialogue === true, execution: binding.execution, sessionId: task.sessionId, groupId, coordinatorMessageId: binding.coordinatorMessageId, members: new Map() }
      groups.set(key, group)
      first.set(task.id, group)
    }
    group.members.set(task.id, task.title)
  }
  return first
}

function validPage(page: Timeline, group: Group) {
  if (page?.sessionId !== group.sessionId || page.groupId !== group.groupId || page.execution !== group.execution ||
      page.coordinatorMessageId !== group.coordinatorMessageId || !Array.isArray(page.tasks) ||
      !Array.isArray(page.events) || page.events.length > 30) return false
  const ids = new Set(page.tasks.map((item) => item.taskId))
  return ids.size === group.members.size && ids.size === page.tasks.length &&
    page.tasks.every((item) => group.members.has(item.taskId) && typeof item.role === "string" &&
      typeof item.status === "string" && (item.latestRunState === null || typeof item.latestRunState === "string") &&
      (item.attention === null || Object.hasOwn(attention, item.attention))) &&
    page.events.every((event) => ids.has(event.taskId) && typeof event.eventId === "string" && event.eventId &&
      typeof event.runId === "string" && typeof event.eventType === "string" &&
      (event.state === null || typeof event.state === "string") && typeof event.createdAt === "string" &&
      parseApiTimestamp(event.createdAt)) &&
    (page.nextBefore === null || (typeof page.nextBefore === "string" && page.nextBefore === page.events.at(-1)?.eventId))
}

export function GroupHistory({ group, backendUrl, fetcher }: {
  group: Group; backendUrl: string; fetcher: typeof fetch
}) {
  const request = useRef<AbortController | null>(null)
  const [page, setPage] = useState<Timeline | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  useEffect(() => () => request.current?.abort(), [])

  async function load(before?: string) {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    setFailed(false)
    const query = new URLSearchParams({ limit: "30" })
    if (before) query.set("before", before)
    const path = `/sessions/${encodeURIComponent(group.sessionId)}/groups/${encodeURIComponent(group.groupId)}/timeline?${query}`
    try {
      const response = await fetcher(apiUrl(backendUrl, path), { signal: controller.signal, cache: "no-store" })
      if (!response.ok) throw new Error("Timeline unavailable")
      const data: Timeline = await response.json()
      if (controller.signal.aborted) return
      if (!validPage(data, group) || data.nextBefore === before) throw new Error("Timeline mismatch")
      const merged = new Map((before ? page?.events ?? [] : []).map((entry) => [entry.eventId, entry]))
      for (const entry of data.events) merged.set(entry.eventId, entry)
      setPage({ ...data, events: [...merged.values()] })
    } catch {
      if (!controller.signal.aborted) setFailed(true)
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return <Disclosure summary="协作记录" className="mt-3 text-sm" onOpenChange={(open) => {
    if (open) void load()
    else { request.current?.abort(); setPage(null); setFailed(false); setBusy(false) }
  }}>
    <div className="space-y-2 rounded-lg bg-[var(--surface-muted)] p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span>{group.execution === "automatic" ? "自动执行" : "手动执行"} · 最新记录在前</span>
        <button type="button" className="underline" onClick={() => void load()} disabled={busy}>刷新记录</button>
      </div>
      {busy && <p role="status">正在加载协作记录…</p>}
      {failed && <p role="alert">暂时无法加载协作记录，请刷新重试。</p>}
      {page && <>
        <ul aria-label="本组任务状态">
          {page.tasks.map((item) => <li key={item.taskId} className="break-words py-1">
            <a className="underline" href={`#task-${item.taskId}`}>{group.members.get(item.taskId)}</a>
            {" · @"}{item.mentionAlias ?? item.role} · {item.attention ? attention[item.attention] : statusLabel(item.latestRunState ?? item.status)}
          </li>)}
        </ul>
        {!page.events.length ? <p>暂无协作事件。</p> : <ol aria-label="协作事件" className="max-h-64 overflow-auto">
          {page.events.map((entry) => <li key={entry.eventId} className="flex flex-wrap justify-between gap-2 border-t border-[var(--border)] py-2">
            <div className="min-w-0 break-words">
              <span>{labels.get(entry.eventType) ?? entry.eventType}</span>
              {entry.state && ` · ${statusLabel(entry.state)}`}
              <p className="text-[var(--muted-foreground)]">{group.members.get(entry.taskId)} · 运行 {entry.runId.slice(0, 8)}</p>
            </div>
            <LocalTime value={entry.createdAt} />
          </li>)}
        </ol>}
        {page.nextBefore && <button type="button" className="underline" disabled={busy}
          onClick={() => void load(page.nextBefore ?? undefined)}>加载更早记录</button>}
      </>}
    </div>
  </Disclosure>
}
