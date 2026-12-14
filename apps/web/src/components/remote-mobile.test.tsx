import { it, expect, vi } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"
import { RemoteMobile } from "./remote-mobile"

it("requests one pairing code, then removes it on revocation", async () => {
  vi.stubGlobal("confirm", () => true)
  vi.stubGlobal("fetch", async (url: string) => Response.json(url.endsWith("mobile") ?
    [{ id: "s", title: "demo" }] : url.endsWith("pair") ? { qr: ["101"] } : []))
  render(<RemoteMobile backendUrl="http://local" />)
  fireEvent.click(await screen.findByText("生成二维码"))
  await screen.findByRole("img")
  fireEvent.click(screen.getByText("撤销配对"))
  await screen.findByText(/已撤销授权/)
  expect(screen.queryByRole("img")).toBeNull()
  vi.unstubAllGlobals()
})
