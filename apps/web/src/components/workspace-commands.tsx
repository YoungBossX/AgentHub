"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { Command, Search, X } from "lucide-react"
import type { SessionTask, WorkspaceSession } from "@/lib/api"
import { labels, views } from "./workspace-tabs"
import type { WorkspaceView } from "./session-workbench-state"

type Extension = { name: string; first: WorkspaceView; second: WorkspaceView; split: "x" | "y" }
const example: Extension = { name: "开发与审查", first: "files", second: "results", split: "x" }

export function parseExtensions(text: string): Extension[] {
  if (text.length > 4096) throw new Error("清单过长")
  const list = JSON.parse(text)
  const names = new Set()
  if (!Array.isArray(list) || list.length > 12) throw new Error("最多 12 个扩展")
  for (const item of list) {
    if (!item || Object.keys(item).sort().join() !== "first,name,second,split"
      || typeof item.name !== "string" || !item.name.trim() || item.name.length > 32 || names.has(item.name)
      || !views.includes(item.first) || !views.includes(item.second) || item.first === item.second
      || !["x", "y"].includes(item.split)) throw new Error("扩展无效")
    names.add(item.name)
  }
  return list
}

type Props = {
  workspaceId: string; sessions: WorkspaceSession[]; current?: string | null
  tasks?: SessionTask[]; jump?: (id: string) => void
  go: (id: string) => void
  apply?: (layout: Pick<Extension, "first"> & Partial<Extension>) => void
}
const button = "rounded-md px-2 py-1.5 text-xs font-medium hover:bg-[var(--sidebar)]"

export function WorkspaceCommands({ workspaceId, current, sessions, tasks, jump, go, apply }: Props) {
  const [opened, setOpened] = useState(false)
  const [query, setQuery] = useState("")
  const [index, setIndex] = useState(0)
  const [extensions, setExtensions] = useState<Extension[]>([])
  const [editor, setEditor] = useState<string | null>(null)
  const [error, setError] = useState("")
  const [recent, setRecent] = useState("")
  const dialog = useRef<HTMLDialogElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const storage = "agenthub.extensions.v1." + workspaceId
  const last = "agenthub.recent-session.v1." + workspaceId
  useEffect(() => {
    if (current && sessions.some(item => item.id === current && item.workspaceId === workspaceId && !item.archivedAt)) {
      try { localStorage.setItem(last, current) } catch { /* Optional. */ }
    }
  }, [last, current, sessions, workspaceId])

  const open = useCallback(() => {
    try {
      setRecent(localStorage.getItem(last) ?? "")
      setExtensions(parseExtensions(localStorage.getItem(storage) ?? "[]"))
    } catch { setExtensions([]) }
    setOpened(true)
  }, [last, storage])
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k" && !event.isComposing
        && !event.altKey && !document.querySelector("dialog[open]")) {
        event.preventDefault()
        open()
      }
    }
    window.addEventListener("keydown", key)
    return () => window.removeEventListener("keydown", key)
  }, [open])

  useEffect(() => {
    if (!opened) return
    const node = dialog.current!
    node.showModal()
    input.current?.focus()
    return () => node.close()
  }, [opened])

  function close() {
    setOpened(false)
    setIndex(0)
    setQuery("")
    setEditor(null)
    setError("")
  }
  function save() {
    try {
      const parsed = parseExtensions(editor ?? "")
      localStorage.setItem(storage, JSON.stringify(parsed))
      setExtensions(parsed)
      setEditor(null)
      setError("")
      setQuery("")
      setIndex(0)
      requestAnimationFrame(() => input.current?.focus())
    } catch {
      setError("请检查 JSON、视图名称、重复名称和浏览器存储权限。最多保存 12 个双栏布局。")
    }
  }

  const trigger = <button type="button" aria-label="命令面板" title="命令面板 (Ctrl+K)"
    className="rounded-md p-2 text-[var(--text-muted)] hover:bg-[var(--sidebar)]" onClick={open}><Command size={16} /></button>
  if (!opened) return trigger
  const entries: { title: string; hint: string; run: () => void }[] = []
  if (apply) {
    entries.push(...views.map(first => ({ title: labels[first], hint: "打开标签", run: () => apply({ first }) })))
    for (const extension of extensions) entries.push({
      title: extension.name, hint: labels[extension.first] + " · " + labels[extension.second], run: () => apply(extension),
    })
  }
  const allowed = sessions.filter(item => item.workspaceId === workspaceId)
  for (const session of allowed) {
    const lastUsed = recent === session.id && !current && !session.archivedAt
    const hint = [lastUsed ? "继续上次工作" : session.archivedAt ? "已归档" : "会话",
      session.boundBranch, session.activeFrontendTargetId, session.activeBackendTargetId].filter(Boolean).join(" · ")
    const entry = { title: session.title, hint, run: () => go(session.id) }
    if (lastUsed) entries.unshift(entry)
    else entries.push(entry)
  }
  if (jump) for (const task of tasks ?? []) {
    if (task.sessionId === current) entries.push({ title: task.title, hint: "定位任务", run: () => jump(task.id) })
  }
  const matches = entries.filter(entry => (entry.title + " " + entry.hint).toLowerCase().includes(query.trim().toLowerCase()))
  const highlighted = Math.min(index, matches.length - 1)
  function select(i: number) {
    if (matches[i]) { close(); matches[i].run() }
  }
  return <>{trigger}
    <dialog ref={dialog} aria-label="工作台命令" className="fixed inset-x-0 top-[10dvh] mx-auto w-[min(34rem,92vw)] rounded-xl border border-[var(--border)] bg-[var(--surface)] text-[var(--foreground)] shadow-2xl backdrop:bg-black/30"
      onCancel={event => { event.preventDefault(); close() }}>
      <div className="flex items-center gap-2 border-b border-[var(--border)] p-3">
        <Search size={16} />
        {editor === null ? <input type="search" ref={input} aria-label="搜索命令、会话和任务" placeholder="搜索命令、项目、会话或任务"
          className="min-w-0 flex-1 bg-transparent text-sm outline-none" value={query}
          onChange={event => { setQuery(event.target.value); setIndex(0) }}
          onKeyDown={event => {
            if (event.nativeEvent.isComposing) return
            if (event.key === "Enter") { event.preventDefault(); select(highlighted) }
            else if (["ArrowUp", "ArrowDown"].includes(event.key) && matches.length) {
              event.preventDefault()
              const next = (highlighted + (event.key === "ArrowUp" ? -1 : 1) + matches.length) % matches.length
              setIndex(next)
              dialog.current?.querySelector<HTMLElement>('[data-row="' + next + '"]')?.scrollIntoView?.({ block: "nearest" })
            }
          }} /> : <strong className="flex-1 text-sm">布局扩展</strong>}
        <button type="button" className={button} aria-label="关闭命令面板" onClick={close}><X size={15} /></button>
      </div>
      {editor === null ? <>
        <div className="max-h-[44dvh] overflow-y-auto p-2">
          {!matches.length && <p className="p-3 text-sm text-[var(--text-muted)]">未找到匹配项</p>}
          {matches.map(({ title, hint }, i) => <button type="button" data-row={i} key={i} onClick={() => select(i)}
            className={"flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-left text-sm hover:bg-[var(--sidebar)] " + (highlighted === i ? "bg-[var(--sidebar)]" : "")}>
            <span className="truncate">{title}</span><span className="max-w-[55%] truncate text-xs text-[var(--text-muted)]">{hint}</span>
          </button>)}
        </div>
        <footer className="flex items-center justify-between border-t border-[var(--border)] px-4 py-2 text-xs text-[var(--text-muted)]">
          ↑↓ 选择 · 回车打开 · Esc 关闭
          {apply && <button type="button" className={button} onClick={() => setEditor(JSON.stringify(extensions.length ? extensions : [example], null, 2))}>布局扩展</button>}
        </footer>
      </> : <div className="space-y-3 p-4 text-xs">
        <p>可粘贴或复制本地 JSON 清单。仅保存到此浏览器。使用 x 左右分屏，y 上下分屏。保存 [] 可清空。</p>
        <p>{views.map(v => labels[v] + " " + v).join(" · ")}</p>
        <textarea aria-label="扩展清单" className="h-40 w-full rounded-md border border-[var(--border)] p-2 font-mono" value={editor} onChange={event => setEditor(event.target.value)} />
        {error && <p role="alert">{error}</p>}
        <button type="button" className={button} onClick={() => { setEditor(null); setError("") }}>取消</button>
        <button type="button" className="rounded-md bg-[var(--primary)] px-3 py-2 text-[var(--primary-foreground)]" onClick={save}>保存扩展</button>
      </div>}
    </dialog>
  </>
}
