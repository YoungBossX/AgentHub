// Executed only inside a fresh browser context. Expected results stay in Python.
import { chromium } from "playwright"
import { readFileSync } from "node:fs"

const probes = {
  array: `
import sort from "/src/sort.js"
import rank from "/src/rank.js"
import mean from "/src/mean.js"
import variance from "/src/variance.js"
import deviation from "/src/deviation.js"
import least from "/src/leastIndex.js"
import greatest from "/src/greatestIndex.js"
import min from "/src/minIndex.js"
import max from "/src/maxIndex.js"
import ticks, {tickStep} from "/src/ticks.js"
import bin from "/src/bin.js"

const cmp=(x,y)=>x==null||y==null?NaN:y-x
const by=x=>x
const stream=xs=>(function*(){yield*xs})()
const sortCases=[[null,2,3],[1,NaN,0],[null,1,null],[3,undefined,1],[NaN,2,2],[0,null,-3]]
const tieCases=[[1,1],[2,1,2],[0,-0,null],[NaN,2,3,2],[5,4,4,5],[0,3,0,1]]
const sparse=[[0,2],[null,0,4],[0],[0,0,3],[NaN,0,-4],["2",0,null,1]]
const spread=[[1,3],[1,1,4],[1,2,3,4],[-2,0,2],[1e9,1e9+2],[null,NaN,2,5]]
const extrema=[[3,3],[1,2,1],[null,2,2],[NaN,-1,-1,0],[0,0,3,0],[2,2,1,1]]
const steps=[[1,0,10],[0.7,0.2,5],[0,-1,10],[-1,-1.5,4],[0.01,0,10],[1.1,0.1,4]]
const bucket=(a,b,n,v)=>bin().domain([a,b]).thresholds(n)(v).map(g=>[g.x0,g.x1,[...g]])
export default {
  r01:[
    ...sortCases.map(xs=>()=>sort(stream(xs),cmp)),
    ...tieCases.map(xs=>()=>Array.from(rank(xs))),
    ()=>sort([3,null,1]),()=>Array.from(rank([])),()=>Array.from(rank([9],by)),()=>sort([4,1,3],by)
  ],
  r02:[
    ...sparse.map(xs=>()=>mean(stream(xs),by)),
    ...spread.map(xs=>()=>[variance(xs),deviation(stream(xs),by)]),
    ()=>variance([4]),()=>mean([null,0,8]),()=>variance([7,7]),()=>mean([3,5],(x,i)=>x+i)
  ],
  r03:[
    ...extrema.map(xs=>()=>least(stream(xs),by)),
    ...extrema.map(xs=>()=>greatest(xs,(x,y)=>x==null||y==null?NaN:x-y)),
    ()=>min([1,1]),()=>max([]),()=>greatest([null,NaN]),()=>least([null,NaN])
  ],
  r04:[
    ...steps.map(args=>()=>ticks(...args)),
    ...[[0.1,1.1,10,[0.3,0.5]],[0.2,1.2,10,[0.3,0.7]],[0.4,1.4,10,[0.6]],
        [0.7,1.7,10,[0.9,1.2]],[-0.7,0.3,10,[-0.4,-0.2]],[0.01,0.11,10,[0.03,0.06]]]
       .map(args=>()=>bucket(...args)),
    ()=>ticks(1,9,4),()=>bucket(0,10,[1,4],[0,1,4,10]),()=>ticks(0,1,4),()=>tickStep(5,-5,5)
  ]
}
`,
  format: `
import {formatLocale, format, formatSpecifier, precisionPrefix, precisionRound} from "/src/index.js"
const fmt=(g,s,x)=>formatLocale({grouping:g,thousands:"_",decimal:",",currency:["€","元"]}).format(s)(x)
const si=format(".3s")
export default {
  r05:[
    ...[[3,2],[2,1],[1,3],[2,3,1],[3,1],[1,2,1]].map(g=>()=>fmt(g,",d",12345678901)),
    ...["$010,.2f","08,.1f","$012,.3f","09,.2f","$011,.1f","010,.3f"].map(s=>()=>fmt([3],s,23.5)),
    ()=>fmt([3],",d",1234),()=>format(".1f")(3),()=>fmt([3],"$.2f",-4),()=>fmt([3],">12,d",12345)
  ],
  r06:[
    ...[.1,.01,.0001,.00002,1e-8,1e-16].map(v=>()=>precisionPrefix(v/1000,v)),
    ...[1e3,1e-6,2e9,9e12,8e-4,1e24].map(v=>()=>[si(v),si(0)]),
    ()=>si(12),()=>precisionPrefix(1,1e6),()=>precisionPrefix(-1e-6,1e-3),()=>format(".2s")(0.12)
  ],
  r07:[
    ...[[1,10],[.1,1],[2,100],[-1,-1000],[.01,.1],[10,1e3]].map(args=>()=>precisionRound(...args)),
    ...[.0012,-.09,.012345,.004,1e-7,9.99e-6].map(x=>()=>[format(".3r")(x),format(".2p")(x)]),
    ()=>precisionRound(.1,4),()=>format(".3r")(123),()=>format(".1p")(0),()=>format(".2r")(-54)
  ],
  r08:[
    ...[".0f","+.0%","08,.0d","$.0f"," .0e","(.0f"].map(s=>()=>String(formatSpecifier(s))),
    ...[1000,1234,-2345,112233,9999,12345.6].map(v=>()=>fmt([3],".6n",v)),
    ()=>String(formatSpecifier(".4f")),()=>format("n")(23),()=>format(".0f")(3.2),()=>String(formatSpecifier("d"))
  ]
}
`,
  color: `
import {rgb,hsl,lab,hcl,cubehelix,color} from "/src/index.js"
const angles=[-1,-60,-121,-239,-300,-770]
const shades=["#ff0000","#00ff00","#0000ff","#ff00ff","#00ffff","#ffff00"]
const alpha=[0,.01,.25,.4,.6,.99]
const steps=[.25,.5,1.5,2,3,-1]
export default {
  r09:[
    ...shades.map(s=>()=>lab(lab(s).copy({opacity:0})).opacity),
    ...alpha.map(a=>()=>cubehelix(rgb(13,120,233,a)).rgb().opacity),
    ()=>lab(lab(22,3,5,.7)).opacity,()=>cubehelix("#abc").opacity,()=>rgb("transparent").opacity,
    ()=>lab(rgb(1,2,3,0)).opacity
  ],
  r10:[
    ...[-1,0,100,101,-5,120].map(l=>()=>hcl(lab(l,0,0)).c),
    ...[0,17,90,180,250,359].map(h=>()=>color("hsl("+h+", 0%, 50%)").h),
    ()=>hcl("#888").c,()=>hsl("#ccc").h,()=>hsl(45,1,.5).formatHex(),()=>hcl("#123").formatHex()
  ],
  r11:[
    ...angles.map(h=>()=>hsl(h,.7,.4).formatHex()),
    ...shades.map(s=>()=>cubehelix(s).h),
    ()=>hsl(25,.7,.4).formatHex(),()=>hsl(721,.5,.4).formatHex(),
    ()=>cubehelix(30,.3,.6,.2).formatHex8(),()=>cubehelix("#000").h
  ],
  r12:[
    ...[0,1,25,50,75,99].map(l=>()=>[lab(l,12,9,.4).brighter(0).l,hcl(30,10,l).brighter(0).l]),
    ...steps.map(k=>()=>cubehelix(50,.3,.4,.3).darker(k).brighter(k).l),
    ()=>lab(12,1,1).brighter().l,()=>cubehelix(1,.5,.4).darker().l,
    ()=>hcl(55,4,30).darker(2).l,()=>lab(10,11,12,0).brighter(3).opacity
  ]
}
`
}

async function measure(browser, {repo, sources}) {
  const origin = "http://agenthub-eval.invalid"
  const context = await browser.newContext({serviceWorkers:"block",acceptDownloads:false,permissions:[]})
  let blocked = false
  try {
    await context.route("**/*", route => {
      const url = new URL(route.request().url())
      if (url.origin === origin && !url.search && route.request().method() === "GET") {
        if (url.pathname === "/") return route.fulfill({
          contentType:"text/html", body:'<link rel="icon" href="data:,">',
          headers:{"Content-Security-Policy":"default-src 'none'; script-src 'self'; img-src data:"}
        })
        const name = url.pathname.slice(1)
        const body = name === "probe.js" ? probes[repo] : Object.hasOwn(sources,name) ? sources[name] : null
        if (typeof body === "string") return route.fulfill({contentType:"text/javascript",body})
      }
      blocked = true
      return route.abort()
    })
    await context.routeWebSocket("**/*", socket=>{blocked=true; void socket.close()})
    const page = await context.newPage()
    context.on("page", popup=>{blocked=true; void popup.close()})
    page.on("dialog", d=>{blocked=true; void d.dismiss()})
    page.on("pageerror", ()=>{blocked=true})
    await page.goto(origin,{timeout:8000})
    const values = await page.evaluate(async()=>{
      const encode = v=>{
        if (Array.isArray(v)) return ["array",...v.map(encode)]
        if (typeof v === "number") return ["number",Object.is(v,-0)?"-0":String(+v.toPrecision(13))]
        if (v === null) return ["null"]
        if (v === undefined) return ["undefined"]
        if (typeof v === "string" || typeof v === "boolean") return [typeof v,v]
        return ["unsupported"]
      }
      const suites = (await import("/probe.js")).default
      return Object.fromEntries(Object.entries(suites).map(([id,checks])=>[id,checks.map(check=>{
        try { return encode(check()) } catch { return ["exception"] }
      })]))
    })
    if (blocked) throw Error("Unexpected browser activity")
    return values
  } finally {
    await context.close()
  }
}

const jobs = JSON.parse(readFileSync(0,"utf8"))
const channel = process.env.AGENTHUB_VALIDATION_BROWSER_CHANNEL ?? (process.platform==="win32"?"msedge":"chromium")
if (!["msedge","chrome","chromium"].includes(channel)) throw Error("Invalid channel")
const browser = await chromium.launch({headless:true,chromiumSandbox:true,...(channel==="chromium"?{}:{channel})})
try {
  const results = []
  for (const job of jobs) results.push(await measure(browser,job))
  console.log(JSON.stringify(results))
} finally {
  await browser.close()
}
