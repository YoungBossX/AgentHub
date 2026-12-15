"use client"
import { WorkspaceActivity } from "./workspace-activity"
import { WorkspaceCommands } from "./workspace-commands"

import { Archive, ArrowUpRight, ChevronRight, FlaskConical, GitBranch, Pin, Plus, Search } from "lucide-react"
import { BrandMark } from "./brand-mark"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { useMemo, useState, type ReactNode } from "react"

import { createWorkspaceSession, type Workspace, type WorkspaceSession } from "@/lib/api"
import { LocalTime } from "./local-time"
import { ThemeToggle } from "./theme-toggle"

const FIRST_PAGE = 8

function sortTasks(tasks: WorkspaceSession[]) {
  const timestamp = (task: WorkspaceSession) => Date.parse(task.lastMessageAt ?? task.updatedAt) || 0
  return [...tasks].sort((a, b) => timestamp(b) - timestamp(a) || a.title.localeCompare(b.title))
}

function groupTasks(tasks: WorkspaceSession[]) {
  const result = { pinned: [] as WorkspaceSession[], recent: [] as WorkspaceSession[], testing: [] as WorkspaceSession[], archived: [] as WorkspaceSession[] }
  for (const task of sortTasks(tasks)) {
    if (task.archivedAt) result.archived.push(task)
    else if (task.pinnedAt) result.pinned.push(task)
    else if (/^smoke session$/i.test(task.title.trim())) result.testing.push(task)
    else result.recent.push(task)
  }
  return result
}

export function WorkspaceOverview({ backendUrl, workspace, sessions, healthSlot }: {
  backendUrl: string
  workspace: Pick<Workspace, "id" | "name" | "defaultBranch">
  sessions: WorkspaceSession[]
  healthSlot: ReactNode
}) {
  const router = useRouter()
  const [creation, setCreation] = useState<"idle" | "pending" | "failed">("idle")
  const [search, setSearch] = useState("")
  const query = search.trim().toLowerCase()
  const groups = useMemo(() => groupTasks(sessions), [sessions])
  const find = (tasks: WorkspaceSession[]) => query
    ? tasks.filter(({ title, boundBranch }) => title.toLowerCase().includes(query) || boundBranch.toLowerCase().includes(query))
    : tasks
  const pinned = find(groups.pinned), recent = find(groups.recent)
  const testing = find(groups.testing), archived = find(groups.archived)
  const total = pinned.length + recent.length + testing.length + archived.length

  async function createTask(button: HTMLButtonElement) {
    if (creation === "pending") return
    setCreation("pending")
    try {
      const created = await createWorkspaceSession(backendUrl, workspace.id, `会话 ${sessions.length + 1}`)
      if (!button.isConnected) return
      if (!created.id?.trim() || created.workspaceId !== workspace.id || sessions.some(task => task.id === created.id)) {
        setCreation("failed")
        return
      }
      router.push(`/?session=${encodeURIComponent(created.id)}`)
    } catch {
      setCreation("failed")
    }
  }

  return (
    <main className="min-h-dvh bg-[var(--background)] text-[var(--foreground)]" data-region="repository-overview">
      <div className="mx-auto grid max-w-[1560px] lg:min-h-dvh lg:grid-cols-[230px_minmax(0,1fr)]">
        <aside data-region="repository-rail" className="min-w-0 border-b border-[var(--border-strong)] bg-[var(--sidebar)] px-4 py-4 sm:px-6 lg:border-r lg:border-b-0 lg:py-7">
          <div className="flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2 text-lg font-semibold">
              <BrandMark />
              <span className="truncate">AgentHub</span>
            </div>
            <div className="flex items-center gap-1">
              <WorkspaceCommands key={"commands-" + workspace.id} workspaceId={workspace.id} sessions={sessions}
                go={id => router.push("/?session=" + encodeURIComponent(id))} />
              <WorkspaceActivity key={workspace.id} backendUrl={backendUrl} workspaceId={workspace.id}
                go={(session, task) => router.push("/?" + new URLSearchParams({ session, focusTask: task }))} />
              <ThemeToggle />
            </div>
          </div>
          <p className="mt-4 text-xs font-medium text-[var(--text-muted)] lg:mt-7">仓库</p>
          <div className="mt-1.5 min-w-0 rounded-lg bg-[var(--surface-raised)] px-3 py-2.5 lg:py-3">
            <h1 className="truncate text-sm font-semibold" title={workspace.name}>{workspace.name}</h1>
            <p className="mt-1 flex items-center gap-1.5 text-xs text-[var(--text-muted)]">
              <GitBranch size={13} className="shrink-0" aria-hidden="true" />
              <span className="min-w-0 truncate" title={workspace.defaultBranch}>{workspace.defaultBranch}</span>
            </p>
          </div>
          <div className="mt-4 hidden lg:block">{healthSlot}</div>
        </aside>

        <div className="min-w-0 px-4 py-5 sm:px-6 lg:px-10 lg:py-9" data-region="workspace-task-column">
          <header className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">任务工作区</h2>
              <p className="mt-1 text-sm text-[var(--text-muted)]">
                {groups.pinned.length + groups.recent.length} 个任务 · 选择一项继续工作
              </p>
            </div>
            <button type="button" disabled={creation === "pending"} onClick={event => createTask(event.currentTarget)}
              className="inline-flex min-h-11 items-center gap-1.5 rounded-md bg-[var(--primary)] px-3 text-sm font-semibold text-[var(--primary-foreground)] disabled:opacity-60">
              <Plus size={16} aria-hidden="true" /> {creation === "pending" ? "正在创建…" : "新建任务工作区"}
            </button>
          </header>
          {creation === "failed" && (
            <p role="alert" className="mt-3 text-sm text-red-600">无法确认任务工作区已创建，请刷新列表后再试。</p>
          )}
          <label className="mt-5 flex min-h-11 items-center gap-2 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-3 focus-within:border-[var(--primary)]">
            <Search size={16} className="shrink-0 text-[var(--text-muted)]" aria-hidden="true" />
            <span className="sr-only">搜索任务</span>
            <input type="search" value={search} onChange={(event) => setSearch(event.target.value)}
              placeholder="按任务名或分支搜索" className="min-w-0 flex-1 bg-transparent py-2 text-sm outline-none" />
          </label>

          <div className="mt-5 grid gap-3">
            <TaskGroup id="pinned" title="置顶任务" tasks={pinned} query={query} />
            <TaskGroup id="recent" title="最近任务" tasks={recent} query={query} />
            {total === 0 && <p className="rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-4 py-6 text-sm text-[var(--text-muted)]">
              {query ? "没有匹配的任务" : "还没有任务工作区，可以从新建开始。"}
            </p>}
            <TaskGroup id="testing" title="测试会话" tasks={testing} query={query} collapsed icon={<FlaskConical size={15} aria-hidden="true" />} />
            <TaskGroup id="archived" title="已归档" tasks={archived} query={query} collapsed icon={<Archive size={15} aria-hidden="true" />} />
          </div>
        </div>
      </div>
    </main>
  )
}

function TaskGroup({ id, title, tasks, query, collapsed = false, icon }: {
  id: string
  title: string
  tasks: WorkspaceSession[]
  query: string
  collapsed?: boolean
  icon?: ReactNode
}) {
  const [expanded, setExpanded] = useState(false)
  const [limit, setLimit] = useState(FIRST_PAGE)
  const open = !collapsed || expanded || Boolean(query)
  if (!tasks.length) return null
  const label = `workspace-group-${id}`
  return (
    <section aria-labelledby={label} className="min-w-0 overflow-hidden rounded-xl border border-[var(--border-strong)] bg-[var(--surface)]">
      <h3 className="text-sm font-semibold">
        {collapsed && !query ? (
          <button id={label} type="button" aria-expanded={open} aria-controls={`${label}-rows`}
            onClick={() => setExpanded(!expanded)}
            className="flex min-h-11 w-full items-center gap-2 px-3 text-left hover:bg-[var(--surface-raised)] sm:px-4">
            <ChevronRight size={15} aria-hidden="true" className={open ? "rotate-90" : undefined} />
            {icon}{title} <span className="text-xs font-normal text-[var(--text-muted)]">{tasks.length}</span>
          </button>
        ) : <span id={label} className="block px-3 py-2.5 sm:px-4">{icon && <span className="mr-1 inline-flex align-middle">{icon}</span>}{title}</span>}
      </h3>
      <div id={`${label}-rows`} hidden={!open}>
        {open && (
          <>
            <ul className="divide-y divide-[var(--border-strong)] border-t border-[var(--border-strong)]">
              {tasks.slice(0, limit).map((task) => <li key={task.id} className="min-w-0">
                <Link href={`/?session=${encodeURIComponent(task.id)}`} prefetch={false} aria-label={task.title}
                  className="flex min-h-14 min-w-0 items-center gap-2.5 px-3 py-2 text-sm hover:bg-[var(--surface-raised)] focus-visible:outline focus-visible:outline-inset focus-visible:outline-[var(--primary)] sm:px-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex min-w-0 items-center gap-1.5">
                      {task.pinnedAt ? <Pin size={13} className="shrink-0 text-[var(--primary)]" aria-hidden="true" /> : null}
                      <span className="truncate font-medium" title={task.title}>{task.title}</span>
                    </div>
                    <div className="flex items-center gap-1.5 text-xs text-[var(--text-muted)]">
                      <GitBranch size={12} className="shrink-0" aria-hidden="true" />
                      <span className="min-w-0 truncate" title={task.boundBranch}>{task.boundBranch}</span>
                    </div>
                  </div>
                  <LocalTime value={task.lastMessageAt ?? task.updatedAt} className="hidden shrink-0 whitespace-nowrap text-xs text-[var(--text-muted)] sm:inline" />
                  <ArrowUpRight size={15} className="shrink-0 text-[var(--text-muted)]" aria-hidden="true" />
                </Link>
              </li>)}
            </ul>
            {tasks.length > limit && <button type="button" onClick={() => setLimit(limit + FIRST_PAGE)}
              className="min-h-11 w-full border-t border-[var(--border-strong)] px-3 text-left text-sm font-medium text-[var(--primary)] hover:bg-[var(--surface-raised)] sm:px-4">
              查看其余 {tasks.length - limit} 个任务
            </button>}
          </>
        )}
      </div>
    </section>
  )
}
