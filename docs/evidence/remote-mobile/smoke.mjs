// Run from the repository root. All browser requests are fulfilled in memory.
import { chromium } from "playwright"
import { readFile } from "node:fs/promises"
import assert from "node:assert/strict"

const html = await readFile("apps/api/app/mobile.html", "utf8")
const browser = await chromium.launch({ channel: "msedge", headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" })
  page.setDefaultTimeout(6000)
  const actions = []
  const errors = []
  const base = "http://127.0.0.1:8765/"
  page.on("pageerror", error => errors.push(error.message))
  page.on("dialog", dialog => dialog.accept())
  await page.route("**/*", async route => {
    const req = route.request()
    if (req.url() === base) return route.fulfill({ contentType: "text/html", body: html.replaceAll("NONCE", "abc123"),
      headers: { "Content-Security-Policy": "default-src 'none'; script-src 'nonce-abc123'; style-src 'nonce-abc123'; connect-src 'self'" } })
    if (req.url() !== base + "action") return route.abort()
    assert.equal(req.headers()["x-mobile"], "1")
    const { action, token, confirmed } = req.postDataJSON()
    assert.equal(token, action === "pair" ? "fixture" : "device")
    if (!["pair", "progress"].includes(action)) {
      assert.equal(confirmed, true)
      actions.push(action)
    }
    return route.fulfill({ json: action === "pair" ? { token: "device" } : {
      session: "Demo", items: [
        { title: "审核 <img>", run: "run1", state: "waiting_approval", approval: '{"reason":"check"}', diff: "+sample" },
        { title: "测试", run: "run2", state: "streaming" },
      ],
    } })
  })
  await page.goto(base + "#fixture")
  await page.getByText("查看 Diff").click()
  assert.equal(page.url(), base)
  assert.equal(await page.getByText("+sample").isVisible(), true)
  assert.equal(await page.locator("img").count(), 0)
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390)
  for (const label of ["批准", "拒绝", "中断", "发送任务"]) {
    if (label === "发送任务") await page.locator("textarea").fill("demo")
    const done = page.waitForResponse(r => r.request().method() === "POST" && r.request().postDataJSON().action === "progress")
    await page.getByRole("button", { name: label }).click()
    await done
  }
  assert.deepEqual(actions, ["approve", "deny", "interrupt", "send"])
  assert.deepEqual(errors, [])
  console.log(JSON.stringify({ browser: browser.version(), viewport: page.viewportSize(), actions, errors }))
} finally { await browser.close() }
