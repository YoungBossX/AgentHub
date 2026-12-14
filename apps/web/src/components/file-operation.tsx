"use client"

import { useRef, useState } from "react"
import { applyCodeEdit, type CodeEditOperation } from "@/lib/api"
import { prepareFile, type FileAction, type Location, type Source } from "@/lib/session-files-api"
import { LocalCodeEditor } from "./local-code-editor"
import { codeEditStateLabel, useCodeEditContext } from "./user-code-edit-context"

export const actions = { create: "新建文件", edit: "编辑", copy: "复制文件", move: "移动或重命名", delete: "删除" }
export const button = "rounded-md border border-[var(--border-strong)] px-2.5 py-1.5 text-xs hover:bg-[var(--surface-muted)] disabled:opacity-50"
const primary = "rounded-md bg-[var(--primary)] px-3 py-1.5 text-xs text-[var(--primary-foreground)] disabled:opacity-50"

export type Draft = { action: FileAction; source?: Source; sourceArtifactId: string; head: string; base: string }

export function FileOperation({ location, draft, close, applied }: {
  location: Location; draft: Draft; close: () => void; applied: (path: string) => void
}) {
  const { action, source, sourceArtifactId, base, head } = draft
  const context = useCodeEditContext()
  const [name, setName] = useState(action === "move" ? source!.path.slice(base.length) : "")
  const [content, setContent] = useState(source?.content ?? "")
  const [operation, setOperation] = useState<CodeEditOperation>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const pending = useRef(false)
  const id = useRef("")
  const editor = action === "edit" || action === "create"
  const destination = action === "move" || action === "copy"
  const target = action === "edit" || action === "delete" ? source!.path : base + name
  const destructive = action === "delete" || action === "move"
  const original = source?.content ?? ""
  const crlf = original.includes("\r\n") && !original.replaceAll("\r\n", "").includes("\n")
  function change() {
    id.current = ""
    setOperation(undefined)
    setError("")
  }
  async function submit() {
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError("")
    try {
      if (!operation) {
        id.current ||= crypto.randomUUID()
        const result = await prepareFile(location, {
          action, sourceArtifactId, operationId: id.current, head, path: source?.path ?? target, sha256: source?.sha256,
          destination: destination ? target : undefined, content: editor ? content : undefined,
        })
        setOperation(result)
        context?.refresh()
      } else if (operation.state === "prepared") {
        const result = await applyCodeEdit(location.backendUrl, location.sessionId, operation.id)
        setOperation(result)
        context?.refresh()
        if (result.state === "applied") applied(action === "delete" ? "" : target)
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "请求失败，请核对文件后重试。")
    } finally {
      pending.current = false
      setBusy(false)
    }
  }
  return <section aria-label="文件操作" className="min-h-0 flex-1 space-y-3 overflow-auto p-4 text-xs">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="text-sm font-semibold">{actions[action]}</h3>
      <button type="button" className={button} disabled={busy} onClick={close}>{operation ? "返回文件列表" : "取消并放弃草稿"}</button>
    </div>
    <p className="break-all text-[var(--muted-foreground)]">来源 Diff {sourceArtifactId.slice(0, 8)} · HEAD {head.slice(0, 8)}</p>
    {source && <p className="break-all font-mono">{source.path} · {source.sha256.slice(0, 12)}</p>}
    {(destination || action === "create") && <label className="block space-y-1">
      <span>目标路径 · 使用已有目录，不覆盖同名文件</span>
      <span className="flex flex-wrap items-center gap-1 font-mono"><span>{base}</span>
        <input aria-label="目标路径" className="min-w-0 flex-1 rounded border border-[var(--border-strong)] bg-[var(--surface)] p-2"
          value={name} disabled={busy} onChange={e => { change(); setName(e.target.value) }} placeholder="目录/文件名" />
      </span>
    </label>}
    {editor && <LocalCodeEditor value={content} disabled={busy} path={target}
      onChange={text => { change(); setContent(crlf ? text.replace(/\r?\n/g, "\r\n") : text) }} />}
    {destructive && <p className="break-all text-amber-700 dark:text-amber-300">
      应用后将{destination ? "新增 " + target + "，并" : ""}删除原文件 {source!.path}。不会移入回收站。
    </p>}
    {!operation && <button type="button" className={primary} disabled={busy || ((destination || action === "create") && !name.trim())
      || (action === "edit" && content === original) || (destination && target === source?.path)}
      onClick={submit}>检查并生成差异</button>}
    {error && <p role="alert" className="break-all text-red-600">{error}</p>}
    {operation && <div className="space-y-2">
      <p>用户修改 · {codeEditStateLabel(operation.state)} · {operation.id.slice(0, 8)}</p>
      {operation.files.map(file => <p key={file.path} className="break-all font-mono">{file.path} · {file.beforeSha256?.slice(0, 12) ?? "新建"} → {file.afterSha256?.slice(0, 12) ?? "删除"}</p>)}
      <pre aria-label="拟应用差异" className="max-h-80 overflow-auto rounded bg-[var(--surface-muted)] p-3">{operation.patch}</pre>
      {operation.state === "prepared" ? <>
        <p>差异已保存到用户修改记录。返回列表不会写入文件。</p>
        <button type="button" disabled={busy} className={destructive ? "rounded-md bg-red-700 px-3 py-2 text-white" : primary}
          onClick={submit}>确认{actions[action]}并应用差异</button>
      </> : <p role="status">请返回列表刷新文件，或在用户修改记录中核对状态。</p>}
    </div>}
  </section>
}
