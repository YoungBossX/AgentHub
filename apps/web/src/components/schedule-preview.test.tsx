import { afterEach, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { BotRecipients } from "./bot-recipients"
import type { AgentContact } from "@/lib/api"

const props = {
  workspaceId: "w", group: true, draft: "@alpha @bravo 修改按钮文案", modes: {},
  agents: ["alpha", "bravo"].map(mentionAlias => ({
    id: mentionAlias + "-id", mentionAlias, role: "frontend", supportedModes: ["frontend"],
    contactType: "custom", status: "available",
  } as AgentContact)),
  onDraft: vi.fn(), setModes: vi.fn(), onParallel: vi.fn(), onDialogue: vi.fn(),
  schedule: { backendUrl: "http://api", sessionId: "s", onMode: vi.fn() },
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks() })

function reply(mode: string) {
  const fetcher = vi.fn().mockResolvedValue(Response.json({
    mode, reason: "建议理由", aliases: mode === "single" ? ["bravo"] : ["alpha", "bravo"],
    estimatedWriterTokens: mode === "single" ? 987 : null,
    history: [{ alias: "bravo", samples: 3, wallMs: 2000, tokens: 987 }],
  }))
  vi.stubGlobal("fetch", fetcher)
  return fetcher
}

it("only previews on request, applies the named single Bot to the draft, and never sends", async () => {
  const fetcher = reply("single")
  render(<BotRecipients {...props} parallel dialogue />)
  expect(fetcher).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText("智能调度"))
  const apply = await screen.findByText("应用到草稿")
  expect(screen.getByText(/预计编码用量约 987 Token/)).toBeTruthy()
  expect(props.onDraft).not.toHaveBeenCalled()
  fireEvent.click(apply)
  expect(props.onDraft).toHaveBeenCalledWith("@bravo 修改按钮文案")
  expect(props.schedule.onMode).toHaveBeenCalledWith("direct")
  expect(props.onParallel).toHaveBeenCalledWith(false)
  expect(props.onDialogue).toHaveBeenCalledWith(false)
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(fetcher.mock.calls[0][0]).toBe("http://api/sessions/s/schedule-preview")
  expect(JSON.parse(fetcher.mock.calls[0][1].body).botBindings.bravo.profileId).toBe("bravo-id")
})

it.each(["parallel", "dynamic", "review", "serial"])("applies %s without changing the assigned group", async mode => {
  reply(mode)
  render(<BotRecipients {...props} />)
  fireEvent.click(screen.getByText("智能调度"))
  fireEvent.click(await screen.findByText("应用到草稿"))
  expect(props.onDraft).not.toHaveBeenCalled()
  expect(props.onParallel).toHaveBeenCalledWith(mode === "parallel")
  expect(props.onDialogue).toHaveBeenCalledWith(mode === "dynamic")
})

it("invalidates previews when the draft changes", async () => {
  reply("single")
  const view = render(<BotRecipients {...props} />)
  fireEvent.click(screen.getByText("智能调度"))
  await screen.findByText("应用到草稿")
  view.rerender(<BotRecipients {...props} draft={props.draft + "和样式"} />)
  expect(screen.queryByText("应用到草稿")).toBeNull()
})

it("offers no application when review is missing", async () => {
  reply("blocked")
  render(<BotRecipients {...props} />)
  fireEvent.click(screen.getByText("智能调度"))
  await screen.findByText("建议理由")
  expect(screen.queryByText("应用到草稿")).toBeNull()
})
