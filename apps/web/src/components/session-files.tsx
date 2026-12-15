"use client"

import { useEffect, useMemo, useState } from "react"
import { ChevronDown, ChevronRight, Copy, FileCode2, Folder, FolderOpen, RefreshCw, Search } from "lucide-react"
import { listFiles, readFile, type Entry, type FileIndex, type Location, type Source } from "@/lib/session-files-api"
import { actions, button, FileOperation, type Draft } from "./file-operation"

const muted = "text-xs text-[var(--muted-foreground)]"
const roots: Record<string, string> = { "demo-frontend": "apps/demo/src/", "demo-backend": "apps/demo-api/" }
const fileActions = ["edit", "copy", "move", "delete"] as const

type Directory = { folders: Map<string, Directory>; files: Entry[] }
function directory(): Directory { return { folders: new Map(), files: [] } }
function tree(entries: Entry[]) {
  const top = directory()
  for (const entry of entries) {
    let parent = top
    for (const name of entry.path.split("/").slice(0, -1)) {
      const child = parent.folders.get(name) ?? directory()
      parent.folders.set(name, child)
      parent = child
    }
    parent.files.push(entry)
  }
  return top
}

type Navigation = { selected: string; open: (path: string) => void }
function Files({ entries, flat, selected, open }: Navigation & { entries: Entry[]; flat?: boolean }) {
  return entries.map(file => <li key={file.path}>
    <button type="button" aria-pressed={selected === file.path} title={file.path} className={
      "flex w-full items-center gap-1.5 rounded px-1.5 py-1.5 text-left " +
      (selected === file.path ? "bg-[var(--primary-soft)] font-medium text-[var(--primary)]" : "hover:bg-[var(--surface-muted)]")}
      onClick={() => open(file.path)}>
      <FileCode2 size={14} className="shrink-0" aria-hidden />
      <span className={flat ? "break-all" : "truncate"}>{flat ? file.path : file.path.split("/").at(-1)}</span>
      {!file.tracked && <span className="ml-auto shrink-0 text-[10px] text-emerald-700 dark:text-emerald-400">新增</span>}
    </button>
  </li>)
}

function Folders({ node, selected, open, collapsed }: Navigation & { node: Directory; collapsed: boolean }) {
  const [closed, setClosed] = useState<string[]>(() => collapsed ? [...node.folders.keys()] : [])
  return <ul>
    {[...node.folders].map(([name, child]) => {
      const folded = closed.includes(name)
      const Arrow = folded ? ChevronRight : ChevronDown
      const Icon = folded ? Folder : FolderOpen
      return <li key={name}>
        <button type="button" className="flex w-full items-center gap-1 rounded py-1.5 text-left hover:bg-[var(--surface-muted)]"
          aria-expanded={!folded} onClick={() => setClosed(folded ? closed.filter(item => item !== name) : [...closed, name])}>
          <Arrow size={13} aria-hidden /><Icon size={14} className="text-[var(--primary)]" aria-hidden />
          <span className="truncate">{name}</span>
        </button>
        <div hidden={folded} className="ml-2 border-l border-[var(--border-strong)] pl-1">
          <Folders node={child} collapsed={collapsed} selected={selected} open={open} />
        </div>
      </li>
    })}
    <Files entries={node.files} selected={selected} open={open} />
  </ul>
}

function Viewer({ location, entry, index, start }: {
  location: Location; entry: Entry; index: FileIndex; start: (draft: Draft) => void
}) {
  const { backendUrl, sessionId } = location
  const [source, setSource] = useState<Source>()
  const [error, setError] = useState("")
  const [copy, setCopy] = useState("")
  const [find, setFind] = useState("")
  const sourceArtifactId = entry.editable && index.sources[entry.targetId]
  useEffect(() => {
    const controller = new AbortController()
    readFile({ backendUrl, sessionId }, entry.path, controller.signal).then(result => {
      if (controller.signal.aborted) return
      if (result.head !== index.head || result.path !== entry.path) setError("文件或分支已变化，请刷新。")
      else setSource(result)
    }).catch(reason => { if (!controller.signal.aborted) setError(reason.message) })
    return () => controller.abort()
  }, [backendUrl, sessionId, entry.path, index.head])
  const lines = useMemo(() => {
    if (!source || !find) return null
    const needle = find.toLowerCase()
    return source.content.split("\n").flatMap((line, i) => line.toLowerCase().includes(needle) ? [String(i + 1) + "  " + line] : [])
  }, [source, find])
  return <section aria-label="文件预览" className="flex min-h-0 min-w-0 flex-1 flex-col gap-2 p-3">
    <div className="flex flex-wrap items-center gap-2">
      <h4 className="min-w-0 flex-1 break-all font-mono font-semibold">{entry.path}</h4>
      <button type="button" className={button} title="复制相对路径" aria-label="复制相对路径" onClick={async () => {
        try { await navigator.clipboard.writeText(entry.path); setCopy("已复制路径") }
        catch { setCopy("复制失败，请手动选取路径") }
      }}><Copy size={14} aria-hidden /></button>
      {copy && <span role="status">{copy}</span>}
    </div>
    {error ? <p role="alert">{error}</p> : !source ? <p role="status">读取文件中…</p> : <>
      <div className="flex flex-wrap items-center gap-2">
        <p className={muted}>{entry.tracked ? "已跟踪" : "未跟踪"} · {new TextEncoder().encode(source.content).length} B · {source.sha256.slice(0, 10)}</p>
        {sourceArtifactId ? fileActions.map(action => <button key={action} type="button" className={button}
          onClick={() => start({ action, source, sourceArtifactId, head: index.head, base: roots[entry.targetId] ?? "" })}>
          {actions[action]}</button>) : <span className={muted}>{entry.targetId.startsWith("external-session-")
            ? "独立副本 · 同目标 Bot 生成已完成的 Diff 后可编辑"
            : entry.editable ? "只读 · 需要同目标已完成的 Diff" : "只读模板"}</span>}
      </div>
      {source.staticPreview && <details>
        <summary className="cursor-pointer">静态预览</summary>
        <p className={muted}>仅查看 HTML 结构。为避免运行项目代码，已移除脚本、样式和外部资源。</p>
        <iframe title="项目静态预览" sandbox="" referrerPolicy="no-referrer"
          className="mt-1 h-64 w-full rounded border bg-white" srcDoc={source.staticPreview} />
      </details>}
      <div className="flex items-center gap-2">
        <input type="search" aria-label="文件内查找" placeholder="文件内查找" value={find} onChange={e => setFind(e.target.value)}
          className="min-w-0 flex-1 rounded border border-[var(--border-strong)] bg-[var(--surface)] px-2 py-1.5" />
        {lines && <span className={muted}>{lines.length} 行匹配</span>}
      </div>
      <pre aria-label="当前文件内容" tabIndex={0} className="min-h-36 flex-1 overflow-auto rounded-md bg-[var(--surface-muted)] p-3 font-mono leading-5">
        {lines ? lines.join("\n") : source.content || "（空文件）"}
      </pre>
    </>}
  </section>
}

function Explorer({ location }: { location: Location }) {
  const { sessionId, backendUrl } = location
  const [index, setIndex] = useState<FileIndex>()
  const [error, setError] = useState("")
  const [revision, setRevision] = useState(0)
  const [path, setPath] = useState("")
  const [query, setQuery] = useState("")
  const [draft, setDraft] = useState<Draft>()
  const [message, setMessage] = useState("")
  const [collapsed, setCollapsed] = useState(false)
  const [treeKey, setTreeKey] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    listFiles({ backendUrl, sessionId }, controller.signal).then(result => {
      if (!controller.signal.aborted) setIndex(result)
    }).catch(reason => { if (!controller.signal.aborted) setError(reason.message) })
    return () => controller.abort()
  }, [backendUrl, sessionId, revision])
  const folders = useMemo(() => tree(index?.files ?? []), [index])
  const selected = index?.files.find(file => file.path === path)
  function reload(selection: string, notice = "") {
    setMessage(notice)
    setPath(selection)
    setError("")
    setIndex(undefined)
    setRevision(v => v + 1)
  }
  if (draft) return <FileOperation location={location} draft={draft} close={() => setDraft(undefined)}
    applied={next => {
      setDraft(undefined)
      setQuery("")
      reload(next, "用户修改已应用，尚未运行测试或评审。")
    }} />
  const search = query.trim().toLowerCase()
  const matches = index?.files.filter(file => file.path.toLowerCase().includes(search)) ?? []
  return <section aria-label="会话文件" className="@container flex min-h-0 min-w-0 flex-1 flex-col overflow-auto text-xs">
    <header className="flex flex-wrap items-center gap-2 border-b border-[var(--border-strong)] p-3">
      <h3 className="text-sm font-semibold">文件</h3>
      {index && <span className={muted}>{index.branch ?? "HEAD"} · {index.head.slice(0, 8)} · {index.files.length} 个文件</span>}
      <button type="button" className={button + " ml-auto"} disabled={!index && !error} onClick={() => reload(path)}>
        <RefreshCw aria-hidden size={13} className="mr-1 inline" />刷新</button>
      {index && Object.entries(index.sources).map(([target, sourceArtifactId]) =>
        <button key={target} type="button" className={button} onClick={() => setDraft({
          action: "create", sourceArtifactId, head: index.head, base: roots[target] ?? "",
        })}>新建{target.startsWith("external-session-") ? "项目" : target === "demo-frontend" ? "前端" : "后端"}文件</button>)}
    </header>
    {message && <p role="status" className="px-3 pt-2">{message}</p>}
    {index?.files.some(file => file.targetId.startsWith("external-session-")) &&
      <p className={muted + " px-3 pt-2"}>独立项目不会安装依赖或启动项目脚本。打开 HTML 文件可预览静态结构。</p>}
    {error ? <p role="alert" className="p-3">{error}</p> : !index ? <p role="status" className="p-3">正在读取目录…</p> :
      <div className="flex min-h-0 flex-1 flex-col @2xl:flex-row">
        <aside aria-label="文件目录" className="flex max-h-52 min-h-28 shrink-0 flex-col gap-2 border-b border-[var(--border-strong)] p-2 @2xl:max-h-none @2xl:w-56 @2xl:border-r @2xl:border-b-0">
          <label className="flex items-center gap-1 rounded border border-[var(--border-strong)] bg-[var(--surface)] px-2 py-1.5">
            <Search size={14} className="shrink-0" aria-hidden />
            <input type="search" aria-label="搜索文件路径" className="min-w-0 flex-1 bg-transparent" value={query}
              placeholder="搜索文件名或路径" onChange={e => setQuery(e.target.value)} />
          </label>
          <div className="flex items-center justify-between gap-1 px-1">
            <span className={muted}>Demo 工作树</span>
            {!search && <button type="button" className="text-[var(--primary)]" onClick={() => {
              setCollapsed(!collapsed); setTreeKey(v => v + 1)
            }}>{collapsed ? "展开全部" : "折叠全部"}</button>}
          </div>
          <div className="min-h-0 overflow-auto">
            {!matches.length ? <p className="p-2">{search ? "没有匹配文件" : "暂无可查看的源码"}</p> :
              search ? <ul><Files entries={matches} flat selected={path} open={setPath} /></ul> :
              <Folders key={treeKey} node={folders} selected={path} open={setPath} collapsed={collapsed} />}
          </div>
        </aside>
        {selected ? <Viewer key={path} location={location} index={index} entry={selected} start={setDraft} /> :
          <div className="m-auto max-w-sm space-y-2 p-4 text-center leading-5">
            <FolderOpen aria-hidden className="mx-auto text-[var(--primary)]" />
            <p className="font-medium">{path ? "文件已移除或不可用，请重新选择" : "选择文件查看当前内容"}</p>
            <p className={muted}>仅显示允许范围内的 Demo 文本。文件发生变化后请刷新，拥有同目标 Diff 后可提议修改。</p>
          </div>}
      </div>}
  </section>
}

export function SessionFiles(location: Location) {
  return <Explorer key={location.backendUrl + "/" + location.sessionId} location={location} />
}
