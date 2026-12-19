import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { BotRooms } from "./bot-rooms"

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

const bots = ["anna", "ben", "lee"].map(id => ({ id, name: id, alias: id }))
const room = { id: "r", name: "编辑器", version: 2, members: ["anna", "ben"] }
const post = { id: "p", text: "创建群聊记录", kind: "settings", sequence: 2 }
function open() {
  render(<BotRooms backendUrl="http://local" sessionId="s" />)
  const dialog = screen.getByLabelText("会话群聊") as HTMLDialogElement
  dialog.showModal = () => { dialog.open = true }
  fireEvent.click(screen.getByLabelText("群聊"))
}

it("keeps a room draft and a pending budget change separate across panel switches", async () => {
  const measure = { known: 0, unknown: 0, sum: null }
  const fetcher = vi.fn(async (url: string) => Response.json(url.endsWith("/bot-usage")
    ? { version: 0, limits: {}, tokens: measure, usd: measure, bots: [], recent: [], dispatches: 0, active: 0 }
    : url.endsWith("/r") ? { room, posts: [post] } : { bots, rooms: [room] }))
  vi.stubGlobal("fetch", fetcher)
  open()
  fireEvent.change(await screen.findByLabelText("群聊发言"), { target: { value: "仍在编辑的需求" } })
  fireEvent.click(screen.getByText("用量与预算"))
  await screen.findByText("本会话暂无派发记录。")
  fireEvent.click(screen.getByText("设置预算"))
  fireEvent.change(screen.getByLabelText("派发次数上限"), { target: { value: "8" } })
  fireEvent.click(screen.getByText("返回群聊"))
  expect((screen.getByLabelText("群聊发言") as HTMLTextAreaElement).value).toBe("仍在编辑的需求")
  fireEvent.click(screen.getByText("用量与预算"))
  expect((screen.getByLabelText("派发次数上限") as HTMLInputElement).value).toBe("8")
  expect(fetcher).toHaveBeenCalledTimes(3)
})

it("creates, reloads and edits a room with distinct Bot IDs", async () => {
  let created = false
  const server = vi.fn(async (url: string, options?: RequestInit) => {
    if (options?.method) {
      created = true
      return Response.json({ room })
    }
    return Response.json(url.endsWith("/r") ? { room, posts: [post] } : { bots, rooms: created ? [room] : [] })
  })
  vi.stubGlobal("fetch", server)
  open()
  fireEvent.change(await screen.findByLabelText("群名"), { target: { value: "编辑器" } })
  fireEvent.click(screen.getByLabelText(/@anna/))
  fireEvent.click(screen.getByLabelText(/@ben/))
  fireEvent.click(screen.getByText("创建群聊"))
  await screen.findByText("创建群聊记录")
  expect(server).toHaveBeenCalledWith("http://local/sessions/s/bot-rooms",
    expect.objectContaining({ method: "POST", body: JSON.stringify({ name: "编辑器", members: room.members }) }))
  fireEvent.click(screen.getByText("管理成员"))
  fireEvent.click(screen.getByLabelText(/@anna/))
  fireEvent.click(screen.getByLabelText(/@lee/))
  fireEvent.click(screen.getByText("保存群聊"))
  await screen.findByText("创建群聊记录")
  expect(server).toHaveBeenCalledWith("http://local/sessions/s/bot-rooms/r",
    expect.objectContaining({ method: "PUT", body: JSON.stringify({ name: "编辑器", members: ["ben", "lee"], version: 2 }) }))
})

it("keeps mentions local, confirms model requests and transfers, and links quotes", async () => {
  const ask = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValue(true)
  const original = { id: "p1", text: "检查搜索", kind: "user", sequence: 2 }
  const question = { id: "p2", text: "@anna 注意竞态", kind: "user", sequence: 3, mentions: ["anna"] }
  const server = vi.fn(async (url: string, options?: RequestInit) => {
    const data = JSON.parse(String(options?.body ?? "{}"))
    if (url.endsWith("/posts")) return Response.json({ room: { ...room, version: 3 }, post: question })
    if (url.endsWith("/reply")) return Response.json(data.confirm
      ? { room: { ...room, version: 4 }, post: { id: "p3", kind: "answer", text: "检查序号", bot: bots[0] } }
      : { ticket: "one", provider: "fixture", preview: { member: bots[0], message: question.text } })
    if (url.endsWith("/transfers")) return Response.json(data.confirm
      ? { room: { ...room, version: 5 }, post: { id: "p4", kind: "transfer", text: "转交完毕" } }
      : [{ id: "t", title: "查错", owner: "anna", targets: ["ben"], revision: "rev" }])
    return Response.json(url.endsWith("/r") ? { room, posts: [original] } : { bots, rooms: [room] })
  })
  vi.stubGlobal("fetch", server)
  open()
  fireEvent.click(await screen.findByText("引用"))
  fireEvent.click(screen.getByText("@anna"))
  const input = screen.getByLabelText("群聊发言") as HTMLTextAreaElement
  expect(input.value).toBe("@anna ")
  fireEvent.change(input, { target: { value: question.text } })
  fireEvent.click(screen.getByText("发送"))
  const reply = await screen.findByText(/请 @anna 答复/)
  expect(server).toHaveBeenLastCalledWith(expect.stringMatching(/posts$/), expect.objectContaining({
    body: JSON.stringify({ version: 2, text: question.text, quoteId: "p1" }),
  }))
  expect(ask).not.toHaveBeenCalled()
  fireEvent.click(reply)
  await vi.waitFor(() => expect(ask).toHaveBeenCalledTimes(1))
  expect(screen.queryByText("检查序号")).toBeNull()
  fireEvent.click(reply)
  await screen.findByText("检查序号")
  fireEvent.click(screen.getByText("转交任务"))
  fireEvent.click(await screen.findByText("转交给 @ben"))
  await screen.findByText("转交完毕")
  expect(ask).toHaveBeenCalledTimes(3)
})

it("confirms independent participants, displays the active question and answers it once", async () => {
  const speakers = bots.slice(0, 2).map((b, i) => ({ ...b, adapter: i ? "claude_code" : "codex", launch: {}, duty: "" }))
  const question = { ...post, kind: "user", text: "检查旧搜索请求" }
  const team = { id: "round", members: speakers, calls: [{ botId: "anna", status: "completed" }],
    maxTurns: 4, question: "支持旧版吗", status: "waiting" }
  let status = ""
  const server = vi.fn(async (url: string, options?: RequestInit) => {
    const data = JSON.parse(String(options?.body ?? "{}"))
    if (url.endsWith("/teams")) {
      if (!data.confirm) return Response.json({ ticket: "once", members: speakers, topic: { message: question.text }, maxTurns: 4 })
      status = "waiting"
      return Response.json({ room })
    }
    if (url.endsWith("/round")) {
      status = "completed"
      return Response.json({ room })
    }
    return Response.json(url.endsWith("/r") ? { room, posts: [question], speakers,
      team: status ? { ...team, status } : null } : { bots, rooms: [room] })
  })
  vi.stubGlobal("fetch", server)
  open()
  fireEvent.click(await screen.findByText("自主讨论"))
  fireEvent.click(screen.getByText("核对讨论范围"))
  const accept = await screen.findByText("确认并开始讨论")
  expect(status).toBe("")
  fireEvent.click(accept)
  await screen.findByText("支持旧版吗")
  fireEvent.change(screen.getByLabelText("答复助手"), { target: { value: "仅新版" } })
  fireEvent.click(screen.getByText("答复并继续"))
  await screen.findByText("讨论完成")
  expect(server.mock.calls.filter(([url]) => url.endsWith("/round"))).toHaveLength(1)
})

it("prefills a completed team's draft by identity, lets the user edit it and waits for confirmation", async () => {
  const writers = bots.map(b => ({ ...b, adapter: "codex", launch: {} }))
  const suggestions = [{ botId:"lee", alias:"lee", text:"负责输入" }, { botId:"anna", alias:"anna", text:"负责输出" }]
  const final = { ...post, kind:"turn", action:"finish", to:"all", bot:writers[0], text:"分工建议", suggestions }
  const drafts: unknown[] = []
  vi.stubGlobal("fetch", vi.fn(async (url:string, options?:RequestInit) => {
    if (url.endsWith("/coding")) {
      drafts.push(JSON.parse(String(options?.body)))
      return Response.json({ ticket:"x", topic:{ message:final.text }, base:"abcdefgh", members:[writers[2], writers[0]], files:[] })
    }
    return Response.json(url.endsWith("/r") ? { room:{ ...room, members:bots.map(b => b.id) }, writers, posts:[final] } : { bots, rooms:[room] })
  }))
  open()
  fireEvent.click(await screen.findByText("按建议分工"))
  expect((screen.getByLabelText("@lee 的分工") as HTMLTextAreaElement).value).toBe("负责输入")
  expect(screen.queryByLabelText("@ben 的分工")).toBeNull()
  fireEvent.change(screen.getByLabelText("@anna 的分工"), { target:{ value:"改为测试" } })
  expect(drafts).toEqual([])
  fireEvent.click(screen.getByText("核对开发范围"))
  await screen.findByText("确认并启动")
  expect(drafts).toEqual([{ postId:"p", version:2, mode:"split", members:["lee","anna"], assignments:["负责输入","改为测试"] }])
})

it("reviews separate writer scopes and the exact combined patch before applying", async () => {
  const writers = bots.slice(0, 2).map((b, i) => ({ ...b, adapter: i ? "claude_code" : "codex", launch: {} }))
  const question = { ...post, kind: "turn", action: "finish", bot: writers[0], text: "分工修复搜索" }
  const proposals = writers.map((bot, i) => ({ runId: bot.id, bot, state: "completed", assignment: i ? "结果" : "输入",
    patch: i ? "+return accepts" : "+return trim", files: ["src/" + bot.id + ".ts"] }))
  const batch = { id: "run", mode: "split", base: "12345", items: proposals }
  let started = false
  let applied = false
  const server = vi.fn(async (url: string, options?: RequestInit) => {
    const d = JSON.parse(String(options?.body ?? "{}"))
    if (url.endsWith("/coding")) {
      if (!d.confirm) return Response.json({ ticket: "start", ...d, members: writers,
        topic: { message: question.text }, files: ["src/anna.ts", "src/ben.ts"], base: batch.base })
      started = d.ticket === "start"
      return Response.json({ post: { batch } })
    }
    if (url.endsWith("/run")) return Response.json({ state: applied ? "applied" : "ready", candidates: proposals, ...batch })
    if (url.endsWith("/apply")) {
      if (!d.confirm) return Response.json({ ticket: "selected", patch: "combined patch" })
      applied = d.ticket === "selected" && d.runIds.join(",") === "anna,ben"
      return Response.json({ state: "applied" })
    }
    return Response.json(url.endsWith("/r") ? { room, writers,
      posts: started ? [question, { id: "batch", kind: "batch", batch }] : [question] } : { bots, rooms: [room] })
  })
  vi.stubGlobal("fetch", server)
  open()
  fireEvent.click(await screen.findByText("并行开发"))
  fireEvent.change(screen.getByLabelText("@anna 的分工"), { target: { value: "输入" } })
  fireEvent.change(screen.getByLabelText("@ben 的分工"), { target: { value: "结果" } })
  fireEvent.click(screen.getByText("核对开发范围"))
  await screen.findByText("src/anna.ts")
  expect(started).toBe(false)
  fireEvent.click(screen.getByText("确认并启动"))
  await screen.findByText("+return trim")
  fireEvent.click(screen.getByText("核对合并差异"))
  await screen.findByText("combined patch")
  expect(applied).toBe(false)
  fireEvent.click(screen.getByText("确认应用到会话"))
  await screen.findByText("已应用到会话")
  expect(applied).toBe(true)
})

it("distinguishes identical patches, missing write outputs and advisory no-change decisions", async () => {
  const writers = bots.map(b => ({ ...b, adapter: "codex", launch: {} }))
  const candidates = writers.map((bot, i) => ({ bot, runId: bot.id, patch: i===2 ? "" : "+s.trim()",
    state: i===2 ? "failed" : "completed", outcome: i===2 ? "no_patch" : undefined, files: ["src/query.ts"] }))
  const batch = { id:"pair", mode:"compare", base:"abcdef", items:candidates, candidates }
  const final = { ...post, kind:"turn", action:"finish", to:"all", bot:writers[0], text:"无需动旧版兼容路径", noChange:true }
  vi.stubGlobal("fetch", vi.fn(async (url:string) => Response.json(url.endsWith("/pair") ? { ...batch, state:"ready" }
    : url.endsWith("/r") ? { room, writers, posts:[final, { id:"b", kind:"batch", batch }] } : { bots, rooms:[room] })))
  open()
  await screen.findByText(/建议保留现状/)
  fireEvent.click(screen.getByText(/查看进度与差异/))
  await screen.findByText(/2 份补丁内容相同/)
  expect(screen.getByText(/未生成补丁/)).toBeTruthy()
  expect(screen.queryByLabelText("选择 @lee 的方案")).toBeNull()
  expect((screen.getByText("核对选中方案") as HTMLButtonElement).disabled).toBe(true)
})

it("offers identical assignments without preferring a candidate and binds delivery to the chosen run", async () => {
  const writers = bots.slice(0,2).map((b,i) => ({ ...b, adapter: i ? "claude_code" : "codex", launch: {} }))
  const candidates = writers.map(bot => ({ bot, runId: bot.id, patch: "+" + bot.id, state: "completed",
    files: ["src/search.ts"], added: 1, removed: 2 }))
  const batch = { id: "pair", mode: "compare", base: "abcdef", items: candidates, candidates }
  const question = { ...post, kind: "user", text: "修复搜索" }
  let started = false
  const server = vi.fn(async (url: string, options?: RequestInit) => {
    const d = JSON.parse(String(options?.body ?? "{}"))
    if (url.endsWith("/coding")) {
      if (!d.confirm) return Response.json({ ticket: "start", members: writers, topic: { message: question.text },
        files: ["src/search.ts"], base: batch.base })
      started = true
      return Response.json({ post: { batch } })
    }
    if (url.endsWith("/pair")) return Response.json({ ...batch, state:"ready" })
    if (url.endsWith("/apply")) return Response.json({ ticket: "only-ben", patch: "chosen patch" })
    return Response.json(url.endsWith("/r") ? { room, writers,
      posts: started ? [question, { id: "batch", kind: "batch", batch }] : [question] } : { bots, rooms: [room] })
  })
  vi.stubGlobal("fetch", server)
  open()
  fireEvent.click(await screen.findByText("同题择优"))
  expect(screen.queryByLabelText("@anna 的分工")).toBeNull()
  fireEvent.click(screen.getByText("核对开发范围"))
  fireEvent.click(await screen.findByText("确认并启动"))
  await screen.findByText("+ben")
  const confirm = screen.getByText("核对选中方案") as HTMLButtonElement
  expect(confirm.disabled).toBe(true)
  fireEvent.click(screen.getByLabelText("选择 @ben 的方案"))
  fireEvent.click(confirm)
  await screen.findByText("chosen patch")
  const sent = server.mock.calls.filter(([url]) => url.endsWith("/coding") || url.endsWith("/apply"))
    .map(([, options]) => JSON.parse(String(options?.body)))
  expect(sent[0]).toMatchObject({ mode: "compare", assignments: [], members: ["anna","ben"] })
  expect(sent[2]).toEqual({ runIds: ["ben"] })
})
