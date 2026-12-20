"use client"

import { useState } from "react"
import { provider, roomRequest, type Speaker } from "@/lib/room-client"

type Preview = {
  ticket: string; base: string; topic: { message: string; quote?: string }; files: string[]
  assignment: string; member: Speaker; preserved: { alias: string; files: string[] }[]
}
const primary = "rounded-lg bg-[var(--primary)] px-3 py-2 font-semibold text-[var(--primary-foreground)] disabled:opacity-50"
const field = "w-full min-w-0 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-2"

export function RepairBranch({ url, busy, run, item, writers, reload, attempts }: {
  url: string; busy: boolean; run: (fn: () => Promise<void>) => void; reload: () => void
  item: { runId: string; bot: Speaker; assignment: string }; writers: Speaker[]; attempts: number
}) {
  const [editing, setEditing] = useState(false)
  const [memberId, setMemberId] = useState(() => writers.find(w => w.id === item.bot.id)?.id ?? writers[0]?.id)
  const [text, setText] = useState(item.assignment)
  const [preview, setPreview] = useState<Preview>()
  if (attempts >= 3) return <p>已重做 3 次，请重新分工。</p>
  if (!writers.length) return <p>请先在群内添加可接手的项目助手。</p>
  if (!editing) return <button type="button" className="mt-2 font-medium text-[var(--primary)]" disabled={busy}
    onClick={() => setEditing(true)}>仅重做此分支</button>
  const data = { runId: item.runId, assignment: text.trim(), memberId }
  return <div className="mt-3 grid min-w-0 gap-2 rounded-xl bg-[var(--surface-muted)] p-3">
    <strong>分支返工 · 第 {attempts + 1} 次，共可重做 3 次</strong>
    {preview ? <>
      <p className="whitespace-pre-wrap">{preview.topic.message}{preview.topic.quote && "\n引用 · " + preview.topic.quote}</p>
      <p>@{preview.member.alias} · {provider(preview.member.adapter)} · {preview.member.launch.model || "默认模型"}</p>
      {preview.member.duty && <p>职责 · {preview.member.duty}</p>}
      <p className="whitespace-pre-wrap">本次分工 · {preview.assignment}</p>
      {preview.preserved.map(p => <p key={p.alias}>保留 @{p.alias} · {p.files.join("、")}</p>)}
      <details><summary className="cursor-pointer">原始基线 {preview.base.slice(0, 8)} · {preview.files.length} 个可读文件</summary>
        <p className="max-h-28 overflow-auto font-mono">{preview.files.join("、")}</p></details>
      <p>在新的独立工作树调用一次，可能产生费用。只共享题面和本次分工，不发送旧补丁。完成后仍需你核对合并。</p>
    </> : <>
      <label>返工负责人<select className={field} disabled={busy} value={memberId}
        onChange={e => setMemberId(e.target.value)}>{writers.map(w =>
          <option key={w.id} value={w.id}>@{w.alias} · {provider(w.adapter)}</option>)}</select></label>
      <label>调整分工<textarea className={field} disabled={busy} rows={3} maxLength={1200} value={text}
        onChange={e => setText(e.target.value)} placeholder="说明需要重做的行为，避开已保留文件" /></label>
    </>}
    <div className="flex flex-wrap justify-end gap-3">
      <button type="button" disabled={busy} onClick={() => preview ? setPreview(undefined) : setEditing(false)}>
        {preview ? "返回调整" : "取消"}</button>
      <button type="button" className={primary} disabled={busy || !text.trim() || !memberId} onClick={() => run(async () => {
        if (!preview) return setPreview(await roomRequest<Preview>(url + "/repair", "POST", data))
        await roomRequest(url + "/repair", "POST", { ...data, confirm: true, ticket: preview.ticket })
        setPreview(undefined)
        setEditing(false)
        reload()
      })}>{preview ? "确认重做一次" : "核对返工"}</button>
    </div>
  </div>
}
