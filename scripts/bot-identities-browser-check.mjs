// Offline interaction smoke. Real components, intercepted API and no external requests.
import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { resolve } from "node:path"
import { pathToFileURL } from "node:url"
import { chromium } from "playwright"

const web = createRequire(resolve("apps/web/package.json"))
const demo = createRequire(resolve("apps/demo/package.json"))
const { build } = await import(pathToFileURL(demo.resolve("vite")).href)
const { default: react } = await import(pathToFileURL(demo.resolve("@vitejs/plugin-react")).href)
const entry = resolve("apps/web/src/bot-check.virtual.tsx").replaceAll("\\", "/")
const fixture = [
  'import React, { useState } from "react"',
  'import { createRoot } from "react-dom/client"',
  'import { CustomAgentEditor } from "@/components/custom-agent-editor"',
  'import { ParallelJoin } from "@/components/parallel-join"',
  'import { WorkerDialogue } from "@/components/worker-dialogue"',
  'import { BotRecipients, botContext } from "@/components/bot-recipients"',
  'const targets = ["frontend","backend"].map(type => ({ targetId:"demo-"+type, name:type, allowedAgents:[type,"review","qa"] }))',
  'const agents = ["alpha","bravo"].map(alias => ({ id:"id-"+alias, displayName:"Designer", mentionAlias:alias, contactType:"custom", status:"available", role:"frontend", supportedModes:["frontend","backend"] }))',
  'function Check() {',
  '  const [native, setNative] = useState(null), [direct, setDirect] = useState(false)',
  '  const [parallel, setParallel] = useState(false)',
  '  const writers = ["alpha", "bravo"].map(id => ({ id, title:id, createdByMessageId:"g", planJson:{agentMentionAlias:id}, taskRuns:[{id:"run-"+id, state:"completed"}] }))',
  '  const anchor = {...writers[1], planJson:{groupAssignment:{parallel:{writers:["alpha","bravo"],joinId:"bravo"}},integration:{artifactId:"cf"}},integrationArtifacts:[{artifactType:"conflict",artifactId:"cf",conflictingFiles:["App.tsx"]}]}',
  '  const [dialogue, setDialogue] = useState(false)',
  '  const [modes, setModes] = useState({}), [draft, setDraft] = useState("task")',
  '  return <><CustomAgentEditor backendUrl={location.origin} workspaceId="local" targets={targets} editing={null} onSaved={async()=>{}} onCancel={()=>{}} />',
  '  <button onClick={()=>{setDirect(true); setDraft("@alpha update demo"); setDialogue(false)}}>单 Bot 验收</button>',
  '  <BotRecipients workspaceId="local" agents={agents} draft={draft} group={!direct} native={native} onNative={setNative} dialogue={dialogue} onDialogue={setDialogue} parallel={parallel} onParallel={setParallel} modes={modes} setModes={setModes} onDraft={setDraft}/>',
  '  {parallel && <ParallelJoin anchor={anchor} tasks={writers} backendUrl={location.origin}/>} ',
  '  {dialogue && <WorkerDialogue backendUrl={location.origin} sessionId="s" groupId="g" title="Demo" onChange={()=>{}}/>}',
  '  <output>{JSON.stringify({draft,...botContext(agents,draft,modes,dialogue,parallel,direct ? native : null)})}</output></>',
  '}',
  'createRoot(document.getElementById("root")).render(<Check/>)',
].join("\n")

const bundle = await build({
  configFile: false, logLevel: "error", define: { "process.env.NODE_ENV": JSON.stringify("production") },
  plugins: [{ name: "bot-fixture", enforce: "pre", resolveId: id => id.replaceAll("\\", "/") === entry ? entry : null, load: id => id === entry ? fixture : null }, react()],
  resolve: { alias: [
    { find: "@", replacement: resolve("apps/web/src").replaceAll("\\", "/") },
    ...["react", "react/jsx-runtime", "react-dom/client"].map(name => ({ find: new RegExp("^" + name + "$"), replacement: web.resolve(name) })),
  ] },
  build: { write: false, lib: { entry, name: "BotCheck", formats: ["iife"] } },
})
const script = (Array.isArray(bundle) ? bundle[0] : bundle).output.find(chunk => chunk.type === "chunk" && chunk.isEntry).code
const browser = await chromium.launch({ channel: process.platform === "win32" ? "msedge" : "chrome", headless: true, chromiumSandbox: true })
try {
  const page = await browser.newPage({ serviceWorkers: "block" })
  page.setDefaultTimeout(10000)
  const errors = [], saved = [], answers = [], reworks = []
  const inbox = {
    revision: 1, stopped: false, waiting: { a: { kind:"question", runId:"r" } },
    tasks: [{ id:"a", alias:"alpha", title:"Demo", writer:true, state:"interrupted", runId:"r" }],
    messages: [{ from:"a", to:"user", kind:"ask", text:"标题用什么？" }],
  }
  const origin = "http://127.0.0.1:47659"
  page.on("pageerror", error => errors.push(error.message))
  await page.route("**/*", route => {
    const req = route.request()
    if (req.url() === origin + "/") return route.fulfill({ contentType:"text/html", body:'<meta charset="utf-8"><div id="root"></div>' })
    if (req.url() === origin + "/workspaces/local/custom-agents" && req.method() === "POST") {
      saved.push(req.postDataJSON())
      return route.fulfill({ status:201, json:{ id:"id-alpha" } })
    }
    if (req.url() === origin + "/tasks/alpha/integration/rework" && req.method() === "POST") {
      reworks.push({ body: req.postDataJSON(), control: req.headers()["x-agenthub-control"] })
      return route.fulfill({ json:{ taskRunId:"next" } })
    }
    if (req.url() === origin + "/sessions/s/groups/g/dialogue") {
      if (req.method() === "POST") {
        answers.push({ body: req.postDataJSON(), control: req.headers()["x-agenthub-control"] })
        inbox.waiting.a.kind = "ready"
        inbox.revision++
      }
      return route.fulfill({ json:inbox })
    }
    return route.abort()
  })
  const open = async () => {
    await page.goto(origin)
    await page.addScriptTag({ content: script })
  }
  const click = name => page.getByRole("button", { name, exact: true }).click()
  await open()
  await page.getByLabel("自定义名称").fill("设计助手")
  await page.getByLabel("@ 别名").fill("Alpha")
  await page.getByLabel("自定义职责").fill("产品设计师")
  await page.getByLabel("执行 CLI").selectOption("claude_file_edit")
  await page.getByLabel("模型 ID").fill("claude-sonnet-4")
  await page.getByLabel("推理强度").selectOption("high")
  await page.getByLabel("Bot 独立记忆").fill("Use plain text")
  await page.getByLabel("backend", { exact: true }).check()
  await Promise.all([page.waitForResponse(r => r.status() === 201), click("保存自定义 Agent")])
  assert.equal(saved[0].mentionAlias, "alpha")
  assert.deepEqual(saved[0].botSettings, { duty:"产品设计师", model:"claude-sonnet-4", effort:"high", memory:"Use plain text" })
  assert.deepEqual(saved[0].supportedTargets, ["demo-frontend", "demo-backend"])
  await click("常用群组")
  await click("@alpha")
  await click("@bravo")
  await page.getByLabel("群组名称").fill("Design")
  await click("保存成员 (2)")
  await open()
  await click("常用群组")
  await page.getByRole("button", {name:/^Design/}).click()
  await page.getByLabel("@bravo 本次执行范围").selectOption("backend")
  const result = JSON.parse(await page.locator("output").innerText())
  assert.equal(result.draft, "@alpha @bravo task")
  assert.deepEqual(result.botBindings, { alpha:{ profileId:"id-alpha", mode:"frontend" }, bravo:{ profileId:"id-bravo", mode:"backend" } })
  const parallel = page.getByLabel(/并行开发 · 独立工作树/)
  await parallel.check()
  assert.equal(JSON.parse(await page.locator("output").innerText()).parallelGroup, true)
  await page.getByText("App.tsx").waitFor()
  await page.getByLabel("选择返工分支").selectOption("alpha")
  await page.getByLabel("修订指令").fill("仅修改标题")
  await click("仅重做所选分支")
  await page.getByText("修订分支已排队").waitFor()
  assert.deepEqual(reworks, [{ body:{ previousRunId:"run-alpha", conflictId:"cf", text:"仅修改标题" }, control:"local-workspace" }])
  await parallel.uncheck()
  await page.getByLabel(/动态协作 · 允许提问/).check()
  assert.equal(JSON.parse(await page.locator("output").innerText()).interactiveGroup, true)
  await page.getByLabel(/等待答复 · 标题用什么/).fill("欢迎")
  await click("答复并继续")
  await page.getByText(/已收到回复，等待恢复/).waitFor()
  assert.deepEqual(answers, [{ body:{ revision:1, kind:"answer", taskId:"a", runId:"r", text:"欢迎" }, control:"local-workspace" }])
  await click("单 Bot 验收")
  const native = page.getByLabel("原生会话", { exact: true })
  assert.equal(await native.inputValue(), "")
  for (const mode of ["new", "resume"]) {
    await native.selectOption(mode)
    assert.equal(JSON.parse(await page.locator("output").innerText()).nativeSession, mode)
  }
  await page.getByLabel("@alpha 本次执行范围").selectOption("backend")
  assert.equal(await native.inputValue(), "")
  assert.equal(JSON.parse(await page.locator("output").innerText()).nativeSession, undefined)
  assert.equal(saved.length, 1)
  assert.deepEqual(errors, [])
  console.log("Bot configuration, scoped targets, saved group reload independent IDs, parallel branch rework, worker answers and native session selection passed.")
} finally {
  await browser.close()
}
