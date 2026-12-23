import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { CustomAgentEditor } from "./custom-agent-editor"
import type { AgentDirectoryEntry, TargetProject } from "@/lib/api"

const mocks = vi.hoisted(() => ({ save: vi.fn() }))
vi.mock("@/lib/api", async (original) => ({ ...await original<typeof import("@/lib/api")>(), saveCustomAgent: mocks.save }))
afterEach(() => { cleanup(); vi.clearAllMocks() })
const target = { targetId: "demo-frontend", name: "演示前端", requiresPlatformMode: false, allowedAgents: ["frontend", "qa", "review"] } as TargetProject

it("preserves a full Unicode prompt and prevents submission until it is valid", () => {
  render(<CustomAgentEditor backendUrl="http://api" workspaceId="workspace" targets={[target]} editing={null} onSaved={vi.fn()} onCancel={vi.fn()} />)
  const prompt = screen.getByLabelText("自定义 System Prompt", { exact: false })
  const save = screen.getByText("保存自定义 Agent")
  const full = "🧪".repeat(8000)
  expect(prompt.getAttribute("maxlength")).toBeNull()
  for (const value of [full + "字", "bad\0prompt", "\ud800"]) {
    fireEvent.change(prompt, { target: { value } })
    expect(prompt).toHaveProperty("value", value)
    expect(prompt.getAttribute("aria-invalid")).toBe("true")
    expect(save).toHaveProperty("disabled", true)
  }
  fireEvent.change(prompt, { target: { value: full } })
  expect(prompt).toHaveProperty("value", full)
  expect(save).toHaveProperty("disabled", false)
  expect(mocks.save).not.toHaveBeenCalled()
})

it("saves an actual custom profile and preserves edits until save succeeds", async () => {
  const saved = vi.fn().mockResolvedValue(undefined)
  mocks.save.mockResolvedValue({ id: "custom" })
  render(<CustomAgentEditor backendUrl="http://api" workspaceId="workspace" targets={[target]} editing={null} onSaved={saved} onCancel={vi.fn()} />)
  fireEvent.change(screen.getByLabelText("自定义名称"), { target: { value: "界面工程师" } })
  fireEvent.change(screen.getByLabelText("@ 别名"), { target: { value: "UI-Designer" } })
  fireEvent.change(screen.getByLabelText("自定义 System Prompt", { exact: false }), { target: { value: "请使用中文" } })
  fireEvent.click(screen.getByText("保存自定义 Agent"))
  await waitFor(() => expect(saved).toHaveBeenCalledOnce())
  expect(mocks.save).toHaveBeenCalledWith("http://api", "workspace", expect.objectContaining({ displayName: "界面工程师", mentionAlias: "ui-designer", toolPolicy: "codex_coding", systemPrompt: "请使用中文", supportedTargets: ["demo-frontend"] }), undefined)
})

it("loads the existing prompt, disables with the same identity, and restricts review tools", async () => {
  mocks.save.mockResolvedValue({ id: "same-id" })
  const editing = { id: "same-id", displayName: "审查助手", role: "review", mentionAlias: "read-review", providerId: "local-claude-code-cli", toolPolicy: "claude_read_only", supportedTargets: ["demo-frontend"], capabilityTags: ["code_review"], systemPrompt: "Read only", status: "available" } as AgentDirectoryEntry
  render(<CustomAgentEditor backendUrl="http://api" workspaceId="workspace" targets={[target]} editing={editing} onSaved={vi.fn()} onCancel={vi.fn()} />)
  expect((screen.getByLabelText("自定义 System Prompt", { exact: false }) as HTMLTextAreaElement).value).toBe("Read only")
  expect(screen.queryByText("Codex · 原生编码工具")).toBeNull()
  fireEvent.click(screen.getByLabelText("启用自定义 Agent"))
  fireEvent.click(screen.getByText("保存自定义 Agent"))
  await waitFor(() => expect(mocks.save).toHaveBeenCalledWith("http://api", "workspace", expect.objectContaining({ enabled: false, toolPolicy: "claude_read_only" }), "same-id"))
})

it("cancels without mutation and shows server rejection without reporting success", async () => {
  mocks.save.mockRejectedValue(new Error("Duplicate alias"))
  const cancel = vi.fn(), saved = vi.fn()
  render(<CustomAgentEditor backendUrl="http://api" workspaceId="workspace" targets={[target]} editing={null} onSaved={saved} onCancel={cancel} />)
  fireEvent.click(screen.getByText("取消自定义编辑"))
  expect(cancel).toHaveBeenCalledOnce(); expect(mocks.save).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText("自定义名称"), { target: { value: "My agent" } })
  fireEvent.change(screen.getByLabelText("@ 别名"), { target: { value: "my-agent" } })
  fireEvent.click(screen.getByText("保存自定义 Agent"))
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Duplicate alias")
  expect(saved).not.toHaveBeenCalled()
  expect((screen.getByLabelText("自定义名称") as HTMLInputElement).value).toBe("My agent")
})

it("saves a free duty and independent preferences across both coding targets", async () => {
  mocks.save.mockResolvedValue({ id: "both" })
  const backend = { ...target, targetId: "demo-backend", name: "演示后端", allowedAgents: ["backend", "qa", "review"] }
  render(<CustomAgentEditor backendUrl="http://api" workspaceId="workspace" targets={[target, backend]} editing={null} onSaved={vi.fn()} onCancel={vi.fn()} />)
  const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label, { exact: false }), { target: { value } })
  fill("自定义名称", "设计助手")
  fill("@ 别名", "both")
  fill("自定义职责", "体验设计师")
  fill("执行 CLI", "claude_file_edit")
  fill("模型 ID", "sonnet")
  fill("推理强度", "high")
  fill("Bot 独立记忆", "偏好暖色")
  fireEvent.click(screen.getByLabelText("演示后端"))
  fireEvent.click(screen.getByText("保存自定义 Agent"))
  await waitFor(() => expect(mocks.save).toHaveBeenCalledWith("http://api", "workspace", expect.objectContaining({
    role: "auto", toolPolicy: "claude_file_edit", supportedTargets: ["demo-frontend", "demo-backend"],
    botSettings: { duty: "体验设计师", model: "sonnet", effort: "high", memory: "偏好暖色" },
  }), undefined))
})
