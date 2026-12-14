import Link from "next/link"
import { AtSign, ChevronRight } from "lucide-react"
import { useId, useState } from "react"

import type { AgentContact, WorkspaceSession } from "@/lib/api"
import { cn } from "@/lib/utils"
import { workspaceSettingsHref } from "@/lib/settings-navigation"
import { AgentAvatar } from "./agent-avatar"

const defaultAliases = new Set(["orchestrator", "frontend", "backend", "qa"])

type SidebarAgentContactsProps = {
  agents: AgentContact[]
  session: WorkspaceSession | null
  onMentionAgent?: (alias: string) => void
}

export function SidebarAgentContacts({ agents, session, onMentionAgent }: SidebarAgentContactsProps) {
  const [openId, setOpenId] = useState<string | null>(null)
  const detailsId = useId()
  const sessionTargets = [session?.activeFrontendTargetId, session?.activeBackendTargetId].filter(Boolean)

  return (
    <section className="mt-7 border-t border-[var(--border)] pt-4" aria-label="协作 Agent">
      <div className="mb-2 flex items-center justify-between gap-2 px-2">
        <p className="text-xs font-semibold text-[var(--muted-foreground)]">协作 Agent</p>
        <Link href={workspaceSettingsHref("/settings/agents#create-agent", session?.id ?? null)} className="text-xs font-medium text-[var(--primary)] hover:underline">对话创建</Link>
      </div>
      {agents.map((agent) => {
        const open = openId === agent.id
        const alias = agent.mentionAlias || (defaultAliases.has(agent.role) ? agent.role : null)
        const reason = assignmentUnavailableReason(agent, alias)
        const assignmentReason = reason ?? (session && onMentionAgent ? null : "请先打开一个会话。")
        const subtitle = agent.contactType === "service" ? "系统服务"
          : agent.contactType === "placeholder" ? "预留角色"
          : alias ? `@${alias}` : agent.role
        const settingsHref = workspaceSettingsHref(agent.contactType === "custom"
          ? `/settings/agents#agent-${encodeURIComponent(agent.id)}`
          : "/settings/runtime", session?.id ?? null)

        return (
          <div key={agent.id} className="mb-1">
            <button type="button" aria-expanded={open} aria-controls={open ? detailsId : undefined}
              onClick={() => setOpenId(open ? null : agent.id)}
              className={cn("flex min-h-11 w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[var(--foreground)] hover:bg-[var(--surface-muted)]", open && "bg-[var(--surface-muted)]")}>
              <AgentAvatar role={agent.role} customId={agent.contactType === "custom" ? agent.id : undefined} />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-xs font-semibold" title={agent.displayName}>{agent.displayName}</span>
                <span className="block truncate text-[10px] text-[var(--muted-foreground)]">{subtitle}</span>
              </span>
              <ChevronRight aria-hidden="true" size={13} className={cn("shrink-0 text-[var(--muted-foreground)]", open && "rotate-90")} />
            </button>
            {open ? (
              <div id={detailsId} className="my-1 grid gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-2.5 text-xs leading-5 text-[var(--foreground)] [overflow-wrap:anywhere]">
                {agent.description ? <p>{agent.description}</p> : null}
                <dl className="grid gap-1 text-[var(--muted-foreground)]">
                  {agent.capabilityTags.length ? <div><dt className="inline font-semibold">能力 </dt><dd className="inline">{agent.capabilityTags.join(" · ")}</dd></div> : null}
                  {agent.supportedTargets.length ? <div><dt className="inline font-semibold">支持目标 </dt><dd className="inline">{agent.supportedTargets.includes("*") ? "由任务选择" : agent.supportedTargets.join(" · ")}</dd></div> : null}
                  {sessionTargets.length ? <div><dt className="inline font-semibold">会话目标 </dt><dd className="inline">{sessionTargets.join(" · ")}</dd></div> : null}
                </dl>
                <p className="text-[var(--muted-foreground)]">{assignmentReason ?? "发送时校验任务和目标。"}</p>
                {agent.contactType !== "placeholder" ? <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  {alias && onMentionAgent && !assignmentReason ? (
                    <button type="button" onClick={() => { setOpenId(null); onMentionAgent(alias) }}
                      className="inline-flex min-h-8 max-w-full items-center gap-1 rounded-md bg-[var(--primary)] px-2 py-1 text-left font-semibold text-[var(--primary-foreground)] hover:bg-[var(--primary-strong)]">
                      <AtSign aria-hidden="true" size={12} className="shrink-0" />
                      <span>在本会话指派</span>
                    </button>
                  ) : null}
                  <Link href={settingsHref} className="inline-flex min-h-8 items-center font-medium text-[var(--primary)] hover:underline">打开配置</Link>
                </div> : null}
              </div>
            ) : null}
          </div>
        )
      })}
    </section>
  )
}

function assignmentUnavailableReason(agent: AgentContact, alias: string | null) {
  if (agent.contactType === "placeholder") return "这是预留角色，暂不能指派。"
  if (agent.contactType === "service") return "这是系统服务，由工作流调用。"
  if (agent.status !== "available") return "此 Agent 当前无法指派。"
  if (!alias) return "此 Agent 暂无可用的 @ 别名。"
  return null
}
