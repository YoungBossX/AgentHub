"use client"

import { useState } from "react"
import type { AgentContact } from "@/lib/api"
import { selectComposerMention } from "./composer-mentions"
import { SchedulePreview, type ScheduleOptions } from "./schedule-preview"

type Team = { name: string; ids: string[] }
type Selection = Record<string, string>

function workers(agents: AgentContact[]) {
  return agents.filter(a => a.contactType === "custom" && a.mentionAlias && a.status === "available")
}

// The server parses the complete message. Only bind the explicit composer prefix
// here so a quoted alias or an email in the task body never becomes a selection.
const recipientPrefix = /^(?:@[A-Za-z][A-Za-z0-9_-]*(?:\s+|$))+/
function selected(agents: AgentContact[], draft: string) {
  const prefix = draft.trimStart().match(recipientPrefix)?.[0] ?? ""
  const all = workers(agents)
  const ids = new Set<string>()
  const result: AgentContact[] = []
  for (const name of prefix.trim().split(/\s+/)) {
    const bot = all.find(a => "@" + a.mentionAlias === name.toLowerCase())
    if (bot && !ids.has(bot.id)) { ids.add(bot.id); result.push(bot) }
  }
  return result
}

function supportsDialogue(bots: AgentContact[], modes: Selection) {
  return bots.length >= 2 && bots.some(bot => ["frontend", "backend"].includes(modes[bot.id] ?? bot.role))
}

function supportsParallel(bots: AgentContact[], modes: Selection) {
  return bots.filter(bot => ["frontend", "backend"].includes(modes[bot.id] ?? bot.role)).length >= 2
}

export type NativeChoice = { botId: string; target: string; mode: "new" | "resume"; continuous?: boolean; live?: boolean }

function offersLiveInput(bot?: AgentContact) {
  return bot?.adapterType === "claude_code" && bot.safeForWrite
}

function nativeRecipient(bots: AgentContact[], modes: Selection) {
  if (bots.length !== 1) return null
  const bot = bots[0]
  const target = modes[bot.id] ?? bot.role
  return ["frontend", "backend"].includes(target) ? { botId: bot.id, target } : null
}

export function botContext(agents: AgentContact[], draft: string, modes: Selection, dialogue = false, parallel = false, native?: NativeChoice | null) {
  const bots = selected(agents, draft)
  const recipient = nativeRecipient(bots, modes)
  const entries = bots.map(bot => [
    bot.mentionAlias!, { profileId: bot.id, mode: modes[bot.id] ?? bot.role },
  ])
  const enabled = dialogue && supportsDialogue(bots, modes)
  const isolated = parallel && supportsParallel(bots, modes)
  const mode = native && recipient?.botId === native.botId && recipient.target === native.target ? native.mode : null
  return entries.length ? {
    botBindings: Object.fromEntries(entries),
    ...(enabled ? { interactiveGroup: true } : {}),
    ...(isolated ? { parallelGroup: true } : {}),
    ...(mode ? { nativeSession: mode } : {}),
    ...(mode && native?.live && offersLiveInput(bots[0]) ? { liveInput: true } : {}),
  } : {}
}

function validTeam(team: Team) {
  return team && typeof team.name === "string" && Array.isArray(team.ids) &&
    team.ids.length >= 2 && team.ids.length <= 7 && team.ids.every(id => typeof id === "string") &&
    new Set(team.ids).size === team.ids.length
}

export function BotRecipients({ workspaceId, agents, draft, group, modes, setModes, onDraft, dialogue, onDialogue, parallel, onParallel, native, onNative, schedule }: {
  schedule?: ScheduleOptions
  workspaceId: string; agents: AgentContact[]; draft: string; group: boolean
  native?: NativeChoice | null; onNative?: (choice: NativeChoice | null) => void
  parallel?: boolean; onParallel?: (enabled: boolean) => void
  dialogue?: boolean; onDialogue?: (enabled: boolean) => void
  modes: Selection; setModes: (value: Selection) => void; onDraft: (value: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [teams, setTeams] = useState<Team[]>([])
  const [name, setName] = useState("")
  const [error, setError] = useState("")
  const key = "agenthub:bot-groups:v1:" + workspaceId
  const available = workers(agents)
  const current = selected(agents, draft)
  const multiple = current.filter(bot => bot.supportedModes.includes("frontend") && bot.supportedModes.includes("backend"))
  const recipient = !group && onNative ? nativeRecipient(current, modes) : null
  const mode = native && recipient?.botId === native.botId && recipient.target === native.target ? native.mode : ""
  if (!available.length || (!group && !multiple.length && !recipient)) return null
  const payload = group && schedule && current.length && draft.trimStart().replace(recipientPrefix, "").trim()
    ? JSON.stringify({ contentMd: draft, ...botContext(agents, draft, modes) }) : null

  function read(): Team[] {
    const value: unknown = JSON.parse(localStorage.getItem(key) ?? "[]")
    if (!Array.isArray(value) || !value.every(validTeam)) throw new Error()
    return value
  }

  function toggle() {
    setError("")
    if (!open) {
      try { setTeams(read()) }
      catch { setError("本机群组读取失败，仍可使用 @ 指派。") }
    }
    setOpen(!open)
  }

  function save() {
    const team = { name: name.trim(), ids: current.map(bot => bot.id) }
    if (!team.name || !validTeam(team) || current.filter(a => a.role === "orchestrator").length > 1) {
      setError("请填写群组名称，并在消息开头 @ 至少两个自定义 Bot，最多一个主控。")
      return
    }
    try {
      const saved = read()
      if (saved.some(t => t.name === team.name)) { setError("此名称已被使用，请换一个群组名称。"); return }
      const next = [...saved, team]
      localStorage.setItem(key, JSON.stringify(next))
      setTeams(next); setName(""); setError("")
    } catch { setError("无法保存本机群组，请检查浏览器存储。") }
  }

  function insertTeam(team: Team) {
    const members = team.ids.map(id => available.find(a => a.id === id))
    if (members.some(a => !a)) { setError("群组中有 Bot 已停用或不可用，未加入任何成员。"); return }
    let next = draft
    for (const member of members) next = selectComposerMention(next, member!.mentionAlias!, "group")
    onDraft(next)
    setOpen(false)
  }

  return <div className="mx-auto mb-1 max-w-3xl text-xs">
    <div className="flex flex-wrap items-center gap-2">
      {recipient && onNative && <label className="inline-flex items-center gap-1">原生会话
        <select aria-label="原生会话" className="rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-1"
          value={mode && native?.continuous ? "continuous" : mode} onChange={e => {
            const value = e.target.value
            onNative(value === "continuous" ? { ...recipient, mode: "new", continuous: true } :
              value === "new" || value === "resume" ? { ...recipient, mode: value } : null)
          }}>
          <option value="">临时会话（默认）</option>
          <option value="continuous">连续对话</option>
          <option value="new">新建并保留</option>
          <option value="resume">续接上次</option>
        </select>
      </label>}
      {mode && native && onNative && offersLiveInput(current[0]) &&
        <label className="inline-flex items-center gap-1">
          <input type="checkbox" checked={!!native.live} onChange={e => onNative({ ...native, live: e.target.checked })} />
          允许运行中补充
        </label>}
      {mode && <p className="w-full text-[var(--text-muted)]">
        本次对话会保存在本机 CLI。仅支持无附件、未启用 MCP 的内置 Demo 或独立项目。
        {native?.live && offersLiveInput(current[0]) && "在「连续追问」中补充。需 Claude Code 支持输入回显，可能增加用量。"}
        {native?.continuous ? (mode === "new" ? "本次新建，后续自动续接同一助手。请等上一轮完成后再发送。" : "下一条将续接同一助手，请等上一轮完成。失效时请新建。") :
          mode === "resume" ? "续接同一 Bot 在当前会话、同一目标的上次保留记录。失效时请新建。" : "新建后，后续续接将使用这次记录。"}
      </p>}
      {group && <button type="button" aria-expanded={open} onClick={toggle}
        className="rounded-md border border-[var(--border)] px-2 py-1 hover:bg-[var(--surface-muted)]">常用群组</button>}
      {schedule && payload && (current.length >= 2 || /(?:^|\s)@(qa|review)(?:\s|$)/i.test(draft)) &&
        <SchedulePreview key={JSON.stringify([schedule.sessionId, payload, parallel, dialogue, !!onParallel])}
          options={schedule} payload={payload} onApply={choice => {
            onDialogue?.(choice.mode === "dynamic")
            onParallel?.(choice.mode === "parallel")
            if (choice.mode === "single") {
              onNative?.(null)
              onDraft("@" + choice.aliases[0] + " " + draft.trimStart().replace(recipientPrefix, ""))
              schedule.onMode("direct")
            }
          }} />}
      {group && onDialogue && supportsDialogue(current, modes) && <label className="inline-flex items-center gap-1">
        <input type="checkbox" checked={!!dialogue} onChange={e => onDialogue(e.target.checked)} />
        动态协作 · 允许提问和委派（最多 6 个任务）
      </label>}
      {group && onParallel && supportsParallel(current, modes) && <label className="inline-flex items-center gap-1">
        <input type="checkbox" checked={!!parallel} onChange={e => onParallel(e.target.checked)} />
        并行开发 · 独立工作树
      </label>}
      {group && parallel && supportsParallel(current, modes) && <p className="w-full text-slate-500">
        仅限干净的内置 Demo 会话。请写明各 Bot 的独立分工。同一 CLI 依次运行，验证合并结果后更新会话。
        {dialogue && "提问只暂停当前分支。委派产生的改动也须通过合并验证。"}
      </p>}
      {multiple.map(bot => <label key={bot.id} className="inline-flex items-center gap-1">@{bot.mentionAlias}
        <select aria-label={"@" + bot.mentionAlias + " 本次执行范围"} className="rounded border border-[var(--border)] bg-[var(--surface)] px-1 py-1"
          value={modes[bot.id] ?? bot.role} onChange={e => setModes({ ...modes, [bot.id]: e.target.value })}>
          <option value="frontend">前端目标</option><option value="backend">后端目标</option>
        </select>
      </label>)}
    </div>
    {group && open && <div className="mt-1 grid max-h-52 gap-2 overflow-auto rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3">
      <p>点击成员加入草稿，按 @ 顺序保存。群组仅保存在此设备的当前工作区。</p>
      <div className="flex flex-wrap gap-1">{available.map(bot =>
        <button key={bot.id} type="button" disabled={current.some(a => a.id === bot.id)}
          className="rounded-md border border-[var(--border)] px-2 py-1 disabled:bg-[var(--primary-soft)] disabled:text-[var(--primary)]"
          onClick={() => onDraft(selectComposerMention(draft, bot.mentionAlias!, "group"))}>@{bot.mentionAlias}</button>)}</div>
      <div className="flex gap-2"><input aria-label="群组名称" placeholder="群组名称" maxLength={40} value={name}
        className="min-w-0 flex-1 rounded-md border border-[var(--border)] px-2 py-1" onChange={e => setName(e.target.value)} />
        <button type="button" onClick={save} className="font-semibold text-[var(--primary)]">保存成员 ({current.length})</button></div>
      {teams.map(team => <button key={team.name} type="button" className="break-words text-left hover:underline"
        onClick={() => insertTeam(team)}>{team.name} · {team.ids.map(id => {
          const bot = available.find(a => a.id === id)
          return bot ? "@" + bot.mentionAlias : "已不可用"
        }).join("、")}</button>)}
      {error && <p role="alert" className="text-rose-700">{error}</p>}
    </div>}
  </div>
}
