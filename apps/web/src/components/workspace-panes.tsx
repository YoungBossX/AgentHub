"use client"

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type DragEvent, type PointerEvent, type ReactNode } from "react"
import { Columns2, Rows2, Square, X, RotateCcw, GripVertical } from "lucide-react"
import type { WorkspaceView as View } from "./session-workbench-state"
import { arrange, closeTab, dock, fits, initial, labels, leaves, reorder, resize, restore, select, views,
  type Divider, type Edge, type Layout } from "./workspace-tabs"

function layoutStore(key: string) {
  const listeners = new Set<() => void>()
  let current = initial
  try {
    const saved = localStorage.getItem(key)
    const previous = saved ?? localStorage.getItem(key.replace("agenthub.tabs.v3.", "agenthub.tabs.v2."))
    current = restore(previous ?? localStorage.getItem(key.replace("agenthub.tabs.v3.", "agenthub.tabs.v1.")))
    if (!previous && !current.tabs.includes("monitor")) current = { ...current, tabs: [...current.tabs, "monitor"] }
    if (!saved && !current.tabs.includes("files")) current = { ...current, tabs: [...current.tabs, "files"] }
  } catch { /* Storage may be disabled. */ }
  return {
    subscribe(fn: () => void) { listeners.add(fn); return () => { listeners.delete(fn) } },
    read: () => current,
    update(next: Layout) {
      current = next
      try { localStorage.setItem(key, JSON.stringify(next)) } catch { /* Keep the in-memory layout. */ }
      listeners.forEach(fn => fn())
    },
  }
}

export function useWorkspacePanes(workspace: string, session: string | null) {
  const key = "agenthub.tabs.v3." + workspace + "." + (session ?? "none")
  const store = useMemo(() => layoutStore(key), [key])
  const layout = useSyncExternalStore(store.subscribe, store.read, () => initial)
  const [size, setSize] = useState({ width: 0, height: 0 })
  const [drag, setDrag] = useState<{ key: string; view: View }>()
  const source = drag?.key === key ? drag.view : undefined
  const compact = !fits(layout.tree, size)
  const visible = compact ? [layout.active] : leaves(layout.tree)
  const activate = (view: View) => store.update(select(layout, view))
  const stop = useCallback(() => setDrag(undefined), [])
  const draggable = (view: View) => ({
    draggable: true,
    onDragStart(event: DragEvent) {
      event.dataTransfer.effectAllowed = "move"
      event.dataTransfer.setData("application/x-agenthub-tab", view)
      setDrag({ key, view })
    },
    onDragEnd: stop,
  })
  return { layout, update: store.update, visible, activate, size, setSize, source, stop, draggable, compact }
}
type Controller = ReturnType<typeof useWorkspacePanes>
const tool = "inline-flex shrink-0 items-center justify-center rounded-md p-2 text-[var(--text-muted)] hover:text-[var(--primary)] disabled:opacity-40"

export function WorkspaceTabs({ controller: c, tasks, results, children }: {
  controller: Controller; tasks: number; results: number; children?: ReactNode
}) {
  const { layout, update, activate, source, stop, compact, size, draggable, visible } = c
  const { active, tabs, tree } = layout
  const closed = views.filter(v => !tabs.includes(v))
  const open = leaves(tree)
  const other = [...tabs, ...closed].find(v => !open.includes(v))
  const counts = { process: tasks, results, conversation: null, git: null, monitor: null, files: null }
  const bar = useRef<HTMLDivElement>(null)
  useEffect(() => {
    bar.current?.querySelector<HTMLElement>('[aria-pressed="true"]')?.scrollIntoView?.({ inline: "nearest", block: "nearest" })
  }, [active])
  function split(edge: "right" | "bottom") {
    if (!other) return
    const next = dock({ ...layout, tabs: tabs.includes(other) ? tabs : [...tabs, other] }, other, active, edge)
    return fits(next.tree, size) ? next : undefined
  }
  const right = split("right"), bottom = split("bottom")
  return <nav aria-label="工作台视图" className="mt-2 flex min-w-0 items-center gap-1">
    <div ref={bar} className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
      {tabs.map(v => <div key={v} className="flex shrink-0 items-center"
        onDragOver={event => { if (source) event.preventDefault() }}
        onDrop={event => {
          if (!source) return
          event.preventDefault()
          update(reorder(layout, source, v))
          stop()
        }}>
        <button type="button" {...draggable(v)} aria-pressed={active === v} onClick={() => activate(v)}
          onKeyDown={event => {
            const step = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0
            if (event.key === "Delete") update(closeTab(layout, v))
            if (event.altKey && step) {
              event.preventDefault()
              const to = tabs[tabs.indexOf(v) + step]
              if (to) update(reorder(layout, v, to))
            }
          }}
          title="拖动排序，拖到窗格边缘分屏或中央交换。Alt + 左右键排序，Delete 关闭"
          className={"inline-flex cursor-grab items-center gap-1 whitespace-nowrap border-b-2 px-2 py-2.5 text-xs font-medium " +
            (active === v ? "border-[var(--primary)] text-[var(--primary)]" : "border-transparent text-[var(--text-muted)]")}>
          {labels[v]}
          {counts[v] !== null && <span className="rounded bg-[var(--surface-muted)] px-1 text-[11px]">{counts[v]}</span>}
          {v !== active && visible.includes(v) && <span aria-hidden className="size-1.5 rounded-full bg-[var(--primary)]" />}
        </button>
        {v === active && tabs.length > 1 && <button type="button" className={tool + " !p-1"} aria-label="关闭当前标签"
          title="关闭当前标签" onClick={() => update(closeTab(layout, v))}><X size={13} /></button>}
      </div>)}
      {children}
    </div>
    {closed.length > 0 && <select className="w-14 shrink-0 rounded bg-[var(--surface-muted)] p-1 text-xs"
      aria-label="重新打开标签" value="" onChange={event => activate(event.target.value as View)}>
      <option disabled value="">打开</option>
      {closed.map(v => <option key={v} value={v}>{labels[v]}</option>)}
    </select>}
    {right && <button type="button" className={tool} aria-label="向右分屏" title={"向右分屏 · " + labels[right.active]}
      onClick={() => update(right)}><Columns2 size={15} /></button>}
    {bottom && <button type="button" className={tool} aria-label="向下分屏" title={"向下分屏 · " + labels[bottom.active]}
      onClick={() => update(bottom)}><Rows2 size={15} /></button>}
    {typeof tree !== "string" && <button type="button" className={tool} aria-label="合并分屏"
      title={compact ? "空间不足，已临时单栏显示。点击取消分屏" : "仅显示当前窗格"}
      onClick={() => update({ ...layout, tree: active })}><Square size={14} /></button>}
    {(typeof tree !== "string" || tabs.join() !== views.join()) &&
      <button type="button" className={tool} aria-label="恢复默认布局" title="恢复默认布局"
        onClick={() => update(initial)}><RotateCcw size={14} /></button>}
  </nav>
}

// Do not fetch Git state until first visit. Switching views should not abort an
// in-flight confirmation or discard an edited subject. Closing the tab unmounts it.
export function LazyTab({ visible, children }: { visible: boolean; children: ReactNode }) {
  const [visited, setVisited] = useState(visible)
  if (visible && !visited) setVisited(true)
  return visited || visible ? children : null
}

function dropZone(event: DragEvent): Edge {
  const box = event.currentTarget.getBoundingClientRect()
  const x = (event.clientX - box.left) / box.width, y = (event.clientY - box.top) / box.height
  const distance = Math.min(x, 1 - x, y, 1 - y)
  if (distance === x && x < .27) return "left"
  if (distance === 1 - x && x > .73) return "right"
  if (distance === y && y < .27) return "top"
  return y > .73 ? "bottom" : "center"
}

const zones = {
  left: "inset-y-0 left-0 w-1/2", right: "inset-y-0 right-0 w-1/2",
  top: "inset-x-0 top-0 h-1/2", bottom: "inset-x-0 bottom-0 h-1/2", center: "inset-0",
}

export function WorkspacePanes({ controller, children }: { controller: Controller; children: Record<View, ReactNode> }) {
  const { layout, visible, update, activate, source, stop, size, setSize, compact } = controller
  const host = useRef<HTMLDivElement>(null)
  const [hover, setHover] = useState<{ target: View; edge: Edge }>()
  const [drag, setDrag] = useState<{ divider: Divider; pointer: number; start: number; ratio: number }>()
  useEffect(() => {
    const node = host.current
    if (!node || typeof ResizeObserver === "undefined") return
    const measure = () => {
      const width = node.clientWidth, height = node.clientHeight
      setSize(current => current.width === width && current.height === height ? current : { width, height })
    }
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    measure()
    return () => observer.disconnect()
  }, [setSize])
  useEffect(() => {
    if (!drag && !source) return
    const cancel = () => { setHover(undefined); setDrag(undefined); stop() }
    const key = (event: KeyboardEvent) => { if (event.key === "Escape") cancel() }
    window.addEventListener("keydown", key)
    window.addEventListener("blur", cancel)
    window.addEventListener("dragend", cancel)
    window.addEventListener("resize", cancel)
    return () => {
      window.removeEventListener("keydown", key)
      window.removeEventListener("blur", cancel)
      window.removeEventListener("dragend", cancel)
      window.removeEventListener("resize", cancel)
    }
  }, [drag, source, stop])

  const tree = compact ? layout.active : drag ? resize(layout.tree, drag.divider.path, drag.ratio) : layout.tree
  const { panes, dividers } = arrange(tree, size)
  const split = visible.length > 1
  function move(event: PointerEvent, commit: boolean) {
    if (!drag || drag.pointer !== event.pointerId) return
    const { divider, start } = drag
    const delta = (divider.axis === "x" ? event.clientX : event.clientY) - start
    const ratio = Math.max(divider.min, Math.min(divider.max, divider.ratio + delta / divider.space))
    if (!commit) setDrag({ ...drag, ratio })
    else {
      setDrag(undefined)
      update({ ...layout, tree: resize(layout.tree, divider.path, ratio) })
    }
  }
  return <div ref={host} data-region="workspace-panes" className={"relative min-h-0 flex-1 overflow-hidden" + (drag ? " select-none" : "")}>
    {views.map(v => {
      const edge = source && hover?.target === v && source !== v ? hover.edge : null
      const canDock = edge && source && !compact && fits(dock(layout, source, v, edge).tree, size)
      return <div key={v} data-pane={v} hidden={!panes[v]} style={split ? panes[v] : { inset: 0 }}
        className="absolute flex min-h-0 min-w-0 flex-col overflow-hidden bg-[var(--surface)]"
        onPointerDownCapture={() => { if (layout.active !== v) activate(v) }}
        onFocusCapture={() => { if (layout.active !== v) activate(v) }}
        onDragOver={event => {
          if (!source || source === v || compact) return
          event.preventDefault()
          const zone = dropZone(event)
          if (zone !== edge) setHover({ target: v, edge: zone })
        }}
        onDragLeave={event => {
          if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setHover(undefined)
        }}
        onDrop={event => {
          if (!source) return
          event.preventDefault()
          const next = dock(layout, source, v, dropZone(event))
          if (!compact && fits(next.tree, size)) update(next)
          setHover(undefined)
          stop()
        }}>
        {split && <div className={"flex h-7 shrink-0 items-center border-b border-[var(--border)] px-2 text-xs " +
          (layout.active === v ? "bg-[var(--surface-muted)] text-[var(--primary)]" : "text-[var(--text-muted)]")}>
          <span {...controller.draggable(v)} className="flex flex-1 cursor-grab items-center gap-1"><GripVertical size={13} />{labels[v]}</span>
          <button type="button" className={tool + " !p-1"} aria-label={"收起窗格 · " + labels[v]}
            onClick={() => {
              const remaining = closeTab(layout, v)
              update({ ...remaining, tabs: layout.tabs })
            }}><X size={13} /></button>
        </div>}
        {children[v]}
        {edge && source && <div className={"pointer-events-none absolute z-30 grid place-items-center rounded-lg border-2 border-dashed border-[var(--primary)] bg-[color-mix(in_srgb,var(--primary)_12%,transparent)] " + zones[edge]}>
          <span className="rounded-md bg-[var(--surface)] px-3 py-1.5 text-xs shadow-sm">
            {!canDock ? "空间不足" : edge === "center" ? (visible.includes(source) ? "交换窗格" : "替换窗格") : "在此分屏"}
          </span>
        </div>}
      </div>
    })}
    {dividers.map(d => {
      const x = d.axis === "x"
      const apply = (ratio: number) => update({ ...layout, tree: resize(layout.tree, d.path, Math.max(d.min, Math.min(d.max, ratio))) })
      return <div key={d.path} role="separator" tabIndex={0} aria-label={x ? "调整左右窗格" : "调整上下窗格"}
        aria-orientation={x ? "vertical" : "horizontal"} aria-valuenow={Math.round(100 * d.ratio)}
        aria-valuemin={Math.round(100 * d.min)} aria-valuemax={Math.round(100 * d.max)}
        title="拖动调整，方向键微调，双击等分，Esc 取消"
        className={"absolute z-20 grid touch-none place-items-center bg-[var(--surface-muted)] text-[var(--border-strong)] hover:text-[var(--primary)] focus-visible:text-[var(--primary)] " + (x ? "cursor-col-resize" : "cursor-row-resize")}
        style={{ left: d.left, top: d.top, width: d.width, height: d.height }}
        onPointerDown={event => {
          if (event.button !== 0 || drag) return
          event.currentTarget.setPointerCapture(event.pointerId)
          event.currentTarget.focus()
          setDrag({ divider: d, pointer: event.pointerId, start: x ? event.clientX : event.clientY, ratio: d.ratio })
        }}
        onPointerMove={event => move(event, false)} onPointerUp={event => move(event, true)}
        onPointerCancel={() => setDrag(undefined)} onLostPointerCapture={() => setDrag(undefined)}
        onDoubleClick={() => apply(.5)}
        onKeyDown={event => {
          const step = event.key === (x ? "ArrowLeft" : "ArrowUp") ? -1 : event.key === (x ? "ArrowRight" : "ArrowDown") ? 1 : 0
          if (step && !drag) { event.preventDefault(); apply(d.ratio + step * .05) }
        }}>
        <span className={"rounded-full bg-current " + (x ? "h-9 w-1" : "h-1 w-9")} />
      </div>
    })}
  </div>
}
