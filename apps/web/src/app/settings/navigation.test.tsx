import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import AgentsPage from "./agents/page"
import ContactsPage from "./contacts/page"
import RuntimePage from "./runtime/page"
import OtherPage from "./other/page"
import { workspaceSettingsHref } from "@/lib/settings-navigation"

vi.mock("@/lib/api", () => ({
  getDemoWorkspace: async () => ({ id: "workspace" }),
  getWorkspaceAgentDirectory: async () => ({ entries: [] }),
  listWorkspaceTargets: async () => [],
  listWorkspaceAgents: async () => [],
  generateAgentConfiguration: async () => { throw new Error("Planner unavailable") },
}))
vi.mock("@/components/skill-settings", () => ({ SkillSettings: () => null }))
vi.mock("@/components/mcp-settings", () => ({ McpSettings: () => null }))
vi.mock("@/components/contact-settings-page-client", () => ({ ContactSettingsPageClient: () => null }))
vi.mock("@/components/runtime-settings-page-client", () => ({ RuntimeSettingsPageClient: () => null }))
afterEach(() => { cleanup(); sessionStorage.clear() })

it.each([
  { session: "chat/1&2#3", query: "?session=chat%2F1%262%233" },
  { session: undefined, query: "" },
  { session: ["first", "second"], query: "" },
])("keeps the chat origin through Agent creation failure and runtime settings: $session", async ({ session, query }) => {
  const agents = render(await AgentsPage({ searchParams: Promise.resolve({ session }) }))
  fireEvent.click(screen.getByText("打开创建对话"))
  fireEvent.change(screen.getByLabelText("描述你想创建的 Agent"), { target: { value: "评审助手" } })
  fireEvent.click(screen.getByText("生成配置草稿"))
  const link = await screen.findByRole<HTMLAnchorElement>("link", { name: "检查运行设置" })
  expect(link.getAttribute("href")).toBe(`/settings/runtime${query}`)

  const params = new URL(link.href).searchParams
  agents.unmount()
  render(await RuntimePage({ searchParams: Promise.resolve({ session: params.get("session") ?? undefined }) }))
  expect(screen.getByRole("link", { name: "返回聊天" }).getAttribute("href")).toBe(`/${query}`)
})

it.each([["agents", AgentsPage], ["contacts", ContactsPage], ["runtime", RuntimePage], ["other", OtherPage]] as const)("%s returns to the originating chat after reload", async (_name, Page) => {
  render(await Page({ searchParams: Promise.resolve({ session: "chat/1?x=y" }) }))
  expect(screen.getByRole("link", { name: "返回聊天" }).getAttribute("href")).toBe("/?session=chat%2F1%3Fx%3Dy")
})

it("uses the workspace entry point for a direct visit or duplicate query values", async () => {
  render(await OtherPage({ searchParams: Promise.resolve({ session: ["first", "second"] }) }))
  expect(screen.getByRole("link", { name: "返回聊天" }).getAttribute("href")).toBe("/")
})

it("carries escaped session IDs before the Agent creation anchor", () => {
  expect(workspaceSettingsHref("/settings/agents#create-agent", "s&2")).toBe("/settings/agents?session=s%262#create-agent")
  expect(workspaceSettingsHref("/settings/agents#create-agent", null)).toBe("/settings/agents#create-agent")
})
