import { controlledRequest, responseErrorMessage } from "./api-core"

export type Speaker = { id: string; alias: string; name: string; adapter: "codex" | "claude_code"
  role: string; duty: string; launch: { model?: string; effort?: string } }
export type Suggestion = { botId: string; alias: string; text: string }
export type Discussion = {
  thread?: { threadId: string }
  id: string; status: string; reason: string; members: Speaker[]; nextId?: string
  question?: string; maxTurns: number; calls: { botId: string; status: string }[]
}
export async function roomRequest<T>(url: string, method = "GET", data?: unknown): Promise<T> {
  const response = await controlledRequest(fetch, url, data ? {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  } : {})
  if (!response.ok) throw new Error(await responseErrorMessage(response, "群聊操作失败，请刷新重试。"))
  return response.json()
}

export function provider(adapter?: string) {
  return adapter === "codex" ? "Codex" : adapter === "claude_code" ? "Claude Code" : "未知"
}
