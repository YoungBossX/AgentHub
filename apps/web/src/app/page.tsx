import { HealthCard } from "@/components/health-card"
import { WorkspaceShell } from "@/components/workspace-shell"
import { WorkspaceOverview } from "@/components/workspace-overview"
import {
  getBackendHealth,
  getDemoWorkspace,
  listWorkspaceAgents,
  listWorkspaceSessions,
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
    return <WorkspaceOverview backendUrl={backendUrl} workspace={workspace} sessions={sessions} healthSlot={healthSlot} />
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
