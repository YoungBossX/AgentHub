import { webcrypto } from "node:crypto"
import { TextEncoder as NodeTextEncoder } from "node:util"
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { createElement } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { sampleDiffArtifact } from "./__fixtures__/sample-diff"
import { DiffCard, parseUnifiedDiff } from "./diff-card"
import { setTheme } from "@/lib/theme"
import { CodeQuoteContext } from "./code-quote-context"

vi.mock("./local-diff-editor", () => ({
  LocalDiffEditor: ({
    modified,
    original,
    theme,
  }: {
    modified?: string
    original?: string
    theme?: string
  }) => (
    <div data-testid="monaco-diff-editor" data-theme={theme}>
      <pre>{original}</pre>
      <pre>{modified}</pre>
    </div>
  ),
}))

afterEach(() => {
  cleanup()
  localStorage.clear()
  sessionStorage.clear()
  delete document.documentElement.dataset.theme
})

describe("DiffCard", () => {
  it("updates an open read-only editor when the workbench theme changes", () => {
    render(<DiffCard diff={sampleDiffArtifact} />)
    fireEvent.click(screen.getByRole("button", { name: "展开 Diff" }))
    fireEvent.click(screen.getByRole("button", { name: "并排对比" }))
    expect(screen.getByTestId("monaco-diff-editor").getAttribute("data-theme")).toBe("vs")
    act(() => setTheme("dark"))
    expect(screen.getByTestId("monaco-diff-editor").getAttribute("data-theme")).toBe("vs-dark")
    act(() => setTheme("light"))
    expect(screen.getByTestId("monaco-diff-editor").getAttribute("data-theme")).toBe("vs")
  })
  it("shows an immediate patch and offers read-only Monaco inspection", () => {
    render(createElement(DiffCard, { diff: sampleDiffArtifact }))

    expect(screen.getByText("Git Diff")).toBeTruthy()
    expect(screen.getByText(/1 个文件变更/)).toBeTruthy()
    expect(screen.getByText(/\+2/)).toBeTruthy()
    expect(screen.getByText(/-1/)).toBeTruthy()
    expect(screen.getByTitle("apps/demo/src/App.tsx")).toBeTruthy()
    expect(screen.queryByTestId("monaco-diff-editor")).toBeNull()

    fireEvent.click(screen.getByRole("button", { name: "展开 Diff" }))
    expect(screen.getByLabelText("代码补丁").textContent).toContain("+      <h1>Welcome back</h1>")
    expect(screen.queryByTestId("monaco-diff-editor")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "并排对比" }))
    expect(screen.getByTestId("monaco-diff-editor")).toBeTruthy()
    expect(screen.getByText(/Welcome back/)).toBeTruthy()
    expect(screen.getByText(/Continue/)).toBeTruthy()
  })

  it("preserves header-like code inside a hunk and shows the real source line numbers", () => {
    const patch = [
      "diff --git a/example.txt b/example.txt", "--- a/example.txt", "+++ b/example.txt",
      "@@ -19,2 +20,2 @@", " keep", "---old code", "+++new code", "",
    ].join("\n")
    const [file] = parseUnifiedDiff(patch)
    expect(file.original).toBe("keep\n--old code\n")
    expect(file.modified).toBe("keep\n++new code\n")

    const quote = vi.fn()
    render(<CodeQuoteContext.Provider value={quote}>
      <DiffCard diff={{ ...sampleDiffArtifact, patchText: patch, changedFiles: ["example.txt"] }} />
    </CodeQuoteContext.Provider>)
    fireEvent.click(screen.getByRole("button", { name: "展开 Diff" }))
    const before = screen.getByText("---old code").parentElement
    const after = screen.getByText("+++new code").parentElement
    expect(before?.querySelector('[aria-label="旧文件第 20 行"]')?.textContent).toBe("20")
    expect(after?.querySelector('[aria-label="新文件第 21 行"]')?.textContent).toBe("21")
    fireEvent.click(screen.getByRole("button", { name: "引用新文件第 21 行" }))
    expect(quote).toHaveBeenCalledWith({
      artifactId: sampleDiffArtifact.artifactId, path: "example.txt", text: "新文件第 21 行\n++new code",
    })
  })

  it("collects line review notes as one explicit, version-bound conversation draft", async () => {
    const quote = vi.fn()
    const element = (diff = sampleDiffArtifact) => <CodeQuoteContext.Provider value={quote}><DiffCard diff={diff} /></CodeQuoteContext.Provider>
    const view = render(element())
    fireEvent.click(screen.getByRole("button", { name: "展开 Diff" }))
    for (const [line, note] of [[4, "Check headline wording"], [5, "Keep the old button text"]]) {
      fireEvent.click(await screen.findByRole("button", { name: `评注新文件第 ${line} 行` }))
      fireEvent.change(screen.getByRole("textbox", { name: "评注意见" }), { target: { value: note } })
      fireEvent.click(screen.getByRole("button", { name: "保存评注" }))
    }
    expect(quote).not.toHaveBeenCalled()
    const draft = screen.getByRole("button", { name: "把 2 条评注带入对话" })
    fireEvent.click(draft)
    expect(quote).toHaveBeenCalledTimes(1)
    expect(quote).toHaveBeenCalledWith(expect.objectContaining({
      artifactId: sampleDiffArtifact.artifactId, path: "apps/demo/src/App.tsx",
      text: expect.stringMatching(/新文件第 4 行[\s\S]*Check headline wording[\s\S]*新文件第 5 行[\s\S]*Keep the old button text/),
    }))
    view.rerender(element({ ...sampleDiffArtifact, patchText: sampleDiffArtifact.patchText.replace("Welcome back", "New revision") }))
    expect(screen.getByText(/Diff 已更新/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: /带入对话/ })).toBeNull()
    expect(quote).toHaveBeenCalledTimes(1)
  })

})

describe("Diff review drafts across a browser reload", () => {
  beforeEach(() => {
    vi.stubGlobal("crypto", webcrypto)
    vi.stubGlobal("TextEncoder", NodeTextEncoder)
  })
  function mount(diff = sampleDiffArtifact, quote = vi.fn()) {
    const view = render(<CodeQuoteContext.Provider value={quote}>
      <DiffCard diff={diff} initiallyExpanded />
    </CodeQuoteContext.Provider>)
    return { ...view, quote }
  }

  function saveReviewDraft() {
    fireEvent.click(screen.getByRole("button", { name: "评注新文件第 4 行" }))
    fireEvent.change(screen.getByRole("textbox", { name: "评注意见" }), { target: { value: "Retain this review note" } })
    fireEvent.click(screen.getByRole("button", { name: "保存评注" }))
  }

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("restores saved notes after remount and never sends them automatically", async () => {
    const first = mount()
    await waitFor(() => expect(screen.getByRole("button", { name: "评注新文件第 4 行" })).not.toHaveProperty("disabled", true))
    saveReviewDraft()
    expect(screen.getByText(/评注保存在当前标签页/)).toBeTruthy()
    first.unmount()
    const second = mount()
    await screen.findByText(/Retain this review note/)
    const draft = screen.getByRole("button", { name: /带入对话/ })
    expect(second.quote).not.toHaveBeenCalled()
    fireEvent.click(draft)
    expect(second.quote).toHaveBeenCalledWith(expect.objectContaining({ text: expect.stringContaining("Retain this review note") }))
    fireEvent.click(screen.getByRole("button", { name: "删除" }))
    second.unmount()
    mount()
    await waitFor(() => expect(screen.getByRole("button", { name: "评注新文件第 4 行" })).not.toHaveProperty("disabled", true))
    expect(screen.queryByText(/Retain this review note/)).toBeNull()
  })

  it("keeps the in-page draft when browser storage is unavailable", async () => {
    const view = mount()
    await screen.findByRole("button", { name: "评注新文件第 4 行" })
    const storage = vi.spyOn(Storage.prototype, "setItem").mockImplementationOnce(() => {
      throw new DOMException("Synthetic quota failure", "QuotaExceededError")
    })
    try {
      saveReviewDraft()
      expect(screen.getByText(/刷新会丢失当前修改/)).toBeTruthy()
      fireEvent.click(screen.getByRole("button", { name: /带入对话/ }))
      expect(view.quote).toHaveBeenCalledWith(expect.objectContaining({ text: expect.stringContaining("Retain this review note") }))
    } finally {
      storage.mockRestore()
    }
  })

  it("never restores old notes for another run or a revised patch", async () => {
    const first = mount()
    await waitFor(() => expect(screen.getByRole("button", { name: "评注新文件第 4 行" })).not.toHaveProperty("disabled", true))
    saveReviewDraft()
    expect(screen.getByText(/评注保存在当前标签页/)).toBeTruthy()
    first.unmount()
    const changedRun = mount({ ...sampleDiffArtifact, taskRunId: "other-run" })
    await waitFor(() => expect(screen.getByRole("button", { name: "评注新文件第 4 行" })).not.toHaveProperty("disabled", true))
    expect(screen.queryByText(/Retain this review note/)).toBeNull()
    changedRun.unmount()
    mount({ ...sampleDiffArtifact, patchText: sampleDiffArtifact.patchText.replace("Welcome back", "Updated") })
    await waitFor(() => expect(screen.getByRole("button", { name: "评注新文件第 4 行" })).not.toHaveProperty("disabled", true))
    expect(screen.queryByText(/Retain this review note/)).toBeNull()
  })
})
