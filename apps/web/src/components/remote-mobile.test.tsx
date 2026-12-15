import { it, expect, vi, afterEach } from "vitest"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { RemoteMobile } from "./remote-mobile"

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it("checks a peer and tracks only the acknowledged assignment without resending text", async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json([]))
    .mockResolvedValueOnce(Response.json([{ name: "writer", platform: "linux", host: "desk" }]))
    .mockResolvedValueOnce(Response.json([{ name: "writer", ok: true, elapsedMs: 32, result: "连接正常" }]))
    .mockResolvedValueOnce(Response.json([{ name: "writer", ok: true, message: "m1", result: "已接收" }]))
    .mockResolvedValueOnce(Response.json([{ name: "writer", ok: true, result: "已完成" }]))
  vi.stubGlobal("fetch", fetcher)
  vi.stubGlobal("confirm", () => true)
  render(<RemoteMobile backendUrl="http://local" />)
  fireEvent.click(await screen.findByRole("checkbox"))
  fireEvent.click(screen.getByText("测试连接"))
  await screen.findByText(/32 ms/)
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "change" } })
  fireEvent.click(screen.getByText("提交远程任务"))
  fireEvent.click(await screen.findByText(/跟踪上次派单/))
  await screen.findByText("已完成")
  expect(JSON.parse(fetcher.mock.calls[4][1].body)).toEqual({
    action: "progress", names: ["writer"], text: "", confirmed: false, receipts: { writer: "m1" },
  })
})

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
