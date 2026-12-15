"use client"

import { createContext, useState } from "react"
import { controlledRequest, responseErrorMessage } from "@/lib/api-core"

export const GitHubTaskDraft = createContext<((text: string) => void) | null>(null)

type Review = {ticket: string; head: string; branch: string}
const field = "w-full rounded border border-[var(--border)] bg-transparent px-2 py-1.5"
const button = "rounded border border-[var(--border)] px-3 py-1.5 text-xs disabled:opacity-50"

export function DraftPull({ url, remote, repository, revision, head }: {
  url: string; remote: string; repository: string; revision: string; head: string
}) {
  const [base, setBase] = useState("")
  const [title, setTitle] = useState("")
  const [description, setDescription] = useState("")
  const [review, setReview] = useState<Review>()
  const [created, setCreated] = useState<number>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  async function submit() {
    if (busy) return
    setBusy(true)
    setError("")
    try {
      const response = await controlledRequest(fetch, url + "/github/pulls", {
        method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ remote, repository, revision, title, description, base,
          action: review ? "create" : "preview", confirm: !!review, ticket: review?.ticket }),
      })
      if (!response.ok) throw new Error(await responseErrorMessage(response, "无法处理草稿 PR"))
      const result = await response.json()
      if (result.head !== head) throw new Error("提交已变化，请刷新。")
      if (!review) setReview(result)
      else if (Number.isSafeInteger(result.number)) setCreated(result.number)
      else throw new Error("未能核实创建结果，请查看 GitHub。")
    } catch (e) {
      setReview(undefined)
      setError(e instanceof Error ? e.message : "请检查 GitHub 状态后重试。")
    } finally { setBusy(false) }
  }
  return <details className="rounded-md border border-[var(--border)] p-3 text-sm">
    <summary className="cursor-pointer font-medium">新建草稿 PR</summary>
    {created ? <a className="text-[var(--primary)]" target="_blank" rel="noopener noreferrer"
      href={"https://github.com/" + repository + "/pull/" + created}>查看草稿 PR #{created}</a> :
      <fieldset disabled={busy} className="mt-3 grid gap-2">
        <p className="text-xs">仅使用已推送的同名分支。预览不会联网，确认后将分支、标题与说明发送到 GitHub。</p>
        <label>目标分支<input className={field} readOnly={!!review} value={base} onChange={e=>setBase(e.target.value)} placeholder="如 main" maxLength={100} /></label>
        <label>PR 标题<input className={field} readOnly={!!review} value={title} onChange={e=>setTitle(e.target.value)} maxLength={140}/></label>
        <label>PR 说明<textarea className={field} readOnly={!!review} value={description} onChange={e=>setDescription(e.target.value)} maxLength={4000}/></label>
        {review && <><p className="break-all">{repository} · {review.branch} → {base} · {head.slice(0,12)}</p>
          <button type="button" className={button} onClick={()=>setReview(undefined)}>返回修改</button></>}
        {error && <p role="alert" className="text-rose-600">{error}</p>}
        <button type="button" className={button} disabled={!title.trim() || !description.trim() || !base.trim()}
          onClick={submit}>{busy ? "处理中…" : review ? "确认发送到 GitHub" : "预览草稿"}</button>
      </fieldset>}
  </details>
}
