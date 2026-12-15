import Link from "next/link"
import { settingsChatHref, type SettingsPageProps } from "@/lib/settings-navigation"
import { ArrowLeft } from "lucide-react"

import { AgentDirectorySettingsPageClient } from "@/components/agent-directory-settings-page-client"
import { getDemoWorkspace, getWorkspaceAgentDirectory, listWorkspaceTargets } from "@/lib/api"

export default async function AgentDirectorySettingsPage({ searchParams }: SettingsPageProps) {
  const { session } = await searchParams
  const sourceSessionId = typeof session === "string" ? session : null
  const returnHref = settingsChatHref(sourceSessionId)
  const backendUrl = process.env.BACKEND_URL ?? "http://127.0.0.1:8000"
  const workspace = await getDemoWorkspace(backendUrl)
  const directory = workspace
    ? await getWorkspaceAgentDirectory(backendUrl, workspace.id)
    : null
  const targets = workspace ? await listWorkspaceTargets(backendUrl, workspace.id, fetch, true) : []

  return (
    <main className="h-screen overflow-y-auto bg-[var(--background)] px-5 py-6">
      <div className="mx-auto grid max-w-6xl gap-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-[11px] font-bold tracking-normal text-[var(--text-muted)]">
              AgentHub 设置
            </p>
            <h1 className="mt-1 text-2xl font-semibold text-slate-950">
              Agent 目录
            </h1>
          </div>
          <Link
            className="inline-flex items-center gap-2 rounded-md border border-[var(--border)] bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition hover:border-[var(--primary-border)] hover:text-[var(--primary)]"
            href={returnHref}
          >
            <ArrowLeft aria-hidden="true" size={16} />
            返回聊天
          </Link>
        </header>

        <AgentDirectorySettingsPageClient
          backendUrl={backendUrl}
          directory={directory}
          sourceSessionId={sourceSessionId}
          workspace={workspace}
          targets={targets}
        />
      </div>
    </main>
  )
}
