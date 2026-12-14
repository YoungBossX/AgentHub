"use client"

import { useEffect, useRef, useState } from "react"
import { Sparkles } from "lucide-react"
import { controlledRequest, responseErrorMessage } from "@/lib/api-core"

type Preview = { provider: string; paths: string[]; ticket: string }
const button = "inline-flex items-center gap-1 rounded-md border border-[var(--border)] px-3 py-1.5 text-xs font-medium hover:border-[var(--primary)] disabled:opacity-45"
const primary = "rounded-md bg-[var(--primary)] px-3 py-1.5 text-xs font-medium text-white"

export function SessionCommitMessage({ url, revision, onAdopt }: {
  url: string; revision: string; onAdopt: (message: string) => void
}) {
  const [preview, setPreview] = useState<Preview>()
  const [suggestion, setSuggestion] = useState<string>()
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])

  async function request(review?: Preview) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    const { signal } = controller
    setError("")
    setPreview(undefined)
    setBusy(review ? "正在生成说明…" : "正在核对暂存内容…")
    try {
      const response = await controlledRequest(fetch, url + "/commit-message", {
        method: "POST", signal, headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: review ? "generate" : "preview", revision, confirm: !!review, ticket: review?.ticket }),
      })
      if (!response.ok) throw new Error(await responseErrorMessage(response, "无法生成说明，请手动填写。"))
      const data = await response.json()
      if (signal.aborted) return
      if (review) setSuggestion(data.message)
      else setPreview(data)
    } catch (e) {
      if (!signal.aborted) setError(e instanceof Error ? e.message : "无法生成说明，请手动填写。")
    } finally {
      if (!signal.aborted) { active.current = null; setBusy("") }
    }
  }

  if (busy) return <p role="status" className="text-xs">{busy}</p>
  if (preview) return <div role="group" aria-label="确认生成提交说明" className="space-y-2 break-all rounded-md bg-[var(--surface-muted)] p-3 text-xs">
    <strong>将以下 {preview.paths.length} 个文件的暂存差异发送给 {preview.provider}</strong>
    <ul className="font-mono">{preview.paths.map(path => <li key={path}>{path}</li>)}</ul>
    <p>请展开上方“已暂存”核对内容。仅发送文件路径、状态和暂存差异，可能消耗模型额度。不会提交或推送。</p>
    <div className="flex gap-2">
      <button className={primary} onClick={() => request(preview)}>确认生成</button>
      <button className={button} onClick={() => setPreview(undefined)}>取消生成</button>
    </div>
  </div>
  if (suggestion) return <div className="space-y-2 rounded-md bg-[var(--surface-muted)] p-3">
    <p role="status" className="break-words"><strong>AI 建议</strong> {suggestion}</p>
    <div className="flex gap-2">
      <button className={primary} onClick={() => { onAdopt(suggestion); setSuggestion(undefined) }}>采用并编辑</button>
      <button className={button} onClick={() => setSuggestion(undefined)}>放弃建议</button>
    </div>
  </div>
  return <div className="flex flex-wrap items-center gap-2">
    <button className={button} onClick={() => request()}><Sparkles size={14} />AI 生成说明</button>
    {error && <p role="alert" className="text-xs text-rose-600">{error}</p>}
  </div>
}
