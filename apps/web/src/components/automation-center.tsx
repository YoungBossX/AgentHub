"use client"

import { useCallback, useEffect, useState } from "react"
import { controlledRequest } from "@/lib/api-core"

type Overview = {
  rules: { name: string; trigger: string; session: string; paused: boolean; at: string; notify?: string }[]
  runs: { id: string; rule: string; updated: number; report: string; attempts: number; status: string }[]
}

export function AutomationCenter({ backendUrl }: { backendUrl: string }) {
  const [data, setData] = useState<Overview>()
  const [error, setError] = useState(false)
  const [busy, setBusy] = useState(false)
  const load = useCallback(async (path = "") => {
    const url = backendUrl + "/automations"
    setBusy(true)
    try {
      if (path && !(await controlledRequest(fetch, url + path, { method: "POST" })).ok) throw Error()
      const response = await fetch(url, { cache: "no-store" })
      if (!response.ok) throw Error()
      setData(await response.json())
      setError(false)
    } catch { setError(true) } finally { setBusy(false) }
  }, [backendUrl])
  useEffect(() => {
    const timer = setTimeout(() => void load(), 0)
    return () => clearTimeout(timer)
  }, [load])

  return <section className="grid gap-4 rounded-xl border bg-white p-5 text-sm">
    <div className="flex items-center justify-between">
      <h2 className="font-semibold">自动化与通知</h2>
      <button disabled={busy} onClick={() => void load()} className="text-blue-700">刷新记录</button>
    </div>
    {error && <p role="alert">操作未完成，请检查本机配置后刷新。</p>}
    {data?.rules.length === 0 && <p>默认关闭。在仓库外的本机扩展配置中添加规则后启用。</p>}
    {data?.rules.map(rule => <div key={rule.name} className="flex flex-wrap items-center gap-3 border-t pt-3">
      <strong>{rule.name}</strong>
      <span>{rule.trigger === "daily" ? "每日 " + rule.at : rule.trigger}</span>
      <span className="text-slate-500">会话 {rule.session} · {rule.notify || "仅本机"}</span>
      <button disabled={busy} className="ml-auto rounded border px-3 py-1"
        onClick={() => void load("/" + rule.name + (rule.paused ? "/resume" : "/pause"))}>
        {rule.paused ? "恢复规则" : "暂停规则"}
      </button>
    </div>)}
    {data?.runs.map(run => <article key={run.id} className="rounded-lg bg-slate-50 p-3">
      <div className="flex flex-wrap gap-2 text-xs text-slate-600">
        <strong>{run.rule}</strong>{new Date(run.updated * 1000).toLocaleString()} · 第 {run.attempts} 次 ·
        {run.status === "completed" ? "已完成" : run.status === "failed" ? "失败" : "执行中"}
        {run.status !== "completed" && <button disabled={busy} className="text-blue-700"
          onClick={() => void load("/" + run.rule + "/retry?run=" + run.id)}>重试（可能重复通知）</button>}
      </div>
      <p className="mt-2 whitespace-pre-wrap break-all">{run.report}</p>
    </article>)}
  </section>
}
