import { Braces, Check, Database, GitFork, LifeBuoy, ScanSearch, Sparkles } from "lucide-react"

import { cn } from "@/lib/utils"

const portraits = new Map([
  ["coding", { hue: 202, Mark: Braces }],
  ["orchestrator", { hue: 252, Mark: GitFork }],
  ["frontend", { hue: 166, Mark: Braces }],
  ["backend", { hue: 28, Mark: Database }],
  ["qa", { hue: 215, Mark: Check }],
  ["review", { hue: 337, Mark: ScanSearch }],
  ["fallback", { hue: 195, Mark: LifeBuoy }],
])

function hueFromId(id: string) {
  let hash = 0
  for (const character of id) hash = (Math.imul(hash, 31) + character.charCodeAt(0)) >>> 0
  return hash % 360
}

export function AgentAvatar({ role, customId, className }: { role?: string; customId?: string; className?: string }) {
  const portrait = role ? portraits.get(role) : undefined
  const Mark = portrait?.Mark ?? Sparkles
  const hue = customId ? hueFromId(customId) : portrait?.hue ?? 223
  const saturation = portrait || customId ? 70 : 16
  const plate = `hsl(${hue} ${saturation}% 92%)`
  const body = `hsl(${hue} ${saturation}% 67%)`
  const ink = `hsl(${hue} ${saturation}% 24%)`

  return (
    <svg data-agent-avatar="" aria-hidden="true" focusable="false" viewBox="0 0 32 32"
      className={cn("block size-8 shrink-0", className)}>
      <rect x=".5" y=".5" width="31" height="31" rx="10" fill={plate} stroke={body} />
      <path d="M7 15H5m19 0h2M15.5 9V6.5" stroke={ink} strokeWidth="1.6" strokeLinecap="round" />
      <circle cx="15.5" cy="5.5" r="1.6" fill={ink} />
      <path d="M6 17c0-5.3 3.7-8.2 9.5-8.2S25 11.7 25 17v2.2c0 4-3.5 6.5-9.5 6.5S6 23.2 6 19.2Z" fill={body} />
      <rect x="8.5" y="13" width="14" height="9.5" rx="4.75" fill={ink} />
      <path d="M12.3 16.5v1.8m6.4-1.8v1.8" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" />
      <circle cx="24.5" cy="24.5" r="6.1" fill="#fff" stroke={plate} strokeWidth="1.5" />
      <Mark x="20.35" y="20.35" size={8.3} color={ink} strokeWidth={2.5} aria-hidden="true" />
    </svg>
  )
}
