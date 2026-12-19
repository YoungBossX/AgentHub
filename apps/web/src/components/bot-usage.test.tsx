import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { BotUsage } from "./bot-usage"

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const tokens = { known: 2, unknown: 0, sum: 670 }
const usd = { known: 1, unknown: 1, sum: 0.08 }
const view = {
  version: 3, limits: { maxCalls: 4, pauseAtTokens: null, pauseAtUsd: null },
  remaining: 2, dispatches: 2, active: 0, mockCount: 1, tokens, usd,
  bots: [{ id: "a", name: "@alpha", dispatches: 2, active: 0, tokens, usd }],
  recent: [{ id: "t", kind: "discussion", name: "@alpha", adapter: "codex", state: "completed",
    startedAt: "2026-12-18T00:02:00", tokenTotal: 120, estimatedCostUsd: null, elapsedMs: 2000 }],
}

it("distinguishes partial spend from a complete total, records zero as a stop, and only saves explicitly", async () => {
  let saved = false
  const request = vi.fn(async (_url: string, options?: RequestInit) => {
    if (options?.method === "PUT") saved = true
    return Response.json(saved ?
      { ...view, version: 4, limits: { ...view.limits, maxCalls: 0 }, remaining: 0, blocked: "预算暂停" } : view)
  })
  vi.stubGlobal("fetch", request)
  render(<BotUsage backendUrl="http://local" sessionId="s" />)
  await screen.findByText("已知 $0.08")
  expect(screen.getByText("1 / 2 份有费用回执")).toBeTruthy()
  expect(screen.getByText("独立讨论 · Codex")).toBeTruthy()
  expect(screen.queryByText("$0.00")).toBeNull()
  fireEvent.click(screen.getByText("设置预算"))
  fireEvent.change(screen.getByLabelText("派发次数上限"), { target: { value: "0" } })
  expect(request).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByText("保存预算"))
  await screen.findByText("预算暂停")
  expect(request.mock.calls.filter(([, options]) => options?.method === "PUT")).toHaveLength(1)
  expect(request).toHaveBeenCalledWith("http://local/sessions/s/bot-usage",
    expect.objectContaining({ method:"PUT", body: JSON.stringify({ version:3, limits:{ maxCalls:0, pauseAtTokens:null, pauseAtUsd:null } }) }))
})

it("shows unavailable values and keeps stale budget edits from silently winning", async () => {
  const empty = { known: 0, unknown: 2, sum: null }
  vi.stubGlobal("fetch", vi.fn(async (_url: string, options?: RequestInit) =>
    options?.method === "PUT" ? Response.json({ detail: "预算已在别处变更" }, { status:409 })
      : Response.json({ ...view, tokens: empty, usd: empty, bots:[] })))
  render(<BotUsage backendUrl="http://local" sessionId="s" />)
  await screen.findByText("暂无费用回执")
  fireEvent.click(screen.getByText("设置预算"))
  fireEvent.click(screen.getByText("保存预算"))
  await screen.findByText(/预算已在别处变更/)
  expect(screen.getByLabelText("派发次数上限")).toBeTruthy()
})
