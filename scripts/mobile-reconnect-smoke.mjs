// Offline Edge smoke. Every request is intercepted and no listening port is opened.
import { chromium } from "playwright"
import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"

const html = await readFile(new URL("../apps/api/app/mobile.html", import.meta.url), "utf8")
const origin = "http://127.0.0.1:8765"
const browser = await chromium.launch({ channel: "msedge", chromiumSandbox: true })
try {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" })
  page.setDefaultTimeout(8000)
  const requests = []
  let state = "up"
  await page.route("**/*", route => {
    const req = route.request()
    if (req.url() === origin + "/") return route.fulfill({ contentType: "text/html", body: html })
    if (req.url() !== origin + "/action") return route.abort()
    const body = req.postDataJSON()
    requests.push(body)
    if (body.action === "pair") return route.fulfill({ json: { token: "local-test" } })
    if (body.action === "send") state = "down"
    if (state === "down") return route.abort()
    if (state === "revoked") return route.fulfill({ status: 403, json: {} })
    return route.fulfill({ json: { session: "离线验收", items: [
      { title: "示例任务", state: "completed", diff: "demo change", run: "run" },
    ] } })
  })
  page.on("dialog", d => d.accept())
  await page.goto(origin + "/#fixture")
  await page.getByText("已完成").waitFor()
  assert.equal(page.url(), origin + "/")
  await page.locator("textarea").fill("update demo")
  await page.getByText("发送任务").click()
  await page.getByText("重新连接").waitFor()
  state = "up"
  await page.getByText("重新连接").click()
  await page.getByText("已完成").waitFor()
  assert.equal(await page.locator("textarea").inputValue(), "update demo")
  assert.equal(requests.filter(x => x.action === "send").length, 1)
  assert.equal(await page.evaluate(() => document.body.scrollWidth <= innerWidth), true)
  state = "revoked"
  await page.evaluate(() => window.dispatchEvent(new Event("online")))
  await page.getByText(/授权已失效/).waitFor()
  assert.equal(await page.locator("textarea").inputValue(), "")
  assert.equal(await page.locator("main").innerText(), "")
  assert.equal(await page.locator("form").isVisible(), false)
  console.log("Edge mobile 390x844: reconnect, no duplicate send, revocation OK")
} finally {
  await browser.close()
}
