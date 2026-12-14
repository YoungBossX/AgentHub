"use client"

import { useMemo, useState } from "react"
import { ArrowUpRight, GitCompare, Pin, Radio } from "lucide-react"
import type { AgentContact, SessionTask } from "@/lib/api"
import { compareApiTimestamps } from "@/lib/date-format"
import { filters, observeTasks, recentEvents, type Filter, type Observation } from "./bot-observation"
import { LocalTime } from "./local-time"
import type { ArtifactPanelItem } from "./preview-card"
import { eventLabel, type SessionVisualEvent } from "./session-event-timeline"

type Actions = { onTask: (id: string) => void; onDiff: (id: string) => void }
type Props = Actions & {
  visible?: boolean; sessionId: string; tasks: SessionTask[]; agents: AgentContact[]
  events: SessionVisualEvent[]; artifacts: ArtifactPanelItem[]
}
const tone = {
  live: "text-[var(--primary)]", attention: "text-amber-700 dark:text-amber-300",
  waiting: "text-[var(--muted-foreground)]", ended: "text-[var(--muted-foreground)]",
}
const priority = { live: 0, attention: 1, waiting: 2, ended: 3 }
const link = "inline-flex items-center gap-1 rounded px-1.5 py-1 text-xs font-medium text-[var(--primary)]"
const muted = "text-xs text-[var(--muted-foreground)]"

function TaskObservation({ row, events, onTask, onDiff }: Actions & { row: Observation; events: SessionVisualEvent[] }) {
  return <li className="space-y-2 border-t border-[var(--border-strong)] px-3 py-3">
    <div className="flex items-start gap-2">
      <h4 className="min-w-0 flex-1 break-words text-sm font-medium">{row.title}</h4>
      <span className={"inline-flex shrink-0 items-center gap-1 text-xs font-semibold " + tone[row.phase]}>
        <span aria-hidden className="size-1.5 rounded-full bg-current" />{row.label}
      </span>
    </div>
    <div className={"flex flex-wrap items-center gap-x-2 gap-y-1 break-all " + muted}>
      {row.target && <span>{row.target}</span>}
      {row.adapter && <span>{row.adapter}</span>}
      {row.isolation && <span>{row.isolation}</span>}
      {row.runId && <span title={row.runId}>第 {row.attempt} 次 · {row.runId.slice(0, 8)}</span>}
    </div>
    {events.length ? <ol aria-label="本次运行最近事件" className="space-y-1 rounded-md bg-[var(--surface-muted)] p-2">
      {events.slice(0, 3).map(event => <li key={event.id} className={"flex flex-wrap justify-between gap-x-2 " + muted}>
        <span>{eventLabel(event.eventType)}</span><LocalTime value={event.createdAt} />
      </li>)}
    </ol> : <p className={muted}>{row.runId ? "暂无本次事件" : "暂无可核对的运行"} · 更新于 <LocalTime value={row.updated} /></p>}
    <div className="-mx-1.5 flex flex-wrap items-center gap-2">
      <button className={link} type="button" onClick={() => onTask(row.taskId)}>
        查看任务 <ArrowUpRight size={13} aria-hidden />
      </button>
      {row.diff && <button className={link} type="button" onClick={() => onDiff(row.diff!)}>
        <GitCompare size={13} aria-hidden />查看 Diff
      </button>}
    </div>
  </li>
}

function MoreTasks({ items, render }: { items: Observation[]; render: (item: Observation) => React.ReactNode }) {
  const [open, setOpen] = useState(false)
  return <details className="border-t border-[var(--border-strong)]" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary className="cursor-pointer p-3 text-xs">其余 {items.length - 3} 项任务</summary>
    {open && <ul>{items.slice(3).map(render)}</ul>}
  </details>
}

export function BotMonitor({ visible = true, sessionId, tasks, agents, events, artifacts, onTask, onDiff }: Props) {
  const [filter, setFilter] = useState<Filter>("all")
  const [request, setRequest] = useState("")
  const [pins, setPins] = useState<string[]>([])
  const [onlyPins, setOnlyPins] = useState(false)
  const rows = useMemo(() => visible ? observeTasks(sessionId, tasks, agents, artifacts) : [], [visible, sessionId, tasks, agents, artifacts])
  const byRun = useMemo(() => recentEvents(sessionId, visible ? events : []), [visible, sessionId, events])
  if (!visible) return null
  const requests = new Map<string, string>()
  for (const row of rows) {
    if (row.request && !requests.has(row.request)) requests.set(row.request, row.title)
  }
  const selection = requests.has(request) ? request : ""
  const pinned = new Set(pins)
  const hasPins = rows.some(row => pinned.has(row.bot.key))
  const counts = { all: 0, live: 0, attention: 0, waiting: 0, ended: 0 }
  const cards = new Map<string, Observation[]>()
  for (const row of rows) {
    if (selection && row.request !== selection) continue
    if (onlyPins && hasPins && !pinned.has(row.bot.key)) continue
    counts.all++
    counts[row.phase]++
    if (filter !== "all" && row.phase !== filter) continue
    const card = cards.get(row.bot.key) ?? []
    card.push(row)
    cards.set(row.bot.key, card)
  }
  const groups = [...cards.entries()].sort(([a], [b]) => Number(pinned.has(b)) - Number(pinned.has(a)))
  function togglePin(key: string) {
    const next = pins.includes(key) ? pins.filter(k => k !== key) : [...pins, key]
    setPins(next)
    if (!next.length) setOnlyPins(false)
  }
  return <section aria-label="多 Bot 同屏观察" className="min-h-0 flex-1 overflow-auto p-3 sm:p-4">
    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
      <h3 className="inline-flex items-center gap-2 text-sm font-semibold">
        <Radio aria-hidden size={16} className="text-[var(--primary)]" />Bot 观察
      </h3>
      {requests.size > 1 && <select aria-label="按请求筛选" value={selection} onChange={e => setRequest(e.target.value)}
        className="max-w-full truncate rounded-md border border-[var(--border-strong)] bg-[var(--surface)] p-1.5 text-xs">
        <option value="">全部请求</option>
        {[...requests].map(([id, title]) => <option key={id} value={id}>{title.slice(0, 24)} · {id.slice(0, 8)}</option>)}
      </select>}
    </div>
    {!rows.length ? <p className={muted}>当前会话暂无任务。发送任务后，可在这里并排查看各 Bot 的进度。</p> : <>
      <div role="group" aria-label="按任务状态筛选" className="mb-2 flex flex-wrap gap-1">
        {(Object.keys(filters) as Filter[]).map(key => <button key={key} type="button" aria-pressed={filter === key}
          onClick={() => setFilter(key)} className={"rounded-md px-2 py-1.5 text-xs " +
            (filter === key ? "bg-[var(--primary-soft)] font-semibold text-[var(--primary)]" : "text-[var(--muted-foreground)]")}>
          {filters[key]} {counts[key]}
        </button>)}
        {hasPins && <label className="ml-auto flex items-center gap-1 text-xs">
          <input type="checkbox" checked={onlyPins} onChange={e => setOnlyPins(e.target.checked)} />只看关注
        </label>}
      </div>
      <p className={"mb-3 " + muted}>状态取自每项任务的最新尝试。每项最多展示会话最近 60 条事件中的 3 条。</p>
      {!groups.length && <p role="status" className={muted}>当前筛选下没有任务。<button type="button" className={link}
        onClick={() => { setFilter("all"); setOnlyPins(false); setRequest("") }}>清除筛选</button></p>}
      <div className="grid items-start gap-3" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 18rem), 1fr))" }}>
        {groups.map(([key, items]) => {
          items.sort((a, b) => priority[a.phase] - priority[b.phase] || compareApiTimestamps(b.updated, a.updated))
          const bot = items[0].bot
          const name = bot.name + (bot.alias ? " @" + bot.alias : "")
          const task = (row: Observation) => <TaskObservation key={row.taskId} row={row}
            events={row.runId ? byRun.get(row.runId) ?? [] : []} onTask={onTask} onDiff={onDiff} />
          return <article key={key} aria-label={name} className="min-w-0 overflow-hidden rounded-xl border border-[var(--border-strong)] bg-[var(--surface)]">
            <div className="flex items-center gap-2 bg-[var(--surface-muted)] px-3 py-2">
              <div className="min-w-0 flex-1">
                <h3 title={name} className="truncate text-sm font-semibold">{name}</h3>
                <p className={muted}>{items.length} 项任务{bot.id && <span className="ml-2 font-mono" title={bot.id}>{bot.id.slice(0, 8)}</span>}</p>
              </div>
              {bot.id && <button type="button" aria-label={"关注 " + name} aria-pressed={pinned.has(key)}
                title={pinned.has(key) ? "取消关注" : "关注并置顶"} onClick={() => togglePin(key)} className={link + " p-2"}>
                <Pin size={15} fill={pinned.has(key) ? "currentColor" : "none"} />
              </button>}
            </div>
            <ul>{items.slice(0, 3).map(task)}</ul>
            {items.length > 3 && <MoreTasks items={items} render={task} />}
          </article>
        })}
      </div>
    </>}
  </section>
}
