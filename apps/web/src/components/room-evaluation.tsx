"use client"

import { useState } from "react"
import { CheckCircle2, CircleAlert, MinusCircle, ScanLine } from "lucide-react"
import { roomRequest } from "@/lib/room-client"

type Profile = "source" | "query" | "results" | "search"
type Check = { kind: string; status: "failed" | "skipped" | "passed"; detail: string; files: string[] }
export type Evaluation = {
  repairable?: string[]
  profile: Profile; recommendation: string | null; reason: string; fingerprint: string; policy: string
  results: { runIds: string[]; status: "failed" | "passed" | "partial"; checks: Check[] }[]
}
const profiles: Record<Profile, string> = {
  source: "仅检查源码", query: "搜索词去首尾空白", results: "拒绝过期结果", search: "完整搜索流程",
}
const detail: Record<Profile, string> = {
  source: "对支持的语言做编译、类型检查和规则审查。未指定行为契约，不推荐赢家。",
  query: "src/query 的 query(s) 仅去首尾空白，保留中间空白与大小写。",
  results: "src/results 的 accepts(a,b) 仅在请求序号完全相等时返回真。",
  search: "同时验证 src/query 的首尾空白处理和 src/results 的请求序号判断。",
}
const kinds: Record<string, string> = {
  compile: "编译", types: "类型", review: "静态审查", behavior: "目标行为", regression: "回归",
}
const labels = { passed: "通过", failed: "失败", partial: "部分完成", skipped: "未执行" }
const styles = {
  passed: "text-emerald-700 dark:text-emerald-300", failed: "text-rose-700 dark:text-rose-300",
  partial: "text-amber-700 dark:text-amber-300", skipped: "text-[var(--text-muted)]",
}

export function RoomEvaluation({ url, busy, run, candidates, comparing, report, enabled, reload }: {
  url: string; busy: boolean; run: (fn: () => Promise<void>) => void; enabled: boolean
  candidates: { runId: string; bot: { alias: string } }[]; comparing: boolean; report?: Evaluation; reload: () => void
}) {
  const [profile, select] = useState<Profile>(report?.profile || "source")
  const [running, setRunning] = useState(false)
  const alias = (id: string) => "@" + candidates.find(i => i.runId === id)?.bot.alias
  return <section className="grid min-w-0 gap-2 rounded-xl border border-[var(--border)] p-3" aria-label="独立验收">
    <div className="flex flex-wrap items-center gap-2">
      <strong className="mr-auto flex items-center gap-2"><ScanLine size={15} /> 本地独立验收</strong>
      {enabled && <>
        <select className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5" aria-label="验收范围"
          value={profile} disabled={busy} onChange={e => select(e.target.value as Profile)}>
          {Object.entries(profiles).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <button type="button" disabled={busy} className="rounded-lg bg-[var(--surface-muted)] px-3 py-1.5 font-semibold text-[var(--primary)] disabled:opacity-50"
          onClick={() => run(async () => {
            setRunning(true)
            try {
              await roomRequest<Evaluation>(url + "/evaluate", "POST", { profile, runIds: candidates.map(c => c.runId) })
            } finally {
              setRunning(false)
              reload()
            }
          })}>{running ? "正在验收…" : comparing ? "验收各候选" : "验收合并结果"}</button>
      </>}
    </div>
    {enabled && <p>{detail[profile]}</p>}
    <p className="text-[var(--text-muted)]">固定参数检查 JS、TS 或 Python。行为样例只适用于可识别的单一纯函数。不会运行项目代码或调用模型，静态审查使用本地规则。</p>
    {report && <>
      <div className="flex flex-wrap items-baseline gap-x-2 rounded-lg bg-[var(--surface-muted)] px-3 py-2">
        <strong>{report.recommendation ? "建议选择 " + alias(report.recommendation) : comparing ? "暂无推荐" : "合并验收"}</strong>
        <p>{report.reason}</p>
      </div>
      <div className="flex flex-wrap gap-x-2 text-[var(--text-muted)]">
        <span>报告 · {profiles[report.profile]}</span><span title={report.fingerprint}>版本 {report.fingerprint.slice(0, 10)}</span>
        {report.policy && <span>{report.policy}</span>}
      </div>
      <div className={"grid min-w-0 gap-2 " + (comparing ? "sm:grid-cols-2" : "")}>
        {report.results.map(result => <article key={result.runIds.join("-")} className="min-w-0 rounded-lg bg-[var(--surface-muted)] p-3">
          <div className="flex flex-wrap justify-between gap-2 break-all">
            <strong>{result.runIds.map(alias).join(" + ")}</strong>
            <strong className={styles[result.status]}>{labels[result.status]}</strong>
          </div>
          {result.checks.map(check => {
            const Icon = check.status === "passed" ? CheckCircle2 : check.status === "failed" ? CircleAlert : MinusCircle
            return <div key={check.kind} className="mt-2 border-t border-[var(--border)] pt-2">
              <span className={"flex items-center gap-1.5 " + styles[check.status]}>
                <Icon size={13} />{kinds[check.kind]} · {labels[check.status]}</span>
              <p className="break-all">{check.detail}</p>
              {check.files.length > 0 && <p className="break-all font-mono">{check.files.join("、")}</p>}
            </div>
          })}
        </article>)}
      </div>
    </>}
  </section>
}
