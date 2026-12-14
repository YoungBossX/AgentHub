"use client"

import { useEffect, useRef, useState, type RefObject } from "react"
import { MousePointer2 } from "lucide-react"
import type { PreviewArtifact, SessionTask } from "@/lib/api"

type Pick = { path: string; tag: string; width: number; height: number; font: number; radius: number }
type Changes = { color?: string; backgroundColor?: string; font?: number; radius?: number }
type Channel = { port: MessagePort; release: () => void }
const tags = new Set(("div main header footer nav aside article section h1 h2 h3 h4 h5 h6 span p a button img " +
  "form label input textarea select ul ol li table tr th td strong b i small em code pre details summary fieldset legend").split(" "))
const button = "rounded-md border border-[var(--border-strong)] px-2.5 py-1.5 hover:bg-[var(--surface-muted)] disabled:opacity-50"

export function currentDemoPreview(tasks: SessionTask[], preview: PreviewArtifact | null) {
  return !!preview && tasks.some(task => {
    const run = task.taskRuns.at(-1)
    return run?.id === preview.taskRunId && run.sessionId === task.sessionId && run.taskId === task.id
      && (task.planJson.targetId ?? task.planJson.frontendTargetId ?? "demo-frontend") === "demo-frontend"
  })
}

// Treat the frame as untrusted. Only structural numbers and fixed tag names may enter a draft.
export function readPick(data: unknown): Pick | null {
  if (!data || typeof data !== "object") return null
  const { steps, tag, width, height, font, radius } = data as Record<string, unknown>
  const bounded = (value: unknown, min: number, max: number): value is number =>
    typeof value === "number" && Number.isInteger(value) && value >= min && value <= max
  if (!Array.isArray(steps) || !steps.length || steps.length > 20 || !Array.from(steps).every(i => bounded(i, 1, 4096))
    || !bounded(width, 0, 100000) || !bounded(height, 0, 100000) || !bounded(font, 0, 1024) || !bounded(radius, 0, 100000)) return null
  const safeTag = typeof tag === "string" && tags.has(tag) ? tag : "*"
  const path = "body" + steps.map((n, i) => " > " + (i === steps.length - 1 ? safeTag : "*") + ":nth-child(" + n + ")").join("")
  return { path, tag: safeTag, width, height, font, radius }
}

function describe(pick: Pick, changes: Changes, request: string) {
  const styles = [
    changes.color && "文字颜色 " + changes.color, changes.backgroundColor && "背景色 " + changes.backgroundColor,
    changes.font !== undefined && "字号 " + changes.font + "px", changes.radius !== undefined && "圆角 " + changes.radius + "px",
  ].filter(Boolean)
  return [
    "请修改 Demo 前端中选中的元素，在源码中核对定位，保留其他元素的行为。",
    "预览定位参考 " + pick.path,
    "点选时尺寸 " + pick.width + " × " + pick.height + "px，字号 " + pick.font + "px。",
    styles.length ? "目标样式 " + styles.join("，") + "。" : "",
    request.trim(),
  ].filter(Boolean).join("\n")
}

export function PreviewDesign({ frame, preview, onDraft }: {
  frame: RefObject<HTMLIFrameElement | null>; preview: PreviewArtifact; onDraft: (text: string) => void
}) {
  const [mode, setMode] = useState<"idle" | "connecting" | "picking" | "picked">("idle")
  const [notice, setNotice] = useState("")
  const [pick, setPick] = useState<Pick>()
  const [changes, setChanges] = useState<Changes>({})
  const [request, setRequest] = useState("")
  const active = useRef<Channel | null>(null)
  useEffect(() => () => { active.current?.release() }, [])
  const origin = "http://127.0.0.1:" + preview.port
  if (!Number.isInteger(preview.port) || preview.port < 1024 || preview.port > 65535 ||
    (preview.url !== origin && preview.url !== origin + "/")) return null

  function end(reason = "") {
    active.current?.release()
    setMode("idle")
    setNotice(reason)
    setPick(undefined)
    setChanges({})
    setRequest("")
  }

  function begin() {
    const node = frame.current
    if (!node?.contentWindow || origin === window.location.origin || typeof MessageChannel === "undefined") {
      end("暂时无法点选，请刷新预览。")
      return
    }
    end()
    setMode("connecting")
    const { port1, port2 } = new MessageChannel()
    const timeout = window.setTimeout(() => end("当前页面未响应，请重新启动预览后再点选。"), 3000)
    const reload = () => end("页面已重新加载，请重新点选。")
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") end() }
    node.addEventListener("load", reload)
    window.addEventListener("keydown", escape)
    active.current = { port: port1, release() {
      active.current = null
      window.clearTimeout(timeout)
      node.removeEventListener("load", reload)
      window.removeEventListener("keydown", escape)
      port1.onmessage = null
      port1.postMessage({ type: "stop" })
      port1.close()
    } }
    let ready = false, selected = false
    port1.onmessage = ({ data }) => {
      if (active.current?.port !== port1) return
      if (data?.type === "closed") { end("已退出点选。"); return }
      if (!ready && data?.type === "ready") {
        ready = true
        window.clearTimeout(timeout)
        setMode("picking")
      } else if (ready && !selected && data?.type === "unsupported") {
        setNotice("此处无法定位，请选择其他元素。")
      } else if (ready && !selected && data?.type === "picked") {
        const info = readPick(data)
        if (!info) { end("定位信息无效，请重新点选。"); return }
        selected = true
        setNotice("")
        setPick(info)
        setMode("picked")
      }
    }
    try { node.contentWindow.postMessage({ type: "agenthub.pick.v1" }, origin, [port2]) }
    catch { end("当前预览无法点选。") }
  }
  function previewStyle(next: Changes) {
    setChanges(next)
    active.current?.port.postMessage({ type: "style", ...next })
  }
  return <section aria-label="预览设计" className="min-w-0 space-y-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3 text-xs">
    <div className="flex flex-wrap items-center gap-2">
      {mode === "idle" || pick ? <button type="button" className={button + " inline-flex items-center gap-1 text-[var(--primary)]"} onClick={begin}>
        <MousePointer2 size={14} aria-hidden />{pick ? "重新点选" : "点选修改"}
      </button> : <span role="status">{mode === "connecting" ? "连接预览中…" : "在预览里点选一个元素，按 Esc 退出。"}</span>}
      {mode !== "idle" && <button type="button" className={button} onClick={() => end()}>退出点选</button>}
      {pick && <span>{pick.tag} · {pick.width} × {pick.height} px</span>}
    </div>
    {notice && <p role="status">{notice}</p>}
    {pick && <>
      <p className="break-all font-mono text-[11px] text-[var(--muted-foreground)]">{pick.path}</p>
      <div className="flex flex-wrap items-center gap-3">
        {(["color", "backgroundColor"] as const).map(key =>
          <label key={key} className="inline-flex items-center gap-1">{key === "color" ? "文字颜色" : "背景色"}
            <input aria-label={key === "color" ? "文字颜色" : "背景色"} type="color" className="h-7 w-8" value={changes[key] ?? (key === "color" ? "#000000" : "#ffffff")}
              onChange={e => previewStyle({ ...changes, [key]: e.target.value })} />
            <span>{changes[key] ?? "原样"}</span>
          </label>)}
        {(["font", "radius"] as const).map(key =>
          <label key={key} className="inline-flex items-center gap-1">{key === "font" ? "字号" : "圆角"}
            <input aria-label={key === "font" ? "字号" : "圆角"} type="range" className="w-24" min={key === "font" ? 8 : 0} max={120} value={changes[key] ?? pick[key]}
              onChange={e => previewStyle({ ...changes, [key]: e.target.valueAsNumber })} />
            <span>{changes[key] ?? pick[key]}px</span>
          </label>)}
        <button type="button" className={button} onClick={() => previewStyle({})}>还原样式</button>
      </div>
      <textarea className="w-full resize-y rounded border border-[var(--border-strong)] bg-[var(--surface)] p-2" rows={2}
        aria-label="元素修改要求" placeholder="补充要求，如调整按钮文案或对齐方式" value={request} maxLength={1200} onChange={e => setRequest(e.target.value)} />
      <p className="text-[var(--muted-foreground)]">试调只在本次预览生效。加入草稿后还原，核对并发送给 Bot 后才会请求修改源码。</p>
      <button type="button" className="rounded bg-[var(--primary)] px-3 py-2 text-[var(--primary-foreground)] disabled:opacity-50"
        disabled={!request.trim() && !Object.keys(changes).length} onClick={() => {
          if (!active.current) return
          onDraft(describe(pick, changes, request))
          end()
        }}>加入对话草稿</button>
    </>}
  </section>
}
