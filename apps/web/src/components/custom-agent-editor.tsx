"use client"

import { useRef, useState } from "react"
import { systemPromptError } from "@/lib/system-prompt"
import { saveCustomAgent, type AgentDirectoryEntry, type AgentProfile, type BotSettings, type CustomAgentInput, type TargetProject } from "@/lib/api"

const POLICIES = [
  { id: "codex_coding", provider: "local-codex-cli", roles: ["frontend", "backend"], label: "Codex · 原生编码工具", description: "沿用 CLI 工作区沙箱、命令与文件范围检查。" },
  { id: "claude_file_edit", provider: "local-claude-code-cli", roles: ["frontend", "backend"], label: "Claude Code · 文件编辑", description: "Read / Write / Edit / MultiEdit，不开放 Bash。" },
  { id: "claude_read_only", provider: "local-claude-code-cli", roles: ["review"], label: "Claude Code · 只读评审", description: "只开放 Read，不开放写入和 Bash。" },
  { id: "planner_no_tools", provider: "claude-cli-planner", roles: ["orchestrator"], label: "Claude Planner · 无执行工具", description: "仅返回规划 JSON，由平台校验后生成任务。" },
]
const CAPABILITIES: Record<string, string[]> = {
  frontend: ["code_write", "diff_analysis", "preview"], backend: ["code_write", "diff_analysis"],
  review: ["code_review", "diff_analysis"], orchestrator: ["code_review", "diff_analysis"],
}
const field = "min-h-10 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm font-normal text-[var(--foreground)] outline-none focus:border-[var(--primary-border)]"

export function CustomAgentEditor({ backendUrl, workspaceId, targets, editing, initialDraft, disabled = false, onDraftChange, onSavingChange, onSaved, onCancel }: {
  backendUrl: string; workspaceId?: string; targets: TargetProject[]; editing: AgentDirectoryEntry | null
  initialDraft?: CustomAgentInput; disabled?: boolean; onDraftChange?: (draft: CustomAgentInput) => void; onSavingChange?: (saving: boolean) => void
  onSaved: (profile: AgentProfile) => Promise<void>; onCancel: () => void
}) {
  const [draft, setDraft] = useState<CustomAgentInput>(() => initialDraft ?? ({
    botSettings: editing?.botSettings ?? undefined,
    displayName: editing?.displayName ?? "", mentionAlias: editing?.mentionAlias ?? "",
    role: editing?.role ?? "frontend", providerId: editing?.providerId ?? "local-codex-cli",
    toolPolicy: editing?.toolPolicy ?? "codex_coding", supportedTargets: editing?.supportedTargets ?? ["demo-frontend"],
    capabilityTags: editing?.capabilityTags ?? CAPABILITIES.frontend, systemPrompt: editing?.systemPrompt ?? "",
    description: editing?.description ?? "", avatarInitials: editing?.avatarInitials ?? "",
    enabled: editing ? editing.status === "available" : true,
  }))
  const promptError = systemPromptError(draft.systemPrompt)
  const [busy, setBusy] = useState(false)
  const saving = useRef(false)
  const savedId = useRef(editing?.id)
  const [error, setError] = useState<string | null>(null)
  const policy = POLICIES.find((item) => item.id === draft.toolPolicy)
  const settings: BotSettings = draft.botSettings ?? { duty: "", memory: "", model: "", effort: "" }
  const canWrite = policy?.roles.includes("frontend")
  function targetsFor(roles: string[]) {
    return targets.filter(target => !target.requiresPlatformMode &&
      roles.some(role => target.allowedAgents.includes(role === "orchestrator" ? "qa" : role)))
  }
  function codingRole(ids: string[]) {
    return ids.some(id => targets.some(t => t.targetId === id && t.allowedAgents.includes("frontend"))) ? "frontend" : "backend"
  }
  const allowedTargets = targetsFor(policy?.roles ?? [])
  const capabilities = CAPABILITIES[canWrite ? codingRole(draft.supportedTargets) : draft.role]
  function configure(next: Partial<BotSettings>) { patch({ botSettings: { ...settings, ...next } }) }
  function choosePolicy(id: string) {
    const next = POLICIES.find(item => item.id === id)!
    const allowed = targetsFor(next.roles)
    const kept = draft.supportedTargets.filter(id => allowed.some(target => target.targetId === id))
    const supportedTargets = kept.length ? kept : allowed.slice(0, 1).map(t => t.targetId)
    const role = next.roles.includes("frontend") ? codingRole(supportedTargets) : next.roles[0]
    patch({ role, toolPolicy: id, providerId: next.provider, supportedTargets,
      capabilityTags: next.roles.includes(draft.role) ? draft.capabilityTags : CAPABILITIES[role],
      botSettings: { ...settings, model: "", effort: "" } })
  }
  function chooseTarget(id: string, checked: boolean) {
    const ids = checked ? [...draft.supportedTargets, id] : draft.supportedTargets.filter(item => item !== id)
    const role = canWrite ? codingRole(ids) : draft.role
    patch({ supportedTargets: ids, role,
      capabilityTags: draft.capabilityTags.filter(tag => CAPABILITIES[role].includes(tag)) })
  }
  function patch(next: Partial<CustomAgentInput>) { const value = { ...draft, ...next }; setDraft(value); onDraftChange?.(value) }

  return <form className="grid gap-4 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 shadow-sm" onSubmit={async (event) => {
    event.preventDefault()
    if (saving.current || disabled || promptError) return
    if (!workspaceId) { setError("请先选择工作区。"); return }
    saving.current = true; setBusy(true); setError(null); onSavingChange?.(true)
    try {
      const profile = await saveCustomAgent(backendUrl, workspaceId, { ...draft, role: "auto" }, savedId.current)
      savedId.current = profile.id
      await onSaved(profile)
    }
    catch (error) { setError(error instanceof Error ? error.message : "保存失败。") }
    finally { saving.current = false; setBusy(false); onSavingChange?.(false) }
  }}>
    <div><h2 className="text-base font-semibold">{editing ? `编辑 ${editing.displayName}` : initialDraft ? "检查生成的 Agent 配置" : "自定义 Agent"}</h2><p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">职责可自由填写。通过 @ 别名分别指派，同一群组可以有多个相同职责的 Bot。</p></div>
    <fieldset disabled={busy || disabled} className="grid min-w-0 gap-4 disabled:opacity-60 [&_input]:min-w-0 [&_select]:min-w-0 [&_textarea]:min-w-0">
      <div className="grid gap-3 md:grid-cols-3">
        <label className="grid gap-1 text-xs font-semibold">自定义名称<input required maxLength={80} className={field} value={draft.displayName} onChange={(event) => patch({ displayName: event.target.value })} /></label>
        <label className="grid gap-1 text-xs font-semibold">@ 别名<input required pattern="[a-zA-Z][a-zA-Z0-9_-]{1,63}" maxLength={64} placeholder="例如 ui-designer" className={field} value={draft.mentionAlias} onChange={(event) => patch({ mentionAlias: event.target.value.toLowerCase() })} /></label>
        <label className="grid gap-1 text-xs font-semibold">头像缩写<input maxLength={3} placeholder="默认取名称前两字" className={field} value={draft.avatarInitials} onChange={event => patch({ avatarInitials: event.target.value })} /></label>
      </div>
      <label className="grid gap-1 text-xs font-semibold">自定义职责<input maxLength={80} className={field} placeholder="例如可访问性专家、架构师、交互设计师" value={settings.duty} onChange={event => configure({ duty: event.target.value })} /></label>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="grid gap-1 text-xs font-semibold">工作权限<select className={field}
          value={canWrite ? "write" : draft.toolPolicy} onChange={event => choosePolicy(event.target.value === "write" ? "codex_coding" : event.target.value)}>
          <option value="write">编写代码</option>
          <option value="claude_read_only">只读评审</option>
          <option value="planner_no_tools">主控规划</option>
        </select></label>
        <label className="grid gap-1 text-xs font-semibold">执行 CLI<select className={field} value={draft.toolPolicy} onChange={event => choosePolicy(event.target.value)}>
          {POLICIES.filter(item => canWrite ? item.roles.includes("frontend") : item.id === draft.toolPolicy).map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select></label>
      </div>
      <p className="text-xs text-[var(--muted-foreground)]">{policy?.description} 网络和目标目录限制继续生效。</p>
      {draft.toolPolicy !== "planner_no_tools" && <div className="grid gap-3 md:grid-cols-2">
        <label className="grid gap-1 text-xs font-semibold">模型 ID<input maxLength={80} pattern="[A-Za-z0-9][A-Za-z0-9._\x2d]*" placeholder="留空使用 CLI 默认模型" className={field} value={settings.model} onChange={event => configure({model: event.target.value})} /></label>
        <label className="grid gap-1 text-xs font-semibold">推理强度<select className={field} value={settings.effort} onChange={event => configure({ effort: event.target.value as BotSettings["effort"] })}>
          <option value="">CLI 默认</option><option value="low">低</option><option value="medium">中</option><option value="high">高</option>
        </select></label>
        <p className="text-xs text-[var(--muted-foreground)] md:col-span-2">请使用当前 CLI 和账号支持的模型及推理强度。切换 CLI 后需重新选择。</p>
      </div>}
      <fieldset className="grid gap-2">
        <legend className="mb-2 text-xs font-semibold">可操作目标</legend>
        <div className="flex flex-wrap gap-3">{allowedTargets.map(target =>
          <label className="flex items-center gap-2 text-xs" key={target.targetId}>
            <input type="checkbox" checked={draft.supportedTargets.includes(target.targetId)}
              onChange={event => chooseTarget(target.targetId, event.target.checked)} />{target.name}
            {target.targetId.startsWith("external-session-") && <span>独立会话 · {target.targetId.slice(17, 25)}</span>}
          </label>)}</div>
        {!allowedTargets.length && <p className="text-xs text-[var(--muted-foreground)]">没有兼容的已注册目标。</p>}
        {canWrite && <p className="text-xs text-[var(--muted-foreground)]">可同时授权前端和后端项目。发送时在消息开头 @ 此 Bot，即可选择本次目标。</p>}
      </fieldset>
      <fieldset className="grid gap-2"><legend className="mb-2 text-xs font-semibold">能力</legend>
        <div className="flex flex-wrap gap-3">{capabilities.map((capability, index) =>
          <label className="flex items-center gap-2 text-xs" key={capability}>
            <input type="checkbox" disabled={index === 0} checked={draft.capabilityTags.includes(capability)}
              onChange={event => patch({ capabilityTags: event.target.checked ? [...draft.capabilityTags, capability] : draft.capabilityTags.filter(tag => tag !== capability) })} />
            {capability}
          </label>)}</div>
      </fieldset>
      <label className="grid gap-1 text-xs font-semibold">
        自定义 System Prompt
        <textarea aria-invalid={Boolean(promptError)} rows={5} className={`${field} resize-y py-2`}
          placeholder="描述职责、偏好和输出格式" value={draft.systemPrompt}
          onChange={(event) => patch({ systemPrompt: event.target.value })} />
        <span className="font-normal text-[var(--muted-foreground)]">仅影响后续运行。运行设置中的提示词可覆盖此项。提示词不能授予额外权限。</span>
      </label>
      {promptError ? <p role="alert" className="text-xs text-red-700">{promptError}</p> : null}
      <label className="grid gap-1 text-xs font-semibold">Bot 独立记忆<textarea rows={3} maxLength={2000} className={field + " resize-y py-2"} placeholder="跨会话保留的项目约定、偏好与经验" value={settings.memory} onChange={event => configure({memory: event.target.value})} /><span className="font-normal text-[var(--muted-foreground)]">手动维护，仅随此 Bot 的后续调用发送到对应模型。请勿填写密码或密钥。</span></label>
      <label className="grid gap-1 text-xs font-semibold">职责说明<input maxLength={1000} className={field} value={draft.description} onChange={(event) => patch({ description: event.target.value })} /></label>
      <label className="flex items-center gap-2 text-xs font-semibold"><input type="checkbox" checked={draft.enabled} onChange={(event) => patch({ enabled: event.target.checked })} />启用自定义 Agent</label>
    </fieldset>
    {error ? <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p> : null}
    <div className="flex flex-wrap justify-end gap-2"><button type="button" disabled={busy || disabled} className={field} onClick={onCancel}>取消自定义编辑</button><button type="submit" disabled={busy || disabled || !workspaceId || Boolean(promptError)} className="rounded-lg bg-[var(--primary)] px-4 py-2 text-sm font-semibold text-[var(--primary-foreground)] disabled:opacity-50">{busy ? "保存中…" : "保存自定义 Agent"}</button></div>
  </form>
}
