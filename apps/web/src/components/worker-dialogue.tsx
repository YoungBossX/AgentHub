"use client"

import { useEffect, useRef, useState } from "react"
import { apiUrl, controlledRequest, responseErrorMessage } from "@/lib/api-core"

type Member = { id: string; alias: string; title: string; runId: string | null; state: string; writer: boolean; parallel?: boolean; parentId?: string; purpose?: string }
type Inbox = {
  revision: number; stopped: boolean; tasks: Member[]
  waiting: Record<string, { kind: "question" | "child" | "ready"; runId: string; childId?: string }>
  messages: { kind: string; from: string; to: string | null; text: string; deliveredRunId?: string }[]
}
const actions = new Map(Object.entries({ ask: "提问", delegate: "委派", send: "留言", reply: "回复", answer: "答复", instruct: "补充", stop: "停止" }))

export function WorkerDialogue({ backendUrl, sessionId, groupId, title, onChange, fetcher = fetch }: {
  backendUrl: string; sessionId: string; groupId: string; title: string; onChange: () => void; fetcher?: typeof fetch
}) {
  const path = apiUrl(backendUrl, "/sessions/" + encodeURIComponent(sessionId) + "/groups/" + encodeURIComponent(groupId) + "/dialogue")
  const [data, setData] = useState<Inbox>()
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const [confirmStop, setConfirmStop] = useState(false)
  const refresh = useRef(onChange)
  useEffect(() => { refresh.current = onChange }, [onChange])
  const done = Boolean(data?.stopped || data?.tasks.every(t => t.state === "completed"))
  useEffect(() => {
    if (busy || done) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function load() {
      try {
        const res = await fetcher(path, { cache: "no-store", signal: controller.signal })
        if (!res.ok) throw new Error()
        const next: Inbox = await res.json()
        if (!controller.signal.aborted) {
          setData(next)
          setError(prev => prev === "协作记录加载失败，正在重试。" ? "" : prev)
        }
      } catch {
        if (!controller.signal.aborted) setError("协作记录加载失败，正在重试。")
      }
      if (!controller.signal.aborted) timer = setTimeout(load, 3000)
    }
    void load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [path, fetcher, busy, done])

  async function submit(kind: "answer" | "instruct" | "stop", task?: Member, key = "") {
    if (!data || busy) return
    setBusy(true)
    setError("")
    try {
      const body = { revision: data.revision, kind, taskId: task?.id, runId: task?.runId, text: drafts[key]?.trim() }
      const res = await controlledRequest(fetcher, path, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      })
      if (!res.ok) throw new Error(await responseErrorMessage(res, "操作未生效，请刷新后重试。"))
      setData(await res.json())
      setDrafts(prev => ({ ...prev, [key]: "" }))
      setConfirmStop(false)
      refresh.current()
    } catch (e) { setError(e instanceof Error ? e.message : "操作失败，请重试。") }
    finally { setBusy(false) }
  }

  const name = (id: string) => id === "user" ? "你" : "@" + data?.tasks.find(t => t.id === id)?.alias
  return <section aria-label="动态协作" className="mx-auto mb-3 grid max-w-3xl gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3 text-xs">
    <div className="flex items-center gap-3">
      <strong className="shrink-0">动态协作</strong>
      <span className="min-w-0 flex-1 truncate">{title}</span>
      {done ? <span>{data?.stopped ? "已停止派发" : "已完成"}</span> : data && <button type="button"
        className="shrink-0 text-rose-700" disabled={busy} onClick={() => setConfirmStop(true)}>停止本组</button>}
    </div>
    {confirmStop && !done && <div className="flex flex-wrap gap-3">
      将中断运行并停止后续任务，保留已有文件改动。
      <button type="button" disabled={busy} onClick={() => submit("stop")}>确认停止</button>
      <button type="button" onClick={() => setConfirmStop(false)}>取消</button>
    </div>}
    {data && data.messages.length > 0 && <details open={!done}>
      <summary className="cursor-pointer text-slate-500">协作记录 · {data.messages.length}</summary>
      <ol className="mt-2 grid max-h-60 gap-2 overflow-auto">
        {data.messages.map((m, i) => <li key={i} className="break-words rounded-md bg-[var(--surface-muted)] p-2">
          <strong>{name(m.from)} {actions.get(m.kind)} {m.to ? name(m.to) : ""}</strong>
          {m.to && m.to !== "user" && <span className="ml-2 text-slate-500">{m.deliveredRunId ? "已装入执行轮次" : data.stopped ? "已取消" : "已排队"}</span>}
          <p className="mt-1 whitespace-pre-wrap">{m.text}</p>
        </li>)}
      </ol>
    </details>}
    {!done && data?.tasks.map(task => {
      const wait = data.waiting[task.id]
      const label = name(task.id) + (task.parentId ? " · " + task.title : "")
      if (wait?.kind === "child") return <p key={task.id}>{label} 等待 {name(wait.childId!)} 完成子任务</p>
      if (wait?.kind === "ready") return <p key={task.id}>{label} 已收到回复，等待恢复</p>
      const answer = wait?.kind === "question"
      if (!task.writer || (!answer && task.runId && (task.parallel || task.parentId && task.purpose !== "instruct" ||
        !["queued", "streaming", "applying_changes"].includes(task.state)))) return null
      const key = [task.id, answer ? wait.runId : "instruct"].join("/")
      const value = drafts[key] ?? ""
      const question = answer ? [...data.messages].reverse().find(m => m.kind === "ask" && m.from === task.id && m.to === "user") : null
      return <form key={key} className="grid gap-1" onSubmit={e => { e.preventDefault(); void submit(answer ? "answer" : "instruct", task, key) }}>
        <label htmlFor={key} className="break-words font-medium">{label}{question ? " 等待答复 · " + question.text : ""}</label>
        <div className="flex gap-2"><input id={key} value={value} disabled={busy} maxLength={1200}
          onChange={e => setDrafts({ ...drafts, [key]: e.target.value })}
          placeholder={answer ? "输入答复，继续此任务" : task.runId ? "在当前任务完成后追加一轮修改" : "为该任务补充指令"}
          className="min-w-0 flex-1 rounded-md border border-[var(--border)] px-2 py-1.5" />
          <button type="submit" className="text-[var(--primary)] disabled:opacity-50" disabled={busy || !value.trim()}>{answer ? "答复并继续" : "追加指令"}</button>
        </div>
      </form>
    })}
    {error && <p role="alert" className="text-rose-700">{error}</p>}
  </section>
}
