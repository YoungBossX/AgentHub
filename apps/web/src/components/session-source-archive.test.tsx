import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { SessionSourceArchive } from "./session-source-archive"

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function setup() {
  const fetcher = vi.fn()
  vi.stubGlobal("fetch", fetcher)
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
  const createURL = vi.fn(() => "blob:test")
  vi.stubGlobal("URL", { createObjectURL: createURL, revokeObjectURL: vi.fn() })
  const view = render(<SessionSourceArchive sessionId="first" backendUrl="http://localhost:8000/" />)
  fireEvent.click(screen.getByText("下载内置模板源码"))
  return { fetcher, click, createURL, view }
}

it("only downloads the requested snapshot through a controlled POST after explicit selection", async () => {
  const { fetcher, click, createURL } = setup()
  expect(fetcher).not.toHaveBeenCalled()
  expect(screen.getByText(/不含未提交修改/)).toBeTruthy()
  const blob = new Blob(["zip"], { type: "application/zip" })
  fetcher.mockResolvedValue({ ok: true, blob: async () => blob })
  fireEvent.click(screen.getByRole("button", { name: "后端 ZIP" }))
  await waitFor(() => expect(click).toHaveBeenCalledTimes(1))
  expect(fetcher).toHaveBeenCalledWith("http://localhost:8000/sessions/first/source-archive/demo-backend",
    expect.objectContaining({ method: "POST", headers: { "x-agenthub-control": "local-workspace" } }))
  expect(createURL).toHaveBeenCalledWith(blob)
})

it("does not download an error body or late results after leaving the session", async () => {
  const { fetcher, click, view } = setup()
  fetcher.mockResolvedValueOnce({ ok: false })
  fireEvent.click(screen.getByRole("button", { name: "前端 ZIP" }))
  expect(await screen.findByRole("alert")).toBeTruthy()
  let finish!: (value: Response) => void
  fetcher.mockReturnValueOnce(new Promise<Response>(resolve => { finish = resolve }))
  fireEvent.click(screen.getByRole("button", { name: "后端 ZIP" }))
  view.unmount()
  expect(fetcher.mock.calls[1][1].signal.aborted).toBe(true)
  await act(async () => {
    finish(new Response("zip", { headers: { "content-type": "application/zip" } }))
  })
  expect(click).not.toHaveBeenCalled()
})
