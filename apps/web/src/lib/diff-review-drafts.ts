export type DiffReviewNote = { path: string; anchor: string; body: string }

const STORAGE_KEY = "agenthub:diff-review-drafts:v1"
const MAX_DRAFTS = 16
const MAX_STORAGE_LENGTH = 480_000
export const MAX_DIFF_REVIEW_NOTES = 24

type Entry = { key: string; notes: DiffReviewNote[] }

export async function diffReviewKey(
  identity: string, patch: string,
): Promise<string | null> {
  if (patch.length > 2_000_000) return null
  try {
    const digest = await globalThis.crypto.subtle.digest(
      "SHA-256", new TextEncoder().encode(JSON.stringify([identity, patch])),
    )
    return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("")
  } catch {
    // HTTP origins other than localhost and restricted browsers may lack SubtleCrypto.
    return null
  }
}

function validNote(value: unknown): value is DiffReviewNote {
  if (!value || typeof value !== "object") return false
  const { path, anchor, body } = value as Partial<DiffReviewNote>
  return typeof path === "string" && path.length > 0 && path.length <= 640 &&
    typeof anchor === "string" && /^[旧新]文件第 \d{1,15} 行$/.test(anchor) &&
    typeof body === "string" && body.trim().length > 0 && body.length <= 400
}

function entries(): Entry[] {
  const raw = sessionStorage.getItem(STORAGE_KEY)
  if (!raw || raw.length > MAX_STORAGE_LENGTH) return []
  let decoded: unknown
  try { decoded = JSON.parse(raw) } catch { return [] }
  if (!Array.isArray(decoded)) return []
  return decoded.slice(-MAX_DRAFTS).filter((entry): entry is Entry =>
    Boolean(entry && typeof entry.key === "string" && /^[a-f0-9]{64}$/.test(entry.key) &&
      Array.isArray(entry.notes) && entry.notes.length <= MAX_DIFF_REVIEW_NOTES && entry.notes.every(validNote)),
  )
}

export function restoreDiffReview(key: string): DiffReviewNote[] {
  try { return entries().find((entry) => entry.key === key)?.notes ?? [] } catch { return [] }
}

export function saveDiffReview(key: string, notes: DiffReviewNote[]): boolean {
  if (notes.length > MAX_DIFF_REVIEW_NOTES || !notes.every(validNote)) return false
  try {
    const next = entries().filter((entry) => entry.key !== key)
    if (notes.length) next.push({ key, notes })
    let encoded = JSON.stringify(next.slice(-MAX_DRAFTS))
    while (encoded.length > MAX_STORAGE_LENGTH && next.length > 1) {
      next.shift()
      encoded = JSON.stringify(next.slice(-MAX_DRAFTS))
    }
    if (encoded.length > MAX_STORAGE_LENGTH) return false
    sessionStorage.setItem(STORAGE_KEY, encoded)
    return true
  } catch {
    return false
  }
}
