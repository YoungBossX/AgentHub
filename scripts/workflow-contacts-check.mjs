// Fixed independent integration checks. No selectors/scripts from a model plan.
import assert from "node:assert/strict"
import { spawn } from "node:child_process"
import { createInterface } from "node:readline"
import { readFile, lstat } from "node:fs/promises"
import { resolve, relative, isAbsolute, extname } from "node:path"
import { fileURLToPath } from "node:url"
import { randomUUID } from "node:crypto"
import { chromium } from "playwright"

const output = resolve(process.env.AGENTHUB_VALIDATION_OUTPUT)
const origin = "http://agenthub-workflow.invalid"
const contract = process.env.AGENTHUB_CONTACTS_CONTRACT ?? "contacts-create-v1"
const review = contract === "contacts-review-v4"
const boundaries = contract === "contacts-boundaries-v3" || review
const resilience = contract === "contacts-resilience-v2" || boundaries
const labels = boundaries ? { list: "联系人列表", name: "姓名", email: "邮箱", submit: "新增联系人" }
  : { list: "Contacts", name: "Name", email: "Email", submit: "Create contact" }
const checks = [], requests = [], pending = new Map()
let browser, child, closed, unavailable = false, browserVersion, id = 0, outputBytes = 0, missingUi = false
let readyResolve, readyReject
const ready = new Promise((resolve, reject) => { readyResolve = resolve; readyReject = reject })
let stderr = ""
async function check(id, operation) {
  try {
    if (boundaries && missingUi && !id.startsWith("api.")
        && !/\.(initial|layout|runtime|same_local_distinct_domain|case_insensitive_duplicate)$/.test(id)) {
      throw new Error("Required Chinese contacts form/list controls are missing")
    }
    await operation(); checks.push({ id, status: "passed" })
  }
  catch (error) { checks.push({ id, status: "failed", detail: String(error.message).slice(0, 400) }) }
}
function request(method, path, body) {
  return new Promise((resolve, reject) => {
    const key = ++id
    const timer = setTimeout(() => { pending.delete(key); reject(new Error("ASGI transport timeout")) }, 6000)
    pending.set(key, { resolve: value => { clearTimeout(timer); resolve(value) }, reject: error => { clearTimeout(timer); reject(error) } })
    child.stdin.write(JSON.stringify({ id: key, method, path, body }) + "\n")
  })
}
try {
  assert.ok(["contacts-create-v1", "contacts-resilience-v2", "contacts-boundaries-v3", "contacts-review-v4"].includes(contract))
  const channel = process.env.AGENTHUB_VALIDATION_BROWSER_CHANNEL ?? (process.platform === "win32" ? "msedge" : "chromium")
  assert.ok(["msedge", "chrome", "chromium"].includes(channel))
  const dataDirectory = process.env.AGENTHUB_WORKFLOW_DATA
  assert.ok(dataDirectory && isAbsolute(dataDirectory))
  const bridgeEnv = { ...process.env, USERPROFILE: dataDirectory }
  child = spawn(process.env.AGENTHUB_WORKFLOW_PYTHON, ["-I", "-B", fileURLToPath(new URL("./workflow-api-bridge.py", import.meta.url)),
    process.env.AGENTHUB_WORKFLOW_BACKEND, dataDirectory], { env: bridgeEnv, stdio: ["pipe", "pipe", "pipe"], windowsHide: true })
  closed = new Promise(resolve => child.once("close", resolve))
  child.stdin.on("error", () => {})
  child.stdout.on("data", chunk => { outputBytes += chunk.length; if (outputBytes > 256 * 1024) { readyReject(new Error("ASGI output budget exceeded")); child.kill() } })
  child.stderr.on("data", chunk => { stderr = (stderr + chunk.toString()).slice(0, 1000) })
  child.on("error", error => readyReject(error))
  child.on("exit", () => {
    const error = new Error("ASGI transport exited")
    readyReject(error)
    for (const item of pending.values()) item.reject(error)
    pending.clear()
  })
  createInterface({ input: child.stdout }).on("line", line => {
    try {
      assert.ok(line.length < 25000)
      const message = JSON.parse(line)
      if (message.ready === true) readyResolve()
      else if (pending.has(message.id)) { pending.get(message.id).resolve(message); pending.delete(message.id) }
    } catch { readyReject(new Error("Invalid ASGI transport output")) }
  })
  const timer = setTimeout(() => readyReject(new Error("ASGI startup timeout")), 10000)
  try { await ready } finally { clearTimeout(timer) }
  browser = await chromium.launch({ headless: true, chromiumSandbox: true, timeout: 30000,
    ...(channel === "chromium" ? {} : { channel }) })
  browserVersion = browser.version()
  for (const [view, width] of [["desktop", 1280], ["narrow", 390]]) {
    missingUi = false
    const context = await browser.newContext({ viewport: { width, height: 850 }, serviceWorkers: "block", acceptDownloads: false, permissions: [] })
    const errors = [], activity = []
    let failNextPost = false, failNextGet = false, corruptNextPost = false, heldInitial = null
    let blocked = 0
    const settleInitial = req => {
      const held = heldInitial
      if (!held || held.request !== req) return
      const error = req.failure()?.errorText
      held.cancelled = error === "net::ERR_ABORTED"
      held.markSettled({ error })
    }
    context.on("requestfinished", settleInitial)
    context.on("requestfailed", settleInitial)
    await context.route("**/*", async route => {
      let fixedInitial
      try {
        const req = route.request(), url = new URL(req.url())
        assert.equal(url.origin, origin)
        if (url.pathname === "/api/contacts") {
          assert.ok(["GET", "POST"].includes(req.method()) && !url.search)
          assert.ok(requests.length + pending.size < 128, "Workflow API request budget exceeded")
          const injected = req.method() === "POST" && failNextPost
          if (injected) failNextPost = false
          const injectedGet = req.method() === "GET" && failNextGet
          if (injectedGet) failNextGet = false
          const held = req.method() === "GET" && heldInitial && !heldInitial.captured ? heldInitial : null
          if (held) { held.captured = true; held.request = req; fixedInitial = held }
          let result = (injected || injectedGet) ? { status: 503, body: { detail: "Temporary evaluation failure" } }
            : await request(req.method(), "/contacts", req.method() === "POST" ? req.postDataJSON() : undefined)
          const backendStatus = result.status
          if (held) {
            held.observed()
            await held.barrier
            if (held.failure) result = { status: 503, body: { detail: "Delayed initial evaluation failure" } }
          }
          assert.ok(Number.isInteger(result.status))
          // Corrupt only delivery after a real successful backend write, never
          // manufacture a saved record or bypass backend duplicate validation.
          const corrupted = req.method() === "POST" && corruptNextPost
          if (corrupted) { corruptNextPost = false; assert.equal(result.status, 201) }
          activity.push({ method: req.method(), status: held?.cancelled ? null : result.status, body: held?.cancelled ? null : result.body })
          requests.push({ view, method: req.method(), status: held?.cancelled ? null : result.status,
            ...(held ? { backendStatus } : {}), ...(held?.cancelled ? { cancelled: true } : {}), ...(injected ? { injected: "fixed_503" } : {}),
            ...(injectedGet ? { injected: "fixed_get_503" } : {}), ...(corrupted ? { injected: "fixed_201_invalid_json" } : {}),
            ...(held ? { injected: held.failure ? "fixed_delayed_initial_503" : "fixed_delayed_initial_snapshot" } : {}) })
          if (held?.cancelled) return
          return await route.fulfill({ status: result.status, contentType: "application/json",
            ...(held ? { headers: { "x-agenthub-fixed-initial": "delayed" } } : {}),
            body: corrupted ? '{"id":' : JSON.stringify(result.body) })
        }
        assert.equal(req.method(), "GET")
        const decoded = decodeURIComponent(url.pathname)
        assert.ok(!decoded.includes("\\") && !decoded.includes("\0"))
        const path = resolve(output, "." + (decoded === "/" ? "/index.html" : decoded))
        const inside = relative(output, path)
        assert.ok(inside && !inside.startsWith("..") && !isAbsolute(inside))
        let current = output
        for (const part of inside.split(/[\\/]/)) {
          current = resolve(current, part)
          const info = await lstat(current)
          assert.ok(!info.isSymbolicLink() && (info.isDirectory() || info.nlink === 1))
        }
        const info = await lstat(path)
        assert.ok(info.isFile() && info.size < 5 * 1024 * 1024)
        const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml" }
        await route.fulfill({ status: 200, contentType: types[extname(path)] ?? "application/octet-stream", body: await readFile(path) })
      } catch {
        // Only the exact intentionally held initial GET may be safely cancelled.
        // Unexpected requests, transport errors and all other aborts stay guarded.
        if (fixedInitial?.request.failure()?.errorText !== "net::ERR_ABORTED") {
          blocked++; await route.abort().catch(() => {})
        }
      }
    })
    await context.routeWebSocket("**/*", socket => { blocked++; socket.close() })
    const page = await context.newPage()
    page.setDefaultTimeout(3500)
    context.on("page", popup => { blocked++; void popup.close() })
    page.on("pageerror", error => errors.push(error.message.slice(0, 150)))
    page.on("dialog", dialog => { blocked++; void dialog.dismiss() })
    try {
      await page.goto(origin, { waitUntil: "load", timeout: 10000 })
      const list = page.getByRole("list", { name: labels.list, exact: true })
      let initial
      await check(`${view}.initial`, async () => {
        await list.getByText("Ada Lovelace", { exact: true }).waitFor()
        initial = activity.find(r => r.method === "GET" && r.status === 200)?.body
        assert.ok(Array.isArray(initial) && initial.length >= 2)
        for (const contact of initial) assert.ok(await list.getByText(contact.name, { exact: true }).isVisible())
        assert.equal(await list.getByRole("listitem").count(), initial.length)
      })
      const name = `${boundaries ? "测试联系人" : "Workflow "}${randomUUID().slice(0, 8)}`, email = `${randomUUID()}@example.invalid`
      const submit = page.getByRole("button", { name: labels.submit, exact: true })
      const nameInput = page.getByLabel(labels.name, { exact: true }), emailInput = page.getByLabel(labels.email, { exact: true })
      // The initial check already allowed mounting/fetching. A wholly missing
      // interface must produce complete business failures within the fixed
      // command budget, rather than repeating the same locator timeout.
      if (boundaries) missingUi = (await list.count()) !== 1 || (await submit.count()) !== 1
        || (await nameInput.count()) !== 1 || (await emailInput.count()) !== 1
      await check(`${view}.create`, async () => {
        await nameInput.fill(name)
        await emailInput.fill(email)
        await submit.click()
        await list.getByText(name, { exact: true }).waitFor()
        const created = activity.find(r => r.method === "POST" && r.status === 201)?.body
        assert.equal(created?.name, name); assert.equal(created?.email, email)
        assert.equal(await list.getByRole("listitem").count(), initial.length + 1)
      })
      const recoveryName = `Recovery ${randomUUID().slice(0, 8)}`, recoveryEmail = `${randomUUID()}@example.invalid`
      if (resilience) {
        async function rejectedFields(expectedName, expectedEmail, before, count) {
          const alert = page.getByRole("alert").first()
          await alert.waitFor({ state: "visible" })
          assert.ok((await alert.innerText()).trim())
          if (boundaries) assert.match(await alert.innerText(), /[\u3400-\u9fff]/, "API rejection needs Chinese guidance")
          assert.equal(await nameInput.inputValue(), expectedName)
          assert.equal(await emailInput.inputValue(), expectedEmail)
          assert.equal(await list.getByRole("listitem").count(), count)
          for (const contact of before) assert.ok(await list.getByText(contact.name, { exact: true }).isVisible(), "Rejection changed an existing contact")
          assert.deepEqual((await request("GET", "/contacts")).body, before, "Rejection changed backend records")
        }
        await check(`${view}.duplicate`, async () => {
          const before = (await request("GET", "/contacts")).body, start = activity.length
          const duplicateName = `Duplicate ${randomUUID().slice(0, 8)}`
          await nameInput.fill(duplicateName); await emailInput.fill(email)
          const response = page.waitForResponse(r => r.url() === `${origin}/api/contacts` && r.request().method() === "POST" && r.status() === 409)
          await submit.click()
          await response
          await page.waitForFunction(() => document.querySelector('[role="alert"]')?.textContent?.trim())
          assert.ok(activity.slice(start).some(r => r.method === "POST" && r.status === 409), "No real duplicate rejection observed")
          await rejectedFields(duplicateName, email, before, initial.length + 1)
          assert.equal(await list.getByText(duplicateName, { exact: true }).count(), 0)
        })
        await check(`${view}.invalid`, async () => {
          const start = activity.filter(r => r.method === "POST").length
          await nameInput.fill(""); await emailInput.fill(recoveryEmail)
          await submit.click()
          assert.equal(await nameInput.evaluate(input => input.validity.valid), false, "Empty Name needs browser validation")
          await nameInput.fill(recoveryName); await emailInput.fill("invalid-email")
          await submit.click()
          await page.waitForLoadState("networkidle")
          assert.equal(await emailInput.evaluate(input => input.validity.valid), false, "Invalid email needs browser validation")
          assert.equal(activity.filter(r => r.method === "POST").length, start, "Invalid form submitted to the API")
          assert.equal(await list.getByRole("listitem").count(), initial.length + 1)
        })
        await check(`${view}.server_failure`, async () => {
          const before = (await request("GET", "/contacts")).body, start = activity.length
          await nameInput.fill(recoveryName); await emailInput.fill(recoveryEmail)
          failNextPost = true
          const response = page.waitForResponse(r => r.url() === `${origin}/api/contacts` && r.request().method() === "POST" && r.status() === 503)
          await submit.click()
          await response
          await page.waitForFunction(() => document.querySelector('[role="alert"]')?.textContent?.trim())
          assert.ok(activity.slice(start).some(r => r.method === "POST" && r.status === 503), "No synthetic rejection observed")
          await rejectedFields(recoveryName, recoveryEmail, before, initial.length + 1)
          assert.equal(await list.getByText(recoveryName, { exact: true }).count(), 0)
        })
        await check(`${view}.retry`, async () => {
          const start = activity.length
          await submit.click()
          await list.getByText(recoveryName, { exact: true }).waitFor()
          assert.ok(activity.slice(start).some(r => r.method === "POST" && r.status === 201 && r.body?.email === recoveryEmail), "Retry did not use the real backend")
          assert.equal(await list.getByRole("listitem").count(), initial.length + 2)
          for (const contact of activity.filter(r => r.method === "GET").at(-1).body) {
            assert.ok(await list.getByText(contact.name, { exact: true }).isVisible(), "Reload list differs from persisted API records")
          }
          assert.ok((await page.getByRole("alert").allTextContents()).every(text => !text.trim()), "Successful retry kept a stale error")
        })
      }
      await check(`${view}.persist`, async () => {
        await page.reload({ waitUntil: "load" })
        await list.getByText(name, { exact: true }).waitFor()
        assert.ok(activity.filter(r => r.method === "GET" && r.status === 200).length >= 2)
        assert.ok(activity.filter(r => r.method === "GET").at(-1).body.some(c => c.name === name && c.email === email))
        if (resilience) {
          await list.getByText(recoveryName, { exact: true }).waitFor()
          assert.ok(activity.filter(r => r.method === "GET").at(-1).body.some(c => c.name === recoveryName && c.email === recoveryEmail))
          assert.equal(await list.getByRole("listitem").count(), initial.length + 2)
        }
      })
      if (boundaries) {
        await check(`${view}.same_local_distinct_domain`, async () => {
          const before = (await request("GET", "/contacts")).body
          const existing = before[0], other = existing.email.split("@")[0] + "@" + randomUUID() + ".example.invalid"
          const created = await request("POST", "/contacts", { name: "不同域名联系人", email: other })
          assert.equal(created.status, 201, "Different domains identify different contacts")
          assert.ok((await request("GET", "/contacts")).body.some(c => c.email === other))
        })
        await check(`${view}.case_insensitive_duplicate`, async () => {
          const before = (await request("GET", "/contacts")).body
          const duplicate = await request("POST", "/contacts", { name: "重复邮箱联系人", email: before[0].email.toUpperCase() })
          assert.equal(duplicate.status, 409, "Full email identity must ignore case")
          assert.deepEqual((await request("GET", "/contacts")).body, before, "Duplicate changed stored contacts")
        })
        await check(`${view}.saved_refresh_failure`, async () => {
          // A missing form is a business failure, not unavailable transport.
          // Keep synchronization inside the recorded check as well.
          await page.reload({ waitUntil: "load" })
          await list.getByText(name, { exact: true }).waitFor()
          const savedName = `已保存联系人${randomUUID().slice(0, 8)}`, savedEmail = `${randomUUID()}@example.invalid`
          await nameInput.fill(savedName); await emailInput.fill(savedEmail)
          const start = activity.length
          failNextGet = true
          try {
            await submit.click()
            await list.getByText(savedName, { exact: true }).waitFor()
            assert.equal(await nameInput.inputValue(), ""); assert.equal(await emailInput.inputValue(), "")
            assert.equal(activity.slice(start).filter(r => r.method === "POST").length, 1)
            assert.ok(activity.slice(start).some(r => r.method === "POST" && r.status === 201 && r.body?.name === savedName))
            assert.ok(activity.slice(start).some(r => r.method === "GET" && r.status === 503))
            const notice = page.getByRole("status").filter({ hasText: /已保存|已创建/ }).first()
            await notice.waitFor({ state: "visible" })
            assert.match(await notice.innerText(), /刷新.*(?:失败|未成功|不可用)|(?:无法|未能).*刷新/)
            assert.doesNotMatch(await notice.innerText(), /(?:保存|创建)(?:操作)?(?:失败|未成功)/)
            assert.doesNotMatch(await notice.getAttribute("class") ?? "", /\b(?:form-error|error|danger|destructive)\b/)
            assert.ok((await page.getByRole("alert").allTextContents()).every(text => !text.trim()))
            await page.reload({ waitUntil: "load" })
            await list.getByText(savedName, { exact: true }).waitFor()
            assert.ok((await request("GET", "/contacts")).body.some(c => c.name === savedName && c.email === savedEmail))
          } finally { failNextGet = false }
        })
        await check(`${view}.whitespace_name`, async () => {
          await nameInput.fill("   "); await emailInput.fill(`${randomUUID()}@example.invalid`)
          const start = activity.length
          const before = (await request("GET", "/contacts")).body
          await submit.click()
          const alert = page.getByRole("alert").first()
          await alert.waitFor({ state: "visible" })
          assert.match(await alert.innerText(), /姓名/)
          assert.match(await alert.innerText(), /必填|为空|空白|填写|输入|有效/)
          assert.equal(activity.slice(start).filter(r => r.method === "POST").length, 0, "Whitespace name must be blocked before POST")
          assert.deepEqual((await request("GET", "/contacts")).body, before)
          const validName = `空白校验后恢复${randomUUID().slice(0, 8)}`
          await nameInput.fill(validName); await submit.click()
          await list.getByText(validName, { exact: true }).waitFor()
          assert.ok((await page.getByRole("alert").allTextContents()).every(text => !text.trim()))
        })
      }
      if (review) {
        await check(`${view}.initial_load_failure`, async () => {
          const start = activity.length
          failNextGet = true
          try {
            await page.reload({ waitUntil: "load" })
            const alert = page.getByRole("alert").first()
            await alert.waitFor({ state: "visible" })
            assert.match(await alert.innerText(), /加载|读取|获取/)
            assert.ok(activity.slice(start).some(r => r.method === "GET" && r.status === 503))
            for (const empty of await page.getByText(/暂无联系人|还没有联系人|没有联系人/).all()) {
              assert.equal(await empty.isVisible(), false, "A failed GET does not establish an empty list")
            }
          } finally { failNextGet = false }
        })
        for (const refreshFailure of [false, true]) {
          const suffix = refreshFailure ? "saved_invalid_response_refresh_failure" : "saved_invalid_response"
          await check(`${view}.${suffix}`, async () => {
            await page.reload({ waitUntil: "load" })
            await list.getByText(name, { exact: true }).waitFor()
            const knownNames = await list.getByRole("listitem").allTextContents()
            const savedName = `响应损坏联系人${randomUUID().slice(0, 8)}`, savedEmail = `${randomUUID()}@example.invalid`
            await nameInput.fill(savedName); await emailInput.fill(savedEmail)
            const start = activity.length
            corruptNextPost = true; failNextGet = refreshFailure
            try {
              await Promise.all([
                page.waitForResponse(response => response.url() === origin + "/api/contacts"
                  && response.request().method() === "GET" && response.status() === (refreshFailure ? 503 : 200)),
                submit.click(),
              ])
              if (refreshFailure) {
                const notice = page.getByRole("status").filter({ hasText: /已保存|已创建/ }).first()
                await notice.waitFor({ state: "visible" })
                assert.match(await notice.innerText(), /刷新|确认|响应/)
                assert.deepEqual(await list.getByRole("listitem").allTextContents(), knownNames,
                  "Unknown response must not discard known contacts or invent a saved row")
                assert.equal(await list.getByText(savedName, { exact: true }).count(), 0)
              } else {
                await list.getByText(savedName, { exact: true }).waitFor()
              }
              for (const notice of await page.getByRole("status").all()) {
                if (!await notice.isVisible()) continue
                assert.doesNotMatch(await notice.innerText(), /(?:保存|创建)(?:操作)?(?:失败|未成功)/)
                assert.doesNotMatch(await notice.getAttribute("class") ?? "", /\b(?:form-error|error|danger|destructive)\b/)
              }
              assert.ok((await page.getByRole("alert").allTextContents()).every(text => !text.trim()), "Confirmed 201 was reported as a failed save")
              assert.equal(await nameInput.inputValue(), ""); assert.equal(await emailInput.inputValue(), "")
              assert.ok(activity.slice(start).some(r => r.method === "GET" && r.status === (refreshFailure ? 503 : 200)))
              const stored = (await request("GET", "/contacts")).body
              assert.equal(stored.filter(c => c.name === savedName && c.email === savedEmail).length, 1)
              await page.reload({ waitUntil: "load" })
              await list.getByText(savedName, { exact: true }).waitFor()
              assert.equal(activity.slice(start).filter(r => r.method === "POST").length, 1, "A confirmed save must not be repeated")
            } finally { corruptNextPost = false; failNextGet = false }
          })
        }
        for (const failure of [false, true]) {
          await check(`${view}.${failure ? "initial_save_failure_race" : "initial_save_race"}`, async () => {
            const held = { failure, captured: false }
            held.barrier = new Promise(resolve => { held.release = resolve })
            held.settled = new Promise(resolve => { held.markSettled = resolve })
            const observed = new Promise(resolve => { held.observed = resolve })
            heldInitial = held
            let timer
            const releaseInitial = async () => {
              held.release()
              let settleTimer
              try {
                const result = await Promise.race([held.settled, new Promise((_, reject) => {
                  settleTimer = setTimeout(() => reject(new Error("Held initial GET did not settle")), 3500)
                })])
                assert.ok(!result.error || result.error === "net::ERR_ABORTED", "Unexpected initial GET transport failure")
              } finally { clearTimeout(settleTimer) }
              // Flush asynchronous React work after the deliberately late reply.
              await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
            }
            const savedName = `并发保存联系人${randomUUID().slice(0, 8)}`, savedEmail = `${randomUUID()}@example.invalid`
            const start = activity.length
            try {
              await page.reload({ waitUntil: "load" })
              await Promise.race([observed, new Promise((_, reject) => {
                timer = setTimeout(() => reject(new Error("Initial GET was not observed")), 3500)
              })])
              clearTimeout(timer)
              await submit.waitFor({ state: "visible" })
              if (!await submit.isEnabled() || !await nameInput.isEnabled() || !await emailInput.isEnabled()) {
                // Blocking edits until initial loading settles is a valid race
                // protection strategy; then prove normal editing still works.
                await releaseInitial()
                if (failure) await page.reload({ waitUntil: "load" })
                await list.getByText("Ada Lovelace", { exact: true }).waitFor()
                await nameInput.fill(savedName); await emailInput.fill(savedEmail)
                await submit.click()
                await list.getByText(savedName, { exact: true }).waitFor()
              } else {
                await nameInput.fill(savedName); await emailInput.fill(savedEmail)
                await Promise.all([
                  page.waitForResponse(r => r.url() === origin + "/api/contacts" && r.request().method() === "GET" && r.status() === 200),
                  submit.click(),
                ])
                await list.getByText(savedName, { exact: true }).waitFor()
                await releaseInitial()
              }
              assert.equal(await list.getByText(savedName, { exact: true }).isVisible(), true, "Late initial GET overwrote a confirmed save")
              assert.ok((await page.getByRole("alert").allTextContents()).every(text => !text.trim()), "Late initial GET restored an obsolete error")
              assert.equal(activity.slice(start).filter(r => r.method === "POST").length, 1)
              assert.equal((await request("GET", "/contacts")).body.filter(c => c.name === savedName && c.email === savedEmail).length, 1)
            } finally { clearTimeout(timer); held.release(); heldInitial = null }
          })
        }
      }
      await check(`${view}.layout`, async () => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)))
      await check(`${view}.runtime`, async () => { assert.equal(errors.length, 0, errors.join("; ")); assert.equal(blocked, 0) })
    } finally { await context.close() }
  }
  // Invalid direct API writes run last: a defective backend must not poison
  // the next viewport and turn one defect into unrelated UI failures.
  if (boundaries) for (const [label, invalidName] of [["ascii", "   "], ["unicode", "\t\u3000"]]) {
    await check(`api.whitespace_${label}`, async () => {
      const before = (await request("GET", "/contacts")).body
      const invalid = await request("POST", "/contacts", { name: invalidName, email: `${randomUUID()}@example.invalid` })
      requests.push({ view: "api", method: "POST", status: invalid.status, contract: `whitespace_${label}` })
      assert.equal(invalid.status, 422, "Backend must independently reject whitespace names")
      assert.deepEqual((await request("GET", "/contacts")).body, before, "Invalid name changed stored contacts")
    })
  }
} catch { unavailable = true }
finally {
  if (browser) await browser.close()
  if (child) {
    child.stdin.end()
    if (child.exitCode === null && child.signalCode === null) {
      const timer = setTimeout(() => child.kill(), 1500)
      await closed
      clearTimeout(timer)
    }
  }
}
const status = unavailable ? "unavailable" : checks.length === (review ? 38 : boundaries ? 28 : resilience ? 18 : 10) && checks.every(c => c.status === "passed") ? "passed" : "failed"
console.log(JSON.stringify({ schemaVersion: review ? "agenthub.workflow_contacts.v4" : boundaries ? "agenthub.workflow_contacts.v3" : resilience ? "agenthub.workflow_contacts.v2" : "agenthub.workflow_contacts.v1", contract, status, checks, browserVersion, requests,
  diagnosticCode: unavailable ? "workflow_transport_or_browser_unavailable" : null }))
process.exitCode = status === "passed" ? 0 : status === "unavailable" ? 2 : 1
