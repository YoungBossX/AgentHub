"use client"

import { useState } from "react"
import { CheckCircle2, CircleAlert, MinusCircle, ScanLine } from "lucide-react"
import { roomRequest } from "@/lib/room-client"

type Profile = "source" | "project" | "query" | "results" | "search" | "isolated"
type TestInfo = { tests: string[]; runner: string; imageId: string; testDigest: string }
type TestReview = TestInfo & {
  ticket: string; base: string; fileCount: number
  inputs: { runIds: string[]; changed: string[]; snapshotDigest: string; bytes: number }[]
  limits: { seconds: number; memoryMiB: number; cpus: number; pids: number }
}
type Check = { kind: string; status: "failed" | "skipped" | "passed"; detail: string; files: string[] }
type Scope = {
  mode: "incremental" | "full"; language: "js" | "py"; totalFiles: number; affectedFiles: number | null
  files: string[]; partialTypeFiles?: string[]; checkedBytes: number; limitations: string[]; batches: number; completedBatches: number
}
export type Evaluation = {
  repairable?: string[]
  profile: Profile; recommendation: string | null; reason: string; fingerprint: string; policy: string
  results: {
    runIds: string[]; status: "failed" | "passed" | "partial"; checks: Check[]; scopes?: Scope[]
    projectCases?: { path: string; total: number; digest: string; targets: string[] } | null
    projectTests?: TestInfo & { snapshotDigest: string; durationMs: number; cleaned: boolean }
  }[]
}
const profiles: Record<Profile, string> = {
  source: "仅检查源码", project: "项目用例（声明式）",
  isolated: "隔离项目测试（Docker）",
  query: "搜索词去首尾空白", results: "拒绝过期结果", search: "完整搜索流程",
}
const detail: Record<Profile, string> = {
  source: "对支持的语言做编译、类型检查和规则审查。未指定行为契约，不推荐赢家。",
  project: "读取基线中的 agenthub.tests.json，按同一组输入和预期结果检验各方案。需要覆盖每个改动文件。",
  isolated: "运行授权基线里的测试和候选代码。先核对每个方案、镜像和测试文件，确认后才会启动本机容器。",
  query: "src/query 的 query(s) 仅去首尾空白，保留中间空白与大小写。",
  results: "src/results 的 accepts(a,b) 仅在请求序号完全相等时返回真。",
  search: "同时验证 src/query 的首尾空白处理和 src/results 的请求序号判断。",
}
const kinds: Record<string, string> = {
  compile: "编译", types: "类型", review: "静态审查", behavior: "目标行为", regression: "回归", unsupported: "其他改动",
  projectTests: "隔离项目测试",
}
const labels = { passed: "通过", failed: "失败", partial: "部分完成", skipped: "未执行" }
const styles = {
  passed: "text-emerald-700 dark:text-emerald-300", failed: "text-rose-700 dark:text-rose-300",
  partial: "text-amber-700 dark:text-amber-300", skipped: "text-[var(--text-muted)]",
}

function ScopeFiles({ label, files }: { label: string; files: string[] }) {
  return <details>
    <summary className="cursor-pointer text-[var(--primary)]">{label}</summary>
    <ul className="mt-1 max-h-36 overflow-y-auto break-all font-mono">
      {files.map(file => <li key={file}>{file}</li>)}
    </ul>
  </details>
}

function CheckedScope({ scope }: { scope: Scope }) {
  const incremental = scope.mode === "incremental"
  return <div className="mt-2 grid gap-1 text-[var(--text-muted)]">
    <p>{incremental ? "增量检查" : "全量检查"} · 已检查 {scope.files.length} 个文件 · {Math.ceil(scope.checkedBytes / 1024)} KiB</p>
    <p>{incremental && (scope.affectedFiles == null ? "影响范围未知 · " : "影响 " + scope.affectedFiles + " 个 · ")}
      同语言共 {scope.totalFiles} 个（{scope.language === "py" ? "Python" : "JS / TS"}）</p>
    {scope.batches > 1 && <p>已检查 {scope.completedBatches}/{scope.batches} 批</p>}
    {scope.limitations.map(note => <p key={note} className={styles.partial}>{note}</p>)}
    {scope.files.length > 0 && <ScopeFiles label="查看检查文件" files={scope.files} />}
    {scope.partialTypeFiles && <ScopeFiles files={scope.partialTypeFiles}
      label={"已核对类型的文件（" + scope.partialTypeFiles.length + "/" + scope.files.length + "）"} />}
  </div>
}

const action = "rounded-lg bg-[var(--surface-muted)] px-3 py-1.5 font-semibold text-[var(--primary)] disabled:opacity-50"

function TestFiles({ info }: { info: TestInfo }) {
  return <div className="grid min-w-0 gap-1 break-all">
    <strong>{info.runner} · {info.tests.length} 个基线测试文件</strong>
    <ul className="max-h-32 overflow-y-auto font-mono">{info.tests.map(file => <li key={file}>{file}</li>)}</ul>
    <div className="flex flex-wrap gap-x-3 text-[var(--text-muted)]">
      <span>镜像 <code title={info.imageId}>{info.imageId.slice(7, 19)}</code></span>
      <span>测试指纹 <code title={info.testDigest}>{info.testDigest.slice(0, 12)}</code></span>
    </div>
  </div>
}

function CheckResult({ check, partialTypes }: { check: Check; partialTypes?: boolean }) {
  const Icon = check.status === "passed" ? CheckCircle2 : check.status === "failed" ? CircleAlert : MinusCircle
  const incomplete = check.kind === "projectTests" || (check.kind === "types" && partialTypes)
  const label = incomplete && check.status === "skipped" ? "未完成" : labels[check.status]
  return <div className="mt-2 border-t border-[var(--border)] pt-2">
    <span className={"flex items-center gap-1.5 " + styles[check.status]}>
      <Icon size={13} />{kinds[check.kind]} · {label}</span>
    <p className="break-all">{check.detail}</p>
    {check.files.length > 0 && <p className="break-all font-mono">{check.files.join("、")}</p>}
  </div>
}

export function RoomEvaluation({ url, busy, run, candidates, comparing, report, enabled, reload, projectTestsEnabled }: {
  url: string; busy: boolean; run: (fn: () => Promise<void>) => void; enabled: boolean
  candidates: { runId: string; bot: { alias: string } }[]; comparing: boolean; report?: Evaluation; reload: () => void
  projectTestsEnabled?: boolean
}) {
  const [profile, select] = useState<Profile>(report?.profile === "isolated" ? "source" : report?.profile || "source")
  const [review, setReview] = useState<TestReview>()
  const [running, setRunning] = useState(false)
  const alias = (id: string) => "@" + candidates.find(i => i.runId === id)?.bot.alias
  const isolated = profile === "isolated" && projectTestsEnabled
  function check(ticket?: string) {
    run(async () => {
      setRunning(true)
      setReview(undefined)
      const runIds = candidates.map(c => c.runId)
      try {
        if (isolated && !ticket) {
          setReview(await roomRequest<TestReview>(url + "/project-tests", "POST", { runIds }))
        } else if (isolated) {
          await roomRequest<Evaluation>(url + "/project-tests", "POST", { runIds, confirm:true, ticket })
        } else {
          await roomRequest<Evaluation>(url + "/evaluate", "POST", { profile, runIds })
        }
      } finally {
        setRunning(false)
        if (!isolated || ticket) reload()
      }
    })
  }
  return <section className="grid min-w-0 gap-2 rounded-xl border border-[var(--border)] p-3" aria-label="独立验收">
    <div className="flex flex-wrap items-center gap-2">
      <strong className="mr-auto flex items-center gap-2"><ScanLine size={15} /> 本地独立验收</strong>
      {enabled && <>
        <select className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5" aria-label="验收范围"
          value={profile} disabled={busy} onChange={e => { setReview(undefined); select(e.target.value as Profile) }}>
          {Object.entries(profiles).map(([k, label]) => k !== "isolated" || projectTestsEnabled
            ? <option key={k} value={k}>{label}</option> : null)}
        </select>
        {!review && <button type="button" disabled={busy || running} className={action} onClick={() => check()}>
          {running ? "正在验收…" : isolated ? "核对隔离测试" : comparing ? "验收各候选" : "验收合并结果"}</button>}
      </>}
    </div>
    {enabled && <p>{detail[profile]}</p>}
    {!isolated && report?.profile !== "isolated" && <p className="text-[var(--text-muted)]">大仓库按改动、依赖和调用方增量检查。用例仅适用于可解析的单一纯函数。全程不执行项目脚本，不调用模型。</p>}
    {enabled && isolated && review && <div className="grid min-w-0 gap-2 rounded-lg border border-amber-500/50 p-3" aria-label="核对测试范围">
      <TestFiles info={review} />
      <p>基线 {review.base.slice(0, 10)} · 每份快照 {review.fileCount} 个文件 · 共 {review.inputs.length} 个独立容器</p>
      {review.inputs.map(item => <div key={item.snapshotDigest + item.runIds[0]} className="break-all">
        <strong>{item.runIds.map(alias).join(" + ")}</strong>
        <div className="flex flex-wrap gap-x-3 text-[var(--text-muted)]">
          <span>快照 <code title={item.snapshotDigest}>{item.snapshotDigest.slice(0, 12)}</code></span>
          <span>{Math.ceil(item.bytes / 1024)} KiB</span>
        </div>
        <p>{item.changed.join("、")}</p>
      </div>)}
      <p>将执行项目代码。每个容器禁网、只读，不挂载宿主目录，不安装依赖。测试限时 {review.limits.seconds} 秒，
        {review.limits.cpus} 核、{review.limits.memoryMiB} MiB、最多 {review.limits.pids} 个进程。</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={action} disabled={busy || running} onClick={() => check(review.ticket)}>确认运行隔离测试</button>
        <button type="button" disabled={busy || running} onClick={() => setReview(undefined)}>取消测试</button>
      </div>
    </div>}
    {report && !review && <>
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
          {result.checks.filter(c => c.kind === "projectTests").map(c => <CheckResult key={c.kind} check={c} />)}
          {result.projectCases && <p className="mt-2 break-all">
            {result.projectCases.total} 个项目用例 · {result.projectCases.path} ·{" "}
            <span className="font-mono" title={result.projectCases.digest}>{result.projectCases.digest.slice(0,10)}</span>
          </p>}
          {result.projectTests && <div className="mt-2 grid gap-1">
            <TestFiles info={result.projectTests} />
            <p>快照 <span title={result.projectTests.snapshotDigest}>{result.projectTests.snapshotDigest.slice(0, 12)}</span>
              {" · "}{(result.projectTests.durationMs / 1000).toFixed(1)} 秒
              {" · "}{result.projectTests.cleaned ? "容器已清理" : "容器清理未核实"}</p>
          </div>}
          {result.scopes?.map(scope => <CheckedScope key={scope.language} scope={scope} />)}
          {result.checks.filter(c => c.kind !== "projectTests").map(c => <CheckResult key={c.kind} check={c}
            partialTypes={result.scopes?.some(scope => !!scope.partialTypeFiles)} />)}
        </article>)}
      </div>
    </>}
  </section>
}
