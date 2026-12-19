"use client"
import Link from "next/link"
import type { ReactNode } from "react"
import { ArrowLeft, Bot, Menu, PanelRight, Check, Circle, CircleDot, Columns2, Workflow } from "lucide-react"
import { cn } from "@/lib/utils"
import type { WorkbenchStage } from "./session-workbench-state"
import { WorkspaceTabs, type useWorkspacePanes } from "./workspace-panes"
import { ThemeToggle } from "./theme-toggle"
export function WorkspaceHeader({ activity, rooms, conversationMode, healthSlot, onModeChange, selectedSessionTitle, taskCount, stages, panes, artifactCount, onToggleSidebar, onToggleInspector, onReviewDiff }: {
  rooms?: ReactNode
  activity?: ReactNode; conversationMode: "direct" | "group"; healthSlot?: ReactNode; onModeChange: (mode: "direct" | "group") => void
  selectedSessionTitle: string; taskCount: number; stages: WorkbenchStage[]; panes: ReturnType<typeof useWorkspacePanes>
  artifactCount: number; onToggleSidebar: () => void; onToggleInspector: () => void; onReviewDiff?: () => void
}) {
  return <header
    className="shrink-0 border-b border-[var(--border)] bg-white px-5 pt-4"
    data-region="top-header"
  >
    <div className="flex items-center justify-between gap-3 max-sm:flex-wrap max-sm:gap-1">
      <div className="flex min-w-0 items-center gap-2">
        <button
          aria-label="切换会话列表"
          className="rounded-lg p-2 lg:hidden"
          onClick={onToggleSidebar}
        >
          <Menu size={18} />
        </button>
        <div className="min-w-0">
          <Link href="/" prefetch={false} aria-label="返回仓库工作区"
            className="inline-flex min-h-11 min-w-11 max-w-full items-center gap-1 rounded text-xs font-semibold text-[var(--text-muted)] hover:text-[var(--foreground)] focus-visible:outline focus-visible:outline-[var(--primary)] sm:min-h-8">
            <ArrowLeft size={13} aria-hidden="true" className="shrink-0" />
            <span className="whitespace-nowrap sm:hidden">返回</span>
            <span className="hidden truncate sm:inline">返回仓库工作区</span>
          </Link>
          <h2 className="mt-1 truncate text-lg font-semibold text-slate-900">{selectedSessionTitle}</h2>
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-2 max-sm:w-full max-sm:justify-between max-sm:gap-0">
        <div className="hidden xl:block">{healthSlot}</div>
        {activity}
        <ThemeToggle />
        <ConversationModeSwitch
          rooms={rooms}
          mode={conversationMode}
          onModeChange={onModeChange}
        />
        <button
          aria-label="切换成果面板"
          className="rounded-lg p-2 text-slate-500 hover:bg-slate-100"
          onClick={onToggleInspector}
        >
          <PanelRight size={17} />
        </button>
      </div>
    </div>
    <ol
      aria-label="交付进度"
      className="mt-4 flex gap-3 overflow-x-auto pb-2 text-[11px]"
    >
      {stages.map((stage) => <li
        key={stage.label}
        title={stage.detail}
        className={cn("flex shrink-0 items-center gap-1.5", stage.state === "ready" ? "text-emerald-700" : stage.state === "active" ? "text-blue-600" : stage.state === "failed" ? "text-red-600" : "text-slate-400")}
      >
        {stage.state === "ready" ? <Check size={12} /> : stage.state === "active" ? <CircleDot size={12} /> : <Circle size={12} />}
        {stage.label}
        <span className="sr-only">
          ：
          {stage.detail}
        </span>
      </li>)}
    </ol>
    <WorkspaceTabs controller={panes} tasks={taskCount} results={artifactCount}>
      {onReviewDiff && <button type="button" onClick={onReviewDiff}
        className="flex shrink-0 items-center gap-1.5 border-b-2 border-transparent py-3 text-xs font-semibold text-[var(--primary)]">
        <Columns2 size={14} aria-hidden="true" /> 审阅 Diff
      </button>}
    </WorkspaceTabs>
  </header>
}
export function ConversationModeSwitch({ mode, onModeChange, rooms }: { mode: "direct" | "group"; onModeChange: (mode: "direct" | "group") => void; rooms?: ReactNode }) {
  return <div role="group" aria-label="Bot 执行模式" className="flex rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] p-0.5">
    {([{ id: "direct", label: "单 Bot", icon: Bot }, { id: "group", label: "主控协作", icon: Workflow }] as const).map((item) => <button
      key={item.id}
      type="button"
      aria-label={item.label}
      title={item.label}
      aria-pressed={mode === item.id}
      onClick={() => onModeChange(item.id)}
      className={cn("flex min-h-9 min-w-9 items-center justify-center gap-1 rounded-md px-2 text-[11px] sm:min-h-8", mode === item.id ? "bg-[var(--surface)] font-semibold text-[var(--foreground)] shadow-sm" : "text-[var(--text-muted)]")}
    >
      <item.icon aria-hidden="true" size={14} />
      <span className="hidden sm:inline">{item.label}</span>
    </button>)}
    {rooms}
  </div>
}
