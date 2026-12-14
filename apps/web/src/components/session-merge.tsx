"use client"

import { useEffect, useRef, useState } from "react"
import { GitMerge } from "lucide-react"
import { controlledRequest, responseErrorMessage } from "@/lib/api-core"
import { ReviewedCommits, type Outgoing, type PublishedFile } from "./session-remote"

type Conflict = { path: string; ours: string | null; theirs: string | null; base: string | null }
type Decision = { choice: "ours" | "theirs" | "manual"; text?: string }
type Preview = {
  status: "current" | "advance" | "merge"; ticket?: string; head: string; tip: string
  branch: string; source: string; changes: PublishedFile[]; conflicts: Conflict[]; incoming: Outgoing[]
}
const small = "text-xs leading-5 text-[var(--text-muted)]"
const button = "rounded-md border border-[var(--border)] px-3 py-1.5 text-xs font-medium disabled:opacity-45"
const code = "max-h-60 overflow-auto rounded bg-[var(--surface-muted)] p-2 font-mono text-xs leading-5"

function hasMarkers(value?: string) {
  return !!value && /^(?:<{7}|={7}|>{7}|\|{7})(?:\s|$)/m.test(value)
}

function ResolveFile({ conflict, decision, choose }: {
  conflict: Conflict; decision?: Decision; choose: (value: Decision) => void
}) {
  const { path, ours, theirs, base } = conflict
  return <fieldset className="min-w-0 space-y-2 rounded-lg border border-amber-500/50 p-3">
    <legend className="break-all px-1 font-mono text-xs">{path}</legend>
    <details className="text-xs">
      <summary className="cursor-pointer">共同版本</summary>
      <pre className={code}>{base ?? "此版本无该文件"}</pre>
    </details>
    <div className="grid min-w-0 gap-2 md:grid-cols-2">
      {(["ours", "theirs"] as const).map(choice => {
        const text = choice === "ours" ? ours : theirs
        const label = choice === "ours" ? "保留本地" : "采用来源"
        return <div className="min-w-0 space-y-1" key={choice}>
          <label className="flex items-center gap-1.5 text-xs">
            <input type="radio" name={path} checked={decision?.choice === choice} onChange={() => choose({ choice })} />
            {label}{text === null ? "（删除文件）" : ""}
          </label>
          <pre className={code}>{text === null ? "文件已删除" : text || "空文件"}</pre>
        </div>
      })}
    </div>
    <label className="flex items-center gap-1.5 text-xs">
      <input type="radio" name={path} checked={decision?.choice === "manual"}
        onChange={() => choose({ choice: "manual", text: ours ?? theirs ?? "" })} />
      手工编辑完整文件
    </label>
    {decision?.choice === "manual" && <textarea spellCheck={false} aria-label={"合并结果 " + path}
      className={code + " min-h-40 w-full border border-[var(--border)]"} value={decision.text}
      onChange={e => choose({ choice: "manual", text: e.target.value })} />}
    {decision?.choice === "manual" && hasMarkers(decision.text) &&
      <p className="text-xs text-rose-600">请先移除冲突标记。</p>}
  </fieldset>
}

export function SessionMerge({ url, revision, branch, branches, remotes, disabled, onLock, onApplied }: {
  url: string; revision: string; branch: string; branches: string[]; remotes: Record<string, string>
  disabled: boolean; onLock: (locked: boolean) => void; onApplied: (head: string) => void
}) {
  const sources = [
    ...branches.filter(name => name !== branch).map(name => ({ value: "local/" + name, label: "本地 · " + name, source: name })),
    ...Object.entries(remotes).map(([remote, repository]) => ({
      value: "remote/" + remote, label: remote + " · " + repository + " · " + branch, remote, repository,
    })),
  ]
  const [selected, setSelected] = useState(sources[0]?.value)
  const source = sources.find(item => item.value === selected)
  const [plan, setPlan] = useState<Preview>()
  const [decisions, setDecisions] = useState<Record<string, Decision>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const active = useRef<AbortController | null>(null)

  useEffect(() => () => { active.current?.abort(); onLock(false) }, [onLock])
  if (!source) return null
  const input = "remote" in source ? { remote: source.remote, repository: source.repository } : { source: source.source }
  const remaining = plan?.conflicts?.filter(item => !decisions[item.path] || hasMarkers(decisions[item.path].text)).length ?? 0

  function cancel() {
    setPlan(undefined)
    setDecisions({})
    setError("")
    onLock(false)
  }

  async function perform(apply: boolean) {
    if (active.current || disabled || (apply && (!plan?.ticket || remaining))) return
    const controller = new AbortController()
    active.current = controller
    setBusy(true)
    if (!apply) setDecisions({})
    setError("")
    onLock(true)
    const fallback = apply ? "未能核对合并结果，请刷新工作区。" : "无法获取合并预览。"
    try {
      const response = await controlledRequest(fetch, url + "/merge", {
        method: "POST", signal: controller.signal, cache: "no-store", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...input, revision, confirm: true,
          ...(apply ? { action: "apply", ticket: plan?.ticket, decisions } : { action: "preview" }) }),
      })
      if (!response.ok) throw new Error(await responseErrorMessage(response, fallback))
      const data = await response.json()
      if (controller.signal.aborted) return
      if (apply) {
        if (data.status !== "applied" || data.branch !== plan?.branch || !data.head) throw new Error(fallback)
        cancel()
        onApplied(data.head)
      } else {
        setPlan(data)
        onLock(!!data.ticket)
      }
    } catch (e) {
      if (!controller.signal.aborted) {
        setPlan(undefined)
        onLock(false)
        setError(e instanceof Error ? e.message : fallback)
      }
    } finally {
      active.current = null
      setBusy(false)
    }
  }

  return <fieldset disabled={disabled || busy} className="min-w-0 space-y-3 break-all rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
    <h3 className="flex items-center gap-2 text-sm font-semibold"><GitMerge size={16} />拉取与合并</h3>
    <div className="flex flex-wrap items-center gap-2">
      <select className="min-w-0 flex-1 rounded-md border border-[var(--border)] bg-[var(--surface)] p-1.5 text-sm"
        aria-label="合并来源" value={selected} disabled={!!plan?.ticket} onChange={e => { cancel(); setSelected(e.target.value) }}>
        {sources.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
      </select>
      {!plan?.ticket && <button className={button} onClick={() => perform(false)}>
        {busy ? "检查中…" : "remote" in source ? "拉取并预览" : "预览合并"}
      </button>}
    </div>
    <p className={small}>合并到当前分支 {branch}。{"remote" in source ? "预览和确认时会连接 GitHub，拉取同名会话分支。" : ""}确认前不改动工作区。</p>
    {error && <p role="alert" className="text-xs text-rose-600">{error}</p>}
    {error && Object.entries(decisions).map(([path, decision]) => decision.choice === "manual" &&
      <details key={path}><summary className="cursor-pointer text-xs">查看未应用的手工内容 · {path}</summary>
        <pre className={code}>{decision.text}</pre><p className={small}>重新预览前请先复制需要保留的内容。</p>
      </details>)}
    {plan?.status === "current" && <p role="status">当前分支已包含来源提交，无需合并。</p>}
    {plan?.ticket && <>
      <p className="text-sm font-semibold">{plan.status === "advance" ? "快进当前分支" : "创建双父合并提交"} · {plan.incoming.length} 条来源提交</p>
      <p className={small}>当前 {plan.head.slice(0, 12)} · 来源 {plan.source} @ {plan.tip.slice(0, 12)}</p>
      <details><summary className="cursor-pointer text-xs">查看来源提交及差异</summary><ReviewedCommits commits={plan.incoming} /></details>
      {plan.changes.length > 0 && <div className="space-y-1">
        <p className={small}>自动合并的文件 · {plan.changes.length}</p>
        {plan.changes.map(file => <details key={file.path}>
          <summary className="cursor-pointer font-mono text-xs">{file.change} · {file.path}</summary>
          <pre className={code}>{file.diff || file.beforeMode + " → " + file.afterMode}</pre>
        </details>)}
      </div>}
      {plan.conflicts.length > 0 && <p className="text-sm font-semibold">文件冲突 · 剩余 {remaining} 项，请逐个选择完整文件版本</p>}
      {plan.conflicts.map(item => <ResolveFile key={item.path} conflict={item} decision={decisions[item.path]}
        choose={decision => setDecisions(current => ({ ...current, [item.path]: decision }))} />)}
      <div className="flex flex-wrap items-center gap-2">
        <button className="rounded-md bg-[var(--primary)] px-3 py-1.5 text-xs font-medium text-white disabled:opacity-45"
          disabled={remaining > 0} onClick={() => perform(true)}>
          {busy ? "合并中…" : plan.status === "advance" ? "确认快进" : "确认合并并提交"}
        </button>
        <button className={button} onClick={cancel}>取消合并</button>
        <span className={small}>仅更新本地 · 预览有效期 5 分钟</span>
      </div>
    </>}
  </fieldset>
}
