import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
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

it("turns a solo request into a local team draft and reviews the exact working delta before launch", async () => {
  const writers = bots.slice(0, 2).map(b => ({ ...b, adapter: "codex", launch: {} }))
  const server = vi.fn(async (url: string, options?: RequestInit) => {
    const data = JSON.parse(String(options?.body ?? "{}"))
    if (url.endsWith("/posts")) return Response.json({ room: { ...room, version: 3 },
      post: { id: "team-question", kind: "user", text: data.text } })
    if (url.endsWith("/coding")) return Response.json({ ticket: "review", base: "abc1234", members: writers,
      files: ["query.ts"], working: { paths: ["query.ts"] }, workingPatch: "+ solo trim", topic: { message: "搜索" } })
    return Response.json(url.endsWith("/r") ? { room, writers, speakers: writers, posts: [] } : { rooms: [room], bots })
  })
  vi.stubGlobal("fetch", server)
  render(<BotRooms backendUrl="http://local" sessionId="s" invitation="修复搜索" />)
  expect((await screen.findByLabelText("群聊发言") as HTMLTextAreaElement).value).toContain("修复搜索")
  expect(server.mock.calls.filter(([, r]) => !!r?.body)).toHaveLength(0)
  fireEvent.click(screen.getByText("带入改动分工"))
  const input = await screen.findByLabelText("@anna 的分工")
  fireEvent.change(input, { target: { value: "接口" } })
  fireEvent.change(screen.getByLabelText("@ben 的分工"), { target: { value: "界面" } })
  fireEvent.click(screen.getByText("核对开发范围"))
  await screen.findByText("+ solo trim")
  expect(JSON.parse(String(server.mock.calls.at(-1)?.[1]?.body))).toMatchObject({
    includeWorking: true, postId: "team-question", version: 3, assignments: ["接口", "界面"],
  })
  expect(server.mock.calls.filter(([, r]) => !!r?.body)).toHaveLength(2)
  fireEvent.click(screen.getByText("返回调整"))
  expect(screen.queryByText("确认并启动")).toBeNull()
})

it("confirms an addressed branch, invalidates an edited preview and isolates topic history", async () => {
  const speakers = bots.slice(0, 2).map(b => ({ ...b, adapter: "codex", launch: {} }))
  const answer = { id: "answer", text: "旧请求晚到", kind: "turn", action: "finish", to: "all",
    threadId: "old", sequence: 3, bot: speakers[0] }
  let sent = false
  const server = vi.fn(async (url: string, options?: RequestInit) => {
    if (url.endsWith("/posts")) return Response.json({ room, post: {
      id: "local", text: "本地备忘", kind: "user", sequence: 6,
    } })
    if (url.endsWith("/threads")) {
      const data = JSON.parse(String(options?.body))
      if (data.confirm) { sent = true; return Response.json({ threadId: "new" }) }
      return Response.json({ ticket: "once", topic: { message: data.text, quote: "仅所选发言" },
        members: speakers, starters: ["anna"], maxTurns: data.maxTurns })
    }
    const posts = [answer, { ...post, id: "other", kind: "user", text: "无关问题" }]
    if (sent) posts.push({ ...answer, id: "new", threadId: "new", text: "新话题答复" })
    return Response.json(url.endsWith("/r") ? { room, speakers, posts } : { rooms: [room], bots })
  })
  vi.stubGlobal("fetch", server)
  open()
  fireEvent.click(await screen.findByText("只看此话题"))
  expect(screen.queryByText("无关问题")).toBeNull()
  fireEvent.click(screen.getByText("分支讨论"))
  const input = screen.getByLabelText("群聊发言")
  fireEvent.change(input, { target: { value: "@anna 排查" } })
  fireEvent.click(screen.getByLabelText(/允许 @ben 接力/))
  fireEvent.click(screen.getByText("核对接力范围"))
  await screen.findByText("仅所选发言")
  expect(sent).toBe(false)
  fireEvent.change(input, { target: { value: "@anna 检查并发" } })
  expect(screen.queryByText("确认并接力")).toBeNull()
  fireEvent.click(screen.getByLabelText(/允许 @ben 接力/))
  fireEvent.change(input, { target: { value: "@anna 排查" } })
  expect(screen.queryByText("确认并接力")).toBeNull()
  fireEvent.click(screen.getByLabelText(/允许 @ben 接力/))
  fireEvent.change(input, { target: { value: "@anna 检查并发" } })
  fireEvent.click(screen.getByText("核对接力范围"))
  fireEvent.click(await screen.findByText("确认并接力"))
  await screen.findByText("新话题答复")
  const calls = server.mock.calls.filter(([url]) => url.endsWith("/threads"))
  expect(calls).toHaveLength(3)
  expect(JSON.parse(String(calls[2][1]?.body))).toMatchObject({ text: "@anna 检查并发", members: ["anna", "ben"],
    parentId: "answer", branch: true, ticket: "once", confirm: true })
  expect(screen.queryByText("无关问题")).toBeNull()
  fireEvent.click(screen.getByText("显示全部话题"))
  expect(screen.getByText("无关问题")).toBeTruthy()
  fireEvent.click(screen.getAllByText("只看此话题")[0])
  fireEvent.change(screen.getByLabelText("群聊发言"), { target: { value: "本地备忘" } })
  fireEvent.click(screen.getByText("发送"))
  await vi.waitFor(() => expect(screen.queryByText("显示全部话题")).toBeNull())
  expect(screen.getByText("本地备忘")).toBeTruthy()
  expect(server.mock.calls.filter(([url]) => url.endsWith("/threads"))).toHaveLength(3)
})

it("follows a changed @ recipient while preserving explicitly opted-in peers", async () => {
  const speakers = bots.map(b => ({ ...b, adapter: "codex", launch: {} }))
  const server = vi.fn(async (url: string) => Response.json(url.endsWith("/r")
    ? { room, speakers, posts: [] } : { rooms: [room], bots }))
  vi.stubGlobal("fetch", server)
  open()
  const input = await screen.findByLabelText("群聊发言")
  fireEvent.change(input, { target: { value: "@anna 检查" } })
  fireEvent.click(screen.getByText("点名接力"))
  const selection = (alias: string) => screen.getByLabelText("允许 @" + alias + " 接力") as HTMLInputElement
  fireEvent.click(selection("lee"))
  fireEvent.change(input, { target: { value: "@ben 改一下" } })
  expect([selection("anna").checked, selection("ben").checked, selection("lee").checked]).toEqual([false, true, true])
})

it("previews the actual speaking order ahead of peers who may be invited later", async () => {
  const speakers = bots.map(b => ({ ...b, adapter: "codex", launch: {} }))
  const message = "@ben 和 @anna 检查搜索"
  const server = vi.fn(async (url: string) => {
    if (url.endsWith("/threads")) return Response.json({ ticket: "order", members: speakers,
      starters: ["ben", "anna"], maxTurns: 4, topic: { message } })
    return Response.json(url.endsWith("/r") ? { room, speakers, posts: [] } : { rooms: [room], bots })
  })
  vi.stubGlobal("fetch", server)
  open()
  fireEvent.change(await screen.findByLabelText("群聊发言"), { target: { value: message } })
  fireEvent.click(screen.getByText("点名接力"))
  fireEvent.click(screen.getByLabelText("允许 @lee 接力"))
  fireEvent.click(screen.getByText("核对接力范围"))
  await screen.findByText("确认并接力")
  expect(screen.getAllByText(/^(第 \d+ 位|可接力) · @/).map(node => node.textContent)).toEqual([
    "第 1 位 · @ben", "第 2 位 · @anna", "可接力 · @lee",
  ])
  expect(server.mock.calls.filter(([url]) => url.endsWith("/threads"))).toHaveLength(1)
})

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

it("reviews exact source lines before consenting to send code to peers", async () => {
  const speakers = bots.slice(0, 2).map(b => ({ ...b, adapter: "codex", launch: {}, duty: "" }))
  const hit = { path: "src/query.ts", line: 7, lines: 15, version: "abc", kind: "source", sample: "return search(query)" }
  const server = vi.fn(async (url: string, options?: RequestInit) => {
    if (url.endsWith("/evidence")) return Response.json({ hits: [hit] })
    if (url.endsWith("/teams")) {
      const input = JSON.parse(String(options?.body))
      return Response.json({ ticket: "once", members: speakers, maxTurns: 4,
        topic: { message: "检索", evidence: [{ ...input.sources[0], text: "7 | return search(query)" }] } })
    }
    return Response.json(url.endsWith("/r") ? { room, posts: [{ ...post, kind: "user" }], speakers, writers: speakers } : { bots, rooms: [room] })
  })
  vi.stubGlobal("fetch", server)
  open()
  fireEvent.click(await screen.findByText("自主讨论"))
  fireEvent.click(screen.getByText("引用项目代码"))
  fireEvent.change(screen.getByLabelText("检索代码"), { target: { value: "search" } })
  fireEvent.click(screen.getByText("查找"))
  fireEvent.click(await screen.findByText("添加引用"))
  fireEvent.click(screen.getByText("核对讨论范围"))
  expect(await screen.findByText("7 | return search(query)")).toBeTruthy()
  const preview = server.mock.calls.find(([url]) => url.endsWith("/teams"))!
  const body = JSON.parse(String(preview[1]?.body))
  expect(body.sources[0]).toMatchObject({ path: hit.path, start: 7, end: 7, version: "abc" })
  expect(body.sources[0].text).toBeUndefined()
  expect(body.confirm).toBeUndefined()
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
  const help = screen.getByRole("checkbox", { name: /允许分工助手互相咨询/ })
  expect((help as HTMLInputElement).checked).toBe(false)
  fireEvent.click(help)
  fireEvent.click(screen.getByText("核对开发范围"))
  await screen.findByText("src/anna.ts")
  expect(screen.getByText(/最多调用 6 次/)).toBeTruthy()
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

it("waits for explicit confirmation before sending an answer to a paused writer", async () => {
  const bot = { ...bots[0], adapter: "codex", launch: {} }
  const item = { bot, runId: "a", state:"interrupted", patch:"", files:[], assignment:"输入",
    help:{state:"user", to:"user", question:"是否忽略空格？", kind:"ask"} }
  const batch = { id:"pending", state:"waiting", mode:"split", base:"12345", items:[item], candidates:[item] }
  let confirmed = false
  vi.stubGlobal("fetch", vi.fn(async (url:string, options?: RequestInit) => {
    if (url.endsWith("/help")) {
      const data = JSON.parse(String(options?.body))
      confirmed = data.action === "reply" && data.text === "是" && data.ticket === "ok" && data.confirm === true
      return Response.json({ticket:"ok"})
    }
    return Response.json(url.endsWith("/pending") ? batch : url.endsWith("/r") ?
      { room, writers:[bot], posts:[{ id:"batch", kind:"batch", batch }] } : { bots, rooms:[room] })
  }))
  open()
  fireEvent.click(await screen.findByText(/查看进度与差异/))
  await screen.findByText(/是否忽略空格/)
  fireEvent.change(screen.getByLabelText("答复 @anna"), { target:{value:"是"} })
  fireEvent.click(screen.getByText("核对答复"))
  await screen.findByText("确认答复并继续")
  expect(confirmed).toBe(false)
  fireEvent.click(screen.getByText("确认答复并继续"))
  await waitFor(() => expect(confirmed).toBe(true))
})

it("offers a new writer only for a failed slot and confirms the preserved files", async () => {
  const writers = bots.map(b => ({ ...b, adapter:"codex", launch:{} }))
  const proposals = writers.slice(0, 2).map((bot, index) => ({ bot, runId:bot.id, assignment: "原分工",
    state: index ? "failed" : "completed", patch: index ? "" : "+ok", files: index ? [] : ["src/query.ts"] }))
  const batch = { id:"partial", mode:"split", state:"blocked", base:"abcd", items:proposals, candidates:proposals }
  let restarted = false
  vi.stubGlobal("fetch", vi.fn(async (url:string, options?: RequestInit) => {
    if (url.endsWith("/repair")) {
      const data = JSON.parse(String(options?.body))
      if (data.confirm) restarted = data.runId === "ben" && data.memberId === "lee" && data.assignment === "仅修改结果" && data.ticket === "restart"
      return Response.json({ ticket:"restart", files:["src/results.ts","src/query.ts"], member:writers[2],
        assignment:"仅修改结果", topic:{ message:"搜索" }, preserved:[{alias:"anna",files:["src/query.ts"]}], base:"abcd" })
    }
    return Response.json(url.endsWith("/partial") ? batch : url.endsWith("/r") ?
      { room, writers, posts:[{ id:"post",kind:"batch",batch }] } : { bots,rooms:[room] })
  }))
  open()
  fireEvent.click(await screen.findByText(/查看进度与差异/))
  fireEvent.click(await screen.findByText("仅重做此分支"))
  const select = screen.getByLabelText("返工负责人") as HTMLSelectElement
  expect(Array.from(select.options).map(option => option.value)).toEqual(["ben", "lee"])
  fireEvent.change(select, {target:{value:"lee"}})
  fireEvent.change(screen.getByLabelText("调整分工"), {target:{value:"仅修改结果"}})
  fireEvent.click(screen.getByText("核对返工"))
  await screen.findByText(/保留 @anna/)
  expect(restarted).toBe(false)
  fireEvent.click(screen.getByText("确认重做一次"))
  await waitFor(() => expect(restarted).toBe(true))
})

it("only offers a post-check retry on the branch that failed a behavior case", async () => {
  const writers = bots.slice(0, 2).map(b => ({ ...b, adapter:"codex", launch:{} }))
  const candidates = writers.map(bot => ({ bot, runId:bot.id, assignment:"修复输入",
    state:"completed", patch:"+" + bot.id, files:["src/" + bot.id + ".ts"] }))
  const evaluation = { profile:"search", reason:"检查合并快照", repairable:["ben"], fingerprint:"abcd",
    results:[{runIds:["anna","ben"],status:"failed",checks:[{kind:"behavior",status:"failed",detail:"固定样例通过 7/8",files:["src/ben.ts"]}]}] }
  const batch = { id:"checked", mode:"split", state:"ready", base:"abcd", items:candidates, candidates, evaluation }
  vi.stubGlobal("fetch", vi.fn(async (url:string) => Response.json(url.endsWith("/checked") ? batch : url.endsWith("/r") ?
    { room, writers, posts:[{id:"post",kind:"batch",batch}] } : { bots,rooms:[room] })))
  open()
  fireEvent.click(await screen.findByText(/查看进度与差异/))
  await screen.findByText(/固定样例通过 7\/8/)
  const retry = screen.getByText("仅重做此分支")
  expect(retry.closest("article")?.textContent).toContain("@ben")
})

it("shows an evidence-based recommendation but never selects or applies it automatically", async () => {
  const writers = bots.slice(0, 2).map(b => ({ ...b, adapter:"codex", launch:{} }))
  const candidates = writers.map(bot => ({ bot, runId:bot.id, assignment:"搜索",
    state:"completed", patch:"+" + bot.id, files:["src/query.ts"] }))
  const batch = { id:"choice", mode:"compare", state:"ready", base:"abcdef", items:candidates, candidates }
  let checks = 0
  const evaluation = { profile:"query", reason:"唯一通过全部检查", recommendation:"anna", fingerprint:"a".repeat(64),
    results: writers.map((w,i) => ({ runIds:[w.id], status:i ? "failed" : "passed",
      scopes: [{ mode:"incremental", language:"js", totalFiles:420, affectedFiles:i ? 86 : 2,
        batches:i ? 2 : 1, completedBatches:1,
        files:["src/query.ts","src/view.ts"], checkedBytes:2048, limitations:i ? ["影响范围超出预算"] : [] }],
      checks:[{kind:"behavior",status:i ? "failed" : "passed",detail:i ? "固定样例通过 2/4" : "固定样例通过 4/4",files:[]}] })) }
  vi.stubGlobal("fetch", vi.fn(async (url:string, options?: RequestInit) => {
    if (url.endsWith("/evaluate")) {
      const request = JSON.parse(String(options?.body))
      expect(request).toEqual({profile:"query",runIds:["anna","ben"]})
      checks++
      return Response.json(evaluation)
    }
    return Response.json(url.endsWith("/choice") ? { ...batch, evaluation:checks ? evaluation : undefined } : url.endsWith("/r") ?
      { room, writers, posts:[{ id:"post",kind:"batch",batch }] } : { bots,rooms:[room] })
  }))
  open()
  fireEvent.click(await screen.findByText(/查看进度与差异/))
  fireEvent.change(await screen.findByLabelText("验收范围"), {target:{value:"query"}})
  fireEvent.click(screen.getByText("验收各候选"))
  await screen.findByText(/建议选择 @anna/)
  expect(screen.getByText(/固定样例通过 2\/4/)).toBeTruthy()
  expect(screen.getAllByText(/增量检查 · 已检查 2 个文件/)).toHaveLength(2)
  expect(screen.getByText(/影响 86 个 · 同语言共 420 个/)).toBeTruthy()
  expect(screen.getByText(/已检查 1\/2 批/)).toBeTruthy()
  expect(screen.getByText(/影响范围超出预算/)).toBeTruthy()
  fireEvent.click(screen.getAllByText("查看检查文件")[0])
  expect(screen.getAllByText("src/view.ts")).toHaveLength(2)
  expect(checks).toBe(1)
  expect((screen.getByText("核对选中方案") as HTMLButtonElement).disabled).toBe(true)
  expect(screen.getAllByRole("radio").some(r => (r as HTMLInputElement).checked)).toBe(false)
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
