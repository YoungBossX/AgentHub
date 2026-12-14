"use client"

import { Bell, X } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { apiUrl } from "@/lib/api-core"
import { LocalTime } from "./local-time"

type Item = { id: string; sessionId: string; session: string; taskId: string; title: string; group: string; state: string; updatedAt: string }
const labels: Record<string, string> = {
  waiting_approval: "等待审批", pending_review: "计划待审", clarification_needed: "待澄清", collaboration: "协作暂停",
  blocked: "受阻", failed: "失败", retryable: "可重试", fallback_available: "可兜底", interrupted: "中断",
  completed: "已完成", cancelled: "已取消", rejected: "已拒绝",
}

export function WorkspaceActivity({ backendUrl, workspaceId, go }: {
  backendUrl: string; workspaceId: string; go: (session: string, task: string) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [items, setItems] = useState<Item[]>([])
  const [error, setError] = useState(false)
  const [loading, setLoading] = useState(true)
  const [revision, refresh] = useState(0)
  const [tab, select] = useState("pending")
  const [read, setRead] = useState<string[]>([])
  const key = "agenthub.activity." + backendUrl + "/" + workspaceId
  useEffect(() => {
    const controller = new AbortController()
    let timer: number
    let busy = false
    async function load() {
      if (busy || document.hidden || controller.signal.aborted) return
      window.clearTimeout(timer)
      busy = true
      try {
        const response = await fetch(apiUrl(backendUrl, "/workspaces/" + encodeURIComponent(workspaceId) + "/activity"),
          { cache: "no-store", signal: controller.signal })
        if (!response.ok) throw Error()
        const data = await response.json()
        if (data.workspaceId !== workspaceId || !Array.isArray(data.items)) throw Error()
        if (!controller.signal.aborted) {
          setItems(data.items)
          setError(false)
          try {
            const ids = JSON.parse(localStorage.getItem(key) ?? "[]")
            if (Array.isArray(ids)) setRead(ids)
          } catch { /* Storage is optional. */ }
        }
      } catch { if (!controller.signal.aborted) setError(true) }
      finally {
        busy = false
        if (!controller.signal.aborted) {
          setLoading(false)
          timer = window.setTimeout(load, 20000)
        }
      }
    }
    void load()
    document.addEventListener("visibilitychange", load)
    return () => { controller.abort(); window.clearTimeout(timer); document.removeEventListener("visibilitychange", load) }
  }, [key, workspaceId, backendUrl, revision])
  const unread = items.filter(item => !read.includes(item.id))
  const pending = items.filter(item => item.group === "pending")
  const visible = tab === "unread" ? unread : items.filter(item => item.group === tab)
  function mark(entries: Item[]) {
    const next = Array.from(new Set([...entries.map(item => item.id), ...read])).slice(0, 500)
    setRead(next)
    try { localStorage.setItem(key, JSON.stringify(next)) } catch { /* Keep read marks in memory. */ }
  }
  return <>
    <button type="button" aria-label={"通知与待办，" + unread.length + " 条未读"} title="通知与待办"
      className="relative rounded-lg p-2" onClick={() => {
        select(pending.length ? "pending" : "recent")
        dialog.current?.showModal()
        refresh(n => n + 1)
      }}>
      <Bell size={17} aria-hidden />
      {!!unread.length && <span className="absolute -right-1 -top-1 rounded-full bg-[var(--primary)] px-1 text-[10px] text-[var(--primary-foreground)]">{unread.length}</span>}
    </button>
    <dialog ref={dialog} aria-label="通知与待办" className="m-auto max-h-[80dvh] w-[min(92vw,32rem)] overflow-auto rounded-xl bg-[var(--surface)] p-4 text-[var(--foreground)] shadow-lg backdrop:bg-black/30">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">跨会话通知与待办</h2>
        <button type="button" aria-label="关闭通知" onClick={() => dialog.current?.close()}><X size={17} /></button>
      </div>
      <div className="my-3 flex flex-wrap gap-2 text-xs">
        {[["pending", "待处理 " + pending.length], ["recent", "最近结果"], ["unread", "未读 " + unread.length]].map(([value, title]) =>
          <button key={value} type="button" className="rounded p-1.5 aria-pressed:bg-[var(--primary-soft)]" aria-pressed={tab === value} onClick={() => select(value)}>{title}</button>)}
        <button className="ml-auto" type="button" disabled={!unread.length} onClick={() => mark(unread)}>全部标为已读</button>
        <button type="button" onClick={() => refresh(n => n + 1)}>刷新通知</button>
      </div>
      {error && <p className="text-xs text-amber-700">通知暂未更新，请刷新重试。</p>}
      {!error && !visible.length && <p className="p-4 text-sm">{loading ? "正在加载…" : "暂无记录"}</p>}
      {visible.map(item => <button type="button" key={item.id} className="block w-full space-y-1 border-t border-[var(--border)] py-3 text-left text-xs" onClick={() => {
        mark([item]); dialog.current?.close(); go(item.sessionId, item.taskId)
      }}>
        <span className="flex flex-wrap justify-between gap-2 text-[var(--muted-foreground)]">
          <span className="break-all">{read.includes(item.id) ? "" : "● "}{item.session}</span><LocalTime value={item.updatedAt} />
        </span>
        <span className="block break-all text-sm"><strong className="mr-2 text-[var(--primary)]">{labels[item.state]}</strong>{item.title}</span>
      </button>)}
      <p className="mt-2 text-xs text-[var(--muted-foreground)]">每类最多 100 项。已读标记保存在本机，不会处理任务。</p>
    </dialog>
  </>
}
