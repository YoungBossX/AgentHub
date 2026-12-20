// Run via tests/test_room_browser.py. The only application transport is a pipe to its fixture.
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { createRequire } from "node:module"
import { resolve } from "node:path"
import { createInterface } from "node:readline"
import { chromium } from "playwright"

if (process.env.AGENTHUB_TEST_ROOM_BROWSER !== "1") throw new Error("Use the isolated room browser test.")
const pipe = createInterface({ input: process.stdin })
const input = pipe[Symbol.asyncIterator]()
async function receive() {
  const { done, value } = await input.next()
  if (done) throw new Error("Room fixture disconnected")
  return JSON.parse(value)
}

const { session, workspace, mode } = await receive()
const web = createRequire(resolve("apps/web/package.json"))
const demo = createRequire(resolve("apps/demo/package.json"))
const postcss = createRequire(web.resolve("@tailwindcss/postcss"))("postcss")
const { buildSync } = createRequire(demo.resolve("vite"))("esbuild")
const from = resolve("apps/web/src/app/globals.css")
const { css } = await postcss([
  web("@tailwindcss/postcss")({ base: resolve("apps/web"), optimize: false }),
]).process(readFileSync(from, "utf8"), { from })
const code = buildSync({
  stdin: {
    loader: "tsx", resolveDir: resolve("apps/web"),
    contents: [
      'import { createRoot } from "react-dom/client"',
      'import { BotHome } from "./src/components/bot-home"',
      'import { BotRooms } from "./src/components/bot-rooms"',
      'import { ContinuousTurns } from "./src/components/continuous-turns"',
      'const session = ' + JSON.stringify(session),
      'const workspace = ' + JSON.stringify(workspace),
      'createRoot(document.getElementById("root")).render(<div className="workspace-viewport">',
      '<div className="composer-stack" data-compact="true"/><header data-region="top-header"><div>',
      '<BotHome backendUrl="" workspaceId={workspace} sessionId={session} agents={[]} go={()=>{}}/>',
      '<BotRooms backendUrl="" sessionId={session}/><ContinuousTurns backendUrl="" sessionId={session}/></div></header></div>)',
    ].join("\n"),
  },
  jsx: "automatic", tsconfig: "apps/web/tsconfig.json", bundle: true, write: false,
  define: { "process.env.NODE_ENV": '"production"' },
}).outputFiles[0].text
const browser = await chromium.launch({
  channel: process.env.AGENTHUB_VALIDATION_BROWSER_CHANNEL || (process.platform === "win32" ? "msedge" : "chrome"),
  headless: true, chromiumSandbox: true,
})
try {
  const page = await browser.newPage({ serviceWorkers: "block", acceptDownloads: false })
  const origin = "http://127.0.0.1:3000"
  const errors = []
  page.setDefaultTimeout(45000)
  page.on("pageerror", error => errors.push(error.message))
  await page.route("**/*", async route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin !== origin) return route.abort()
    if (url.pathname === "/") {
      return route.fulfill({ contentType: "text/html", body: '<!doctype html><meta charset="utf-8"><div id="root"></div>' })
    }
    if (!url.pathname.startsWith("/workspaces/" + workspace + "/bots/") &&
        !url.pathname.startsWith("/sessions/" + session + "/turns") &&
        !url.pathname.startsWith("/sessions/" + session + "/bot-")) return route.abort()
    const control = request.headers()["x-agenthub-control"]
    const method = request.method()
    const body = request.postDataJSON()
    process.stdout.write(JSON.stringify({ method, path: url.pathname + url.search, body, control }) + "\n")
    await route.fulfill(await receive())
  })
  await page.goto(origin)
  await page.addStyleTag({ content: css })
  await page.addScriptTag({ content: code })
  const click = name => page.getByRole("button", { name, exact: true }).click()
  const wait = text => page.getByText(text, { exact: true }).first().waitFor()
  let checks = 0
  async function check(label) {
    for (const width of [1280, 375]) {
      await page.setViewportSize({ width, height: 810 })
      const fits = await page.locator("dialog[open]").evaluate(dialog =>
        dialog.scrollWidth <= dialog.clientWidth && dialog.getBoundingClientRect().width <= window.innerWidth)
      assert.ok(fits, label + " overflow at " + width)
      checks++
    }
  }

  async function direct() {
    await click("连续追问")
    await page.getByLabel("追问内容").fill("只修改 src/results.ts")
    await click("加入队列")
    await wait("1. 只修改 src/results.ts")
    await check("queue")
    await click("编辑")
    await page.getByLabel("追问内容").fill("检查 src/results.ts 的序号")
    await click("保存修改")
    await wait("1. 检查 src/results.ts 的序号")
    await check("edit")
    await click("撤回")
    await wait("预览交接")
    await page.getByLabel("追问内容").fill("fix stale results in src/results.ts")
    await click("预览交接")
    await wait("确认交接并执行")
    await check("cross CLI")
    await click("确认交接并执行")
    await page.getByText(/bravo .*执行中/).waitFor()
    await click("关闭")
  }

  async function group() {
    await click("群聊")
    await click("用量与预算")
    await click("设置预算")
    await page.getByLabel("派发次数上限").fill(mode === "compare" ? "2" : mode === "repair" ? "3" : "6")
    await check("budget")
    await click("保存预算")
    await page.getByText(/上限 [236] 次/).waitFor()
    await click("返回群聊")
    if (mode === "split") {
      await click("自主讨论")
      await check("roster")
      await page.getByText("引用项目代码", {exact:true}).click()
      await page.getByLabel("检索代码").fill("query.ts")
      await click("查找")
      await click("添加引用")
      await check("citation")
      await click("核对讨论范围")
      await page.getByText(/1 \| export const query/).waitFor()
      await check("approval")
      await click("确认并开始讨论")
      await wait("等你答复")
      await check("waiting")
      await page.getByLabel("答复助手").fill("空白输入保持为空")
      await click("答复并继续")
      await wait("讨论完成")
      await check("handoff")
      await click("按建议分工")
      assert.match(await page.getByLabel("@alpha 的分工").inputValue(), /query\.ts/)
      assert.match(await page.getByLabel("@bravo 的分工").inputValue(), /results\.ts/)
    } else if (mode === "compare") {
      await click("同题择优")
    } else {
      await click("并行开发")
      if (mode === "assistance") await page.getByRole("checkbox", {name:/允许分工助手/}).check()
      await page.getByLabel("@alpha 的分工").fill("去除首尾空格")
      await page.getByLabel("@bravo 的分工").fill("调整序号")
    }
    await check("assign")
    await click("核对开发范围")
    await wait("确认并启动")
    await check("scope")
    await click("确认并启动")
    if (mode === "assistance") {
      await wait("等待你答复")
      await check("paused")
      await page.getByLabel("答复 @alpha").fill("both ends")
      await click("核对答复")
      await wait("确认答复并继续")
      await check("resume")
      await click("确认答复并继续")
    } else if (mode === "repair") {
      await wait("存在文件冲突")
      await check("conflict")
      await page.getByRole("button", {name:"仅重做此分支"}).last().click()
      await page.getByLabel("调整分工").fill("只改 src/results.ts")
      await click("核对返工")
      await wait("确认重做一次")
      await check("repair")
      await click("确认重做一次")
    }
    await wait("可以核对差异")
    await check("diff")
    await page.getByLabel("验收范围").selectOption(mode === "compare" ? "query" : "search")
    await click(mode === "compare" ? "验收各候选" : "验收合并结果")
    await page.getByText(/固定样例通过/).first().waitFor()
    await check("evaluation")
    if (mode === "compare") {
      assert.ok(await page.getByRole("button", { name: "核对选中方案" }).isDisabled())
      await page.getByLabel("选择 @bravo 的方案").check()
      await click("核对选中方案")
    } else {
      await click("核对合并差异")
    }
    await wait("即将应用到会话的差异")
    await check("review")
    await click("确认应用到会话")
    await wait("已应用到会话")
    await check("receipt")
    await click("返回群聊")
    await click("用量与预算")
    await wait("按助手统计")
    await check("monitor")
    await page.keyboard.press("Escape")
    await page.locator("dialog[open]").waitFor({ state: "hidden" })
    await click("助手主页")
    await click("用量与预算")
    await wait("按助手统计")
    await check("bot-home")
  }
  if (mode === "direct") await direct()
  else await group()
  assert.deepEqual(errors, [])
  await page.close()
  process.stdout.write(JSON.stringify({ checks }) + "\n")
} finally {
  await browser.close()
  pipe.close()
  process.stdin.pause()
}
