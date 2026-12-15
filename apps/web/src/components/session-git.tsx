"use client"

import { useEffect, useRef, useState } from "react"
import { GitBranch, GitCommitHorizontal, RefreshCw } from "lucide-react"
import { SessionCommitMessage } from "./session-commit-message"
import { SessionMerge } from "./session-merge"
import { SessionRemote } from "./session-remote"
import { apiUrl, controlledRequest, responseErrorMessage } from "@/lib/api-core"

type Change = { path: string; index: string; worktree: string; stagedDiff: string; workingDiff: string }
type Commit = { oid: string; parents: string[]; subject: string }
type Snapshot = {
  project?: { base: string; source: string }
  revision: string; head: string; branch: string | null; branches: Record<string, string>
  history: Commit[]; files: Change[]; hidden: number; blockedIndex: boolean; remotes?: Record<string, string>
}
type Operation = { action: "stage" | "unstage" | "commit" | "create" | "switch"; value: string }
const button = "inline-flex shrink-0 items-center gap-1 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3 py-1.5 text-xs font-medium hover:border-[var(--primary)] disabled:opacity-45"
const primary = "inline-flex items-center gap-1 rounded-md bg-[var(--primary)] px-3 py-1.5 text-xs font-medium text-white disabled:opacity-45"
const input = "min-w-0 flex-1 rounded-md border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5 text-sm"
const card = "min-w-0 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4"
const labels: Record<string, string> = { A: "新增", "?": "未跟踪", M: "修改", D: "删除", T: "类型变更" }

function FileList({ files, staged, run }: { files: Change[]; staged: boolean; run: (op: Operation) => void }) {
  if (!files.length) return null
  return <div className="space-y-1">
    <h3 className="text-xs font-semibold text-[var(--text-muted)]">{staged ? "已暂存" : "工作区"} · {files.length}</h3>
    {files.map(file => {
      const patch = staged ? file.stagedDiff : file.workingDiff
      return <div key={file.path} className="flex items-start gap-2 border-b border-[var(--border)] py-2">
        <details className="min-w-0 flex-1">
          <summary className="cursor-pointer break-all py-1.5 font-mono text-xs">
            <span className="mr-2 font-sans text-[var(--text-muted)]">{labels[staged ? file.index : file.worktree]}</span>{file.path}
          </summary>
          <pre className="max-h-72 overflow-auto rounded-md bg-[var(--surface-muted)] p-2 text-xs leading-5">{patch
            ? patch.split("\n").map((line, i) => <span key={i} className={line.startsWith("+") ? "text-emerald-600" : line.startsWith("-") ? "text-rose-500" : ""}>{line}{"\n"}</span>)
            : "无文本行差异，请检查空文件或权限变更。"}</pre>
        </details>
        <button className={button} onClick={() => run({ action: staged ? "unstage" : "stage", value: file.path })}>
          {staged ? "撤销暂存" : "暂存"}
        </button>
      </div>
    })}
  </div>
}

function History({ snapshot }: { snapshot: Snapshot }) {
  const { history, head, branches } = snapshot
  const lanes: (string | null)[] = []
  const points = history.map(commit => {
    let lane = lanes.indexOf(commit.oid)
    if (lane === -1) lane = lanes.indexOf(null)
    if (lane === -1) lane = lanes.length
    lanes[lane] = null
    for (const parent of commit.parents) {
      if (lanes.includes(parent)) continue
      const free = lanes.indexOf(null)
      lanes[free === -1 ? lanes.length : free] = parent
    }
    return lane * 14 + 7
  })
  return <section className={card}>
    <h3 className="mb-2 text-sm font-semibold">提交历史 <span className="text-xs font-normal text-[var(--text-muted)]">· 最近 {history.length} 条</span></h3>
    <div className="flex gap-2">
      <svg aria-hidden="true" className="shrink-0 text-[var(--primary)]" width={lanes.length * 14} height={history.length * 32}>
        {history.map((c, i) => c.parents.map(parent => {
          const j = history.findIndex(row => row.oid === parent)
          if (j < 0) return null
          const y = i * 32 + 16, end = j * 32 + 16
          return <path key={c.oid + parent} stroke="currentColor" opacity=".5" fill="none"
            d={["M", points[i], y, "C", points[i], y + 16, points[j], y + 16, points[j], end].join(" ")} />
        }))}
        {points.map((x, i) => <circle key={history[i].oid} cx={x} cy={i * 32 + 16} r={history[i].oid === head ? 5 : 3} fill="currentColor" />)}
      </svg>
      <ol className="min-w-0 flex-1">{history.map(c => <li key={c.oid} className="flex h-8 items-center gap-2 text-xs">
        <code title={c.oid} className="text-[var(--text-muted)]">{c.oid.slice(0, 8)}</code>
        {head === c.oid && <strong className="text-[var(--primary)]">HEAD</strong>}
        {Object.keys(branches).filter(name => branches[name] === c.oid).map(name =>
          <span className="max-w-24 truncate rounded bg-[var(--surface-muted)] px-1" key={name} title={name}>{name}</span>)}
        <span className="truncate" title={c.subject}>{c.subject}</span>
      </li>)}</ol>
    </div>
  </section>
}

async function read(url: string, signal: AbortSignal) {
  const response = await fetch(url, { signal, cache: "no-store" })
  if (!response.ok) throw new Error(await responseErrorMessage(response, "无法读取 Git 状态。"))
  return await response.json() as Snapshot
}

export function SessionGit({ backendUrl, sessionId, archived = false }: {
  backendUrl: string; sessionId: string; archived?: boolean
}) {
  const url = apiUrl(backendUrl, "/sessions/" + encodeURIComponent(sessionId) + "/git")
  const [state, setState] = useState<Snapshot>()
  const [busy, setBusy] = useState(true)
  const [mergeLocked, setMergeLocked] = useState(false)
  const [remoteBusy, setRemoteBusy] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [name, setName] = useState("")
  const [draft, setDraft] = useState({ text: "", revision: "" })
  const message = !draft.revision || draft.revision === state?.revision ? draft.text : ""
  const setMessage = (text: string, revision = "") => setDraft({ text, revision })
  const messageInput = useRef<HTMLInputElement>(null)
  const [pending, setPending] = useState<Operation>()
  const active = useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    active.current = controller
    read(url, controller.signal).then(data => {
      if (!controller.signal.aborted) setState(data)
    }).catch(e => {
      if (!controller.signal.aborted) setError(e.message)
    }).finally(() => { if (!controller.signal.aborted) setBusy(false) })
    return () => active.current?.abort()
  }, [url])

  async function run(op?: Operation) {
    if (busy || remoteBusy || (op && (!state || archived))) return
    const controller = new AbortController()
    active.current?.abort()
    const { signal } = controller
    active.current = controller
    setBusy(true)
    setPending(undefined)
    setNotice("")
    setError("")
    try {
      if (op) {
        const response = await controlledRequest(fetch, url, {
          method: "POST", signal, headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...op, confirm: true, revision: state?.revision }),
        })
        if (!response.ok) throw new Error(await responseErrorMessage(response, "操作未完成，请刷新后核对。"))
        if (op.action === "commit") { setMessage(""); setNotice("已提交到会话本地分支。") }
        if (op.action === "create") setName("")
      }
      const data = await read(url, signal)
      if (!signal.aborted) setState(data)
    } catch (e) {
      if (!signal.aborted) setError(e instanceof Error ? e.message : "请刷新后核对本地状态。")
    } finally {
      if (!signal.aborted) setBusy(false)
    }
  }

  async function exportPatch() {
    if (!state?.project || busy) return
    const controller = new AbortController()
    active.current?.abort()
    active.current = controller
    const { signal } = controller
    setBusy(true)
    setNotice("")
    try {
      const path = "/sessions/" + encodeURIComponent(sessionId) + "/project-patch"
      const response = await controlledRequest(fetch, apiUrl(backendUrl, path), {
        method: "POST", signal, headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ head: state.head }),
      })
      if (!response.ok) throw new Error(await responseErrorMessage(response, "无法导出补丁。"))
      const blob = await response.blob()
      if (signal.aborted) return
      const link = document.createElement("a")
      link.href = URL.createObjectURL(blob)
      link.download = "project-" + state.head.slice(0, 12) + ".patch"
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 1000)
      setNotice("已请求下载补丁。请先在原项目的干净副本中运行 git apply --check 核对。")
    } catch (e) {
      if (!signal.aborted) setError(e instanceof Error ? e.message : "无法导出补丁。")
    } finally {
      if (!signal.aborted) setBusy(false)
    }
  }

  const staged = state?.files.filter(file => file.index) ?? []
  const working = state?.files.filter(file => file.worktree) ?? []
  const clean = state && !state.files.length && !state.hidden
  return <section className="mx-auto max-w-3xl space-y-4 text-sm" aria-label="会话 Git" aria-busy={busy}>
    <div className="flex items-center gap-2">
      <GitBranch size={18} /><h2 className="font-semibold">会话 Git</h2>
      <span className="text-xs text-[var(--text-muted)]">{state?.project ? "独立项目" : "内置 Demo"} · 会话分支</span>
      <button className={button + " ml-auto"} disabled={busy || remoteBusy || mergeLocked} onClick={() => run()}><RefreshCw size={13} />{busy ? "读取中…" : "刷新"}</button>
    </div>
    {error && <p role="alert" className="text-rose-600">{error} 请刷新后再操作。</p>}
    {notice && <p role="status">{notice}</p>}
    {archived && <p>已归档会话仅可查看。</p>}
    {state && <>
      {state.project && <div className={card + " space-y-2 text-xs leading-5"}>
        <p>原项目版本 <code title={state.project.source}>{state.project.source.slice(0, 12)}</code> · 只导出当前分支相对初始快照已提交的改动。独立仓库不共享原项目历史，不提供远端推送或自动合并。</p>
        <button className={button} disabled={busy || !!pending || !!error || state.head === state.project.base}
          onClick={exportPatch}>导出已提交补丁</button>
      </div>}
      <fieldset className="min-w-0 space-y-4" disabled={busy || remoteBusy || mergeLocked || archived || !!error || !!pending}>
        <div className={card + " space-y-3"}>
          <div className="flex flex-wrap items-center gap-2">
            <strong className="break-all">{state.branch ?? "分离 HEAD"}</strong><code className="text-xs">{state.head.slice(0, 8)}</code>
            {state.branch && Object.keys(state.branches).length > 1 && <select aria-label="切换分支" className={input}
              value={state.branch} disabled={!clean} onChange={e => setPending({ action: "switch", value: e.target.value })}>
              {Object.keys(state.branches).map(branch => <option key={branch}>{branch}</option>)}
            </select>}
          </div>
          <p className="text-xs text-[var(--text-muted)]">{state.branch
            ? "仅列出本会话分支。工作区和暂存区均干净时可切换。"
            : "请先从当前版本创建会话分支，已有改动会随分支保留。"}</p>
          <div className="flex gap-2">
            <input className={input} aria-label="新分支名称" placeholder="新分支名称，如 login-form" maxLength={40} value={name} onChange={e => setName(e.target.value)} />
            <button className={button} disabled={!/^[a-z][a-z0-9_-]{0,39}$/.test(name) || Object.hasOwn(state.branches, name)}
              onClick={() => setPending({ action: "create", value: name })}>新建分支</button>
          </div>
          {name && !/^[a-z][a-z0-9_-]{0,39}$/.test(name) && <p className="text-xs">用小写字母开头，仅含小写字母、数字、短横线和下划线。</p>}
        </div>
        <div className={card + " space-y-4"}>
          {clean && <p className="text-[var(--text-muted)]">工作区干净，没有待提交的改动。</p>}
          {!!state.hidden && <p>有 {state.hidden} 项超出范围或无法安全显示。{state.blockedIndex && "暂存区包含未显示的文件，已阻止提交。"}</p>}
          <FileList files={working} staged={false} run={run} />
          <FileList files={staged} staged run={run} />
          {!!staged.length && <>
            <div className="flex flex-wrap gap-2">
              <input ref={messageInput} className={input} aria-label="提交说明" placeholder="说明本次修改" maxLength={160} value={message} onChange={e => setMessage(e.target.value)} />
              <button className={button} onClick={() => setMessage("更新 " + staged[0].path.split("/").pop() + (staged.length > 1 ? " 等 " + staged.length + " 个文件" : ""))}>按文件名填写</button>
            </div>
            {!state.project && !busy && !error && !pending && !archived && state.branch && !state.blockedIndex &&
              <SessionCommitMessage key={state.revision} url={url} revision={state.revision}
                onAdopt={text => { setMessage(text, state.revision); messageInput.current?.focus() }} />}
            <button className={primary} disabled={!state.branch || state.blockedIndex || !message.trim()}
              onClick={() => setPending({ action: "commit", value: message.trim() })}><GitCommitHorizontal size={15} />提交到本地 · {staged.length}</button>
          </>}
        </div>
      </fieldset>
      {pending && <div role="group" aria-label="确认 Git 操作" className={card + " sticky bottom-0 max-h-72 space-y-2 overflow-auto break-all shadow-lg"}>
        {pending.action === "commit" ? <>
          <strong>确认将以下暂存版本提交到 {state.branch}</strong>
          <p>{pending.value}</p>
          <ul className="font-mono text-xs">{staged.map(file => <li key={file.path}>{file.path}</li>)}</ul>
          <p className="text-xs">未暂存的改动将保留。提交作者为 AgentHub User，不推送到远程。</p>
        </> : <p>{pending.action === "create" ? "从当前版本创建并切换到 " : "切换分支并更新工作区文件至 "}{pending.value}</p>}
        <div className="flex gap-2">
          <button className={primary} disabled={archived || busy} onClick={() => run(pending)}>确认操作</button>
          <button className={button} onClick={() => setPending(undefined)}>取消</button>
        </div>
      </div>}
      {!state.project && !busy && !error && !pending && !archived && state.branch && clean && <SessionMerge
        key={"merge-" + state.revision} url={url} branch={state.branch} branches={Object.keys(state.branches)}
        remotes={state.remotes ?? {}} revision={state.revision} disabled={remoteBusy} onLock={setMergeLocked}
        onApplied={async head => { await run(); setNotice("已在本地合并至 " + head.slice(0, 12) + "，未推送。") }} />}
      {!state.project && !busy && !mergeLocked && !error && !pending && !archived && state.remotes && <SessionRemote
        key={"push-" + state.revision} url={url} remotes={state.remotes} revision={state.revision} head={state.head}
        ready={!!state.branch && !!clean} onBusy={setRemoteBusy} />}
      <History snapshot={state} />
    </>}
  </section>
}
