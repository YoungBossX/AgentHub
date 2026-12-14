import { RemoteMobile } from "@/components/remote-mobile"
import { OperatorTools } from "@/components/operator-tools"
import { AutomationCenter } from "@/components/automation-center"
import Link from "next/link"
import { settingsChatHref, type SettingsPageProps } from "@/lib/settings-navigation"
import { ArrowLeft } from "lucide-react"

export default async function OtherSettingsPage({ searchParams }: SettingsPageProps) {
  const returnHref = settingsChatHref((await searchParams).session)
  return (
    <main className="h-screen overflow-y-auto bg-[var(--background)] px-5 py-6">
      <div className="mx-auto grid max-w-5xl gap-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-[11px] font-bold tracking-normal text-[var(--text-muted)]">
              AgentHub 设置
            </p>
            <h1 className="mt-1 text-2xl font-semibold text-slate-950">
              其他设置
            </h1>
          </div>
          <Link
            className="inline-flex items-center gap-2 rounded-md border border-[var(--border)] bg-white px-3 py-2 text-sm font-semibold text-slate-700 transition hover:border-[var(--primary-border)] hover:text-[var(--primary)]"
            href={returnHref}
          >
            <ArrowLeft aria-hidden="true" size={16} />
            返回聊天
          </Link>
        </header>

        <RemoteMobile backendUrl={process.env.BACKEND_URL ?? "http://127.0.0.1:8000"} />
        <OperatorTools backendUrl={process.env.BACKEND_URL ?? "http://127.0.0.1:8000"} />
        <AutomationCenter backendUrl={process.env.BACKEND_URL ?? "http://127.0.0.1:8000"} />
      </div>
    </main>
  )
}
