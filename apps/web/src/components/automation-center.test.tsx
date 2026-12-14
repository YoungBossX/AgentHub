import { it, expect, vi } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"
import { AutomationCenter } from "./automation-center"

it("controls the selected rule through the local request guard", async () => {
  let paused = false
  const request = vi.fn(async (url: string) => {
    if (url.endsWith("/pause")) paused = true
    return Response.json({ rules: [{ name: "daily", trigger: "daily", paused }], runs: [] })
  })
  vi.stubGlobal("fetch", request)
  render(<AutomationCenter backendUrl="http://local" />)
  fireEvent.click(await screen.findByText("暂停规则"))
  await screen.findByText("恢复规则")
  expect(request).toHaveBeenCalledWith("http://local/automations/daily/pause", expect.objectContaining({
    headers: { "x-agenthub-control": "local-workspace" },
  }))
  vi.unstubAllGlobals()
})
