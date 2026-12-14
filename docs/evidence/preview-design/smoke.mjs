// Windows, installed local dependencies and Edge. Run from the AgentHub root.
// Render the actual PreviewPanel against a separate, disposable Vite React app.
import { createServer } from "node:http"
import { spawn } from "node:child_process"
import { createInterface } from "node:readline"
import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { resolve } from "node:path"
import { pathToFileURL } from "node:url"
import { chromium } from "playwright"

const web = createRequire(resolve("apps/web/package.json"))
const demo = createRequire(resolve("apps/demo/package.json"))
const { build } = await import(pathToFileURL(demo.resolve("vite")).href)
const { default: react } = await import(pathToFileURL(demo.resolve("@vitejs/plugin-react")).href)
const entry = resolve("apps/web/src/design-check.virtual.tsx").replaceAll("\\", "/")
const fixture = `import React from "react"
import {createRoot} from "react-dom/client"
import {PreviewPanel} from "@/components/preview-card"
import {samplePreviewArtifact} from "@/components/__fixtures__/sample-preview"
import "@/app/globals.css"

const artifact = {...samplePreviewArtifact, url:window.demoURL, port:Number(new URL(window.demoURL).port)}
const item = {artifact,id:"a",kind:"preview",taskRunId:artifact.taskRunId,taskTitle:"Demo"}
function App(){
  const [draft,setDraft]=React.useState("")
  return <main className="workbench-layout inspector-expanded h-screen">
    <PreviewPanel artifactItems={[item]} selectedArtifactId="a" frameKey={1} onDesignDraft={setDraft}/>
    <output hidden>{draft}</output>
  </main>
}
createRoot(document.getElementById("root")).render(<App/>)`
const bundle = await build({
  configFile: false, css:{postcss:{plugins:[web("@tailwindcss/postcss")({base:resolve("apps/web")})]}}, logLevel: "error", define: { "process.env.NODE_ENV": JSON.stringify("production") },
  plugins: [{ name: "design-fixture", enforce: "pre", resolveId: id => id === "@/lib/load-local-monaco" ? "offline-monaco" : id.replaceAll("\\", "/") === entry ? entry : null, load: id => id === "offline-monaco" ? "export async function loadLocalMonaco(){throw new Error()}" : id === entry ? fixture : null }, react()],
  resolve: { alias: [
    { find: "@", replacement: resolve("apps/web/src").replaceAll("\\", "/") },
    ...["react", "react/jsx-runtime", "react-dom/client"].map(name => ({ find: new RegExp("^" + name + "$"), replacement: web.resolve(name) })),
  ] },
  build: { write: false, lib: { entry, name: "DesignCheck", formats: ["iife"] } },
})
const script = (Array.isArray(bundle) ? bundle[0] : bundle).output.find(chunk => chunk.type === "chunk" && chunk.isEntry).code

const css = (Array.isArray(bundle) ? bundle[0] : bundle).output.find(o => o.fileName.endsWith(".css")).source
const bridge = String.raw`import sys, tempfile, time, os
from pathlib import Path
import httpx
with tempfile.TemporaryDirectory(prefix="agenthub-design-") as folder:
    root = Path(folder) / "apps/demo"
    root.mkdir(parents=True)
    os.environ["AGENTHUB_DATABASE_URL"] = "sqlite:///" + (Path(folder)/"runtime.sqlite3").as_posix()
    from app.previews import SubprocessPreviewRunner, preview_command, reserve_preview_port
    (root/"package.json").write_text('{"type":"module","scripts":{"dev":"vite"}}')
    (root/"index.html").write_text('<!doctype html><head></head><body><div id="root"></div><script type="module" src="/main.tsx"></script></body>')
    (root/"node_modules").symlink_to(Path.cwd().parent/"demo/node_modules", target_is_directory=True)
    (root.parent.parent/"node_modules").symlink_to(Path.cwd().parent.parent/"node_modules", target_is_directory=True)
    source = """import React from 'react';
import {createRoot} from 'react-dom/client';
window.clicks=0;
createRoot(document.getElementById('root')).render(<main>
  <button style={{fontSize:16,borderRadius:4}} onClick={()=>window.clicks++}>PRIVATE_BUTTON</button>
  <input type="password" defaultValue="PRIVATE_VALUE"/>
</main>);"""
    (root/"main.tsx").write_text(source)
    runner = SubprocessPreviewRunner()
    try:
        port = reserve_preview_port()
        process = runner.start_bounded(preview_command(port), root, enable_picker=True)
        url = f"http://127.0.0.1:{port}"
        with httpx.Client(trust_env=False) as client:
            for _ in range(100):
                try:
                    if client.get(url).status_code == 200: break
                except httpx.ConnectError: pass
                time.sleep(.1)
            else: raise RuntimeError("Preview did not start")
        print(url, flush=True)
        sys.stdin.readline()
        assert (root/"main.tsx").read_text()==source
    finally:
        runner.close()
    assert not runner.has_owned_processes
`
const browser = await chromium.launch({channel:"msedge", headless:true, chromiumSandbox:true})
const preview = spawn(resolve(".venv/Scripts/python.exe"),["-u","-c",bridge],{
  cwd:resolve("apps/api"), stdio:["pipe","pipe","inherit"], env:{...process.env,PYTHONUTF8:"1"},
})
const hostServer = createServer((_req,res)=>{
  res.writeHead(200,{"Content-Type":"text/html; charset=utf-8"})
  res.end('<!doctype html><meta charset="utf-8"><div id="root"></div>')
})
const done = new Promise(resolve=>preview.on("exit",resolve))
try {
  const origin = (await createInterface({input:preview.stdout})[Symbol.asyncIterator]().next()).value
  assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/)
  await new Promise(resolve=>hostServer.listen(0,"127.0.0.1",resolve))
  const host = "http://127.0.0.1:" + hostServer.address().port
  const page = await browser.newPage({viewport:{width:980,height:900}})
  page.setDefaultTimeout(6000)
  const errors = []
  page.on("pageerror", e=>errors.push(e.message))
  await page.route("**/*",route=>{
    const url=route.request().url()
    if (url.startsWith(host+"/")) return route.continue()
    return url.startsWith(origin+"/") ? route.continue() : route.abort()
  })
  await page.goto(host)
  await page.evaluate(url=>{window.demoURL=url},origin)
  await page.addStyleTag({content:css})
  await page.addScriptTag({content:script})
  const iframe = page.frameLocator("iframe")
  const target = iframe.getByRole("button",{name:"PRIVATE_BUTTON"})
  const click = name=>page.getByRole("button",{name,exact:true}).click()
  const clicks = ()=>target.evaluate(el=>el.ownerDocument.defaultView.clicks)
  const font = ()=>target.evaluate(el=>getComputedStyle(el).fontSize)
  await target.waitFor()
  assert.equal(await font(),"16px")
  await target.click()
  assert.equal(await clicks(),1)
  await click("点选修改")
  await page.getByText(/在预览里点选/).waitFor()
  await iframe.locator("input").click()
  await page.getByText(/此处无法定位/).waitFor()
  await target.click()
  await page.getByLabel("元素修改要求").waitFor()
  assert.equal(await clicks(),1)
  const setSize = async () => {
    await page.getByLabel("字号").press("ArrowRight")
    await page.waitForTimeout(180)
    assert.equal(await font(),"17px")
  }
  await setSize()
  await page.getByLabel("文字颜色").fill("#245678")
  await page.getByLabel("背景色").fill("#ccddff")
  await page.getByLabel("圆角").press("ArrowRight")
  await page.waitForTimeout(150)
  assert.deepEqual(await target.evaluate(el=>{
    const style=getComputedStyle(el)
    return [style.color,style.backgroundColor,style.borderTopLeftRadius]
  }),["rgb(36, 86, 120)","rgb(204, 221, 255)","5px"])
  await click("还原样式")
  await page.waitForTimeout(150)
  assert.equal(await font(),"16px")
  await setSize()
  await page.getByLabel("元素修改要求").fill("调整主按钮")
  await click("加入对话草稿")
  const draft = await page.locator("output").textContent()
  assert.match(draft,/button:nth-child\(1\)/)
  assert.match(draft,/字号 17px/)
  assert.match(draft,/调整主按钮/)
  assert.doesNotMatch(draft,/PRIVATE|245678|ccddff|圆角/)
  assert.equal(await font(),"16px")
  await target.click()
  assert.equal(await clicks(),2)
  await page.setViewportSize({width:390,height:800})
  await click("点选修改")
  await page.getByText(/在预览里点选/).waitFor()
  await target.click()
  await page.getByLabel("元素修改要求").waitFor()
  const region = page.getByRole("region",{name:"预览设计"})
  assert.ok(await region.evaluate(n=>n.scrollWidth <= n.clientWidth))
  await page.keyboard.press("Escape")
  await page.getByText("点选修改",{exact:true}).waitFor()
  assert.equal(await clicks(),2)
  await click("点选修改")
  await page.getByText(/在预览里点选/).waitFor()
  await target.click()
  await page.getByLabel("元素修改要求").waitFor()
  await target.evaluate(el=>el.before(document.createElement("span")))
  await page.getByText("点选修改",{exact:true}).waitFor()
  assert.deepEqual(errors,[])
  console.log(JSON.stringify({edge:browser.version(),viewports:[[980,900],[390,800]],clicks:[1,1,2,2],fontPx:[16,17,16,17,16],styleControlsVerified:4,structureChangeCancelled:true,passwordRejected:true,privateMarkersInDraft:false,pageErrors:errors.length}))
} finally {
  hostServer.close()
  preview.stdin.end()
  await browser.close()
  assert.equal(await done,0)
}
