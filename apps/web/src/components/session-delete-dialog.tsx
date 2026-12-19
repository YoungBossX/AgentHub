"use client"

import { useEffect, useRef, useState } from "react"
import { ApiRequestError, deleteSession, type WorkspaceSession } from "@/lib/api"
import { LocalTime } from "./local-time"

export function SessionDeleteDialog({ backendUrl, session, onCancel, onDeleted }: {
  backendUrl: string
  session: WorkspaceSession
  onCancel: () => void
  onDeleted: (session: WorkspaceSession) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  useEffect(() => {
    const node = dialog.current!
    node.showModal()
    return () => node.close()
  }, [])

  async function confirm() {
    if (busy) return
    setBusy(true)
    try {
      await deleteSession(backendUrl, session)
    } catch (cause) {
      setError(cause instanceof ApiRequestError ? cause.message : "无法确认删除结果，请刷新会话列表。")
      setBusy(false)
      return
    }
    onDeleted(session)
  }

  return (
    <dialog ref={dialog} aria-labelledby="delete-title" aria-describedby="delete-session delete-scope"
      onCancel={event => { event.preventDefault(); if (!busy) onCancel() }}
      className="m-auto w-[min(92vw,26rem)] rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 text-[var(--foreground)] shadow-xl backdrop:bg-black/40">
      <h2 id="delete-title" className="text-base font-semibold">永久删除会话？</h2>
      <div id="delete-session" className="my-3 rounded-lg bg-[var(--surface-muted)] px-3 py-2">
        <p className="max-h-24 overflow-auto text-sm font-medium break-all">{session.title}</p>
        <p className="mt-1 text-xs text-[var(--muted-foreground)]">创建于 <LocalTime value={session.createdAt} /></p>
      </div>
      <p id="delete-scope" className="text-sm leading-6">
        消息、附件、任务、运行记录、群聊及其发言、相关产物和会话专属记忆快照将被永久删除，无法恢复。项目文件和 Git 工作树会保留。
      </p>
      {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
      <div className="mt-5 flex justify-end gap-2 text-sm">
        <button type="button" disabled={busy} onClick={onCancel}
          className="rounded-lg border border-[var(--border)] px-4 py-2 hover:bg-[var(--surface-muted)] disabled:opacity-50">取消</button>
        <button type="button" disabled={busy || !!error} onClick={confirm}
          className="rounded-lg bg-red-600 px-4 py-2 font-medium text-white hover:bg-red-700 disabled:opacity-50">
          {busy ? "正在删除…" : "永久删除"}
        </button>
      </div>
    </dialog>
  )
}
