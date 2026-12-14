"use client"

import { useCallback, useEffect, useState } from "react"
import { controlledRequest, responseErrorMessage } from "@/lib/api-core"

type Account = { name: string; used: number; limit: number }
type Registry = {
  analysts: { name: string; provider: string; accounts: Account[]; host?: string }[]
  servers: { name: string; tools: string[] }[]
}
type Item = { name: string; kind: string; id: string }

export async function localRequest(url: string, body?: unknown) {
  const response = await controlledRequest(fetch, url, body === undefined ? { cache: "no-store" } : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  })
  if (!response.ok) throw Error(await responseErrorMessage(response, "请检查设置或输入内容"))
  return response.json()
}

const panel = "grid gap-3 rounded-xl border bg-white p-5 text-sm"
const action = "rounded-md border bg-white px-3 py-1.5 text-blue-800 hover:bg-blue-50 disabled:opacity-50"

export function OperatorTools({ backendUrl }: { backendUrl: string }) {
  const base = backendUrl + "/operator"
  const [registry, setRegistry] = useState<Registry>()
  const [items, setItems] = useState<Item[]>([])
  const [packages, setPackages] = useState("")
  const [bundle, setBundle] = useState("")
  const [text, setText] = useState("")
  const [result, setResult] = useState("")
  const [info, setInfo] = useState("")
  const [busy, setBusy] = useState(false)
  const refresh = useCallback(async () => {
    setRegistry(await localRequest(base))
    const ws = await localRequest(backendUrl + "/workspaces/demo")
    const path = base + "/packages/" + ws.id
    setPackages(path)
    setItems(await localRequest(path))
  }, [backendUrl, base])
  useEffect(() => {
    const timer = setTimeout(() => void refresh().catch(() => setInfo("本机扩展服务不可用")), 0)
    return () => clearTimeout(timer)
  }, [refresh])

  async function run(work: () => Promise<void>) {
    setBusy(true)
    setInfo("")
    try { await work() } catch (error) {
      setInfo(error instanceof SyntaxError ? "请填写有效 JSON" : String(error))
    } finally { setBusy(false) }
  }

  return <>
    <section className={panel}>
      <h2 className="font-semibold">分析 Bot 与 MCP 服务</h2>
      {!registry?.analysts.length && !registry?.servers.length ?
        <p>默认关闭。请在本机扩展配置中登记分析程序、账号或只读服务。</p> :
        <textarea className="rounded border p-3" value={text} onChange={e => setText(e.target.value)}
          maxLength={6000} placeholder="分析文本，或 MCP 参数 JSON。请勿输入凭据。" />}
      {registry?.analysts.map(bot => <div className="flex flex-wrap items-center gap-2" key={bot.name}>
        <strong>{bot.name}</strong><span>{bot.provider} · {bot.host || "本机"}</span>
        {bot.accounts.map(a => <button className={action} key={a.name} disabled={busy || !text.trim() || a.used >= a.limit}
          onClick={() => void run(async () => {
            if (!confirm("将输入发送给 " + bot.name + " 的 " + a.name + " 账号，可能产生费用。继续？")) return
            setResult("")
            try {
              setResult((await localRequest(base + "/analysts/" + bot.name, { account: a.name, text })).result)
            } finally { await refresh() }
          })}>{a.name} · 今日 {a.used}/{a.limit} · 分析</button>)}
      </div>)}
      {registry?.servers.map(server => <div className="flex flex-wrap items-center gap-2" key={server.name}>
        <strong>{server.name}</strong>
        {["", ...server.tools].map(tool => <button key={tool} className={action} disabled={busy}
          onClick={() => void run(async () => {
            setResult("")
            const query = tool ? { tool, arguments: JSON.parse(text || "{}") } : {}
            setResult((await localRequest(base + "/servers/" + server.name, query)).result)
          })}>{tool || "检查连接"}</button>)}
      </div>)}
      {result && <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-3">{result}</pre>}
    </section>
    {info && <p role="status" className="break-all text-sm">{info}</p>}
    <section className={panel}>
      <h2 className="font-semibold">分享 Bot 与 Skill</h2>
      <p>点击条目生成 JSON。分享前请检查提示词与引用资料，导入时请使用新名称或别名。</p>
      <div className="flex flex-wrap gap-2">{items.map(item =>
        <button key={item.id} disabled={busy} className={action} onClick={() => void run(async () => {
          const value = await localRequest(packages + "/" + item.kind + "/" + item.id, {})
          setBundle(JSON.stringify(value, null, 2))
        })}>{item.kind} · {item.name}</button>)}</div>
      <textarea className="h-44 rounded border p-3 font-mono" placeholder="粘贴配置 JSON" value={bundle}
        onChange={e => setBundle(e.target.value)} />
      <div className="flex gap-2">
        <button className={action} disabled={!bundle || busy} onClick={() => void run(async () => {
          await navigator.clipboard.writeText(bundle)
          setInfo("配置已复制")
        })}>复制配置</button>
        <button className={action} disabled={!packages || !bundle || busy} onClick={() => void run(async () => {
          await localRequest(packages, JSON.parse(bundle))
          setInfo("已导入，默认停用")
          await refresh()
        })}>导入新配置</button>
      </div>
    </section>
  </>
}
