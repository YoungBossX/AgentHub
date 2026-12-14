import { describe, expect, it, vi } from "vitest"
import { deleteSession, organizeSession, pinSessionMessage, listWorkspaceSessions, ApiRequestError } from "./api"

describe("organization transport", () => {
  it("requires the exact confirmed session revision and a no-content response", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "请先停止预览" }), { status: 409 }))
    const session = { id: "a/b", title: "会话 1", workspaceId: "ws", updatedAt: "2026-12-14T00:00:00",
      sessionType: "demo", boundBranch: "main", worktreePath: "/private", createdAt: "2026-12-14", lastMessageAt: null, status: "active" }
    await deleteSession("http://api", session, fetcher)
    expect(fetcher).toHaveBeenCalledWith("http://api/sessions/a%2Fb", {
      method: "DELETE", headers: { "content-type": "application/json", "x-agenthub-control": "local-workspace" },
      body: JSON.stringify({ workspaceId: "ws", expectedTitle: session.title, expectedUpdatedAt: session.updatedAt, confirm: true }),
    })
    await expect(deleteSession("http://api", session, fetcher)).rejects.toThrow("请先停止预览")
  })
  it("updates only requested session metadata", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ id: "s", pinnedAt: "date" }), { status: 200 }))
    await organizeSession("http://api/", "s", { pinned: true }, fetcher)
    expect(fetcher).toHaveBeenCalledWith("http://api/sessions/s/organization", { method: "PATCH", headers: { "content-type": "application/json", "x-agenthub-control": "local-workspace" }, body: '{"pinned":true}' })
  })
  it("pins within the supplied session and preserves backend errors", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Message not found in this Session" }), { status: 404 }))
    await expect(pinSessionMessage("http://api", "s", "m", true, fetcher)).rejects.toThrow(ApiRequestError)
    expect(fetcher.mock.calls[0][0]).toBe("http://api/sessions/s/messages/m/pin")
  })
  it("uses an explicit archive/all view while keeping the default active URL", async () => {
    const fetcher = vi.fn().mockImplementation(() => Promise.resolve(new Response("[]")))
    await listWorkspaceSessions("http://api", "ws", fetcher)
    await listWorkspaceSessions("http://api", "ws", fetcher, "all")
    await listWorkspaceSessions("http://api", "ws", fetcher, "archived")
    expect(fetcher.mock.calls.map(call => call[0])).toEqual(["http://api/workspaces/ws/sessions", "http://api/workspaces/ws/sessions?view=all", "http://api/workspaces/ws/sessions?view=archived"])
  })
})
