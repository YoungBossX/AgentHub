// Only fixed assets enter the sandbox. Expected results remain in the controller.
import { chromium } from "playwright"
import { isDeepStrictEqual } from "node:util"
import { readFile } from "node:fs/promises"
import { join } from "node:path"

const vectors = JSON.parse(process.env.AGENTHUB_EVAL_VECTORS)
const dist = process.env.AGENTHUB_VALIDATION_OUTPUT
const origin = "http://agenthub-coding.invalid"
const channel = process.env.AGENTHUB_VALIDATION_BROWSER_CHANNEL ?? (process.platform === "win32" ? "msedge" : "chromium")
if (!["chromium", "msedge", "chrome"].includes(channel)) throw Error("Unsupported channel")
const browser = await chromium.launch({ headless: true, chromiumSandbox: true, timeout: 10000,
  ...(channel === "chromium" ? {} : { channel }) })
try {
  let blocked = false
  const ctx = await browser.newContext({ serviceWorkers: "block", acceptDownloads: false, permissions: [] })
  await ctx.route("**/*", async route => {
    const url = new URL(route.request().url())
    const name = url.pathname === "/" ? "index.html" : url.pathname.slice(1)
    const type = { html: "text/html", css: "text/css", js: "text/javascript" }[name.split(".").at(-1)]
    if (url.origin !== origin || route.request().method() !== "GET" ||
        !(name === "index.html" || /^assets\/[\w.-]+\.(js|css)$/.test(name))) {
      blocked = true
      return route.abort()
    }
    await route.fulfill({ body: await readFile(join(dist, name)), contentType: type })
  })
  await ctx.routeWebSocket("**/*", socket => { blocked = true; socket.close() })
  const page = await ctx.newPage()
  ctx.on("page", popup => { blocked = true; void popup.close() })
  page.on("pageerror", () => { blocked = true })
  page.on("dialog", dialog => { blocked = true; void dialog.dismiss() })
  await page.goto(origin, { timeout: 10000 })
  const checks = []
  for (const [index, tests] of vectors.entries()) {
    const group = []
    for (const [input, expected] of tests) {
      try {
        const result = await page.evaluate(([i, x]) => {
          const output = window.codingRules[i](x)
          return [output, x]
        }, [index, input])
        group.push(isDeepStrictEqual(result, [expected, input]))
      } catch {
        group.push(false)
      }
    }
    checks.push(group)
  }
  await ctx.close()
  console.log(JSON.stringify({ checks, blocked, version: browser.version() }))
} finally {
  await browser.close()
}
