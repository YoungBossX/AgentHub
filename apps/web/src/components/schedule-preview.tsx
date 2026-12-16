"use client"

import { useState } from "react"
import { apiUrl, controlledRequest, responseErrorMessage } from "@/lib/api-core"

const labels = {
  single: "单 Bot", serial: "串行开发", parallel: "并行开发", dynamic: "动态协作",
  review: "编码后审查", blocked: "需要调整",
}

type Advice = {
  mode: keyof typeof labels
  aliases: string[]
  estimatedWriterTokens: number | null
  reason: string
  history: { alias: string; samples: number; tokens: number | null; wallMs: number | null }[]
}

export type ScheduleOptions = {
  backendUrl: string
  sessionId: string
  onMode: (mode: "direct" | "group") => void
}

export function SchedulePreview({ options, payload, onApply }: {
  options: ScheduleOptions
  payload: string
  onApply: (choice: Advice) => void
}) {
  const [advice, setAdvice] = useState<Advice | null>(null)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)

  async function preview() {
    setBusy(true)
    setError("")
    try {
      const response = await controlledRequest(fetch, apiUrl(options.backendUrl,
        "/sessions/" + options.sessionId + "/schedule-preview"), {
        method: "POST", headers: { "Content-Type": "application/json" }, body: payload,
      })
      if (!response.ok) throw new Error(await responseErrorMessage(response, "无法评估，请检查候选成员和需求。"))
      setAdvice(await response.json())
    } catch (err) {
      setError(err instanceof Error ? err.message : "调度预览失败，请重试。")
    } finally {
      setBusy(false)
    }
  }

  return <>
    <button type="button" disabled={busy} aria-expanded={!!advice}
      className="rounded-md border border-[var(--border)] px-2 py-1 text-[var(--primary)] hover:bg-[var(--surface-muted)]"
      onClick={() => advice ? setAdvice(null) : void preview()}>
      {busy ? "正在评估…" : "智能调度"}
    </button>
    {error && <span role="alert" className="text-rose-700">{error}</span>}
    {advice && <section aria-label="调度建议" className="order-last grid w-full gap-1 rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2 leading-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <strong className="break-words">{labels[advice.mode]} · {advice.aliases.map(a => "@" + a).join(" ")}</strong>
        <div className="flex gap-3">
          <button type="button" onClick={() => setAdvice(null)}>关闭</button>
          {advice.mode !== "blocked" && <button type="button" className="font-semibold text-[var(--primary)]"
            onClick={() => { setAdvice(null); onApply(advice) }}>应用到草稿</button>}
        </div>
      </div>
      <p>{advice.reason}</p>
      {advice.estimatedWriterTokens != null && <p>预计编码用量约 {advice.estimatedWriterTokens.toLocaleString()} Token（按每人一次调用估算）</p>}
      <p className="text-[var(--text-muted)]">仅调整草稿，仍须手动发送。{advice.mode === "single" && "其余候选成员将从草稿移除。"}</p>
      <details className="text-[var(--text-muted)]">
        <summary className="cursor-pointer">本会话历史参考 · 编码调用中位数</summary>
        {advice.history.map(h => <p key={h.alias}>@{h.alias} · {h.tokens == null || h.wallMs == null
          ? "暂无完整记录" : h.samples + " 次 · " + (h.wallMs / 1000).toFixed(1) + " 秒 · " + h.tokens.toLocaleString() + " Token"}</p>)}
        <p>按当前 Bot 配置、目标和工具统计成功记录，不含排队、合并和审查。每人至少 3 次才估算，动态协作次数不定，不做合计。</p>
      </details>
    </section>}
  </>
}
