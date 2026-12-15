import type { CodeEditOperation } from "./api"
import { apiUrl, controlledRequest, responseErrorMessage } from "./api-core"

export type Entry = { path: string; bytes: number; tracked: boolean; targetId: string; editable: boolean }
export type FileIndex = { head: string; branch: string | null; files: Entry[]; sources: Record<string, string> }
export type Source = { head: string; path: string; content: string; sha256: string; staticPreview?: string }
export type FileAction = "create" | "edit" | "copy" | "move" | "delete"
export type FileProposal = {
  action: FileAction; operationId: string; sourceArtifactId: string; head: string; path: string
  sha256?: string; content?: string; destination?: string
}
export type Location = { backendUrl: string; sessionId: string }

async function request<T>({ backendUrl, sessionId }: Location, body: unknown, suffix = "", signal?: AbortSignal) {
  const route = "/sessions/" + encodeURIComponent(sessionId) + "/files" + suffix
  const response = await controlledRequest(fetch, apiUrl(backendUrl, route), {
    method: "POST", cache: "no-store", signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  })
  if (!response.ok) throw new Error(await responseErrorMessage(response, "文件请求失败，请核对当前会话和文件范围。"))
  return await response.json() as T
}

export const listFiles = (location: Location, signal?: AbortSignal) => request<FileIndex>(location, {}, "", signal)
export const readFile = (location: Location, path: string, signal?: AbortSignal) =>
  request<Source>(location, { path }, "", signal)
export const prepareFile = (location: Location, body: FileProposal) => request<CodeEditOperation>(location, body, "/prepare")
