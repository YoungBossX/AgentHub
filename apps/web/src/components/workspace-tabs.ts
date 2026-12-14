import type { WorkspaceView as View } from "./session-workbench-state"

export const labels = { conversation: "对话", process: "执行过程", results: "成果", git: "Git", monitor: "Bot 观察", files: "文件" } as const
export const views = Object.keys(labels) as View[]
export type Edge = "left" | "right" | "top" | "bottom" | "center"
type Axis = "x" | "y"
export type Tree = View | { axis: Axis; ratio: number; first: Tree; second: Tree }
export type Layout = { tabs: View[]; active: View; tree: Tree }
export type Size = { width: number; height: number }
export type Rect = Size & { left: number; top: number }
export type Divider = Rect & { path: string; axis: Axis; ratio: number; min: number; max: number; space: number }
export const initial: Layout = { tabs: views, active: "conversation", tree: "conversation" }

export function leaves(tree: Tree): View[] {
  return typeof tree === "string" ? [tree] : [...leaves(tree.first), ...leaves(tree.second)]
}

export function restore(raw: string | null): Layout {
  if (!raw || raw.length > 1024) return initial
  try {
    const { tabs, active, tree } = JSON.parse(raw)
    if (!Array.isArray(tabs) || tabs.length > views.length || new Set(tabs).size !== tabs.length ||
        !tabs.every(v => views.includes(v)) || !tabs.includes(active)) return initial
    const used = new Set<View>()
    function parse(node: Tree, depth: number): Tree {
      if (typeof node === "string" && tabs.includes(node) && !used.has(node)) {
        used.add(node)
        return node
      }
      if (!node || typeof node !== "object" || depth >= views.length - 1 ||
          !["x", "y"].includes(node.axis) || !Number.isFinite(node.ratio) ||
          node.ratio <= 0 || node.ratio >= 1) throw new Error("Invalid pane")
      return { axis: node.axis, ratio: node.ratio, first: parse(node.first, depth + 1), second: parse(node.second, depth + 1) }
    }
    const safe = parse(tree, 0)
    return used.has(active) ? { tabs, active, tree: safe } : initial
  } catch { return initial }
}

function replace(tree: Tree, view: View, next: Tree | null): Tree | null {
  if (typeof tree === "string") return tree === view ? next : tree
  const first = replace(tree.first, view, next), second = replace(tree.second, view, next)
  if (!first || !second) return first ?? second
  return { ...tree, first, second }
}

export function select(layout: Layout, active: View): Layout {
  const tabs = layout.tabs.includes(active) ? layout.tabs : [...layout.tabs, active]
  const tree = leaves(layout.tree).includes(active) ? layout.tree : replace(layout.tree, layout.active, active)!
  return { tabs, active, tree }
}

export function closeTab(layout: Layout, view: View): Layout {
  if (layout.tabs.length <= 1) return layout
  const tabs = layout.tabs.filter(v => v !== view)
  const tree = replace(layout.tree, view, null) ?? tabs[Math.min(layout.tabs.indexOf(view), tabs.length - 1)]
  return { tabs, tree, active: layout.active === view ? leaves(tree)[0] : layout.active }
}

export function reorder(layout: Layout, view: View, to: View): Layout {
  const tabs = layout.tabs.filter(v => v !== view)
  tabs.splice(layout.tabs.indexOf(to), 0, view)
  return { ...layout, tabs }
}

export function dock(layout: Layout, source: View, target: View, edge: Edge): Layout {
  if (source === target || !layout.tabs.includes(source) || !leaves(layout.tree).includes(target)) return layout
  if (edge === "center") {
    function swap(tree: Tree): Tree {
      if (typeof tree !== "string") return { ...tree, first: swap(tree.first), second: swap(tree.second) }
      return tree === source ? target : tree === target ? source : tree
    }
    return { ...layout, tree: swap(layout.tree), active: source }
  }
  const base = replace(layout.tree, source, null)!
  const before = edge === "left" || edge === "top"
  const tree = replace(base, target, {
    axis: edge === "left" || edge === "right" ? "x" : "y", ratio: 0.5,
    first: before ? source : target, second: before ? target : source,
  })!
  return { ...layout, tree, active: source }
}

export function resize(tree: Tree, path: string, ratio: number): Tree {
  if (typeof tree === "string") return tree
  if (!path) return { ...tree, ratio }
  const child = path[0] === "0" ? "first" : "second"
  return { ...tree, [child]: resize(tree[child], path.slice(1), ratio) }
}

const gap = 8
function minimum(tree: Tree, axis: Axis): number {
  if (typeof tree === "string") return axis === "x" ? 320 : 154
  const a = minimum(tree.first, axis), b = minimum(tree.second, axis)
  return tree.axis === axis ? a + gap + b : Math.max(a, b)
}

export function fits(tree: Tree, size: Size) {
  return typeof tree === "string" || (size.width >= Math.max(560, minimum(tree, "x")) && size.height >= minimum(tree, "y"))
}

// Flatten the tree into sibling rectangles so moving or resizing a view never remounts its controls.
export function arrange(tree: Tree, size: Size) {
  const panes: Partial<Record<View, Rect>> = {}
  const dividers: Divider[] = []
  function visit(node: Tree, rect: Rect, path: string) {
    if (typeof node === "string") { panes[node] = rect; return }
    const { axis, first, second } = node
    const dim = axis === "x" ? "width" : "height"
    const pos = axis === "x" ? "left" : "top"
    const space = rect[dim] - gap
    const low = minimum(first, axis), high = space - minimum(second, axis)
    const length = Math.min(high, Math.max(low, Math.round(space * node.ratio)))
    const start = rect[pos] + length
    dividers.push({ ...rect, [pos]: start, [dim]: gap, axis, path, space, ratio: length / space, min: low / space, max: high / space })
    visit(first, { ...rect, [dim]: length }, path + "0")
    visit(second, { ...rect, [pos]: start + gap, [dim]: space - length }, path + "1")
  }
  visit(tree, { ...size, top: 0, left: 0 }, "")
  return { panes, dividers }
}
