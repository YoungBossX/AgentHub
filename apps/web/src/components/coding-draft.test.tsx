import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { CodingDraft } from "./coding-draft"

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it("requires explicit consent, previews the result, and invalidates it on a source change", async () => {
  const tools = { analysts: [{ name: "writer", provider: "custom", coding: true, accounts: [{ name: "a", used: 0, limit: 1 }] }] }
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(tools)).mockResolvedValueOnce(Response.json({ code: "new" }))
    .mockResolvedValueOnce(Response.json(tools))
  vi.stubGlobal("fetch", fetcher)
  vi.stubGlobal("confirm", vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true))
  const props = { base: "http://localhost", path: "page.ts", source: "old", disabled: false, onReplace: vi.fn() }
  const view = render(<CodingDraft {...props} />)
  fireEvent.click(screen.getByText("选择编码工具"))
  fireEvent.change(await screen.findByLabelText("修改要求"), { target: { value: "change" } })
  const button = screen.getByText(/writer.*账号 a/)
  fireEvent.click(button)
  expect(fetcher).toHaveBeenCalledTimes(1)
  fireEvent.click(button)
  await screen.findByText("替换编辑器草稿")
  expect(props.onReplace).not.toHaveBeenCalled()
  view.rerender(<CodingDraft {...props} source="changed" />)
  expect(screen.queryByText("替换编辑器草稿")).toBeNull()
})
