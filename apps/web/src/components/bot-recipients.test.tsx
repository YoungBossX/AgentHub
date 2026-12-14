import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import type { AgentContact } from "@/lib/api"
import { BotRecipients, botContext } from "./bot-recipients"

const bot = (id: string, alias: string) => ({
  id, mentionAlias: alias, displayName: "设计", contactType: "custom", status: "available",
  role: "frontend", supportedModes: ["frontend", "backend"],
} as AgentContact)
const agents = [bot("a", "alpha"), bot("b", "bravo")]
const props = { workspaceId: "test", agents, draft: "@alpha @bravo 任务", group: true,
  modes: {}, setModes: vi.fn(), onDraft: vi.fn() }
afterEach(() => { cleanup(); localStorage.clear(); vi.clearAllMocks() })

it("binds each Bot by ID, independently scopes its target, and ignores email and quoted text", () => {
  expect(botContext(agents, "@alpha @bravo @alpha 任务", { b: "backend" })).toEqual({
    botBindings: { alpha: { profileId: "a", mode: "frontend" }, bravo: { profileId: "b", mode: "backend" } },
  })
  expect(botContext(agents, "mail@alpha.example \"@bravo\"", {})).toEqual({})
  render(<BotRecipients {...props} />)
  fireEvent.change(screen.getAllByRole("combobox")[1], { target: { value: "backend" } })
  expect(props.setModes).toHaveBeenCalledWith({ b: "backend" })
})

it("reloads only local workspace IDs, follows renames, and refuses partial teams", () => {
  const view = render(<BotRecipients {...props} />)
  fireEvent.click(screen.getByText("常用群组"))
  fireEvent.change(screen.getByLabelText("群组名称"), { target: { value: "设计组" } })
  fireEvent.click(screen.getByText("保存成员 (2)"))
  expect(props.onDraft).not.toHaveBeenCalled()
  view.unmount()
  const other = render(<BotRecipients {...props} workspaceId="other" />)
  fireEvent.click(screen.getByText("常用群组"))
  expect(screen.queryByText(/设计组/)).toBeNull()
  other.unmount()
  const next = render(<BotRecipients {...props} draft="任务" agents={[bot("a", "renamed"), agents[1], bot("c", "alpha")]} />)
  fireEvent.click(screen.getByText("常用群组"))
  fireEvent.click(screen.getByText(/设计组/))
  expect(props.onDraft).toHaveBeenCalledWith("@renamed @bravo 任务")
  next.rerender(<BotRecipients {...props} draft="任务" agents={[agents[1]]} />)
  fireEvent.click(screen.getByText("常用群组"))
  fireEvent.click(screen.getByText(/设计组/))
  expect(screen.getByRole("alert").textContent).toContain("已停用")
  expect(props.onDraft).toHaveBeenCalledTimes(1)
})

it("opts in only for an explicit group of coding Bots", () => {
  const toggle = vi.fn()
  render(<BotRecipients {...props} onDialogue={toggle} />)
  fireEvent.click(screen.getByRole("checkbox"))
  expect(toggle).toHaveBeenCalledWith(true)
  expect(botContext(agents, props.draft, {}, true)).toHaveProperty("interactiveGroup", true)
  expect(botContext(agents, "@alpha alone", {}, true)).not.toHaveProperty("interactiveGroup")
  expect(botContext(agents, props.draft, {})).not.toHaveProperty("interactiveGroup")
})

it("binds parallel isolation only to two selected writers and never mixes dialogue", () => {
  const toggle = vi.fn()
  render(<BotRecipients {...props} onParallel={toggle} />)
  fireEvent.click(screen.getByRole("checkbox"))
  expect(toggle).toHaveBeenCalledWith(true)
  expect(botContext(agents, props.draft, {}, false, true)).toHaveProperty("parallelGroup", true)
  expect(botContext(agents, props.draft, {}, true, true)).not.toHaveProperty("parallelGroup")
  expect(botContext(agents, props.draft, { b: "review" }, false, true)).not.toHaveProperty("parallelGroup")
})
