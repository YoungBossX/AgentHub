"use client"

import { useEffect, useState } from "react"
import { ArrowLeft, GitBranch, GitCompareArrows } from "lucide-react"
import { apiUrl } from "@/lib/api-core"
import { provider, roomRequest, type Speaker, type Suggestion } from "@/lib/room-client"

const border = "rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3"
const button = "rounded-lg px-3 py-2 font-medium hover:bg-[var(--surface-muted)] disabled:opacity-50"
const primary = "rounded-lg bg-[var(--primary)] px-4 py-2 font-medium text-[var(--primary-foreground)] disabled:opacity-50"
const titles: Record<string, string> = {
  running: "等待各分支交付", ready: "可以核对差异", applied: "已应用到会话", conflict: "存在文件冲突",
  stale: "项目或基线已变化", blocked: "未收齐可用补丁", failed: "执行失败", interrupted: "已中断",
  unresolved: "写入中断，请到文件编辑记录核对", applying: "正在写入", prepared: "已记录采纳请求，请检查编辑记录",
  invalid: "补丁为空、范围不符或证据已变化", completed: "已生成补丁", cancelled: "已取消", queued: "排队中",
  streaming: "开发中", collecting_diff: "收集差异", applying_changes: "写入独立工作树", waiting_approval: "等待审批",
}
type Common = { url: string; busy: boolean; run: (action: () => Promise<void>) => void; close: () => void }
type Proposal = { ticket: string; members: Speaker[]; files: string[]; base: string; topic: { message: string; quote?: string } }
type Candidate = { bot: Speaker; runId: string; state: string; files: string[]; assignment: string; patch: string
  added?: number; removed?: number; outcome?: string | null }
type Batch = { id: string; state: string; mode: string; base: string; conflicts?: string[]; candidates: Candidate[]
  selected?: string[]; receipt?: { patch: string; files: { path: string }[] } }
type Review = { ticket: string; patch: string; runIds: string[] }

function MatchingPatches({ candidates }: { candidates: Candidate[] }) {
  const patches = new Map<string, string[]>()
  for (const { patch, bot } of candidates) {
    if (patch) patches.set(patch, [...(patches.get(patch) ?? []), "@" + bot.alias])
  }
  return Array.from(patches.values()).filter(group => group.length > 1).map(group =>
    <p key={group[0]} className="rounded-lg bg-[var(--surface-muted)] px-3 py-2" role="status">
      {group.join("、")} 的 {group.length} 份补丁内容相同。采纳时仅应用一份。</p>)
}

function Back({ busy, close }: Pick<Common, "busy" | "close">) {
  return <button type="button" disabled={busy} className={button + " flex items-center gap-1"} onClick={close}>
    <ArrowLeft size={14} /> 返回群聊</button>
}

export function AssignWork({ url, busy, run, close, writers, mode, postId, version, started, draft }: Common & {
  draft?: Suggestion[]
  writers: Speaker[]; mode: "split" | "compare"; postId: string; version: number; started: (batch: string) => Promise<void>
}) {
  const comparing = mode === "compare"
  const [selected, setSelected] = useState(() => draft?.map(s => s.botId) ?? writers.slice(0, 2).map(m => m.id))
  const [instructions, setInstructions] = useState<Record<string, string>>(() =>
    Object.fromEntries((draft ?? []).map(s => [s.botId, s.text])))
  const [approval, setApproval] = useState<Proposal>()
  const assignments = comparing ? [] : selected.map(id => instructions[id]?.trim() ?? "")
  const valid = selected.length >= 2 && selected.length <= 4 && assignments.every(Boolean)
  const request = { mode, postId, members: selected, assignments, version }
  return <section className="grid min-w-0 gap-3 text-xs leading-5" aria-label="安排开发">
    <header className="flex items-center justify-between gap-2"><strong className="flex items-center gap-1.5 text-sm">
      <GitBranch size={16} /> {comparing ? "同题择优" : "并行开发"}</strong><Back busy={busy} close={close} /></header>
    {writers.length < 2 ? <p>请在群里加入至少两位已授权此项目、可写入代码的自定义 CLI 助手。</p> : approval ? <>
      <blockquote className={border + " max-h-28 overflow-auto whitespace-pre-wrap break-all"}>
        {approval.topic.message}{approval.topic.quote && "\n引用 · " + approval.topic.quote}</blockquote>
      {approval.members.map((m, index) => <div key={m.id} className={border + " break-all"}>
        <strong>@{m.alias} · {provider(m.adapter)} · {m.launch.model || "默认模型"}</strong>
        {!comparing && <><p className="whitespace-pre-wrap">{assignments[index]}</p>{m.duty && <p>职责 · {m.duty}</p>}</>}</div>)}
      <details open className={border}>
        <summary>受管快照 {approval.base.slice(0, 8)} · {approval.files.length} 个可见文件</summary>
        <ul className="mt-2 max-h-32 overflow-auto break-all font-mono">{approval.files.map(f => <li key={f}>{f}</li>)}</ul>
      </details>
      <p>每位助手使用独立 Git 工作树，{comparing ? "接收相同题面，不共享答案" : "接收上方话题、自己的职责和分工"}，可读取快照中的代码。每人调用一次，共 {selected.length} 次，可能产生费用。同一服务限流时排队。不会自动采纳、更改原项目或推送。</p>
      <footer className="flex justify-end gap-2">
        <button type="button" className={button} disabled={busy} onClick={() => setApproval(undefined)}>返回调整</button>
        <button type="button" className={primary} disabled={busy} onClick={() => run(async () => {
          const response = await roomRequest<{ post: { batch: { id: string } } }>(url, "POST",
            { ...request, confirm: true, ticket: approval.ticket })
          await started(response.post.batch.id)
        })}>确认并启动</button>
      </footer>
    </> : <>
      <p>{comparing ? "选择 2 至 4 位助手独立完成同一个需求。对比差异后仅可采纳一个方案。"
        : "选择 2 至 4 位助手，分配不同文件。多份补丁涉及同一文件时暂停合并。"}仅修改受管项目中已有的文本文件。</p>
      {draft && <p>已按讨论结论填入建议分工。请核对并修改，确认前不会启动。</p>}
      {writers.map(m => <div className={border} key={m.id}>
        <label className="flex items-center gap-2 break-all font-medium">
          <input type="checkbox" checked={selected.includes(m.id)} disabled={busy}
            onChange={e => setSelected(e.target.checked ? [...selected, m.id] : selected.filter(id => id !== m.id))} />
          @{m.alias} · {provider(m.adapter)} · {m.launch.model || "默认模型"}</label>
        {!comparing && selected.includes(m.id) && <textarea aria-label={"@" + m.alias + " 的分工"} rows={2} maxLength={1200}
          className="mt-2 w-full rounded-md bg-[var(--surface-muted)] px-3 py-2" placeholder="说明修改目标和文件范围"
          disabled={busy} value={instructions[m.id] ?? ""}
          onChange={e => setInstructions({ ...instructions, [m.id]: e.target.value })} />}
      </div>)}
      <button type="button" className={primary + " justify-self-end"} disabled={busy || !valid}
        onClick={() => run(async () => setApproval(await roomRequest<Proposal>(url, "POST", request)))}>核对开发范围</button>
    </>}
  </section>
}

function Patch({ text }: { text: string }) {
  return <pre className="mt-2 max-h-[36dvh] overflow-auto rounded-lg bg-[var(--surface-muted)] p-2 font-mono text-xs leading-5">
    {text.split("\n").map((line, i) => <span className={"block min-w-max " + (
      line.startsWith("+") ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
      : line.startsWith("-") ? "bg-rose-500/10 text-rose-700 dark:text-rose-300" : ""
    )} key={i}>{line}</span>)}
  </pre>
}

export function CompareWork({ url, busy, run, close, backendUrl, updated }: Common & {
  backendUrl: string; updated: () => Promise<void>
}) {
  const [view, setView] = useState<Batch>()
  const [review, setReview] = useState<Review>()
  const [selection, setSelection] = useState("")
  const comparing = view?.mode === "compare"
  const [error, setError] = useState(false)
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    let live = true
    let timeout: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const result = await roomRequest<Batch>(url)
        if (!live) return
        setView(result)
        setError(false)
        if (result.state === "running") timeout = setTimeout(poll, 1800)
      } catch {
        if (live) setError(true)
      }
    }
    void poll()
    return () => { live = false; clearTimeout(timeout) }
  }, [url, refresh])
  function reload() { setReview(undefined); setSelection(""); setRefresh(n => n + 1) }
  return <section className="grid min-w-0 gap-3 text-xs leading-5" aria-label="开发成果">
    <header className="flex flex-wrap items-center gap-1">
      <strong className="mr-auto flex items-center gap-1.5 text-sm">
        <GitCompareArrows size={16} /> {view ? titles[view.state] || "核对交付" : "加载开发进度"}</strong>
      <button type="button" className={button} disabled={busy} onClick={reload}>刷新进度</button>
      <Back busy={busy} close={close} />
    </header>
    {error && <p role="alert">进度同步失败，请刷新重试。</p>}
    {view && <><p>基线 {view.base.slice(0, 8)} · 仅核对范围和文件版本。未执行项目代码或业务测试。</p>
      {view.conflicts?.length ? <p role="alert" className="break-all">多个分支修改了 {view.conflicts.join("、")}，请重新分工。</p> : null}
      {comparing && <MatchingPatches candidates={view.candidates} />}
      <div className={"grid min-w-0 gap-2 " + (comparing ? "sm:grid-cols-2" : "")}>
      {view.candidates.map(item => <article className={border + " min-w-0 break-all " +
        (selection === item.runId ? "ring-2 ring-[var(--primary)]" : "")} key={item.runId}>
        <div className="flex flex-wrap items-center gap-2">
          <strong className="mr-auto">@{item.bot.alias} · {provider(item.bot.adapter)}</strong>
          <span>{item.outcome === "no_patch" ? "未生成补丁，不能采纳" : titles[item.state] ?? "处理中"}</span>
          {view.state === "running" && !["completed", "failed", "interrupted", "cancelled"].includes(item.state) &&
            <button type="button" disabled={busy} className={button} onClick={() => run(async () => {
              await roomRequest(apiUrl(backendUrl, "/task-runs/" + item.runId + "/interrupt"), "POST", {})
              reload()
            })}>中断此分支</button>}
        </div>
        <p>{comparing ? (item.bot.launch.model || "默认模型") : item.assignment}</p>
        {item.patch && <p className="text-[var(--text-muted)]">{item.files.length} 个文件 · +{item.added} −{item.removed}</p>}
        {item.patch && <Patch text={item.patch} />}
        {view.state === "applied" && view.selected?.includes(item.runId) && <strong>已采纳</strong>}
        {comparing && item.patch && view.state === "ready" && <label className="mt-2 flex cursor-pointer items-center gap-2">
          <input type="radio" name="candidate" disabled={busy || !!review} checked={selection === item.runId}
            onChange={() => setSelection(item.runId)} />选择 @{item.bot.alias} 的方案</label>}
      </article>)}
      </div>
      {view.receipt && <Patch text={view.receipt.patch} />}
      {view.state === "ready" && !error && (review ? <>
        <strong>即将应用到会话的差异</strong>
        <Patch text={review.patch} />
        <p>只写入此会话。操作会留下用户编辑记录，原仓库保持不变。</p>
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" disabled={busy} className={button} onClick={reload}>返回对比</button>
          <button type="button" disabled={busy} className={primary} onClick={() => run(async () => {
            const result = await roomRequest<{ state: string }>(url + "/apply", "POST",
              { confirm: true, ticket: review.ticket, runIds: review.runIds })
            reload()
            await updated()
            if (result.state !== "applied") throw new Error("未完成写入，请核对编辑记录。")
          })}>确认应用到会话</button>
        </div>
      </> : <button type="button" className={primary + " justify-self-end"} disabled={busy || (comparing && !selection)} onClick={() => run(async () => {
          const runIds = comparing ? [selection] : view.candidates.map(c => c.runId)
          const preview = await roomRequest<Review>(url + "/apply", "POST", { runIds })
          setReview({ ...preview, runIds })
        })}>{comparing ? "核对选中方案" : "核对合并差异"}</button>)}
    </>}
  </section>
}
