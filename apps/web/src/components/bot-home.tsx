"use client"

import { useEffect, useRef, useState } from "react"
import { BookUser, X } from "lucide-react"
import type { AgentContact } from "@/lib/api"
import { apiUrl, controlledRequest, responseErrorMessage } from "@/lib/api-core"
import { BotUsage } from "./bot-usage"

type Work = { taskId: string; task: string; status: string; sessionId: string; session: string }
type Home = { memory: string | null; pending: Work[]; history: Work[] }
const states: Record<string, string> = {
  pending: "待启动", queued: "排队中", waiting_approval: "待审批", waiting_target_lock: "等待写入",
  running: "进行中", completed: "已完成", failed: "失败", blocked: "受阻",
  interrupted: "已中断", waiting_dependency: "等待前置任务", cancelled: "已取消",
}

export function BotHome({ backendUrl, workspaceId, sessionId, agents, go }: {
  sessionId?: string
  backendUrl: string; workspaceId: string; agents: AgentContact[]; go: (session: string, task: string) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [id, setId] = useState("")
  const [usage, setUsage] = useState(false)
  const bots = agents.filter(a => a.contactType === "custom" && a.status === "available")
  return <>
    <button type="button" title="助手主页" aria-label="助手主页" className="p-1 text-[var(--text-muted)] hover:text-[var(--primary)]"
      onClick={() => { setId("coding"); dialog.current?.showModal() }}><BookUser size={17} /></button>
    <dialog ref={dialog} aria-label="助手主页" onClose={() => { setId(""); setUsage(false) }}
      className="m-auto max-h-[85dvh] w-[min(94vw,36rem)] rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5 text-sm text-[var(--foreground)] shadow-xl backdrop:bg-black/40">
      <div className="flex items-center justify-between"><h2 className="text-base font-semibold">助手主页</h2>
        <button type="button" aria-label="关闭助手主页" onClick={() => dialog.current?.close()}><X size={18} /></button></div>
      {sessionId && <div className="mt-3 flex gap-2 text-xs">
        <button type="button" aria-pressed={!usage} onClick={() => setUsage(false)}
          className="rounded-md px-3 py-2 aria-pressed:bg-[var(--surface-muted)]">助手与待办</button>
        <button type="button" aria-pressed={usage} onClick={() => setUsage(true)}
          className="rounded-md px-3 py-2 aria-pressed:bg-[var(--surface-muted)]">用量与预算</button>
      </div>}
      {sessionId && id && <div hidden={!usage}>
        <BotUsage key={sessionId} backendUrl={backendUrl} sessionId={sessionId} active={usage} />
      </div>}
      <div hidden={!!sessionId && usage}>
      <select aria-label="选择助手" className="my-4 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] p-2" value={id}
        onChange={e => setId(e.target.value)}>
        <option value="coding">编程助手</option>
        {bots.map(a => <option key={a.id} value={a.id}>{a.displayName} · @{a.mentionAlias}</option>)}
      </select>
      {id && <HomeBody key={id} url={apiUrl(backendUrl, "/workspaces/" + workspaceId + "/bots/" + id)}
        go={item => { dialog.current?.close(); go(item.sessionId, item.taskId) }} />}
      </div>
    </dialog>
  </>
}

function HomeBody({ url, go }: { url: string; go: (item: Work) => void }) {
  const [home, setHome] = useState<Home | null>(null)
  const [pending, setPending] = useState(true)
  const [note, setNote] = useState("")
  const [error, setError] = useState("")
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    void controlledRequest(fetch, url + "/home", { signal: controller.signal }).then(async response => {
      if (!response.ok) throw new Error()
      const data: Home = await response.json()
      if (!controller.signal.aborted) { setHome(data); setNote(data.memory ?? ""); setPending(data.pending.length > 0) }
    }).catch(() => { if (!controller.signal.aborted) setError("无法加载助手主页，请重新打开。") })
    return () => controller.abort()
  }, [url])
  async function save() {
    setSaving(true)
    setError("")
    try {
      const response = await controlledRequest(fetch, url + "/memory", {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ previous: home?.memory, memory: note }),
      })
      if (!response.ok) { setError(await responseErrorMessage(response, "保存失败")); return }
      const { memory } = await response.json()
      setHome(current => current && { ...current, memory })
      setNote(memory)
    } catch { setError("保存失败，请检查本地服务。") } finally { setSaving(false) }
  }
  const items = home ? pending ? home.pending : home.history : []
  return <>
    {error && <p role="alert" className="text-rose-600">{error}</p>}
    {!home && !error && <p>加载中…</p>}
    {home && <>
      {home.memory !== null && <details className="mb-4 rounded-lg bg-[var(--surface-muted)] p-3">
        <summary className="cursor-pointer font-medium">个人记忆 · {home.memory ? "已保存" : "未设置"}</summary>
        <p className="my-2 text-xs">用于此助手后续执行，可能随指令发送给模型。请勿填写密钥。修改后可能需要新建原生会话。</p>
        <textarea aria-label="个人记忆" rows={3} maxLength={2000} disabled={saving} value={note} onChange={e => setNote(e.target.value)}
          className="w-full rounded border border-[var(--border)] bg-[var(--surface)] p-2" />
        <button type="button" onClick={() => void save()} disabled={saving || home.memory === note}
          className="mt-1 font-medium text-[var(--primary)] disabled:opacity-50">{saving ? "保存中…" : "保存记忆"}</button>
      </details>}
      <div className="flex gap-4 border-b border-[var(--border)] pb-2">
        <button type="button" aria-pressed={pending} className="aria-pressed:text-[var(--primary)]" onClick={() => setPending(true)}>待处理 {home.pending.length}</button>
        <button type="button" aria-pressed={!pending} className="aria-pressed:text-[var(--primary)]" onClick={() => setPending(false)}>会话历史</button>
      </div>
      <p className="my-2 text-xs text-[var(--text-muted)]">最近 50 条未归档会话中的任务，点击定位原会话。</p>
      {!items.length && <p className="py-6 text-center">暂无{pending ? "待处理任务" : "历史任务"}</p>}
      {items.map(item => <button key={item.taskId} type="button" onClick={() => go(item)}
        className="grid w-full gap-1 rounded-lg p-2 text-left hover:bg-[var(--surface-muted)]">
        <span className="truncate text-xs text-[var(--text-muted)]">{item.session} · {states[item.status] ?? item.status}</span>
        <span className="line-clamp-2 break-all">{item.task}</span>
      </button>)}
    </>}
  </>
}
