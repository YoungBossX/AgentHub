"use client"

import { useState } from "react"
import { roomRequest } from "@/lib/room-client"

type Kind = "source" | "diff"
type Hit = { path: string; kind: Kind; version: string; lines: number; line: number; sample: string }
export type Reference = Pick<Hit, "path" | "kind" | "version"> & { start: number; end: number }
const field = "rounded-md border border-[var(--border)] bg-[var(--surface)] p-1.5"

export function RoomEvidence({ url, busy, run, sources, change }: {
  url: string; busy: boolean; run: (fn: () => Promise<void>) => void
  sources: Reference[]; change: (refs: Reference[]) => void
}) {
  const [query, setQuery] = useState("")
  const [kind, setKind] = useState<Kind>("source")
  const [hits, setHits] = useState<Hit[]>()
  return <details className="min-w-0 rounded-lg border border-[var(--border)] p-2">
    <summary className="cursor-pointer font-medium">引用项目代码{sources.length ? " · " + sources.length : ""}</summary>
    <p className="my-2 leading-5">仅检索受管项目已导入的文本。可留空查看文件；差异与导入版本比较。最多 4 段，每段 60 行、3,000 字符，合计 6,000 字符。下一步可核对原文。</p>
    <div className="flex flex-wrap gap-2">
      <select aria-label="检索类型" value={kind} className={field} disabled={busy}
        onChange={e => { setKind(e.target.value as Kind); setHits(undefined) }}>
        <option value="source">源码</option><option value="diff">差异</option>
      </select>
      <input className={field + " min-w-0 flex-1"} aria-label="检索代码" value={query} maxLength={120}
        disabled={busy} placeholder="路径或关键字" onChange={e => { setQuery(e.target.value); setHits(undefined) }} />
      <button type="button" className={field} disabled={busy} onClick={() => run(async () => {
        const result = await roomRequest<{ hits: Hit[] }>(url + "/evidence", "POST", { query, kind })
        setHits(result.hits)
      })}>查找</button>
    </div>
    {hits && <div className="my-2 grid max-h-44 gap-2 overflow-auto">
      {!hits.length && <p>没有可用匹配。</p>}
      {hits.map((h, i) => <div key={i} className="flex min-w-0 items-center gap-2">
        <div className="min-w-0 flex-1"><p className="break-all">{h.path} · {h.line}/{h.lines} 行</p>
          <code className="block truncate">{h.sample}</code></div>
        <button type="button" className="text-[var(--primary)]" disabled={busy || sources.length >= 4} onClick={() =>
          change([...sources, { path: h.path, kind: h.kind, version: h.version, start: h.line, end: h.line }])}>添加引用</button>
      </div>)}
      {hits.length === 60 && <p>仅列出前 60 项，请缩小检索范围。</p>}
    </div>}
    {sources.map((s, i) => <div key={i} className="mt-2 flex flex-wrap items-center gap-2">
      <span className="break-all">{s.path} · {s.kind === "source" ? "源码" : "差异"}</span>
      {(["start", "end"] as const).map(key => <label key={key}>{key === "start" ? "起始行" : "结束行"}
        <input type="number" className={field + " w-20"} min={1} value={s[key] || ""} disabled={busy} onChange={e =>
          change(sources.map((ref, j) => j === i ? { ...ref, [key]: Number(e.target.value) } : ref))} /></label>)}
      <button type="button" disabled={busy} onClick={() => change(sources.filter((_, j) => i !== j))}>移除</button>
    </div>)}
  </details>
}
