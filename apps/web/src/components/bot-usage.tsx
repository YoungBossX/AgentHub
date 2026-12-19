"use client"

import { useEffect, useState } from "react"
import { Gauge, RefreshCw } from "lucide-react"
import { apiUrl } from "@/lib/api-core"
import { provider, roomRequest } from "@/lib/room-client"

type Measure = { known: number; unknown: number; sum: number | null }
type Totals = { dispatches: number; active: number; tokens: Measure; usd: Measure }
type Row = { id: string; name: string; adapter: string; state: string; kind: string; startedAt: string
  elapsedMs: number | null; tokenTotal: number | null; estimatedCostUsd: number | null }
type Limits = { maxCalls: number | null; pauseAtTokens: number | null; pauseAtUsd: number | null }
type Usage = Totals & { version: number; remaining: number | null; limits: Limits; blocked: string | null
  mockCount: number; bots: (Totals & { name: string; id: string })[]; recent: Row[] }

const kinds: Record<string, string> = { task: "任务", group: "主控协作", split: "并行开发", compare: "同题择优",
  discussion: "独立讨论", planner: "规划与对话", summary: "主控汇总", room_reply: "群内答复", commit: "提交说明" }
const labels: Record<string, string> = { queued: "排队中", running: "运行中", completed: "已完成", failed: "失败",
  waiting_approval: "等待审批", applying_changes: "写入中", collecting_diff: "收集差异", streaming: "执行中",
  stopped: "已停止", interrupted: "已中断", expired: "已超时", cancelled: "已取消" }
const button = "rounded-md border border-[var(--border)] px-2.5 py-1.5 hover:bg-[var(--surface-muted)] disabled:opacity-50"
const panel = "min-w-0 rounded-xl border border-[var(--border)] p-3"
const muted = "text-[var(--text-muted)]"
function money(n: number) {
  return n > 0 && n < 0.0001 ? "< $0.0001" : "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 })
}
function readNumber(data: FormData, key: keyof Limits) {
  const value = data.get(key)
  return value ? Number(value) : null
}

export function BotUsage({ backendUrl, sessionId, active = true }: { backendUrl: string; sessionId: string; active?: boolean }) {
  const url = apiUrl(backendUrl, "/sessions/" + sessionId + "/bot-usage")
  const [data, setData] = useState<Usage>()
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    if (editing || !active) return
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    async function load() {
      try {
        const view = await roomRequest<Usage>(url)
        if (alive) { setData(view); setError("") }
      } catch {
        if (alive) setError("加载失败，请刷新会话用量。")
      }
      if (alive) timer = setTimeout(load, 4000)
    }
    void load()
    return () => { alive = false; clearTimeout(timer) }
  }, [url, refresh, editing, active])

  async function save(form: FormData) {
    if (!data || busy) return
    setBusy(true)
    setError("")
    const limits = { maxCalls: readNumber(form, "maxCalls"), pauseAtTokens: readNumber(form, "pauseAtTokens"),
      pauseAtUsd: readNumber(form, "pauseAtUsd") }
    try {
      const result = await roomRequest<Usage>(url, "PUT", { version: data.version, limits })
      setData(result)
      setEditing(false)
    } catch (e) { setError(e instanceof Error ? e.message : "预算保存失败。") }
    finally { setBusy(false) }
  }

  return <section className="mt-3 grid min-w-0 gap-3 text-xs leading-5 tabular-nums" aria-label="当前会话用量">
    <div className="flex flex-wrap items-center gap-2">
      <h3 className="mr-auto flex items-center gap-1.5 text-sm font-medium"><Gauge size={16} /> 当前会话</h3>
      {!editing && <>
        <button type="button" className={button} aria-label="刷新会话用量" onClick={() => setRefresh(n => n + 1)}><RefreshCw size={14} /></button>
        <button type="button" className={button} disabled={!data} onClick={() => setEditing(true)}>设置预算</button>
      </>}
    </div>
    {error && <p role="alert" className="text-rose-600">{error}</p>}
    {!data && !error && <p role="status">读取派发记录…</p>}
    {data && <>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        <div className={panel}><p className={muted}>累计派发</p>
          <p className="my-1 break-all text-base font-semibold">{data.dispatches} 次</p>
          {data.active} 次在途 · {data.remaining === null ? "不限次数" : "剩余 " + data.remaining + " 次"}</div>
        <div className={panel}><p className={muted}>Token 用量</p>
          <p className="my-1 break-all text-base font-semibold">{data.tokens.sum === null ? "暂无回执" :
            (data.tokens.unknown ? "已知 " : "") + data.tokens.sum.toLocaleString("zh-CN")}</p>
          {data.tokens.known} / {data.dispatches} 份有记录</div>
        <div className={panel + " col-span-2 sm:col-span-1"}><p className={muted}>估算费用 · 美元</p>
          <p className="my-1 break-all text-base font-semibold">{data.usd.sum === null ? "暂无费用回执" :
            (data.usd.unknown ? "已知 " : "") + money(data.usd.sum)}</p>
          <p>{data.usd.known} / {data.dispatches} 份有费用回执</p></div>
      </div>
      {data.blocked && <p className="rounded-lg bg-amber-500/10 p-2" role="status">{data.blocked}</p>}
      {editing ? <form className={panel + " grid gap-3"} onSubmit={e => { e.preventDefault(); void save(new FormData(e.currentTarget)) }}>
        <div className="grid gap-2 sm:grid-cols-3">
          {([["maxCalls","派发次数上限",0,1000000],["pauseAtTokens","Token 暂停线",1,1e12],
            ["pauseAtUsd","美元暂停线",0.000001,1e7]] as const).map(([key,label,min,max]) =>
            <label key={key}>{label}<input className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5"
              type="number" min={min} max={max} step={key === "pauseAtUsd" ? "any" : 1}
              placeholder="不限" name={key} defaultValue={data.limits[key] ?? ""} disabled={busy} /></label>)}
        </div>
        <p>留空表示不限。次数填 0 暂停新派发，已排队或在途的调用继续执行。调整上限不清零用量，也不会自动重启任务。</p>
        <p>达到暂停线或已结束的调用缺少相应回执时，停止新派发。在途调用可能超出暂停线，实际账单以服务商为准。</p>
        <div className="flex justify-end gap-2">
          <button type="button" className={button} disabled={busy} onClick={() => setEditing(false)}>取消并刷新</button>
          <button type="submit" className="rounded-lg bg-[var(--primary)] px-3 py-1.5 text-[var(--primary-foreground)]" disabled={busy}>保存预算</button>
        </div>
      </form> : <p className={muted}>上限 {data.limits.maxCalls ?? "不限"} 次 · Token 暂停线 {data.limits.pauseAtTokens ?? "不限"} · 美元暂停线 {data.limits.pauseAtUsd ?? "不限"}</p>}
      <p className={muted}>按本会话的执行尝试计数，含排队、失败、重试、群聊和模型规划。另有 {data.mockCount} 次本地模拟。一次派发可能产生多个模型请求，费用仅为服务商返回的估算。</p>
      {data.bots.length > 0 && <div className={panel}>
        <h4 className="mb-2 font-semibold">按助手统计</h4>
        {data.bots.map(bot => <div key={bot.id} className="flex flex-wrap items-baseline gap-x-3 border-t border-[var(--border)] py-1.5">
          <strong className="mr-auto min-w-0 break-all">{bot.name}</strong>
          <span>{bot.dispatches} 次 · {bot.active} 在途</span>
          <span>{bot.tokens.sum === null ? "—" : (bot.tokens.unknown ? "已知 " : "") + bot.tokens.sum.toLocaleString("zh-CN")} Token</span>
          <span>{bot.usd.sum === null ? "—" : (bot.usd.unknown ? "部分 " : "") + money(bot.usd.sum)}</span>
        </div>)}
      </div>}
      <div className={panel}>
        <h4 className="mb-2 font-semibold">最近派发 · 在途优先</h4>
        {!data.recent.length && <p className={muted}>本会话暂无派发记录。</p>}
        {data.recent.map(row => <article key={row.id} className="border-t border-[var(--border)] py-2">
          <div className="flex flex-wrap items-baseline gap-x-3"><strong className="min-w-0 break-all">{row.name}</strong>
            <span className="mr-auto">{kinds[row.kind] || "任务"} · {row.adapter === "planner" ? "规划模型" : provider(row.adapter)}</span>
            <span>{labels[row.state] ?? "处理中"}</span></div>
          <div className={"flex flex-wrap gap-x-3 " + muted}>
            <time>{new Date(row.startedAt + "Z").toLocaleString("zh-CN", { hour12:false })}</time>
            <span>{row.elapsedMs === null ? "—" : (row.elapsedMs/1000).toFixed(1) + " 秒"}</span>
            <span>{row.tokenTotal ?? "—"} Token</span><span>{row.estimatedCostUsd === null ? "—" : money(row.estimatedCostUsd)}</span>
          </div>
        </article>)}
      </div>
    </>}
  </section>
}
