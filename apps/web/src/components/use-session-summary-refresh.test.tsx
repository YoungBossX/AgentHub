import { act, cleanup, render } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { useSessionEventRefresh } from "./use-session-event-refresh"

const mocks = vi.hoisted(() => ({ tasks: vi.fn() }))
vi.mock("@/lib/api", async (original) => ({ ...await original<typeof import("@/lib/api")>(), listSessionTasks: mocks.tasks }))
const refreshHistory = vi.fn(), setTasks = vi.fn(), reportSyncError = vi.fn(), setArtifactRefreshVersion = vi.fn(), setSyncError = vi.fn()
const initialRevision = { current: 0 }
class Source { close = vi.fn() }
function Harness({ sessionId, pending, revision = initialRevision }: { sessionId: string; pending: boolean; revision?: { current: number } }) {
  useSessionEventRefresh({ backendUrl: "http://local", selectedSessionId: sessionId, summaryPending: pending, messageRevisionRef: revision, refreshHistory, setTasks, reportSyncError, setArtifactRefreshVersion, setSyncError })
  return null
}
beforeEach(() => { refreshHistory.mockResolvedValue(undefined) })
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); vi.clearAllMocks() })
describe("pending group summary recovery", () => {
  it("rejects an older refresh after a pin mutation and requests fresh messages", async () => {
    vi.useFakeTimers(); vi.stubGlobal("EventSource", Source)
    const revision = { current: 0 }
    let resolve!: () => void
    mocks.tasks.mockResolvedValue([])
    refreshHistory.mockImplementationOnce(() => new Promise<void>((done) => { resolve = done }))
    render(<Harness sessionId="one" pending revision={revision} />)
    await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
    revision.current += 1
    await act(async () => { resolve(); await vi.advanceTimersByTimeAsync(0) })
    expect(refreshHistory).toHaveBeenCalledTimes(2)
  })
  it("polls only while pending without recreating SSE and stops on cleanup", async () => {
    vi.useFakeTimers(); const source = vi.fn(function () { return new Source() }); vi.stubGlobal("EventSource", source)
    mocks.tasks.mockResolvedValue([])
    const { rerender, unmount } = render(<Harness sessionId="one" pending={false} />)
    await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
    expect(mocks.tasks).not.toHaveBeenCalled()
    rerender(<Harness sessionId="one" pending />)
    await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
    expect(mocks.tasks).toHaveBeenCalledWith("http://local", "one")
    expect(refreshHistory).toHaveBeenCalledTimes(1)
    expect(source).toHaveBeenCalledTimes(1)
    rerender(<Harness sessionId="one" pending={false} />)
    await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
    expect(mocks.tasks).toHaveBeenCalledTimes(1)
    unmount(); await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
    expect(mocks.tasks).toHaveBeenCalledTimes(1)
  })
  it("ignores the old session response after switching", async () => {
    vi.useFakeTimers(); vi.stubGlobal("EventSource", Source)
    let resolve!: (value: []) => void
    mocks.tasks.mockImplementationOnce(() => new Promise((done) => { resolve = done })).mockResolvedValue([])
    const { rerender } = render(<Harness sessionId="one" pending />)
    await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
    rerender(<Harness sessionId="two" pending={false} />)
    await act(async () => { resolve([]); await Promise.resolve() })
    expect(setTasks).not.toHaveBeenCalled()
    expect(refreshHistory).toHaveBeenCalledTimes(1)
  })
})
