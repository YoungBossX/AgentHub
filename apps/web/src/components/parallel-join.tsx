"use client"

import { useState } from "react"
import type { SessionTask } from "@/lib/api"
import { apiUrl, controlledRequest, responseErrorMessage } from "@/lib/api-core"

type Group = { writers: string[]; joinId: string }
type Props = {
  anchor: SessionTask; tasks: SessionTask[]; backendUrl?: string
  fetcher?: typeof fetch; onChange?: () => void
}

export function ParallelJoin({ anchor, tasks, backendUrl, fetcher = fetch, onChange }: Props) {
  const [choice, setChoice] = useState("")
  const [text, setText] = useState("")
  const [busy, setBusy] = useState(false)
  const [feedback, setFeedback] = useState("")
  const group = (anchor.planJson.groupAssignment as { parallel?: Group } | undefined)?.parallel
  if (!group || group.joinId !== anchor.id) return null
  const writers = tasks.filter(t => t.createdByMessageId === anchor.createdByMessageId &&
    (group.writers.includes(t.id) || (t.planJson.workerPurpose === "delegate" &&
      t.planJson.parallelGroup === anchor.planJson.parallelGroup &&
      group.writers.includes(String(t.planJson.parallelRootId)))))
  const total = group.writers.length + writers.filter(t => !group.writers.includes(t.id)).length
  const completed = writers.filter(t => t.taskRuns.at(-1)?.state === "completed").length
  const waiting = writers.some(t => t.taskRuns.at(-1)?.errorCode === "WORKER_WAITING")
  const failed = writers.some(t => t.taskRuns.at(-1)?.errorCode !== "WORKER_WAITING" &&
    ["failed", "interrupted"].includes(t.taskRuns.at(-1)?.state ?? ""))
  const verified = anchor.integrationArtifacts?.find(record => record.verified)
  const info = anchor.planJson.integration as { artifactId?: string } | undefined
  const conflict = anchor.integrationArtifacts?.find(r => r.artifactType === "conflict" && r.artifactId === info?.artifactId)
  const selected = writers.find(t => t.id === choice)
  const blocked = !verified && !!conflict && completed === total
  const status = verified ? "合并已验证" : blocked ? "合并受阻" : failed ? "等待重试失败分支" :
    waiting ? "等待答复或委派结果" : completed === total ? "等待合并验证" : "独立工作树执行中"

  async function act(rework: boolean) {
    if (!backendUrl || busy || !conflict || (rework && (!selected || !text.trim()))) return
    const body = rework ? JSON.stringify({
      previousRunId: selected?.taskRuns.at(-1)?.id, conflictId: conflict.artifactId, text: text.trim(),
    }) : undefined
    setBusy(true)
    setFeedback("")
    try {
      const path = "/tasks/" + encodeURIComponent(rework ? choice : anchor.id) + "/integration/" + (rework ? "rework" : "retry")
      const res = await controlledRequest(fetcher, apiUrl(backendUrl, path), {
        method: "POST", headers: body ? { "Content-Type": "application/json" } : undefined, body,
      })
      if (!res.ok) throw new Error(await responseErrorMessage(res, "操作未完成，请刷新后重试。"))
      const result = await res.json()
      setFeedback(rework ? "修订分支已排队" : result.status === "ready" ? "合并已完成" : "仍有冲突或验证未通过")
      if (rework) setText("")
    } catch (e) { setFeedback(e instanceof Error ? e.message : "操作失败") }
    finally { setBusy(false); onChange?.() }
  }

  return <section aria-label="并行开发" className="mt-3 grid gap-2 rounded-lg border border-slate-200 bg-white p-3">
    <div className="flex flex-wrap items-center gap-2">
      <strong>并行开发 · {completed}/{total} 分支完成</strong>
      <span className={blocked ? "text-amber-800" : verified ? "text-emerald-700" : "text-slate-600"}>{status}</span>
    </div>
    {verified && <p className="break-words">{verified.mergeCommit?.slice(0, 10)} · {verified.combinedValidation?.map(v => v.targetId + " " + v.checks.join(" / ")).join(" · ")}</p>}
    {blocked && <><p className="break-words text-amber-800">{conflict.reason} {conflict.conflictingFiles?.join("、")}</p>
      {backendUrl && <div className="grid gap-2">
        <p>会话未合并。可指定一个 Bot 从原基线重做，保留其他分支。重做会再次调用模型。</p>
        <select aria-label="选择返工分支" className="min-w-0 rounded border p-1.5" disabled={busy}
          value={choice} onChange={e => setChoice(e.target.value)}>
          <option value="">选择返工分支</option>
          {writers.map(t => <option key={t.id} value={t.id}>@{String(t.planJson.agentMentionAlias)} · {t.title}</option>)}
        </select>
        <input aria-label="修订指令" maxLength={1200} placeholder="说明该分支应修改的文件和内容" disabled={busy}
          className="min-w-0 rounded border p-1.5" value={text} onChange={e => setText(e.target.value)} />
        <div className="flex flex-wrap gap-3">
          <button type="button" className="font-medium text-blue-700 disabled:opacity-40" disabled={busy || !selected || !text.trim()} onClick={() => void act(true)}>仅重做所选分支</button>
          <button type="button" disabled={busy} onClick={() => void act(false)}>仅重试合并验证</button>
        </div>
      </div>}
    </>}
    {feedback && <p role="status">{feedback}</p>}
  </section>
}
