// Run from the Windows checkout root with existing dependencies and Edge.
// Intercept requests and forward them to FastAPI TestClient in a disposable Git fixture.
// The editor is outside this copy workflow. No HTTP server or external network.
import assert from "node:assert/strict"
import { createRequire } from "node:module"
import { resolve } from "node:path"
import { pathToFileURL } from "node:url"
import { chromium } from "playwright"

const web = createRequire(resolve("apps/web/package.json"))
const demo = createRequire(resolve("apps/demo/package.json"))
const { build } = await import(pathToFileURL(demo.resolve("vite")).href)
const { default: react } = await import(pathToFileURL(demo.resolve("@vitejs/plugin-react")).href)
const entry = resolve("apps/web/src/files-check.virtual.tsx").replaceAll("\\", "/")
const fixture = `import React from "react"; import {createRoot} from "react-dom/client"
import {WorkspacePanes,WorkspaceTabs,useWorkspacePanes,LazyTab} from "@/components/workspace-panes"
import {SessionFiles} from "@/components/session-files"
import "@/app/globals.css"
function App(){
 const c=useWorkspacePanes("work","a")
 return <main className="workbench-main flex h-screen min-h-0 min-w-0 flex-col overflow-hidden bg-white">
 <WorkspaceTabs controller={c} tasks={1} results={1} />
 <WorkspacePanes controller={c}>{{conversation:<p>对话区域</p>,process:<div>任务</div>,results:<div>成果</div>,git:<div>Git</div>,monitor:<p>观察</p>,files:<LazyTab visible={c.visible.includes("files")}><SessionFiles backendUrl={location.origin} sessionId="a"/></LazyTab>}}</WorkspacePanes>
 </main>
}
createRoot(document.getElementById("root")).render(<App/>)`
const bundle = await build({
  configFile: false, css:{postcss:{plugins:[web("@tailwindcss/postcss")({base:resolve("apps/web")})]}}, logLevel: "error", define: { "process.env.NODE_ENV": JSON.stringify("production") },
  plugins: [{ name: "files-fixture", enforce: "pre", resolveId: id => id === "@/lib/load-local-monaco" ? "offline-monaco" : id.replaceAll("\\", "/") === entry ? entry : null, load: id => id === "offline-monaco" ? "export async function loadLocalMonaco(){throw new Error()}" : id === entry ? fixture : null }, react()],
  resolve: { alias: [
    { find: "@", replacement: resolve("apps/web/src").replaceAll("\\", "/") },
    ...["react", "react/jsx-runtime", "react-dom/client"].map(name => ({ find: new RegExp("^" + name + "$"), replacement: web.resolve(name) })),
  ] },
  build: { write: false, lib: { entry, name: "FilesCheck", formats: ["iife"] } },
})
const script = (Array.isArray(bundle) ? bundle[0] : bundle).output.find(chunk => chunk.type === "chunk" && chunk.isEntry).code
const browser = await chromium.launch({ channel: process.platform === "win32" ? "msedge" : "chrome", headless: true, chromiumSandbox: true })

const css=(Array.isArray(bundle)?bundle[0]:bundle).output.find(o=>o.fileName.endsWith(".css")).source

import {spawn} from "node:child_process"
import {createInterface} from "node:readline"
const bridge = String.raw`import sys, json, tempfile, os
from pathlib import Path
import pytest
from contextlib import closing
sys.path.insert(0, str(Path.cwd() / "tests"))
with tempfile.TemporaryDirectory(prefix="agenthub-file-smoke-") as directory, pytest.MonkeyPatch.context() as mp:
    tmp = Path(directory).resolve()
    os.environ["AGENTHUB_DATABASE_URL"]="sqlite:///"+(tmp/"runtime.sqlite3").as_posix()
    from test_session_files import branch_db, edit_db, files_api, PATH
    with closing(branch_db.__wrapped__(tmp,mp)) as gen, closing(edit_db.__wrapped__(next(gen),tmp,mp)) as fixture, closing(files_api.__wrapped__(next(fixture))) as api:
        client,url,root,_ = next(api)
        sid = url.split("/")[2]
        client.base_url = "http://127.0.0.1:8000"
        copied = root / "apps/demo/src/copy.tsx"
        for line in sys.stdin:
            req = json.loads(line)
            result = client.post(req["path"].replace("/sessions/a/", "/sessions/"+sid+"/"),json=req["body"],headers={"X-AgentHub-Control":req["header"]})
            assert (root / PATH).read_bytes()==b"baseline\n"
            if not req["path"].endswith("/apply") and req["path"].endswith("/prepare"):
                assert not copied.exists()
            if req["path"].endswith("/apply"):
                assert copied.read_bytes()==b"baseline\n"
            print(json.dumps([result.status_code,result.json()]),flush=True)
        next(api,None)
        next(fixture,None)
        next(gen,None)
`
const api = spawn(resolve(".venv/Scripts/python.exe"),["-u","-c",bridge],{cwd:resolve("apps/api"),env:{...process.env,PYTHONUTF8:"1"},stdio:["pipe","pipe","inherit"]})
const done=new Promise(resolve=>api.on("exit",resolve))
const answers=createInterface({input:api.stdout})[Symbol.asyncIterator]()
try{
 const page=await browser.newPage({viewport:{width:1520,height:800}})
 page.setDefaultTimeout(10000)
 const errors=[]
 page.on("pageerror",e=>errors.push(e.message))
 const requests=[]
 await page.route("**/*",async route=>{
   const r=route.request()
   if(r.url()==="http://127.0.0.1:48710/")return route.fulfill({contentType:"text/html",body:'<!doctype html><meta charset="utf-8"><div id="root" class="workbench-layout inspector-expanded"></div>'})

   if(r.url().startsWith("http://127.0.0.1:48710/sessions/a/")){
     const path=new URL(r.url()).pathname
     requests.push(path)
     api.stdin.write(JSON.stringify({path,body:r.postDataJSON(),header:r.headers()["x-agenthub-control"]})+"\n")
     const [status,json]=JSON.parse((await answers.next()).value)
     assert.equal(status,200)
     return route.fulfill({status,json})
   }
   return route.abort()
 })
 const show=async()=>{await page.goto("http://127.0.0.1:48710/");await page.addStyleTag({content:css});await page.addScriptTag({content:script});await page.waitForTimeout(250)}
 const btn=name=>page.getByRole("button",{name,exact:typeof name==="string"})
 const pane=v=>page.locator("[data-pane="+v+"]")
 const count=async n=>{await page.waitForTimeout(160);assert.equal(await page.locator("[data-pane]:visible").count(),n)}
 const drag=async(name,v,x,y)=>{const box=await pane(v).boundingBox();await btn(name).dragTo(pane(v),{targetPosition:{x:box.width*x,y:box.height*y}})}



 await show()
 assert.equal(requests.length,0)
 await drag("文件","conversation",.94,.5)
 await count(2)
 await btn("App.tsx").click()
 await page.getByLabel("当前文件内容").waitFor()
 assert.equal((await page.getByLabel("当前文件内容").textContent()).trim(),"baseline")
 await page.getByLabel("文件内查找").fill("LINE")
 await page.getByText("1 行匹配").waitFor()
 await btn("复制文件").click()
 await page.getByLabel("目标路径").fill("copy.tsx")
 await btn("检查并生成差异").click()
 await page.getByLabel("拟应用差异").waitFor()
 assert.equal(requests.length,3)
 await btn("确认复制文件并应用差异").click()
 await page.getByLabel("当前文件内容").waitFor()
 assert.equal((await page.getByLabel("当前文件内容").textContent()).trim(),"baseline")
 await page.setViewportSize({width:390,height:780})
 await btn("文件").click()
 await count(1)
 await page.getByLabel("搜索文件路径").fill("copy")
 await page.getByRole("button",{name:/apps\/demo\/src\/copy\.tsx/}).waitFor()
 const region=page.getByRole("region",{name:"会话文件"})
 assert.ok(await region.evaluate(n=>n.scrollWidth<=n.clientWidth))
 assert.deepEqual(errors,[])
 assert.equal(requests.length,6)
 assert.equal(requests.filter(path=>path.endsWith("/apply")).length,1)
 const widths=await region.evaluate(n=>({client:n.clientWidth,scroll:n.scrollWidth}))
 console.log(JSON.stringify({
   browser:"Edge",version:browser.version(),node:process.version,
   fixture:"FastAPI TestClient, SQLite and temporary Git worktree",
   viewports:[[1520,800],[390,780]],filePanelAt390:widths,
   initialRequests:0,requests:requests.map(path=>path.replace(/code-edits\/[^/]+\//,"code-edits/{id}/")),
   noWriteBeforeConfirmation:true,sourcePreserved:true,copiedBytesVerified:true,pageErrors:errors.length
 }))
} finally {api.stdin.end();await browser.close();assert.equal(await done,0)}
