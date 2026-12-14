"use client"

import { useEffect, useRef, useState } from "react"
import { SessionGitHub } from "./session-github"
import { CloudUpload } from "lucide-react"
import { controlledRequest, responseErrorMessage } from "@/lib/api-core"

export type PublishedFile = { path: string; change: string; diff: string; beforeMode: string; afterMode: string }
export type Outgoing = { oid: string; author: string; committer: string; message: string; files: PublishedFile[] }
type Preview = {
  status: "synced" | "unchanged" | "create" | "advance" | "verified"
  remote: string; repository: string; branch: string; head: string
  remoteHead?: string; base?: string; commits?: Outgoing[]; ticket?: string
}
const button = "rounded-md border border-[var(--border)] px-3 py-1.5 text-xs font-medium hover:border-[var(--primary)] disabled:opacity-45"
const hint = "text-xs leading-5 text-[var(--text-muted)]"

export function ReviewedCommits({ commits }: { commits: Outgoing[] }) {
  return <ol className="max-h-80 space-y-2 overflow-auto">
    {commits.map(commit => <li key={commit.oid} className="rounded-md bg-[var(--surface-muted)] p-3 text-xs">
      <p className="whitespace-pre-wrap"><code className="mr-2">{commit.oid.slice(0, 8)}</code>{commit.message}</p>
      <p className={hint}>作者 {commit.author}</p>
      {commit.committer !== commit.author && <p className={hint}>提交者 {commit.committer}</p>}
      {commit.files.map(file => <details key={file.path} className="mt-1">
        <summary className="cursor-pointer font-mono">{file.change} · {file.path}</summary>
        <p className={hint}>文件模式 {file.beforeMode} → {file.afterMode}</p>
        <pre className="overflow-auto leading-5">{file.diff || "无文本差异"}</pre>
      </details>)}
    </li>)}
  </ol>
}

export function SessionRemote({ url, remotes, revision, head, ready, onBusy }: {
  url: string; remotes: Record<string, string>; revision: string; head: string; ready: boolean; onBusy: (value: boolean) => void
}) {
  const names = Object.keys(remotes)
  const [remote, setRemote] = useState(names.includes("origin") ? "origin" : names[0])
  const [preview, setPreview] = useState<Preview>()
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState<"preview" | "push">()
  const [error, setError] = useState("")
  const active = useRef<AbortController | null>(null)

  useEffect(() => () => {
    active.current?.abort()
    onBusy(false)
  }, [onBusy])

  function reset() {
    setChecked(false)
    setPreview(undefined)
    setError("")
  }

  async function perform(action: "preview" | "push") {
    if (active.current || !ready || !remote || (action === "push" && (!preview?.ticket || !checked))) return
    const controller = new AbortController()
    active.current = controller
    const pushing = action === "push"
    setBusy(action)
    onBusy(true)
    reset()
    const fallback = pushing ? "未能验证推送结果，请重新查询远端状态。" : "查询失败，请检查 Git 登录状态。"
    try {
      const response = await controlledRequest(fetch, url + "/remote", {
        method: "POST", cache: "no-store", signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, remote, repository: remotes[remote], revision, confirm: true,
          ticket: pushing ? preview?.ticket : undefined }),
      })
      if (!response.ok) {
        setError(await responseErrorMessage(response, fallback))
        return
      }
      const data: Preview = await response.json()
      if (data.repository !== remotes[remote] || (pushing && (data.status !== "verified" ||
        data.head !== preview?.head || data.branch !== preview?.branch))) {
        setError(fallback)
        return
      }
      setPreview(data)
    } catch {
      setError(fallback)
    } finally {
      active.current = null
      setBusy(undefined)
      onBusy(false)
    }
  }

  return <fieldset disabled={!!busy} className="min-w-0 space-y-3 break-all rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
    <h3 className="flex items-center gap-2 text-sm font-semibold"><CloudUpload size={16} />远程仓库</h3>
    {!names.length ? <p className={hint}>未找到可用远程。请在本机 Git 配置同一收发地址的 GitHub HTTPS 仓库。</p> : <>
      <div className="flex flex-wrap items-center gap-2">
        <select className="min-w-0 flex-1 rounded-md border border-[var(--border)] bg-[var(--surface)] p-1.5 text-sm"
          aria-label="选择远程仓库" value={remote} onChange={e => { reset(); setRemote(e.target.value) }}>
          {names.map(name => <option key={name} value={name}>{name} · {remotes[name]}</option>)}
        </select>
        <button type="button" className={button} disabled={!ready} onClick={() => perform("preview")}>
          {busy === "preview" ? "查询中…" : "查询并预览推送"}
        </button>
      </div>
      <p className={hint}>{ready ? "查询会连接 GitHub 并读取分支状态。确认前不会上传提交。" : "请先创建会话分支并提交全部改动。"}</p>
    </>}
    {error && <p role="alert" className="text-xs text-rose-600">{error}</p>}
    {busy === "push" && <p role="status">正在推送并核对远端提交…</p>}
    {preview && <div className="space-y-2 text-sm">
      <p className="font-mono text-xs">github.com/{preview.repository} · {preview.branch}</p>
      {preview.status === "verified" && <p role="status">推送成功，已核对远端提交 {preview.head.slice(0, 12)}。</p>}
      {preview.status === "synced" && <p role="status">远端已同步 · {preview.head.slice(0, 12)}</p>}
      {preview.status === "unchanged" && <p role="status">没有待发布的提交，不创建远端分支。</p>}
      {preview.ticket && preview.commits && <>
        <p className="font-semibold">{preview.status === "create" ? "创建同名远端分支" : "快进远端分支"} · {preview.commits.length} 条提交</p>
        <p className={hint}>{preview.remoteHead ? "远端版本" : "共同基线"} {preview.base?.slice(0, 12)} → 本地版本 {preview.head.slice(0, 12)}</p>
        <ReviewedCommits commits={preview.commits} />
        <label className="flex items-start gap-2 text-xs leading-5">
          <input type="checkbox" className="mt-1 shrink-0" checked={checked} onChange={e => setChecked(e.target.checked)} />
          我已核对目标和提交，允许上传代码及作者信息。公开仓库中的内容对所有人可见。
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="rounded-md bg-[var(--primary)] px-3 py-1.5 text-xs font-medium text-white disabled:opacity-45"
            disabled={!checked} onClick={() => perform("push")}>确认推送</button>
          <button type="button" className={button} onClick={reset}>取消推送</button>
          <span className={hint}>预览 5 分钟内有效</span>
        </div>
      </>}
    </div>}
    {remote && !busy && !preview?.ticket && <SessionGitHub key={remote} url={url} remote={remote}
      repository={remotes[remote]} revision={revision} head={head} />}
  </fieldset>
}
