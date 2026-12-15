"use client"

import { useState } from "react"
import { localRequest } from "./operator-tools"

type Tool = { name: string; provider: string; model?: string; coding: boolean
  accounts: { name: string; used: number; limit: number
    reported?: { samples: number; inputTokens: number; outputTokens: number } }[] }

export function CodingDraft({ base, path, source, disabled, onReplace }: {
  base: string; path: string; source: string; disabled: boolean; onReplace: (value: string) => void
}) {
  const [tools, setTools] = useState<Tool[]>()
  const [instruction, setInstruction] = useState("")
  const [proposal, setProposal] = useState<{ source: string; path: string; code: string }>()
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const url = base + "/operator"
  async function load() {
    try {
      setTools((await localRequest(url)).analysts.filter((item: Tool) => item.coding))
    } catch { setError("无法获取编码工具，请检查本机配置。") }
  }
  async function request(name: string, account: string) {
    if (!confirm("向 " + name + "（账号 " + account + "）发送文件路径、当前完整草稿和要求？可能联网并消耗额度。请确认 " + path + " 不含敏感信息。")) return
    setBusy(true)
    setProposal(undefined)
    setError("")
    try {
      const { code } = await localRequest(url + "/analysts/" + name + "/code", { source, path, account, instruction, confirm: true })
      setProposal({ source, path, code })
    } catch (e) { setError(e instanceof Error ? e.message : "未生成草稿") }
    finally { await load(); setBusy(false) }
  }
  return <fieldset disabled={disabled || busy} className="grid gap-2 rounded border p-2 [&_button]:rounded [&_button]:border [&_button]:p-2 [&_button:disabled]:opacity-50">
    <button type="button" onClick={() => { setError(""); void load() }}>{tools ? "刷新工具与用量" : "选择编码工具"}</button>
    {tools && (tools.length ? <>
      <p>仅生成备选草稿。今日调用次数包含分析与失败尝试，Token 为账号下工具回报的编码用量。</p>
      <textarea aria-label="修改要求" placeholder="说明希望如何修改当前文件" maxLength={2000} value={instruction}
        onChange={e => { setInstruction(e.target.value); setProposal(undefined) }} className="rounded border p-2" />
      {tools.map(t => t.accounts.map(a => <button key={t.name + "/" + a.name} type="button"
        disabled={!instruction.trim() || a.used >= a.limit || source.length > 24000} onClick={() => void request(t.name, a.name)}>
        {t.name} · {t.model || t.provider} · 账号 {a.name} · {a.used}/{a.limit} 次 · {a.reported
          ? a.reported.samples + " 次回报，输入 " + a.reported.inputTokens + " / 输出 " + a.reported.outputTokens : "Token 未回报"}
      </button>))}
      {source.length > 24000 && <p>草稿超过 24000 字符，无法发送。</p>}
    </> : <p>未启用编码工具。请在本机扩展配置中为受信工具开启 allowCode。</p>)}
    {error && <p role="alert">{error}</p>}
    {busy && <p role="status">正在生成备选草稿…</p>}
    {proposal && (proposal.path === path && proposal.source === source ? <>
      <pre className="max-h-48 overflow-auto">{proposal.code}</pre>
      <button type="button" onClick={() => { onReplace(proposal.code); setProposal(undefined) }}>替换编辑器草稿</button>
    </> : <p>当前源码已变化，请重新生成。</p>)}
  </fieldset>
}
