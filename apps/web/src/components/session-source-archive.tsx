"use client"

import { useEffect, useRef, useState } from "react"
import { apiUrl, controlledRequest } from "@/lib/api-core"

export function SessionSourceArchive({ backendUrl, sessionId }: { backendUrl: string; sessionId: string }) {
  const active = useRef<AbortController | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  useEffect(() => () => { active.current?.abort() }, [sessionId, backendUrl])

  async function download(target: "demo-frontend" | "demo-backend") {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setBusy(true)
    setFailed(false)
    try {
      const path = `/sessions/${encodeURIComponent(sessionId)}/source-archive/${target}`
      const response = await controlledRequest(fetch, apiUrl(backendUrl, path), {
        method: "POST", signal: controller.signal, redirect: "error",
      })
      if (!response.ok) throw new Error("Snapshot unavailable")
      const blob = await response.blob()
      if (controller.signal.aborted) return
      if (blob.type !== "application/zip" || !blob.size) throw new Error("Invalid archive")
      const link = document.createElement("a")
      link.download = `${target}-${sessionId.slice(0, 8)}-committed.zip`
      link.href = URL.createObjectURL(blob)
      try {
        link.click()
      } finally {
        setTimeout(() => URL.revokeObjectURL(link.href), 30_000)
      }
    } catch {
      if (!controller.signal.aborted) setFailed(true)
    } finally {
      active.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return <details className="mb-4 rounded-lg border border-[var(--border)] p-3 text-xs">
    <summary className="cursor-pointer font-medium">下载内置模板源码</summary>
    <p className="my-2 leading-relaxed text-[var(--muted-foreground)]">
      仅打包本会话 Git HEAD 已提交的内置模板文件，不含未提交修改、模板外文件或外部项目。
      ZIP 内附提交号和文件清单，分享前请检查敏感内容。
    </p>
    <div className="flex gap-2">
      {(["demo-frontend", "demo-backend"] as const).map(target =>
        <button key={target} type="button" disabled={busy} onClick={() => download(target)}
          className="rounded border border-[var(--border)] px-3 py-2 font-medium disabled:opacity-60">
          {target === "demo-frontend" ? "前端 ZIP" : "后端 ZIP"}
        </button>)}
    </div>
    {busy && <p role="status" className="mt-2">正在打包已提交的源码…</p>}
    {failed && <p role="alert" className="mt-2">源码包不可用。请确认会话工作树和已提交的模板文件仍在，再重试。</p>}
  </details>
}
