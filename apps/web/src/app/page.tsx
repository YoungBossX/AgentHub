import Link from "next/link"
import { HealthCard } from "@/components/health-card"
import { WorkspaceShell } from "@/components/workspace-shell"
import {
  getBackendHealth,
  getDemoWorkspace,
  listWorkspaceAgents,
  listWorkspaceSessions,
  type WorkspaceSession,
} from "@/lib/api"

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const backendUrl = process.env.BACKEND_URL ?? "http://127.0.0.1:8000"
  const [health, workspace, query] = await Promise.all([
    getBackendHealth(backendUrl),
    getDemoWorkspace(backendUrl),
    searchParams,
  ])
  const healthSlot = <HealthCard health={health} backendUrl={backendUrl} />
  const sessions = workspace ? await listWorkspaceSessions(backendUrl, workspace.id, undefined, "all") : []
  const session = Array.isArray(query.session) ? query.session[0] : query.session
  if (workspace && !session && query.entry !== "conversation") {
    const active = sessions.filter((item) => !item.archivedAt)
    const archived = sessions.filter((item) => item.archivedAt)
    return (
      <main className="min-h-dvh bg-[var(--background)] px-5 py-8 text-[var(--foreground)] sm:px-10">
        <div className="mx-auto max-w-4xl space-y-8">
          <header className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <p className="text-sm text-[var(--muted-foreground)]">AgentHub · 仓库工作区</p>
              <h1 className="mt-1 break-all text-3xl font-semibold">{workspace.name}</h1>
              <p className="mt-2 break-all text-sm text-[var(--muted-foreground)]">默认分支：{workspace.defaultBranch}</p>
            </div>
            {healthSlot}
          </header>
          <section aria-labelledby="active-workspaces" className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 id="active-workspaces" className="text-lg font-semibold">任务工作区</h2>
              <Link href="/?entry=conversation" prefetch={false}
                className="rounded-md bg-[var(--primary)] px-4 py-2 text-sm font-medium text-[var(--primary-foreground)]">
                新建任务工作区
              </Link>
            </div>
            {active.length ? <TaskWorkspaces sessions={active} /> :
              <p className="rounded-lg border border-[var(--border)] p-5 text-sm">
                还没有活跃任务。从新建工作区开始，或者打开下面的已归档任务。
              </p>}
          </section>
          {archived.length ? <details className="space-y-3">
            <summary className="cursor-pointer text-sm font-medium">已归档（{archived.length}）</summary>
            <TaskWorkspaces sessions={archived} />
          </details> : null}
        </div>
      </main>
    )
  }
  const agents = workspace ? await listWorkspaceAgents(backendUrl, workspace.id) : []

  return (
    <div className="h-screen overflow-hidden bg-[var(--background)]">
      <WorkspaceShell
        backendUrl={backendUrl}
        healthSlot={healthSlot}
        initialAgents={agents}
        initialSessions={sessions}
        workspace={workspace}
      />
    </div>
  )
}

function TaskWorkspaces({ sessions }: { sessions: WorkspaceSession[] }) {
  return <ul className="grid gap-3 sm:grid-cols-2">
    {sessions.map((session) => <li key={session.id} className="min-w-0 rounded-lg border border-[var(--border)] p-4">
      <Link href={`/?session=${encodeURIComponent(session.id)}`} prefetch={false}
        className="block break-all text-sm font-semibold hover:underline">
        {session.title}
      </Link>
      <p className="mt-1 break-all text-xs text-[var(--muted-foreground)]">分支：{session.boundBranch}</p>
    </li>)}
  </ul>
}
