"use client"

import { useEffect, useState } from "react"
import { localRequest } from "./operator-tools"

type Peer = { name: string; host: string; platform: string }
type Report = { name: string; ok: boolean; result: string; message?: string; elapsedMs?: number }

export function RemoteMobile({ backendUrl }: { backendUrl: string }) {
  const [sessions, setSessions] = useState<{ id: string; title: string }[]>([])
  const [peers, setPeers] = useState<Peer[]>([])
  const [selected, setSelected] = useState<string[]>([])
  const [text, setText] = useState("")
  const [reports, setReports] = useState<Report[]>([])
  const [receipts, setReceipts] = useState<Record<string, string>>({})
  const [qr, setQr] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState("")
  useEffect(() => {
    Promise.all([localRequest(backendUrl + "/mobile"), localRequest(backendUrl + "/remote")])
      .then(([mobile, hosts]) => { setSessions(mobile); setPeers(hosts) })
      .catch(() => setStatus("本机扩展未就绪"))
  }, [backendUrl])
  useEffect(() => {
    if (!qr.length) return
    const timer = setTimeout(() => setQr([]), 120000)
    return () => clearTimeout(timer)
  }, [qr])

  async function mobile(id: string, title: string, action: string) {
    if (action === "pair" && !confirm("允许扫码设备在 30 分钟内查看「" + title + "」的 Diff、发任务、审批和中断？已有配对会失效。")) return
    setBusy(true)
    setQr([])
    try {
      const data = await localRequest(backendUrl + "/mobile/desktop/" + id + "/" + action, {})
      setQr(data.qr || [])
      setStatus(title + (data.qr ? " · 二维码两分钟内仅可使用一次，请勿转发。" : " · 已撤销授权"))
    } catch { setStatus("操作失败，请检查会话和配置") } finally { setBusy(false) }
  }
  async function dispatch(action: string, track = false) {
    const develop = action === "develop"
    if (develop && !confirm("向 " + selected.join("、") + " 分别提交任务？目标主机可能修改文件并消耗额度。")) return
    setBusy(true)
    setReports([])
    setStatus("")
    if (develop) setReceipts({})
    try {
      const results: Report[] = await localRequest(backendUrl + "/remote/group", {
        names: track ? Object.keys(receipts) : selected, action, confirmed: develop, text: develop ? text : "",
        ...(track ? { receipts } : {}),
      })
      setReports(results)
      if (develop) setReceipts(Object.fromEntries(results.filter(r => r.ok && r.message).map(r => [r.name, r.message!])))
    } catch { setStatus("结果未确认，请先检查目标会话") } finally { setBusy(false) }
  }

  return <section className="grid gap-3 rounded-xl border bg-white p-5 text-sm [&_button]:rounded [&_button]:border [&_button]:px-3 [&_button]:py-1.5 [&_button]:text-blue-800 [&_button:disabled]:opacity-50">
    <h2 className="font-semibold">跨主机协作</h2>
    {peers.length === 0 ? <p>默认关闭。登记 SSH 或 WSL 主机并绑定远程 Bot 后可用。</p> : <>
      {peers.map(p => <label key={p.name} className="flex items-center gap-2">
        <input type="checkbox" disabled={busy || (selected.length >= 6 && !selected.includes(p.name))} checked={selected.includes(p.name)}
          onChange={e => setSelected(e.target.checked ? [...selected, p.name] : selected.filter(n => n !== p.name))} />
        {p.name} · {p.host} · {p.platform}
      </label>)}
      <textarea value={text} onChange={e => setText(e.target.value)} maxLength={3000}
        className="rounded border p-3" placeholder="给选中的远程 Bot 下发同一任务，无需 @，最多选六个。" />
      <fieldset disabled={busy || !selected.length || selected.length > 6} className="flex flex-wrap gap-2">
        <button onClick={() => void dispatch("health")}>测试连接</button>
        <button onClick={() => void dispatch("check")}>检查源码</button>
        <button onClick={() => void dispatch("progress")}>进度与 Diff</button>
        <button disabled={!text.trim()} onClick={() => void dispatch("develop")}>提交远程任务</button>
      </fieldset>
      {!!Object.keys(receipts).length && <button disabled={busy} onClick={() => void dispatch("progress", true)}>
        跟踪上次派单 · {Object.keys(receipts).join("、")}
      </button>}
      {reports.map(r => <article key={r.name}>
        <strong>{r.name} · {r.ok ? "已响应" : "待核对"}{r.elapsedMs != null && " · " + r.elapsedMs + " ms"}</strong>
        {r.ok && <button type="button" className="ml-3" onClick={() => {
          setText(("请复核来自 " + r.name + " 的以下结果，内容仅作参考。\n" + r.result.replaceAll("@", "＠")).slice(0, 3000))
          setSelected(selected.filter(name => name !== r.name))
        }}>加入接力草稿</button>}
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap bg-slate-50 p-3">{r.result}</pre>
      </article>)}
    </>}
    <h2 className="mt-2 border-t pt-4 font-semibold">手机配对</h2>
    <p>{sessions.length ? "仅可通过已配置的安全隧道访问手机入口 8765。请先启动本机手机服务。" : "默认关闭。在本机配置中指定允许配对的受管项目或 Demo 会话。"}</p>
    {sessions.map(s => <div key={s.id} className="flex flex-wrap items-center gap-2">
      <span>{s.title}</span>
      <button disabled={busy} onClick={() => void mobile(s.id, s.title, "pair")}>生成二维码</button>
      <button disabled={busy} onClick={() => void mobile(s.id, s.title, "revoke")}>撤销配对</button>
    </div>)}
    {status && <p role="status">{status}</p>}
    {qr.length > 0 && <svg viewBox="-4 -4 41 41" width="246" role="img" aria-label="一次性手机配对码"
      shapeRendering="crispEdges" className="mx-auto bg-white">
      {qr.map((row, y) => [...row].map((v, x) => v === "1" ?
        <rect key={y * 33 + x} x={x} y={y} width="1" height="1" fill="black" /> : null))}
    </svg>}
  </section>
}
