export const SYSTEM_PROMPT_LIMIT = 8000

export function systemPromptError(text?: string | null): string | null {
  if (!text) return null
  if (text.includes("\0") || /[\uD800-\uDFFF]/u.test(text)) {
    return "提示词中有无效字符，请移除后重试。"
  }
  // The API counts Unicode code points. HTML maxlength counts UTF-16 code units.
  if (text.length > SYSTEM_PROMPT_LIMIT && (
    text.length > 2 * SYSTEM_PROMPT_LIMIT || Array.from(text).length > SYSTEM_PROMPT_LIMIT
  )) {
    return "提示词最多 " + SYSTEM_PROMPT_LIMIT + " 个字符，请精简后重试。"
  }
  return null
}
