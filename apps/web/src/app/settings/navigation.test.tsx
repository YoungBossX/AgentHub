import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import AgentsPage from "./agents/page"
import ContactsPage from "./contacts/page"
import RuntimePage from "./runtime/page"
import OtherPage from "./other/page"
import { workspaceSettingsHref } from "@/lib/settings-navigation"

vi.mock("@/lib/api", () => ({ getDemoWorkspace: vi.fn(async () => null) }))
vi.mock("@/components/agent-directory-settings-page-client", () => ({ AgentDirectorySettingsPageClient: () => null }))
vi.mock("@/components/contact-settings-page-client", () => ({ ContactSettingsPageClient: () => null }))
vi.mock("@/components/runtime-settings-page-client", () => ({ RuntimeSettingsPageClient: () => null }))
afterEach(cleanup)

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
