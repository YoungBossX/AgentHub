import { it, expect, vi } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"
import { OperatorTools } from "./operator-tools"

it("previews a portable package and imports only on explicit click", async () => {
  const request = vi.fn(async (url: string, init: RequestInit) => Response.json(
    url.endsWith("/operator") ? { analysts: [], servers: [] } : url.endsWith("/demo") ? { id: "ws" } : url.endsWith("/ws") && !init.method ?
      [{ name: "Alpha", kind: "bot", id: "a" }] : { version: 1 }))
  vi.stubGlobal("fetch", request)
  render(<OperatorTools backendUrl="http://local" />)
  fireEvent.click(await screen.findByText("bot · Alpha"))
  await screen.findByDisplayValue(/version/)
  expect(request).toHaveBeenCalledTimes(4)
  fireEvent.click(screen.getByText("导入新配置"))
  await screen.findByText("已导入，默认停用")
  vi.unstubAllGlobals()
})
