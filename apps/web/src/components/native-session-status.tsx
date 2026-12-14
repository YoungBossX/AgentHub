"use client"

import { useState } from "react"
import type { SessionTask } from "@/lib/api"
import { apiUrl, controlledRequest, responseErrorMessage } from "@/lib/api-core"

export function NativeSessionStatus({ task, backendUrl, busy, fetcher = fetch, onChange }: {
  task: SessionTask; backendUrl?: string; busy?: boolean; fetcher?: typeof fetch; onChange?: () => void
}) {
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState("")
  const latest = task.taskRuns.at(-1)
  const info = latest?.metricsJson.nativeSession as { mode: string; confirmed: boolean } | undefined
  const resume = (info?.mode ?? task.planJson.nativeSession) === "resume"
  const failed = latest && ["failed", "interrupted"].includes(latest.state)

  async function restart() {
    if (!backendUrl || busy || pending) return
    setPending(true)
    setMessage("")
    try {
      const endpoint = "/tasks/" + encodeURIComponent(task.id) + "/native-session/new"
      const response = await controlledRequest(fetcher, apiUrl(backendUrl, endpoint), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ previousRunId: latest?.id ?? null }),
      })
      if (!response.ok) throw new Error(await responseErrorMessage(response, "无法新建原生会话，请刷新后重试。"))
      setMessage("已请求新建原生会话")
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "请求失败")
    } finally {
      setPending(false)
      onChange?.()
    }
  }

  return <section aria-label="原生会话状态" className="space-y-1 text-xs text-[var(--text-muted)]">
    <p>原生会话 · {resume ? "续接上次" : "新建并保留"}
      {info?.confirmed ? " · 已核对会话标识" : failed ? " · 本轮未成功，无法从本轮续接" : ""}
    </p>
    {resume && backendUrl && (!latest || (failed && info)) && <div>
      <p>如果原生会话已失效，可用新会话执行本任务。将调用模型并保留新的本机记录。</p>
      <button type="button" className="font-medium text-[var(--primary)] disabled:opacity-50"
        disabled={busy || pending} onClick={() => void restart()}>新建原生会话并运行</button>
    </div>}
    {message && <p role="status">{message}</p>}
  </section>
}
