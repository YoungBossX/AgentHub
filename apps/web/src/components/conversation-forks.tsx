"use client"

import { useEffect, useRef, useState } from "react"
import { GitFork } from "lucide-react"
import { roomRequest, provider, type Speaker } from "@/lib/room-client"

type Fork = { id: string; name: string; members: string[]; version: number }
type Index = { bots: Speaker[]; forks: Fork[] }
type Detail = Fork & {
  posts: { id: string; kind: "origin" | "user" | "turn" | "status"; text: string }[]
  activeId?: string; reason?: string
  snapshots: ({ id: string; historical: boolean; createdAt: string; paths: string[] } |
    { id: string; unavailable: true })[]
}
type Props = {
  sessionId: string; backendUrl: string; anchor?: { id: string; contentMd: string }
  onDraft?: (text: string) => void; onClose: () => void; changed: () => void
}
type Question = { ticket: string; topic: { quote: string; message: string }; bot: Speaker }
type Recovery = { ticket: string; patch: string; id: string }
const button = "rounded-md border border-[var(--border-strong)] px-2.5 py-1.5 hover:bg-[var(--surface-muted)] disabled:opacity-50"
const primary = "rounded-md bg-[var(--primary)] px-3 py-1.5 text-[var(--primary-foreground)] disabled:opacity-50"
const field = "w-full rounded-md border border-[var(--border-strong)] bg-[var(--surface)] p-2"
const panel = "space-y-2 rounded-lg border border-[var(--border-strong)] p-3"
const subtle = "text-xs leading-5 text-[var(--text-muted)]"
const excerpt = "max-h-52 overflow-auto whitespace-pre-wrap break-words rounded-md bg-[var(--surface-muted)] p-2 text-xs"

export function ConversationForks(props: Props) {
  const { sessionId, backendUrl, anchor, onClose } = props
  const base = backendUrl + "/sessions/" + encodeURIComponent(sessionId) + "/forks"
  const dialog = useRef<HTMLDialogElement>(null)
  const [index, setIndex] = useState<Index>()
  const [selected, setSelected] = useState<Fork>()
  const [bot, setBot] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  useEffect(() => {
    dialog.current?.showModal?.()
    let current = true
    roomRequest<Index>(base).then(value => { if (current) setIndex(value) })
      .catch(e => { if (current) setError(e.message) })
    return () => { current = false }
  }, [base])

  const member = index?.bots.find(b => b.id === bot) ?? index?.bots[0]
  async function create() {
    if (!member || !anchor || busy || !index) return
    setBusy(true); setError("")
    try {
      const fork = await roomRequest<Fork>(base, "POST", { messageId: anchor.id, botId: member.id })
      setIndex({ ...index, forks: [fork, ...index.forks] })
      setSelected(fork)
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  return <dialog aria-label="对话分叉" ref={dialog} onClose={onClose}
    className="m-auto max-h-[88dvh] w-[min(40rem,95vw)] overflow-auto rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 text-sm text-[var(--foreground)] shadow-xl backdrop:bg-black/30">
    <header className="mb-4 flex items-center gap-2">
      <GitFork size={17} /><strong className="mr-auto">对话分叉</strong>
      {selected && <button type="button" onClick={() => setSelected(undefined)}>全部分叉</button>}
      <button type="button" className={button} onClick={onClose}>关闭</button>
    </header>
    {error && <p role="alert">{error}</p>}
    {index && (selected ? <SideThread {...props} key={selected.id} url={base + "/" + selected.id}
      bot={index.bots.find(b => b.id === selected.members[0])} /> : <div className="space-y-4">
      {anchor && <div className={panel}>
        <strong>从这条消息开始</strong>
        <p className={excerpt}>{anchor.contentMd.slice(0, 500)}</p>
        <p className={subtle}>只在本机创建。提问前可核对截至这条消息的上下文，分叉助手不能读写文件。</p>
        {member ? <>
          <select aria-label="选择分叉助手" className={field} value={member.id} onChange={e => setBot(e.target.value)}>
            {index.bots.map(b => <option key={b.id} value={b.id}>{b.name} · @{b.alias} · {provider(b.adapter)}</option>)}
          </select>
          <button type="button" className={primary} disabled={busy} onClick={create}>创建分叉</button>
        </> : <p>请先创建并启用一位独立 CLI 助手。</p>}
      </div>}
      <p className={subtle}>{index.forks.length ? "本会话的分叉" : "还没有分叉。点击消息下方的分叉图标，另开一条讨论。"}</p>
      {index.forks.map(f => <button type="button" key={f.id} disabled={busy}
        className={button + " block w-full truncate text-left"} onClick={() => setSelected(f)}>{f.name}</button>)}
    </div>)}
  </dialog>
}

function SideThread({ url, bot, onDraft, onClose, changed }: Pick<Props, "onDraft" | "onClose" | "changed"> & {
  url: string; bot?: Speaker
}) {
  const [thread, setThread] = useState<Detail>()
  const [text, setText] = useState("")
  const [question, setQuestion] = useState<Question>()
  const [files, setFiles] = useState<{ path: string; targetId: string }[]>()
  const [paths, setPaths] = useState<string[]>([])
  const [restore, setRestore] = useState<Recovery>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [note, setNote] = useState("")
  const generation = useRef(0)
  const messages = useRef<HTMLDivElement>(null)
  const active = thread?.activeId
  const loaded = !!thread
  const last = thread?.posts.at(-1)?.id
  useEffect(() => {
    if (messages.current) messages.current.scrollTop = messages.current.scrollHeight
  }, [last])
  useEffect(() => {
    let cancelled = false
    let timer: number | undefined
    async function load() {
      const id = ++generation.current
      try {
        const item = await roomRequest<Detail>(url)
        if (!cancelled && generation.current === id) { setThread(item); setError("") }
      } catch (e) { if (!cancelled && generation.current === id) setError((e as Error).message) }
      if (active && !cancelled) timer = window.setTimeout(load, 2000)
    }
    if (busy) return
    if (!loaded) void load()
    else if (active) timer = window.setTimeout(load, 2000)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [active, url, busy, loaded])

  async function run(action: () => Promise<void>) {
    if (busy) return
    setBusy(true); generation.current++
    setError(""); setNote(""); setQuestion(undefined); setRestore(undefined)
    try { await action() } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  async function refresh() { setThread(await roomRequest<Detail>(url)) }
  async function ask() {
    const result = await roomRequest<Question>(url + "/ask", "POST", {
      text, version: thread?.version, confirm: !!question, ticket: question?.ticket,
    })
    if (!question) return setQuestion(result)
    setText("")
    await refresh()
  }
  async function save(historical: boolean) {
    await roomRequest(url + "/snapshots", "POST", historical ? { historical } : { paths })
    setPaths([]); setFiles(undefined); setNote("已保存到本机，不随提问发送。")
    await refresh()
  }
  async function recover(id: string) {
    const endpoint = url + "/snapshots/" + id + "/restore"
    if (!restore || restore.id !== id) return setRestore({ ...await roomRequest<Recovery>(endpoint, "POST", {}), id })
    const receipt = await roomRequest<{ state: string }>(endpoint, "POST", { confirm: true, ticket: restore.ticket })
    if (receipt.state !== "applied") throw new Error("恢复未完成，请先到用户修改记录核对文件状态。")
    setNote("已按预览恢复为用户修改。请重新运行检查。")
    changed()
    await refresh()
  }

  const labels = { origin: "分叉起点", user: "你", turn: bot?.name ?? "助手", status: "状态" }
  return <div className="space-y-3">
    <div className="flex items-center gap-2">
      <span className="mr-auto font-medium">{bot ? bot.name + " · " + provider(bot.adapter) : "助手不可用"}</span>
      <button type="button" disabled={busy} onClick={() => run(refresh)}>刷新</button>
    </div>
    {error && <p className="text-red-600" role="alert">{error}</p>}
    {note && <p role="status">{note}</p>}
    {thread && <>
      <div ref={messages} className="max-h-[32dvh] space-y-2 overflow-auto">
        {thread.posts.map(p => <div key={p.id} className={panel}>
          <strong className={subtle}>{labels[p.kind]}</strong>
          <p className="whitespace-pre-wrap break-words">{p.text}</p>
          {p.kind === "turn" && onDraft && <button type="button" className={button}
            onClick={() => { onDraft(p.text); onClose() }}>带回主线草稿</button>}
        </div>)}
      </div>
      {active ? <button type="button" disabled={busy} className={button} onClick={() => run(async () => {
        await roomRequest(url + "/stop/" + active, "POST", {}); await refresh()
      })}>停止本次提问</button> : <>
        {thread.reason && <p className={subtle}>{thread.reason}</p>}
        <textarea className={field} disabled={busy || !bot} value={text} maxLength={1400} aria-label="分叉问题"
          placeholder="单独提问，不打断主任务" onChange={e => { setText(e.target.value); setQuestion(undefined) }} />
        {question && <div className={panel}>
          <p>仅向 @{question.bot.alias} 发送下列对话片段和问题，消耗一次模型调用。</p>
          <pre className={excerpt}>{question.topic.quote}</pre><p className="break-words">{question.topic.message}</p>
        </div>}
        <button type="button" className={primary} disabled={busy || !text.trim() || !bot}
          onClick={() => run(ask)}>{question ? "确认发送一次" : "预览提问"}</button>
      </>}
      <div className={panel}>
        <strong>代码快照</strong>
        <p className={subtle}>会话空闲时可保存已完成修改的受管文本。历史版本只取分叉起点对应的文件修改。恢复不会切换 Git 分支。</p>
        <div className="flex flex-wrap gap-2">
          <button className={button} type="button" disabled={busy} onClick={() => run(() => save(true))}>提取起点版本</button>
          <button className={button} type="button" disabled={busy} onClick={() => run(async () => {
            setFiles(await roomRequest(url + "/files")); setPaths([])
          })}>选择当前文件</button>
        </div>
        {files && (files.length ? <>
          <div className="max-h-40 overflow-auto">{files.map(f => <label key={f.path} className="block break-all py-1">
            <input type="checkbox" className="mr-2" checked={paths.includes(f.path)} disabled={busy ||
              (!paths.includes(f.path) && (paths.length >= 8 || files.some(v => paths.includes(v.path) && f.targetId !== v.targetId)))}
              onChange={e => setPaths(e.target.checked ? [...paths, f.path] : paths.filter(p => p !== f.path))} />{f.path}
          </label>)}</div>
          <button className={button} type="button" disabled={busy || !paths.length} onClick={() => run(() => save(false))}>保存当前快照</button>
        </> : <p>还没有可核对的已完成修改。</p>)}
        {thread.snapshots.map(s => "unavailable" in s
          ? <p key={s.id} className={subtle}>快照校验失败，已禁止恢复。</p>
          : <div key={s.id} className="space-y-1 border-t border-[var(--border-strong)] pt-2">
          <p className={subtle}>{s.historical ? "起点版本" : "手动保存"} · {new Date(s.createdAt + "Z").toLocaleString("zh-CN")}</p>
          <p className="break-all">{s.paths.join("、")}</p>
          {restore?.id === s.id && <>
            <pre className={excerpt}>{restore.patch}</pre>
            <p>确认后覆盖预览中的文件内容，记为用户修改。未选文件保留。</p>
          </>}
          <button type="button" disabled={busy} className={button} onClick={() => run(() => recover(s.id))}>
            {restore?.id === s.id ? "确认恢复文件" : "预览恢复"}
          </button>
        </div>)}
      </div>
    </>}
  </div>
}
