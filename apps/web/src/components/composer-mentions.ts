export function selectComposerMention(draft: string, alias: string, mode: "direct" | "group"): string {
  const mention = `@${alias}`
  if (mode === "group") {
    const prefix = draft.match(/^(?:@[A-Za-z][A-Za-z0-9_-]*(?:\s+|$))+/)?.[0] ?? ""
    if (prefix.toLowerCase().trim().split(/\s+/).includes(mention.toLowerCase())) return draft
    return `${prefix}${prefix && !/\s$/.test(prefix) ? " " : ""}${mention} ${draft.slice(prefix.length)}`
  }
  return `${mention} ${draft.replace(/^(?:@[A-Za-z][A-Za-z0-9_-]*(?:\s+|$))+/, "")}`
}
