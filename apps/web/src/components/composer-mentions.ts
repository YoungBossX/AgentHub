export function clearComposerRecipients(draft: string): string {
  return draft.replace(/^\s*(?:@[A-Za-z][A-Za-z0-9_-]*(?:\s+|$))+/, "")
}

export function selectComposerMention(draft: string, alias: string, mode: "direct" | "group"): string {
  const mention = `@${alias}`
  if (mode === "group") {
    const prefix = draft.match(/^(?:@[A-Za-z][A-Za-z0-9_-]*(?:\s+|$))+/)?.[0] ?? ""
    if (prefix.toLowerCase().trim().split(/\s+/).includes(mention.toLowerCase())) return draft
    return `${prefix}${prefix && !/\s$/.test(prefix) ? " " : ""}${mention} ${draft.slice(prefix.length)}`
  }
  return `${mention} ${clearComposerRecipients(draft)}`
}
