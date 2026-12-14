"use client"

import { useMemo, useState } from "react"
import { Search, ShieldCheck } from "lucide-react"

import {
  createAgentProfileDraft,
  getWorkspaceAgentDirectory,
  type AgentDirectory,
  type AgentDirectoryEntry,
  type AgentProfile,
  type Workspace,
  type TargetProject,
} from "@/lib/api"
import { cn } from "@/lib/utils"
import { CustomAgentEditor } from "@/components/custom-agent-editor"
import { AgentCreationChat } from "@/components/agent-creation-chat"
import { AgentAvatar } from "./agent-avatar"
import { SkillSettings } from "./skill-settings"
import { McpSettings } from "./mcp-settings"

type AgentDirectorySettingsPageClientProps = {
  backendUrl?: string
  directory: AgentDirectory | null
  sourceSessionId?: string | null
  workspace: Workspace | null
  targets?: TargetProject[]
}

type FilterKey = "role" | "provider" | "capability" | "target" | "status"

const FILTERS: Array<{ key: FilterKey; label: string }> = [
  { key: "role", label: "角色筛选" },
  { key: "provider", label: "Provider 筛选" },
  { key: "capability", label: "能力筛选" },
  { key: "target", label: "目标筛选" },
  { key: "status", label: "状态筛选" },
]

export function AgentDirectorySettingsPageClient({
  backendUrl = "http://127.0.0.1:8000",
  directory,
  sourceSessionId,
  workspace,
  targets = [],
}: AgentDirectorySettingsPageClientProps) {
  const [entries, setEntries] = useState<AgentDirectoryEntry[]>(
    directory?.entries ?? [],
  )
  const [query, setQuery] = useState("")
  const [editing, setEditing] = useState<AgentDirectoryEntry | null>(null)
  const [editorVersion, setEditorVersion] = useState(0)
  const [customStatus, setCustomStatus] = useState<string | null>(null)
  const [draftName, setDraftName] = useState("")
  const [draftRole, setDraftRole] = useState("")
  const [draftDescription, setDraftDescription] = useState("")
  const [draftStatus, setDraftStatus] = useState<"idle" | "saving">("idle")
  const [draftError, setDraftError] = useState<string | null>(null)
  const [filters, setFilters] = useState<Record<FilterKey, string>>({
    capability: "all",
    provider: "all",
    role: "all",
    status: "all",
    target: "all",
  })
  const options = useMemo(() => buildFilterOptions(entries), [entries])
  const filteredEntries = entries.filter((entry) =>
    matchesEntry(entry, filters, query),
  )

  return (
    <section className="grid gap-4">
      <SkillSettings key={workspace?.id} backendUrl={backendUrl} workspaceId={workspace?.id} agents={entries} />
      <McpSettings key={`mcp:${workspace?.id}`} backendUrl={backendUrl} workspaceId={workspace?.id} agents={entries} />
      <AgentCreationChat backendUrl={backendUrl} workspaceId={workspace?.id} sourceSessionId={sourceSessionId} targets={targets} onSaved={async () => {
        const updated = workspace ? await getWorkspaceAgentDirectory(backendUrl, workspace.id) : null
        if (!updated) throw new Error("目录刷新失败")
        setEntries(updated.entries)
      }} />
      <CustomAgentEditor key={`${editing?.id ?? "new"}:${editorVersion}`} backendUrl={backendUrl} workspaceId={workspace?.id} targets={targets} editing={editing} onCancel={() => { setEditing(null); setEditorVersion((value) => value + 1); setCustomStatus(null) }} onSaved={async () => {
        const updated = workspace ? await getWorkspaceAgentDirectory(backendUrl, workspace.id) : null
        if (!updated) throw new Error("档案已保存，目录刷新失败，请重新加载页面核对。")
        setEntries(updated.entries); setEditing(null); setEditorVersion((value) => value + 1); setCustomStatus("自定义 Agent 已保存。可在运行设置中选择，或通过 @ 别名指派。")
      }} />
      {customStatus ? <p role="status" className="text-sm text-emerald-700">{customStatus}</p> : null}
      <div className="grid gap-3 rounded-lg border border-[var(--border)] bg-white p-4 shadow-sm">
        <label className="grid gap-1 text-xs font-semibold text-slate-700">
          搜索 Agent
          <span className="relative">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[var(--text-muted)]"
              size={15}
            />
            <input
              className="min-h-10 w-full rounded-md border border-[var(--border)] bg-white pl-9 pr-3 text-sm text-slate-900 outline-none transition focus:border-[var(--primary-border)]"
              onChange={(event) => setQuery(event.target.value)}
              placeholder="按名称、角色、Provider 搜索"
              value={query}
            />
          </span>
        </label>

        <div className="grid gap-2 md:grid-cols-5">
          {FILTERS.map((filter) => (
            <label
              className="grid gap-1 text-xs font-semibold text-slate-700"
              key={filter.key}
            >
              {filter.label}
              <select
                aria-label={filter.label}
                className="min-h-10 rounded-md border border-[var(--border)] bg-white px-2 text-sm text-slate-900 outline-none transition focus:border-[var(--primary-border)]"
                onChange={(event) =>
                  setFilters((current) => ({
                    ...current,
                    [filter.key]: event.target.value,
                  }))
                }
                value={filters[filter.key]}
              >
                <option value="all">全部</option>
                {options[filter.key].map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      </div>

      <form
        className="grid gap-3 rounded-lg border border-[var(--border)] bg-white p-4 shadow-sm"
        onSubmit={async (event) => {
          event.preventDefault()
          if (!workspace) {
            setDraftError("请先选择工作区。")
            return
          }
          const displayName = draftName.trim()
          const role = draftRole.trim()
          if (!displayName || !role) {
            setDraftError("请填写草稿名称和角色。")
            return
          }
          setDraftError(null)
          setDraftStatus("saving")
          try {
            const profile = await createAgentProfileDraft(backendUrl, workspace.id, {
              adapterType: "scripted_mock",
              capabilityTags: ["code_review", "diff_analysis"],
              description: draftDescription.trim(),
              displayName,
              providerId: "local-scripted-mock",
              role,
              safeForReview: true,
              safeForWrite: false,
              supportedModes: ["review", "read_only"],
              supportedTargets: ["demo-frontend"],
            })
            setEntries((current) => [...current, entryFromDraftProfile(profile)])
            resetDraftForm()
          } catch (error) {
            setDraftError(error instanceof Error ? error.message : "保存草稿失败。")
          } finally {
            setDraftStatus("idle")
          }
        }}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-sm font-semibold text-slate-950">安全草稿 Agent</p>
          </div>
        </div>

        <div className="grid gap-2 md:grid-cols-3">
          <label className="grid gap-1 text-xs font-semibold text-slate-700">
            草稿名称
            <input
              className="min-h-10 rounded-md border border-[var(--border)] bg-white px-3 text-sm text-slate-900 outline-none transition focus:border-[var(--primary-border)]"
              onChange={(event) => setDraftName(event.target.value)}
              value={draftName}
            />
          </label>
          <label className="grid gap-1 text-xs font-semibold text-slate-700">
            草稿角色
            <input
              className="min-h-10 rounded-md border border-[var(--border)] bg-white px-3 font-mono text-sm text-slate-900 outline-none transition focus:border-[var(--primary-border)]"
              onChange={(event) => setDraftRole(event.target.value)}
              placeholder="ui_review"
              value={draftRole}
            />
          </label>
          <label className="grid gap-1 text-xs font-semibold text-slate-700">
            草稿描述
            <input
              className="min-h-10 rounded-md border border-[var(--border)] bg-white px-3 text-sm text-slate-900 outline-none transition focus:border-[var(--primary-border)]"
              onChange={(event) => setDraftDescription(event.target.value)}
              value={draftDescription}
            />
          </label>
        </div>

        {draftError ? (
          <p className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-sm font-semibold text-rose-700">
            {draftError}
          </p>
        ) : null}

        <div className="flex flex-wrap justify-end gap-2">
          <button
            className="min-h-10 rounded-md border border-[var(--border)] bg-white px-4 text-sm font-semibold text-slate-700 transition hover:border-[var(--primary-border)]"
            onClick={resetDraftForm}
            type="button"
          >
            取消
          </button>
          <button
            className="min-h-10 rounded-lg bg-[var(--primary)] px-4 text-sm font-semibold text-[var(--primary-foreground)] transition hover:bg-[var(--primary-strong)] disabled:opacity-60"
            disabled={draftStatus === "saving"}
            type="submit"
          >
            保存草稿
          </button>
        </div>
      </form>

      <div className="grid gap-3 lg:grid-cols-2">
        {filteredEntries.map((entry) => (
          <AgentDirectoryCard entry={entry} key={entry.id} onEdit={() => { setEditing(entry); setCustomStatus(null) }} />
        ))}
      </div>

      {filteredEntries.length === 0 ? (
        <div className="rounded-lg border border-dashed border-[var(--border)] bg-white p-8 text-center text-sm text-[var(--muted-foreground)]">
          没有匹配的 Agent。
        </div>
      ) : null}
    </section>
  )

  function resetDraftForm() {
    setDraftName("")
    setDraftRole("")
    setDraftDescription("")
    setDraftError(null)
  }
}

function AgentDirectoryCard({ entry, onEdit }: { entry: AgentDirectoryEntry; onEdit: () => void }) {
  return (
    <article id={`agent-${entry.id}`} className="grid scroll-mt-4 gap-3 rounded-lg border border-[var(--border)] bg-white p-4 shadow-sm target:border-[var(--primary)]">
      <div className="flex min-w-0 items-start gap-3">
        <AgentAvatar role={entry.role} customId={entry.entryType === "custom" ? entry.id : undefined} className="size-10" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="truncate text-base font-semibold text-slate-950">
              {entry.displayName}
            </h3>
            <DirectoryPill label={statusLabel(entry.status)} tone="status" />
            <DirectoryPill
              label={entry.compatibility.compatible ? "兼容" : "不兼容"}
              tone={entry.compatibility.compatible ? "ok" : "danger"}
            />
          </div>
          <p className="mt-1 font-mono text-xs text-[var(--muted-foreground)]">
            @{entry.mentionAlias ?? entry.role} · {entry.adapterType}
            {entry.botSettings?.duty && <span className="ml-2 font-sans">{entry.botSettings.duty}</span>}
          </p>
        </div>
      </div>

      <p className="text-sm leading-6 text-slate-600">{entry.description}</p>

      <div className="flex flex-wrap gap-1.5">
        <DirectoryPill label={entry.providerId} tone="provider" />
        <DirectoryPill label={entry.authStatus} tone="status" />
        <DirectoryPill label={entry.available ? "可用" : "不可用"} tone={entry.available ? "ok" : "danger"} />
        {entry.runtimeSelectedForRoles.map((role) => (
          <DirectoryPill key={role} label={`已选：${role}`} tone="selected" />
        ))}
      </div>

      <div className="grid gap-2 text-xs text-slate-600">
        <MetaRow label="能力" values={entry.capabilityTags} />
        <MetaRow label="目标" values={entry.supportedTargets} />
        <MetaRow label="模式" values={entry.supportedModes} />
      </div>

      <div className="flex flex-wrap gap-1.5">
        <DirectoryPill label={entry.safeForWrite ? "可写" : "只读"} tone={entry.safeForWrite ? "ok" : "status"} />
        <DirectoryPill label={entry.safeForReview ? "可评审" : "不可评审"} tone={entry.safeForReview ? "ok" : "status"} />
        <DirectoryPill label={entry.entryType === "draft" ? "草稿" : entry.entryType === "custom" ? "自定义" : "内置"} tone="status" />
        {entry.toolPolicy ? <DirectoryPill label={entry.toolPolicy} tone="status" /> : null}
        {entry.entryType === "custom" ? <button type="button" className="ml-auto rounded-md border border-[var(--border)] px-3 py-1 text-xs font-semibold" onClick={onEdit}>编辑 {entry.displayName}</button> : null}
      </div>

      {entry.compatibility.reasons.length > 0 || entry.compatibility.warnings.length > 0 ? (
        <div className="grid gap-1 rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
          <span className="inline-flex items-center gap-1 font-semibold">
            <ShieldCheck aria-hidden="true" size={13} />
            兼容性说明
          </span>
          {[...entry.compatibility.reasons, ...entry.compatibility.warnings].map(
            (reason) => (
              <p key={reason}>{reason}</p>
            ),
          )}
        </div>
      ) : null}
    </article>
  )
}

function MetaRow({ label, values }: { label: string; values: string[] }) {
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-1.5">
      <span className="font-semibold text-slate-700">{label}</span>
      {values.length === 0 ? (
        <span className="text-[var(--muted-foreground)]">未声明</span>
      ) : (
        values.map((value) => <DirectoryPill key={value} label={value} tone="meta" />)
      )}
    </div>
  )
}

function DirectoryPill({
  label,
  tone,
}: {
  label: string
  tone: "provider" | "meta" | "status" | "ok" | "danger" | "selected"
}) {
  return (
    <span
      className={cn(
        "max-w-full rounded-md border px-2 py-1 text-xs font-semibold",
        tone === "provider"
          ? "border-blue-200 bg-blue-50 text-blue-700"
          : tone === "ok"
            ? "border-emerald-200 bg-emerald-50 text-emerald-700"
            : tone === "danger"
              ? "border-rose-200 bg-rose-50 text-rose-700"
              : tone === "selected"
                ? "border-violet-200 bg-violet-50 text-violet-700"
                : tone === "meta"
                  ? "border-slate-200 bg-slate-50 text-slate-600"
                  : "border-[var(--border)] bg-white text-slate-600",
      )}
      title={label}
    >
      {label}
    </span>
  )
}

function buildFilterOptions(entries: AgentDirectoryEntry[]) {
  return {
    capability: sortedUnique(entries.flatMap((entry) => entry.capabilityTags)),
    provider: sortedUnique(entries.map((entry) => entry.providerId)),
    role: sortedUnique(entries.map((entry) => entry.role)),
    status: sortedUnique(entries.map((entry) => entry.status)),
    target: sortedUnique(entries.flatMap((entry) => entry.supportedTargets)),
  }
}

function matchesEntry(
  entry: AgentDirectoryEntry,
  filters: Record<FilterKey, string>,
  query: string,
) {
  const normalizedQuery = query.trim().toLowerCase()
  const queryMatch =
    !normalizedQuery ||
    [entry.displayName, entry.role, entry.providerId, entry.adapterType]
      .join(" ")
      .toLowerCase()
      .includes(normalizedQuery)
  return (
    queryMatch &&
    matchesScalar(entry.role, filters.role) &&
    matchesScalar(entry.providerId, filters.provider) &&
    matchesScalar(entry.status, filters.status) &&
    matchesList(entry.capabilityTags, filters.capability) &&
    matchesList(entry.supportedTargets, filters.target)
  )
}

function matchesScalar(value: string, filter: string) {
  return filter === "all" || value === filter
}

function matchesList(values: string[], filter: string) {
  return filter === "all" || values.includes(filter)
}

function sortedUnique(values: string[]) {
  return Array.from(new Set(values.filter(Boolean))).sort((a, b) =>
    a.localeCompare(b),
  )
}

function entryFromDraftProfile(profile: AgentProfile): AgentDirectoryEntry {
  return {
    adapterType: profile.adapterType,
    agentProfileId: profile.id,
    authStatus: "not_required",
    available: false,
    avatarInitials: profile.avatarInitials,
    capabilityTags: profile.capabilityTags,
    compatibility: {
      compatible: false,
      mode: profile.supportedModes[0] ?? null,
      reasons: ["draft profile is disabled until validated"],
      requiredCapabilities: [],
      role: profile.role,
      targetId: null,
      warnings: [],
    },
    description: profile.description,
    displayName: profile.displayName,
    entryType: "draft",
    id: profile.id,
    providerId: profile.providerId,
    role: profile.role,
    runtimeSelectedForRoles: [],
    safeForReview: profile.safeForReview,
    safeForWrite: false,
    status: profile.status,
    supportedModes: profile.supportedModes,
    supportedTargets: profile.supportedTargets,
  }
}

function statusLabel(status: string) {
  return {
    available: "可用",
    disabled: "停用",
    draft_only: "草稿",
    planned: "计划中",
    unavailable: "不可用",
  }[status] ?? status
}
