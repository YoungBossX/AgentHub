"use client"

import { useEffect, useEffectEvent, useRef, useState } from "react"
import { MessagesSquare, X } from "lucide-react"
import { apiUrl } from "@/lib/api-core"
import { provider, roomRequest as request, type Discussion, type Speaker, type Suggestion } from "@/lib/room-client"
import { StartDiscussion, DiscussionStatus } from "./room-discussion"
import { AssignWork, CompareWork } from "./room-coding"
import { BotUsage } from "./bot-usage"

type Bot = { id: string; name: string; alias: string }
type Room = { id: string; name: string; members: string[]; version: number }
type Post = { id: string; sequence: number; kind: string; text: string; createdAt: string
  suggestions?: Suggestion[]; noChange?: boolean
  batch?: { id: string; base: string; mode: string; items: { bot: Speaker }[] }
  quote?: { id: string; text: string }; bot?: Bot; provider?: string; mentions?: string[]; action?: string; to?: string }
type Choice = { id: string; title: string; owner: string; targets: string[]; target: string; revision: string }
type Preview = { provider: string; ticket: string; preview: { member: { alias: string; name: string; role: string }; message: string; quote: string } }
type Changed = { room: Room; post: Post; sessionUpdatedAt: string }
type OnChange = (updatedAt: string, transferred: boolean) => void
type Draft = { text: string; quote?: Post }
type Directory = { rooms: Room[]; bots: Bot[] }
type Thread = { room: Room; posts: Post[]; more: boolean; speakers?: Speaker[]; writers?: Speaker[] | null; team?: Discussion; sessionUpdatedAt?: string }

const field = "min-w-0 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2"
const button = "rounded-lg px-3 py-2 font-medium hover:bg-[var(--surface-muted)] disabled:opacity-50"
const primary = "rounded-lg bg-[var(--primary)] px-4 py-2 font-medium text-[var(--primary-foreground)] disabled:opacity-50"

const actions: Record<string, string> = { ask: "提问", delegate: "委派分析", send: "观点", finish: "总结", reply: "回复", guide: "补充指令", answer: "答复" }
function author(p: Post) {
  if (p.kind === "turn") {
    const to = p.to === "user" ? "你" : p.to === "parent" ? "发起方" : p.to === "all" ? "" : "@" + p.to
    return "@" + p.bot?.alias + " · " + provider(p.provider) + " · " + actions[p.action!] + (to ? " → " + to : "")
  }
  if (p.kind === "intervention") return "我 · " + actions[p.action!]
  return p.bot ? "@" + p.bot.alias + " · 规划模型 " + p.provider : "我"
}

export function BotRooms({ backendUrl, sessionId, onChange }: { backendUrl: string; sessionId: string; onChange?: OnChange }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [open, setOpen] = useState(false)
  const [usage, setUsage] = useState(false)
  const [last, setLast] = useState("")
  return <>
    <button type="button" title="群聊" aria-label="群聊" aria-haspopup="dialog"
      className="flex min-h-9 min-w-9 items-center justify-center gap-1 rounded-md px-2 text-[11px] text-[var(--text-muted)] hover:bg-[var(--surface)] sm:min-h-8"
      onClick={() => { setOpen(true); dialog.current?.showModal() }}>
      <MessagesSquare size={14} /><span className="hidden sm:inline">群聊</span>
    </button>
    <dialog aria-label="会话群聊" ref={dialog} onClose={() => { setOpen(false); setUsage(false) }}
      className="m-auto max-h-[94dvh] w-[min(96vw,44rem)] rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-4 text-sm text-[var(--foreground)] shadow-xl backdrop:bg-black/40">
      <div className="mb-3 flex items-center gap-3"><h2 className="mr-auto text-base font-semibold">会话群聊</h2>
        <button type="button" className={button + " text-xs"} onClick={() => setUsage(!usage)}>{usage ? "返回群聊" : "用量与预算"}</button>
        <button type="button" aria-label="关闭群聊" onClick={() => dialog.current?.close()}><X size={18} /></button></div>
      {open && <div hidden={!usage}>
        <BotUsage key={sessionId} backendUrl={backendUrl} sessionId={sessionId} active={usage} />
      </div>}
      {open && <div hidden={usage}><Rooms base={apiUrl(backendUrl, "/sessions/" + sessionId + "/bot-rooms")}
        backendUrl={backendUrl} remember={setLast} initial={last} onChange={onChange} /></div>}
    </dialog>
  </>
}

function Rooms({ base, backendUrl, initial, remember, onChange }: {
  base: string; backendUrl: string; initial: string; remember: (id: string) => void; onChange?: OnChange
}) {
  const [directory, setDirectory] = useState<Directory>({ rooms: [], bots: [] })
  const [thread, setThread] = useState<Thread>()
  const [editing, setEditing] = useState<"new" | "edit">()
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(true)
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const [choices, setChoices] = useState<Choice[]>()
  const [topic, setTopic] = useState<string>()
  const [coding, setCoding] = useState<{ postId: string; mode: "split" | "compare"; draft?: Suggestion[] } | { batch: string }>()
  const log = useRef<HTMLDivElement>(null)
  const room = thread?.room
  const draft = room && drafts[room.id] || { text: "" }
  function compose(changes: Partial<Draft>) {
    if (room) setDrafts(current => ({ ...current, [room.id]: { ...draft, ...changes } }))
  }
  function apply(change: Changed) {
    onChange?.(change.sessionUpdatedAt, change.post.kind === "transfer")
    setThread(current => current && { ...current, room: change.room, posts: [...current.posts, change.post] })
    setChoices(undefined)
    if (log.current) log.current.scrollTop = 0
  }

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setError("")
    try { await action() } catch (e) {
      setError(e instanceof Error ? e.message : "本地服务不可用。")
    } finally { setBusy(false) }
  }

  function display({ data, history }: { data: Directory; history?: Thread }) {
    setCoding(undefined)
    setTopic(undefined)
    setChoices(undefined)
    setThread(history)
    setDirectory(data)
    setEditing(history ? undefined : "new")
  }

  async function load(id?: string) { display(await readRoom(base, id)) }
  const [first] = useState(initial)
  useEffect(() => {
    let active = true
    void readRoom(base, first).then(result => { if (active) display(result) })
      .catch(() => { if (active) setError("加载群聊失败，请刷新重试。") })
      .finally(() => { if (active) setBusy(false) })
    return () => { active = false }
  }, [base, first])
  const bots = new Map(directory.bots.map(b => [b.id, b]))
  const url = base + "/" + room?.id
  const running = thread?.team?.status === "running"
  const active = running || thread?.team?.status === "waiting"
  const version = room?.version
  const announce = useEffectEvent((time: string) => onChange?.(time, false))
  useEffect(() => {
    if (!running || busy || editing) return
    let live = true
    let timer: ReturnType<typeof setTimeout>
    async function refresh() {
      try {
        const next = await request<Thread>(url)
        if (!live) return
        if (next.room.version !== version || next.team?.status !== "running") {
          setThread(current => {
            if (!current || current.room.id !== next.room.id || current.room.version > next.room.version) return current
            const prior = current.posts.filter(p => p.sequence < next.posts[0]?.sequence)
            return { ...next, posts: [...prior, ...next.posts], more: prior.length ? current.more : next.more }
          })
          if (next.sessionUpdatedAt) announce(next.sessionUpdatedAt)
        }
      } catch {
        if (live) setError("讨论进度暂时无法同步，请刷新查看。")
      }
      if (live) timer = setTimeout(refresh, 1500)
    }
    timer = setTimeout(refresh, 1200)
    return () => { live = false; clearTimeout(timer) }
  }, [url, running, busy, editing, version])
  async function reload(tasksChanged = false) {
    const next = await request<Thread>(url)
    setThread(next)
    if (next.sessionUpdatedAt) onChange?.(next.sessionUpdatedAt, tasksChanged)
  }
  async function ask(post: Post, botId: string) {
    const data = { postId: post.id, botId, version: room?.version }
    const { provider, ticket, preview } = await request<Preview>(url + "/reply", "POST", data)
    const question = preview.message + (preview.quote ? "\n引用内容\n" + preview.quote : "")
    const { name, alias, role } = preview.member
    if (window.confirm("使用规划模型 " + provider + " 以 " + name + "（@" + alias + " · " + role +
        "）的角色答复一次？将发送上述成员信息和下列内容，可能消耗额度。无工具权限。\n\n" + question)) {
      apply(await request<Changed>(url + "/reply", "POST", { ...data, confirm: true, ticket }))
    }
  }
  if (room && coding) {
    const shared = { busy, run, close: () => { setCoding(undefined); setError("") } }
    return <div className="grid min-w-0 gap-3">
      {error && <p role="alert" className="text-rose-600">{error}</p>}
      {busy && <p role="status">处理中…</p>}
      {"postId" in coding
        ? <AssignWork {...shared} writers={thread?.writers ?? []} {...coding} version={room.version}
          url={url + "/coding"} started={async batch => { setCoding({ batch }); await reload(true) }} />
        : <CompareWork {...shared} writers={thread?.writers ?? []} url={url + "/coding/" + coding.batch}
          backendUrl={backendUrl} updated={() => reload(true)} />}
    </div>
  }
  return <div className="grid min-w-0 gap-3">
    <div className="flex flex-wrap items-center gap-1">
      {room && <select aria-label="切换群聊" value={room.id} disabled={busy} className={field + " flex-1"}
        onChange={event => { const id = event.target.value; remember(id); void run(() => load(id)) }}>
        {directory.rooms.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
      </select>}
      <button type="button" disabled={busy} className={button} onClick={() => setEditing("new")}>新建群聊</button>
      {room && <button type="button" disabled={busy} className={button} onClick={() => setEditing("edit")}>管理成员</button>}
      <button type="button" disabled={busy} className={button} onClick={() => void run(() => load(room?.id))}>刷新</button>
    </div>
    {error && <p role="alert" className="text-rose-600">{error}</p>}
    {busy && <p role="status">处理中…</p>}
    {editing ? <form key={editing + room?.id} className="grid gap-3" onSubmit={event => {
      event.preventDefault()
      const data = new FormData(event.currentTarget)
      const edit = editing === "edit" && room
      void run(async () => {
        const result = await request<Changed>(edit ? base + "/" + edit.id : base, edit ? "PUT" : "POST",
          { name: data.get("name"), members: data.getAll("members"), version: edit ? edit.version : undefined })
        remember(result.room.id)
        onChange?.(result.sessionUpdatedAt, false)
        await load(result.room.id)
      })
    }}>
      <input name="name" aria-label="群名" required maxLength={48} placeholder="群名，例如「编辑器搜索」" className={field}
        defaultValue={editing === "edit" ? room?.name : ""} />
      <p className="text-xs text-[var(--text-muted)]">选择 2 至 8 位助手，可选同角色成员。群聊仅保存在当前会话中。</p>
      {editing === "edit" && room?.members.some(id => !bots.has(id)) && <p>保存时将移除停用的成员。</p>}
      <div className="grid gap-2 sm:grid-cols-2">
        {directory.bots.map(b => <label key={b.id} className={field + " flex cursor-pointer items-center gap-2"}>
          <input type="checkbox" name="members" value={b.id} defaultChecked={editing === "edit" && room?.members.includes(b.id)} />
          <span className="truncate">{b.name} · @{b.alias}</span></label>)}
      </div>
      <div className="flex justify-end gap-2">
        {room && <button type="button" className={button} disabled={busy} onClick={() => setEditing(undefined)}>取消</button>}
        <button type="submit" className={primary} disabled={busy}>{editing === "new" ? "创建群聊" : "保存群聊"}</button>
      </div>
    </form> : thread && room && <>
      <div className="flex flex-wrap gap-1 text-xs text-[var(--text-muted)]">
        {room.members.map(id => <button type="button" key={id} className={button} disabled={busy || !bots.has(id)}
          onClick={() => compose({ text: "@" + bots.get(id)?.alias + " " + draft.text })}>
          {bots.has(id) ? "@" + bots.get(id)?.alias : "已停用"}</button>)}
        <button type="button" className={button + " ml-auto"} disabled={busy}
          onClick={() => void run(async () => setChoices(choices ? undefined : await request<Choice[]>(url + "/transfers")))}>
          {choices ? "收起转交" : "转交任务"}</button>
      </div>
      {choices && <div className="grid max-h-40 gap-2 overflow-auto rounded-lg border border-[var(--border)] p-2 text-xs">
        <p>可转交群内成员尚未启动、没有依赖和附件的单 Bot 编码任务。接手人须为支持同一目标的自定义助手。</p>
        {!choices.length && <p>暂无符合条件的任务。</p>}
        {choices.map(choice => <div key={choice.id} className="grid gap-1">
          <span className="break-all">@{bots.get(choice.owner)?.alias} · {choice.title} · {choice.target}</span>
          {choice.targets.map(id => <button type="button" className={field} key={id} disabled={busy} onClick={() => {
            if (!window.confirm("将「" + choice.title + "」转交给 @" + bots.get(id)?.alias + "？转交后仍需手动启动。")) return
            void run(async () => {
              apply(await request<Changed>(url + "/transfers", "POST", { version: room.version, taskId: choice.id,
                botId: id, revision: choice.revision, confirm: true }))
            })
          }}>转交给 @{bots.get(id)?.alias}</button>)}
        </div>)}
      </div>}
      {topic && !active && <StartDiscussion key={topic + room.version} postId={topic} url={url} version={room.version}
        speakers={thread.speakers ?? []} managed={!!thread.writers} busy={busy} run={run} reload={reload} close={() => setTopic(undefined)} />}
      {thread.team && !topic && <DiscussionStatus key={thread.team.id} team={thread.team} url={url}
        version={room.version} busy={busy} run={run} reload={reload} />}
      <div ref={log} className="flex h-[34dvh] flex-col-reverse overflow-y-auto rounded-xl bg-[var(--surface-muted)] p-3" role="log">
        <div className="grid shrink-0 gap-3">
          {thread.more && <button type="button" className={button} disabled={busy} onClick={() => void run(async () => {
            const earlier = await request<Thread>(base + "/" + room.id + "?before=" + thread.posts[0].sequence)
            setThread({ ...thread, posts: [...earlier.posts, ...thread.posts], more: earlier.more })
          })}>查看更早消息</button>}
          {thread.posts.map(p => p.batch
            ? <button type="button" className={field + " grid gap-1 text-left"} key={p.id} disabled={busy}
                onClick={() => setCoding({ batch: p.batch!.id })}>
                <strong>{p.batch.mode === "compare" ? "同题择优" : "并行开发"} · {p.batch.base.slice(0, 8)}</strong>
                <span className="truncate text-xs">{p.batch.items.map(item => "@" + item.bot.alias).join("、")}</span>
                <span className="text-xs text-[var(--primary)]">查看进度与差异 →</span>
              </button>
            : ["settings", "transfer", "team", "status"].includes(p.kind)
            ? <p className="break-all text-center text-xs text-[var(--text-muted)]" key={p.id}>{p.text}</p>
            : <article key={p.id} className="min-w-0 break-all rounded-xl bg-[var(--surface)] p-3">
              <p className="text-xs text-[var(--text-muted)]">{author(p)}</p>
              {p.quote && <blockquote className="my-2 line-clamp-2 border-l-2 border-[var(--primary)] pl-2 text-xs">{p.quote.text}</blockquote>}
              <p className="my-1 whitespace-pre-wrap">{p.text}</p>
              {p.noChange && <p className="mb-1 text-xs text-[var(--text-muted)]">讨论建议保留现状 · 未执行代码</p>}
              {p.suggestions?.map(s => <p key={s.botId} className="my-1 border-l-2 border-[var(--border)] pl-2 text-xs leading-5">
                建议 @{s.alias} · {s.text}</p>)}
              <div className="flex flex-wrap gap-3 text-xs text-[var(--primary)]">
                <button type="button" disabled={busy} onClick={() => compose({ quote: p })}>引用</button>
                {p.kind === "user" && !active && <button type="button" disabled={busy}
                  onClick={() => setTopic(p.id)}>自主讨论</button>}
                {thread.writers && !active && <>
                  {p.suggestions?.length && p.suggestions.every(s => thread.writers?.some(w => w.id === s.botId && w.alias === s.alias))
                    ? <button type="button" disabled={busy} onClick={() => setCoding({ postId: p.id, mode: "split", draft: p.suggestions })}>按建议分工</button>
                    : <button type="button" disabled={busy} onClick={() => setCoding({ postId: p.id, mode: "split" })}>并行开发</button>}
                  <button type="button" disabled={busy} onClick={() => setCoding({ postId: p.id, mode: "compare" })}>同题择优</button>
                </>}
                {p.mentions?.filter(id => room.members.includes(id) && bots.has(id)).map(id =>
                  <button key={id} type="button" disabled={busy} onClick={() => void run(() => ask(p, id))}>
                    请 @{bots.get(id)?.alias} 答复 · 调用模型</button>)}
              </div>
            </article>)}
        </div>
      </div>
      {draft.quote && <div className="flex gap-2 text-xs">
        <span className="flex-1 truncate">引用 · {draft.quote.text}</span>
        <button type="button" onClick={() => compose({ quote: undefined })}>取消引用</button>
      </div>}
      <form className="grid gap-2" onSubmit={event => {
        event.preventDefault()
        if (busy || !draft.text.trim()) return
        void run(async () => {
          apply(await request<Changed>(url + "/posts", "POST", { version: room.version, text: draft.text, quoteId: draft.quote?.id }))
          compose({ text: "", quote: undefined })
        })
      }}>
        <textarea rows={2} className={field} aria-label="群聊发言" placeholder="讨论方案，点击上方成员或输入 @ 提及…"
          disabled={busy} maxLength={2000} value={draft.text} onChange={e => compose({ text: e.target.value })} />
        <div className="flex items-center justify-between gap-3">
          <p className="text-xs text-[var(--text-muted)]">{active ? "普通发言不进入讨论，请用上方讨论区介入。" : "发言仅保存在本地。可从已发消息启动独立助手讨论。"}</p>
          <button type="submit" className={primary + " shrink-0"} disabled={busy || !draft.text.trim()}>发送</button>
        </div>
      </form>
    </>}
  </div>
}

async function readRoom(base: string, id?: string) {
  const data = await request<Directory>(base)
  const selected = data.rooms.find(item => item.id === id) ?? data.rooms[0]
  const history = selected && await request<Thread>(base + "/" + selected.id)
  return { data, history }
}
