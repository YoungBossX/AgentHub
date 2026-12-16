// Source modules run only in a fresh sandboxed browser context. The driver never receives expected values.
import { chromium } from "playwright"
import ts from "typescript"
import { readFileSync } from "node:fs"

const drivers = {
  t01: `import {conformsTo} from "/src/compat/predicate/conformsTo.ts"
    export default ([count,fail]) => {
      const keys = Array.from({length:count},(_,i)=>i)
      const calls = []
      conformsTo(Object.fromEntries(keys.map(i=>[i,i])),
        Object.fromEntries(keys.map(i=>[i,()=>{calls.push(i);return i!==fail}])))
      return calls.join("")
    }`,
  t02: `import {curry} from "/src/function/curry.ts"
    import {curryRight} from "/src/function/curryRight.ts"
    export default ([right,n,a,b]) => (right?curryRight:curry)(function(x,y){
      return (this?.n??0)+10*x+y
    })(a).call({n},b)`,
  t03: `import {truncate} from "/src/compat/string/truncate.ts"
    export default ([s,len,omission])=>truncate(s,len==="absent"?{omission}:{length:len==="u"?undefined:len,omission})`,
  t04: `import {negate} from "/src/function/negate.ts"
    export default ([n,x,y]) => negate(function(a,b){return a+b >= (this?.n??1)}).call(n==null?null:{n},x,y)`,
  t05: `import {capitalize} from "/src/compat/string/capitalize.ts";export default capitalize`,
  t06: `import {round} from "/src/math/round.ts";export default args=>round(...args)`,
  t07: `import {before} from "/src/function/before.ts";import {after} from "/src/function/after.ts"
    export default ([mode,count,start])=>{
      const f=(mode==="before"?before:after)(count,function(x){return (this?.n??0)+x})
      return [0,1,2].map(i=>f.call({n:start+i},i+1)??null)
    }`,
  t08: `import {isJSONValue} from "/src/predicate/isJSONValue.ts"
    export default ([s,depth])=>isJSONValue([Number(s),{n:Number(s)},[Number(s)]][depth])`,
  t09: `import {reduce as map} from "/src/map/reduce.ts";import {reduce as set} from "/src/set/reduce.ts"
    export default ([kind,initial])=>{
      let count=0
      const args=initial==="absent"?[]:[initial==="null"?null:undefined]
      const input=kind==="map"?new Map([[1,2],[3,4]]):new Set([1,2])
      ;(kind==="map"?map:set)(input,()=>++count,...args)
      return count
    }`,
  t10: `import {clone} from "/src/object/clone.ts"
    export default ([i,n])=>{
      const b=new Uint8Array([1,2,3,4]).buffer
      const c=clone(new DataView(b,i,n))
      return [c.byteOffset,c.byteLength,c.getUint8(0),c.buffer!==b]
    }`,
  j01: `import nice from "/src/nice.js";export default args=>nice(...args)`,
  j02: `import q,{quantileSorted,quantileIndex} from "/src/quantile.js"
    import select from "/src/quickselect.js"
    export default ([op,n])=>{
      if(op==="select") { const a=select([3,1,2],n);return n>=3?a:a[n] }
      return String(({value:q,index:quantileIndex,sorted:quantileSorted})[op]([2],Number(n)))
    }`,
  j03: `import bisector from "/src/bisector.js"
    export default ([values,x])=>{
      const a=values.map(v=>({v})), b=bisector((d,n)=>d.v-n)
      return [b.left(a,x),b.right(a,x)]
    }`,
  j04: `import bin from "/src/bin.js"
    export default ([lo,hi,values])=>{
      const bins=bin().domain([lo,hi])(values)
      return [bins.flat().length, bins.at(-1).filter(v=>v===hi).length]
    }`,
  j05: `import bin from "/src/bin.js";export default xs=>bin().domain([-2,2]).thresholds([0])(xs).flat().length`,
  j06: `import locale from "/src/locale.js"
    export default ([pattern,x])=>locale({decimal:".",currency:["$",""]}).formatPrefix(pattern,1000)(x)`,
  j07: `import locale from "/src/locale.js"
    export default ([pattern,x])=>locale({decimal:".",currency:["$",""]}).format(pattern)(Number(x))`,
  j08: `import trim from "/src/formatTrim.js";export default trim`,
  j09: `import locale from "/src/locale.js"
    export default ([nan,x])=>locale({decimal:".",currency:["$",""],nan:nan??undefined}).format(".1f")(Number(x))`,
  j10: `import color from "/src/color.js";export default x=>color(x)?.opacity??null`,
}

function transpile(fileName, source) {
  if (!fileName.endsWith(".ts")) return source
  const result = ts.transpileModule(source, {fileName, reportDiagnostics:true, compilerOptions:{
    module:ts.ModuleKind.ESNext, target:ts.ScriptTarget.ES2022, noCheck:true,
  }})
  if (result.diagnostics.some(d=>d.category===ts.DiagnosticCategory.Error)) throw Error("TypeScript syntax error")
  return result.outputText
}

async function evaluate(browser, {id, files, inputs}) {
  const origin = "http://agenthub-eval.invalid"
  const ctx = await browser.newContext({serviceWorkers:"block", acceptDownloads:false, permissions:[]})
  const sources = new Map(Object.entries(files).map(([name, body])=>["/"+name,transpile(name,body)]))
  sources.set("/driver.js", drivers[id])
  let blocked = false
  try {
    await ctx.route("**/*", route=>{
      const url = new URL(route.request().url())
      if(url.origin===origin && route.request().method()==="GET" && !url.search) {
        if(url.pathname==="/") return route.fulfill({contentType:"text/html",body:'<link rel="icon" href="data:,">'})
        const body=sources.get(url.pathname)??sources.get(url.pathname+".js")
        if(body) return route.fulfill({contentType:"text/javascript",body})
      }
      blocked = true
      return route.abort()
    })
    await ctx.routeWebSocket("**/*", socket=>{blocked=true;void socket.close()})
    const page=await ctx.newPage()
    ctx.on("page",popup=>{blocked=true;void popup.close()})
    page.on("dialog",d=>{blocked=true;void d.dismiss()})
    page.on("pageerror",()=>{blocked=true})
    await page.goto(origin, {timeout:10000})
    await page.evaluate(async()=>{window.runProbe=(await import("/driver.js")).default})
    const outputs=[]
    for (const x of inputs) {
      outputs.push(await page.evaluate(value=>{
        try { return {value:window.runProbe(value)} }
        catch { return {error:true} }
      },x))
    }
    if(blocked) throw Error("Blocked request or page error")
    return outputs
  } finally {
    await ctx.close()
  }
}

const jobs=JSON.parse(readFileSync(0,"utf8"))
const channel=process.env.AGENTHUB_VALIDATION_BROWSER_CHANNEL??(process.platform==="win32"?"msedge":"chromium")
if(!["msedge","chrome","chromium"].includes(channel)) throw Error("Invalid channel")
const browser=await chromium.launch({headless:true,chromiumSandbox:true,...(channel==="chromium"?{}:{channel})})
try {
  const results=[]
  for(const job of jobs) {
    try { results.push(await evaluate(browser,job)) }
    catch(e){ throw Error(job.id+" "+e.message.slice(0,160)) }
  }
  console.log(JSON.stringify(results))
} finally { await browser.close() }
