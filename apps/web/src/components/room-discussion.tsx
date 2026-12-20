"use client"

import { useState } from "react"
import { CircleStop, MessagesSquare } from "lucide-react"
import { roomRequest, provider, type Speaker, type Discussion } from "@/lib/room-client"

const field = "min-w-0 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5"
const button = "rounded-lg px-3 py-2 font-medium hover:bg-[var(--surface-muted)] disabled:opacity-50"
const primary = "rounded-lg bg-[var(--primary)] px-3 py-2 font-medium text-[var(--primary-foreground)] disabled:opacity-50"
const titles: Record<string, string> = { running: "讨论中", waiting: "等你答复", completed: "讨论完成",
  stopped: "已停止", expired: "讨论中断", limited: "达到调用上限", failed: "讨论未完成" }

import { RoomEvidence, type Reference } from "./room-evidence"

type Scope = { version: number; postId: string; members: string[]; maxTurns: number; sources?: Reference[] }
type Preview = { ticket: string; topic: { message: string; quote: string
  evidence?: (Omit<Reference, "version"> & { text: string })[] }; members: Speaker[]; maxTurns: number }
type Common = { url: string; version: number; busy: boolean; run: (action: () => Promise<void>) => void; reload: () => Promise<void> }

export function StartDiscussion({ url, version, busy, run, reload, postId, speakers, managed, close }: Common & {
  postId: string; speakers: Speaker[]; managed?: boolean; close: () => void
}) {
  const [sources, setSources] = useState<Reference[]>([])
  const [selected, setSelected] = useState(speakers.slice(0, 2).map(m => m.id))
  const [limit, setLimit] = useState(4)
  const [approval, setApproval] = useState<{ scope: Scope; preview: Preview }>()
  const members = approval?.preview.members ?? selected.map(id => speakers.find(m => m.id === id)!)
  const endpoint = url + "/teams"
  const valid = selected.length >= 2 && selected.length <= 6 && limit >= selected.length && limit <= 12 && Number.isInteger(limit)
  return <section aria-label="设置自主讨论" className="grid gap-2 rounded-xl border border-[var(--border)] p-3 text-xs">
    <div className="flex items-center justify-between gap-2">
      <strong className="flex items-center gap-2 text-sm"><MessagesSquare size={16} /> 独立助手讨论</strong>
      <button type="button" className={button} disabled={busy} onClick={close}>取消</button>
    </div>
    {speakers.length < 2 ? <p>请先在群内添加至少两位已启用的自定义 Codex 或 Claude Code 助手。</p> : <>
      {approval ? <>
        <blockquote className="max-h-32 overflow-y-auto whitespace-pre-wrap break-all rounded-lg bg-[var(--surface-muted)] p-2">
          {approval.preview.topic.message}{approval.preview.topic.quote && "\n引用 · " + approval.preview.topic.quote}
        </blockquote>
        {members.map(m => <p key={m.id} className="break-all">@{m.alias} · {m.name} · {provider(m.adapter)} · {m.launch.model || "默认模型"}{m.duty && " · " + m.duty}</p>)}
        {approval.preview.topic.evidence?.map((e, i) => <div key={i} className="min-w-0 break-all">
          <b>{e.path} · {e.kind === "source" ? "源码" : "差异"} · {e.start}–{e.end} 行</b>
          <pre className="mt-1 max-h-44 overflow-auto whitespace-pre-wrap rounded bg-[var(--surface-muted)] p-2">{e.text}</pre>
        </div>)}
        <p className="leading-5">最多调用 {approval.preview.maxTurns} 次，可能产生费用。各助手接收上面的话题、自己的公开职责、参与者别名和这次讨论中的发言。补充指令和答复也会共享。{sources.length ? "所列代码片段将发给所有讨论成员，请确认可以共享。" : "不带项目文件。"}不带个人记忆或其他群聊，不自动改代码。</p>
        <div className="flex justify-end gap-2">
          <button type="button" disabled={busy} className={button} onClick={() => setApproval(undefined)}>返回调整</button>
          <button type="button" disabled={busy || approval.scope.version !== version} className={primary} onClick={() => run(async () => {
            await roomRequest(endpoint, "POST", { ...approval.scope, confirm: true, ticket: approval.preview.ticket })
            close()
            await reload()
          })}>确认并开始讨论</button>
        </div>
      </> : <>
        <p>按选择顺序发言，助手可相互提问和委派分析。请选择 2 至 6 位成员。</p>
        {managed && <RoomEvidence url={endpoint} sources={sources} change={setSources} busy={busy} run={run} />}
        <div className="grid gap-2 sm:grid-cols-2">
          {speakers.map(m => <label key={m.id} className={field + " flex cursor-pointer items-center gap-2"}>
            <input type="checkbox" checked={selected.includes(m.id)} disabled={busy} onChange={event =>
              setSelected(event.target.checked ? [...selected, m.id] : selected.filter(id => id !== m.id))} />
            <span className="truncate">{selected.includes(m.id) ? selected.indexOf(m.id) + 1 + ". " : ""}@{m.alias} · {provider(m.adapter)}</span>
          </label>)}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label>调用上限 <input className={field + " w-16"} type="number" min={Math.max(2, selected.length)} max={12} value={limit}
            onChange={e => setLimit(Number(e.target.value))} /> 次</label>
          <button type="button" className={primary} disabled={busy || !valid} onClick={() => run(async () => {
            const scope = { postId, version, members: selected, maxTurns: limit, ...(sources.length ? { sources } : {}) }
            const preview = await roomRequest<Preview>(endpoint, "POST", scope)
            setApproval({ scope, preview })
          })}>核对讨论范围</button>
        </div>
      </>}
    </>}
  </section>
}

export function DiscussionStatus({ url, version, busy, run, reload, team }: Common & { team: Discussion }) {
  const [text, setText] = useState("")
  const waiting = team.status === "waiting"
  const active = waiting || team.status === "running"
  const next = team.members.find(m => m.id === team.nextId)
  const intervene = (action: string) => run(async () => {
    await roomRequest(url + "/teams/" + team.id, "POST", { action, version, text: action === "stop" ? "" : text })
    setText("")
    await reload()
  })
  return <section aria-label="自主讨论进度" className="grid gap-2 rounded-xl border border-[var(--border)] px-3 py-2 text-xs">
    <div className="flex flex-wrap items-center gap-2">
      <span className="font-semibold text-[var(--primary)]" role="status">{team.thread ? "点名接力 · " : ""}{titles[team.status]}</span>
      {active && next && <span className="truncate">@{next.alias} · {provider(next.adapter)}</span>}
      <span>已派发 {team.calls.length} / {team.maxTurns} 次</span>
      {active && <button type="button" disabled={busy} onClick={() => intervene("stop")}
        className={button + " ml-auto flex items-center gap-1 text-rose-600"}><CircleStop size={14} /> 停止讨论</button>}
    </div>
    {team.reason && <p>{team.reason}</p>}
    {waiting && <p className="break-all">{team.question}</p>}
    {active && (waiting || team.calls.length < team.maxTurns) &&
      <div className="flex gap-2">
        <input aria-label={waiting ? "答复助手" : "补充指令"} className={field + " flex-1"} maxLength={1000}
          placeholder={waiting ? "答复将共享给本次讨论成员" : "补充要求，在下一轮共享"} value={text} onChange={e => setText(e.target.value)} />
        <button type="button" className={primary} disabled={busy || !text.trim()} onClick={() => intervene(waiting ? "answer" : "guide")}>
          {waiting ? "答复并继续" : "补充指令"}
        </button>
      </div>}
  </section>
}
