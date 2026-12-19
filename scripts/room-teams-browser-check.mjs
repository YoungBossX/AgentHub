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
      'const session = ' + JSON.stringify(session),
      'const workspace = ' + JSON.stringify(workspace),
      'createRoot(document.getElementById("root")).render(<div className="workspace-viewport">',
      '<div className="composer-stack" data-compact="true"/><header data-region="top-header"><div>',
      '<BotHome backendUrl="" workspaceId={workspace} sessionId={session} agents={[]} go={()=>{}}/>',
      '<BotRooms backendUrl="" sessionId={session}/></div></header></div>)',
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

  await click("群聊")
  await click("用量与预算")
  await click("设置预算")
  await page.getByLabel("派发次数上限").fill(mode === "compare" ? "2" : "6")
  await check("budget")
  await click("保存预算")
  await page.getByText(/上限 [26] 次/).waitFor()
  await click("返回群聊")
  if (mode === "split") {
    await click("自主讨论")
    await check("roster")
    await click("核对讨论范围")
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
  } else {
    await click("同题择优")
  }
  await check("assign")
  await click("核对开发范围")
  await wait("确认并启动")
  await check("scope")
  await click("确认并启动")
  await wait("可以核对差异")
  await check("diff")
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
  assert.deepEqual(errors, [])
  await page.close()
  process.stdout.write(JSON.stringify({ checks }) + "\n")
} finally {
  await browser.close()
  pipe.close()
  process.stdin.pause()
}
