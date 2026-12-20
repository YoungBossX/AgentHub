"use client"

import { useState } from "react"
import { provider, roomRequest, type Speaker } from "@/lib/room-client"

type Relay = { parentId?: string; parentLabel?: string; branch: boolean }
type Request = { version: number; text: string; members: string[]; maxTurns: number; parentId?: string; branch: boolean }
type Preview = { ticket: string; members: Speaker[]; starters: string[]; maxTurns: number
  topic: { message: string; quote: string } }
type Props = {
  url: string; speakers: Speaker[]; version: number; text: string; relay: Relay; busy: boolean
  run: (action: () => Promise<void>) => void; close: () => void; started: (threadId: string) => Promise<void>
}
const button = "rounded-lg border border-[var(--border-strong)] px-2.5 py-1.5 disabled:opacity-50"
const primary = "rounded-lg bg-[var(--primary)] px-3 py-2 text-[var(--primary-foreground)] disabled:opacity-50"

export function RoomRelay({ speakers, url, text, version, relay, busy, run, close, started }: Props) {
  // Only the server's reviewed starter list controls dispatch. These boxes
  // choose who may participate, including peers that do not have to speak.
  const [choices, setChoices] = useState<Record<string, boolean>>({})
  const prose = text.replace(/```[\s\S]*?(?:```|$)|~~~[\s\S]*?(?:~~~|$)|`[^`\n]*`|「[^」]*」|“[^”]*”|"[^"]*"/g, " ")
    .split("\n").filter(line => !/^\s*>|^ {4}|^\t/.test(line)).join("\n")
  const addressed = new Set(Array.from(prose.matchAll(/(?<![A-Za-z0-9._%+\\-])@([A-Za-z][A-Za-z0-9_-]*)(?![A-Za-z0-9_-]|\.[A-Za-z0-9])/g),
    match => match[1].toLowerCase()))
  const allowed = speakers.filter(b => choices[b.id] ?? addressed.has(b.alias.toLowerCase())).map(b => b.id)
  const [limit, setLimit] = useState(4)
  const [approval, setApproval] = useState<{ preview: Preview; request: Request }>()
  const approved = approval && approval.request.text === text && approval.request.version === version &&
    approval.request.maxTurns === limit && approval.request.members.length === allowed.length &&
    approval.request.members.every((id, i) => id === allowed[i]) ? approval : null
  const order = new Map(approved?.preview.starters.map((id, i) => [id, i + 1]))
  const participants = approved?.preview.members.slice().sort((a, b) =>
    (order.get(a.id) ?? order.size + 1) - (order.get(b.id) ?? order.size + 1))
  const valid = text.trim() && allowed.length && allowed.length <= 6 && Number.isInteger(limit) && limit >= 1 && limit <= 12

  function prepare() {
    const request = { version, text, members: allowed, maxTurns: limit, parentId: relay.parentId, branch: relay.branch }
    run(async () => {
      setApproval({ preview: await roomRequest<Preview>(url + "/threads", "POST", request), request })
    })
  }

  return <section aria-label="点名接力" className="grid min-w-0 gap-2 rounded-xl border border-[var(--border-strong)] p-3 text-xs leading-5">
    <div className="flex items-center justify-between gap-3">
      <strong>{relay.branch ? "分支讨论" : relay.parentId ? "沿此追问" : "点名接力"}</strong>
      <button type="button" disabled={busy} onClick={close}>取消接力</button>
    </div>
    {approved ? <>
      {approved.preview.topic.quote && <blockquote className="max-h-32 overflow-auto whitespace-pre-wrap break-all border-l-2 border-[var(--primary)] pl-2">
        {approved.preview.topic.quote}</blockquote>}
      <p className="whitespace-pre-wrap break-all">{approved.preview.topic.message}</p>
      {participants?.map(member => <div key={member.id} className="break-all">
        <strong>{order.has(member.id) ? "第 " + order.get(member.id) + " 位" : "可接力"} · @{member.alias}</strong>
        {" · " + provider(member.adapter) + " · " + (member.launch.model || "默认模型")}
        {member.duty && <p>{member.duty}</p>}
      </div>)}
      <p>只发送以上问题、引用片段和本轮接力回复。按点名顺序发言，最多调用 {approved.preview.maxTurns} 次，可能产生费用。无文件和命令权限。</p>
      <div className="flex justify-end gap-2">
        <button className={button} type="button" disabled={busy} onClick={() => setApproval(undefined)}>返回调整</button>
        <button className={primary} type="button" disabled={busy} onClick={() => run(async () => {
          setApproval(undefined)
          const result = await roomRequest<{ threadId: string }>(url + "/threads", "POST",
            { ...approved.request, confirm: true, ticket: approved.preview.ticket })
          await started(result.threadId)
        })}>确认并接力</button>
      </div>
    </> : <>
      {relay.parentLabel && <p className="line-clamp-2 break-all">
        {relay.branch ? "只引用所选消息" : "引用同一路径的最近消息"} · {relay.parentLabel}</p>}
      <p>在上方输入 @助手 和问题。被点名者先答复，只有被继续点名的同伴才会接力。最多选 6 人。</p>
      <div className="flex flex-wrap gap-2">
        {speakers.map(b => <label key={b.id} className={button + " inline-flex items-center gap-1"}>
          <input type="checkbox" aria-label={"允许 @" + b.alias + " 接力"} checked={allowed.includes(b.id)}
            disabled={busy || (allowed.length >= 6 && !allowed.includes(b.id))}
            onChange={e => setChoices({ ...choices, [b.id]: e.target.checked })} />
          @{b.alias} · {provider(b.adapter)}
        </label>)}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label>最多调用 <input type="number" min={1} max={12} aria-label="接力次数上限" className={button + " w-16"}
          value={limit || ""} disabled={busy} onChange={e => setLimit(Number(e.target.value))} /> 次</label>
        <button type="button" disabled={busy || !valid} className={primary} onClick={prepare}>核对接力范围</button>
      </div>
    </>}
  </section>
}

export type { Relay }
