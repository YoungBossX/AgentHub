export type SettingsPageProps = {
  searchParams: Promise<{ session?: string | string[] }>
}

export function workspaceSettingsHref(path: `/settings/${string}`, sessionId: string | null): string {
  if (!sessionId) return path
  const [pathname, anchor] = path.split("#", 2)
  return `${pathname}?session=${encodeURIComponent(sessionId)}${anchor ? `#${anchor}` : ""}`
}

export function settingsChatHref(sessionId: string | string[] | null | undefined): string {
  return typeof sessionId === "string" && sessionId ? `/?session=${encodeURIComponent(sessionId)}` : "/"
}
