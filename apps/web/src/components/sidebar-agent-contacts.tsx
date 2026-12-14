import Link from "next/link"
import { AtSign, ChevronRight, Plus } from "lucide-react"
import { useId, useState } from "react"

import type { AgentContact, WorkspaceSession } from "@/lib/api"
import { capabilityLabel, contactAlias, contactSubtitle, targetLabel } from "@/lib/agent-contact-labels"
import { cn } from "@/lib/utils"
import { workspaceSettingsHref } from "@/lib/settings-navigation"
import { AgentAvatar } from "./agent-avatar"

export type CodingAssistantChoice = { active: boolean; select: () => void }

type SidebarAgentContactsProps = {
  codingAssistant?: CodingAssistantChoice
  agents: AgentContact[]
  session: WorkspaceSession | null
  onMentionAgent?: (alias: string) => void
}

export function SidebarAgentContacts({ agents, session, onMentionAgent, codingAssistant }: SidebarAgentContactsProps) {
  const [openId, setOpenId] = useState<string | null>(null)
  const detailsId = useId()
  const sessionTargets = [session?.activeFrontendTargetId, session?.activeBackendTargetId].filter(Boolean)

  return (
    <section className="mt-7 border-t border-[var(--border)] pt-4" aria-label="协作助手">
      <div className="mb-2 flex items-center justify-between gap-2 px-2">
        <p className="text-xs font-semibold text-[var(--muted-foreground)]">协作助手</p>
        <Link href={workspaceSettingsHref("/settings/agents#create-agent", session?.id ?? null)} className="inline-flex shrink-0 items-center gap-0.5 text-xs font-medium text-[var(--primary)] hover:underline">
          <Plus size={13} aria-hidden="true" />创建助手
        </Link>
      </div>
      {codingAssistant && (
        <button type="button" aria-pressed={codingAssistant.active} disabled={!session}
          onClick={() => { setOpenId(null); codingAssistant.select() }}
          className={cn("mb-1 flex min-h-11 w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left hover:bg-[var(--surface-muted)]",
            codingAssistant.active && "bg-[var(--primary-soft)] text-[var(--primary)]")}>
          <AgentAvatar role="coding" />
          <span className="min-w-0">
            <span className="block truncate text-xs font-semibold">编程助手</span>
            <span className="block truncate text-[10px] text-[var(--muted-foreground)]">开发与代码检查</span>
          </span>
        </button>
      )}
      {!codingAssistant && !agents.length && <p className="px-2 text-xs leading-5 text-[var(--muted-foreground)]">暂无可指派的助手，可按需创建。</p>}
      {agents.map((agent) => {
        const open = openId === agent.id
        const alias = contactAlias(agent)
        const canAssign = session && onMentionAgent && alias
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
                <span className="block truncate text-[10px] text-[var(--muted-foreground)]">{contactSubtitle(agent)}</span>
              </span>
              <ChevronRight aria-hidden="true" size={13} className={cn("shrink-0 text-[var(--muted-foreground)]", open && "rotate-90")} />
            </button>
            {open ? (
              <div id={detailsId} className="my-1 grid gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-2.5 text-xs leading-5 text-[var(--foreground)] [overflow-wrap:anywhere]">
                {agent.description ? <p>{agent.description}</p> : null}
                <dl className="grid gap-1 text-[var(--muted-foreground)]">
                  {agent.capabilityTags.length ? <div><dt className="inline font-semibold">能力 </dt><dd className="inline">{agent.capabilityTags.map(capabilityLabel).join(" · ")}</dd></div> : null}
                  {agent.supportedTargets.length ? <div><dt className="inline font-semibold">支持目标 </dt><dd className="inline">{agent.supportedTargets.includes("*") ? "由任务选择" : agent.supportedTargets.map(targetLabel).join(" · ")}</dd></div> : null}
                  {sessionTargets.length ? <div><dt className="inline font-semibold">会话目标 </dt><dd className="inline">{sessionTargets.join(" · ")}</dd></div> : null}
                </dl>
                <p className="text-[var(--muted-foreground)]">{canAssign ? "发送时校验任务和目标。" : "请先打开一个会话。"}</p>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  {canAssign ? (
                    <button type="button" onClick={() => { setOpenId(null); onMentionAgent(alias) }}
                      className="inline-flex min-h-8 max-w-full items-center gap-1 rounded-md bg-[var(--primary)] px-2 py-1 text-left font-semibold text-[var(--primary-foreground)] hover:bg-[var(--primary-strong)]">
                      <AtSign aria-hidden="true" size={12} className="shrink-0" />
                      <span>在本会话指派</span>
                    </button>
                  ) : null}
                  <Link href={settingsHref} className="inline-flex min-h-8 items-center font-medium text-[var(--primary)] hover:underline">打开配置</Link>
                </div>
              </div>
            ) : null}
          </div>
        )
      })}
    </section>
  )
}
