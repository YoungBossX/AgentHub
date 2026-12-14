import { expect, it } from "vitest"
import { arrange, closeTab, dock, fits, initial, leaves, reorder, resize, restore, select, views } from "./workspace-tabs"

const pair = dock(initial, "process", "conversation", "right")
const three = dock(pair, "results", "process", "bottom")
const grid = dock(three, "git", "conversation", "top")

it("docks on all four sides, swaps and moves visible views without duplicates", () => {
  expect(leaves(grid.tree)).toEqual(["git", "conversation", "process", "results"])
  const swapped = dock(grid, "process", "git", "center")
  expect(leaves(swapped.tree)).toEqual(["process", "conversation", "git", "results"])
  const moved = dock(swapped, "results", "git", "left")
  expect(leaves(moved.tree)).toEqual(["process", "conversation", "results", "git"])
  expect(dock(moved, "git", "git", "right")).toBe(moved)
  expect(leaves(dock(pair, "git", "process", "center").tree)).toEqual(["conversation", "git"])
  expect(select(pair, "conversation").tree).toBe(pair.tree)
})

it("reorders and closes tabs, collapses an empty side and reopens closed views", () => {
  const ordered = reorder(initial, "git", "conversation")
  expect(ordered.tabs).toEqual(["git", "conversation", "process", "results", "monitor", "files"])
  const closed = closeTab(pair, "process")
  expect(closed.tree).toBe("conversation")
  expect(closed.active).toBe("conversation")
  expect(select(closed, "process").tabs).toContain("process")
  const last = views.reduce(closeTab, grid)
  expect(last.tabs).toHaveLength(1)
  expect(leaves(last.tree)).toEqual(last.tabs)
})

it("bounds nested dividers and prevents a split from shrinking a pane below its minimum", () => {
  const size = { width: 900, height: 500 }
  expect(fits(grid.tree, size)).toBe(true)
  expect(fits(grid.tree, { ...size, width: 640 })).toBe(false)
  expect(fits(grid.tree, { ...size, height: 310 })).toBe(false)
  const tree = resize(resize(grid.tree, "", .98), "0", .25)
  const { panes, dividers } = arrange(tree, size)
  expect(dividers).toHaveLength(3)
  expect(panes.process?.width).toBe(320)
  expect(panes.git?.height).toBe(154)
  expect(panes.conversation?.top).toBe(162)
  expect(panes.results?.left).toBe(580)
})

it("restores only a valid layout and rejects unknown, duplicate and stale entries", () => {
  expect(restore(JSON.stringify(grid))).toEqual(grid)
  for (const value of ["{", null, "x".repeat(2048), ...[
    { ...grid, tabs: ["conversation", "git"] }, { ...grid, active: "missing" },
    { ...pair, active: "git" }, { ...grid, tabs: [...views, "git"] },
    { ...pair, tree: { axis: "x", first: "process", second: "process", ratio: .5 } },
    { ...pair, tree: { axis: "x", first: "conversation", second: "process", ratio: -1 } },
  ].map(v => JSON.stringify(v))]) expect(restore(value)).toEqual(initial)
})
