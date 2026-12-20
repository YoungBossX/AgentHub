"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { interruptTaskRun } from "@/lib/api"
import { provider, roomRequest } from "@/lib/room-client"

type Queue = {
  teamRequest?: string
  canInject?: boolean; steers?: { id: string; status: "received" | "pending" | "unconfirmed" }[]
  recipients?: { id: string; alias: string; adapter: string }[]
  runId: string | null; alias?: string; target?: string; version: number; active: boolean
  stale: boolean; paused: boolean; reason?: string; items: { id: string; text: string }[]
}
const button = "rounded-md border border-[var(--border-strong)] px-2.5 py-1.5 hover:bg-[var(--surface-muted)] disabled:opacity-50"
function targetName(target?: string) {
  if (target?.startsWith("external-session-")) return "受管项目"
  if (target === "demo-frontend") return "演示前端"
  if (target === "demo-backend") return "演示后端"
  return target || "当前会话"
}

type Transfer = { ticket: string; report: { request: string; requestTruncated?: boolean; patchTruncated?: boolean
  patch: string; files: string[]; failure?: string; status: string; next: string; fromAdapter: string } }

export function ContinuousTurns({ sessionId, backendUrl, changed, onInvite }: {
  sessionId: string; backendUrl: string; changed?: () => void; onInvite?: (text: string) => void
}) {
  const url = backendUrl + "/sessions/" + encodeURIComponent(sessionId) + "/turns"
  const [open, setOpen] = useState(false)
  const [queue, setQueue] = useState<Queue>()
  const [text, setText] = useState("")
  const [editing, setEditing] = useState<string>()
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const [to, setTo] = useState("")
  const [proposal, setProposal] = useState<Transfer>()
  const recipient = queue?.recipients?.find(option => option.id === to) ?? queue?.recipients?.[0]
  const dialog = useRef<HTMLDialogElement>(null)
  const generation = useRef(0)

  const reload = useCallback(async (pinned?: Queue) => {
    const token = ++generation.current
    try {
      const result = await roomRequest<Queue>(url)
      if (token !== generation.current) return
      if (pinned && (pinned.runId !== result.runId || pinned.version !== result.version || result.stale)) {
        setQueue({ ...pinned, canInject: false })
        setError("执行或队列已变化。已保留草稿，请刷新队列后核对接收人。")
        return
      }
      setQueue(result); setError(""); setProposal(undefined)
    } catch (e) {
      if (token === generation.current) setError((e as Error).message)
    }
  }, [url])

  const hasDraft = !!text
  useEffect(() => {
    if (!open || busy || editing || (hasDraft && !queue?.active) || error) return
    const timer = window.setInterval(() => void reload(hasDraft ? queue : undefined), 3500)
    return () => window.clearInterval(timer)
  }, [open, busy, editing, hasDraft, queue, error, reload])

  async function handoff() {
    if (!queue?.runId || !recipient || busy) return
    generation.current++
    setBusy(true)
    setError("")
    try {
      const result = await roomRequest<Transfer>(url + "/handoff", "POST", { runId: queue.runId,
        recipientId: recipient.id, text: text.trim(), confirm: !!proposal, ticket: proposal?.ticket })
      if (proposal) {
        setText(""); setProposal(undefined); changed?.(); await reload()
      } else setProposal(result)
    } catch (e) { setError((e as Error).message); setProposal(undefined) } finally { setBusy(false) }
  }

  async function action(kind: string, id?: string) {
    if (!queue?.runId || busy) return
    const write = ["add", "edit", "priority", "steer"].includes(kind)
    if (kind === "priority" && !window.confirm("将这条追问置顶并暂停队列，同时请求中断当前轮。已有文件改动会保留，核对后再继续。")) return
    if (kind === "resume" && !window.confirm("已核对当前工作树，继续派发队列？失败或中断的原生对话将新开一轮，可能消耗额度。")) return
    generation.current++
    setBusy(true)
    setProposal(undefined)
    setError("")
    try {
      const result = await roomRequest<Queue>(url, "POST", { action: kind, runId: queue.runId,
        version: queue.version, id, text: write ? text.trim() : undefined })
      setQueue(result)
      if (write) { setText(""); setEditing(undefined) }
      if (kind === "priority" && result.active) await interruptTaskRun(backendUrl, queue.runId)
      changed?.()
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  return <>
    <button type="button" className="text-[var(--primary)]" onClick={() => {
      setOpen(true); dialog.current?.showModal?.(); void reload()
    }}>连续追问</button>
    <dialog aria-label="连续追问" ref={dialog} onClose={() => setOpen(false)}
      className="m-auto max-h-[84dvh] w-[min(34rem,94vw)] overflow-auto rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 text-sm text-[var(--foreground)] shadow-xl backdrop:bg-black/30">
      {open && <div className="space-y-3">
        <header className="flex items-center gap-3"><strong className="mr-auto">连续追问</strong>
          <button type="button" disabled={busy} onClick={() => { setEditing(undefined); void reload() }}>刷新队列</button>
          <button type="button" onClick={() => { setOpen(false); dialog.current?.close?.() }}>关闭</button>
        </header>
        {error && <p role="alert" className="text-red-600">{error}</p>}
        {queue && (queue.runId ? <>
          <p className="break-words font-medium" title={queue.target}>{queue.alias} · {targetName(queue.target)} · {queue.paused ? "已暂停" : queue.active ? "执行中" : "已结束"}</p>
          {queue.teamRequest && onInvite && <button type="button" className={button} disabled={busy}
            title="带入本轮任务草稿，邀请同伴复核或继续开发" onClick={() => {
              setOpen(false); dialog.current?.close?.(); onInvite(queue.teamRequest!)
            }}>邀请团队</button>}
          <p className="text-xs leading-5 text-[var(--text-muted)]">
            {queue.canInject ? "补充会直接发给当前 Claude Code 进程，可能增加用量。CLI 回显仅确认收到输入。"
              : queue.active && "当前暂不能直接补充。可加入队列，或中断并核对后继续。"}
            队列中的追问在上一轮成功后逐条执行，可能消耗额度。重启保留队列，失败暂停。
          </p>
          {!!queue.steers?.length && <ul aria-live="polite" className="space-y-1 text-xs">
            {queue.steers.map((item, i) => <li key={item.id}>本轮补充 {i + 1} · {item.status === "received"
              ? "CLI 已确认收到" : item.status === "pending" ? "等待 CLI 确认" : "未确认收到，请核对结果。未自动重发"}</li>)}
          </ul>}
          {queue.reason && <p role="status">{queue.reason}</p>}
          <ol className="space-y-2">{queue.items.map((item, i) =>
            <li key={item.id} className="rounded-lg bg-[var(--surface-muted)] p-3">
              <p className="mb-2 whitespace-pre-wrap break-words">{i + 1}. {item.text}</p>
              <div className="flex flex-wrap gap-3 text-xs">
                <button type="button" disabled={busy || !!editing || queue.stale || !i} onClick={() => void action("up", item.id)}>上移</button>
                <button type="button" disabled={busy || !!editing || queue.stale || i === queue.items.length - 1} onClick={() => void action("down", item.id)}>下移</button>
                <button type="button" disabled={busy || !!editing || !!text || queue.stale} onClick={() => { setEditing(item.id); setText(item.text) }}>编辑</button>
                <button type="button" disabled={busy || !!editing} onClick={() => void action("remove", item.id)}>撤回</button>
              </div>
            </li>)}</ol>
          {!queue.stale && <>
            <textarea aria-label="追问内容" rows={3} maxLength={2000} disabled={busy}
              placeholder={queue.canInject ? "补充当前要求，或排到下一轮…" : "填写下一轮的编码要求…"}
              className="w-full rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] p-2"
              value={text} onChange={e => {
                if (!text) generation.current++
                setText(e.target.value); setProposal(undefined)
              }} />
            <div className="flex flex-wrap gap-2 text-xs">
              {queue.canInject && !editing && <button type="button" disabled={busy || !text.trim()}
                className="rounded-md bg-[var(--primary)] px-2.5 py-1.5 text-[var(--primary-foreground)] disabled:opacity-50" onClick={() => void action("steer")}>
                补充到当前轮</button>}
              <button type="button" className={button} disabled={busy || !text.trim()}
                onClick={() => void action(editing ? "edit" : "add", editing)}>{editing ? "保存修改" : "加入队列"}</button>
              {editing ? <button type="button" disabled={busy} onClick={() => { setText(""); setEditing(undefined) }}>取消编辑</button>
                : queue.active && <button type="button" className={button} disabled={busy || !text.trim()}
                  onClick={() => void action("priority")}>中断并置顶</button>}
              {!!queue.items.length && <button type="button" className={button} disabled={busy || !!editing || (queue.paused && queue.active)}
                onClick={() => void action(queue.paused ? "resume" : "pause")}>{queue.paused ? "核对后继续" : "暂停队列"}</button>}
            </div>
            {recipient && <section className="space-y-2 border-t border-[var(--border-strong)] pt-3 text-xs">
              <label>也可以转交给 <select className={button} disabled={busy} value={recipient.id}
                onChange={e => { setTo(e.target.value); setProposal(undefined) }}>
                {queue.recipients?.map(bot => <option key={bot.id} value={bot.id}>@{bot.alias} · {provider(bot.adapter)}</option>)}
              </select></label>
              <p>填写上方的剩余工作。接手者会在同一工作树新建本机 CLI 会话，不继承原生会话或其他聊天，确认后调用一次。</p>
              {proposal && <div className="space-y-2 break-words rounded-lg bg-[var(--surface-muted)] p-3">
                <p>原需求 · {proposal.report.request}{proposal.report.requestTruncated && "（已截断）"}</p>
                <p>{provider(proposal.report.fromAdapter)} · {proposal.report.status === "completed" ? "已完成范围检查" :
                  proposal.report.status === "interrupted" ? "已中断" : "未完成"} {proposal.report.failure} · 未核实业务测试</p>
                <p>{proposal.report.files.join("、") || "没有可核验的补丁，请先检查工作树。"}</p>
                {proposal.report.patch && <pre className="max-h-48 overflow-auto">{proposal.report.patch}</pre>}
                {proposal.report.patchTruncated && <p>仅发送上方截取的差异。</p>}
                <p>剩余工作 · {proposal.report.next}</p>
              </div>}
              <button type="button" className={button} disabled={!text.trim() || busy}
                onClick={() => void handoff()}>{proposal ? "确认交接并执行" : "预览交接"}</button>
            </section>}
          </>}
        </> : <p>先启动一个单 Bot 编码任务，即可追加追问。</p>)}
      </div>}
    </dialog>
  </>
}
