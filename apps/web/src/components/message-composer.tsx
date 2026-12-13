"use client"

import { useCallback, useEffect, useId, useImperativeHandle, useLayoutEffect, useRef, useState, type Ref, type FormEvent, type ReactNode } from "react"
import { ArrowDown, ArrowUp, ChevronRight, FileText, MessageSquare, Paperclip, Send, X } from "lucide-react"
import { useCompactInput } from "./use-workbench-viewport"
import type { DraftAttachment } from "./use-message-attachments"
import { attachmentReadLabel } from "./message-attachments"
import { FileName } from "./file-name"

import { Button } from "@/components/ui/button"
import type { ArtifactPanelItem } from "@/components/preview-card"
import type { ChatMessage } from "@/lib/api"

export type ComposerContextItem = {
  artifact?: ArtifactPanelItem
  id: string
  kind: "artifact" | "deployment" | "message" | "note" | "selected_text"
  message?: ChatMessage
  selectedText?: string
  metadata?: { path: string; source: "editor_draft" }
  summary?: string
  title: string
}

type MessageComposerProps = {
  placeholder?: string
  skillSelector?: ReactNode
  attachments?: DraftAttachment[]
  attachmentsBlocked?: boolean
  onAttach?: (files: File[]) => void
  onRemoveAttachment?: (key: string) => void
  inputRef?: Ref<HTMLTextAreaElement>
  contextItems: ComposerContextItem[]
  draft: string
  isPending: boolean
  onClearContext: () => void
  onDraftChange: (value: string) => void
  onMoveContextItem: (id: string, direction: "up" | "down") => void
  onRemoveContextItem: (id: string) => void
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
}

export function MessageComposer({
  placeholder = "给 Agent 发消息，输入 @ 选择角色…",
  skillSelector,
  attachments = [],
  attachmentsBlocked = false,
  onAttach,
  onRemoveAttachment,
  inputRef,
  contextItems,
  draft,
  isPending,
  onClearContext,
  onDraftChange,
  onMoveContextItem,
  onRemoveContextItem,
  onSubmit,
}: MessageComposerProps) {
  const hasContext = contextItems.length > 0
  const fileInput = useRef<HTMLInputElement>(null)
  const textarea = useRef<HTMLTextAreaElement>(null)
  const composition = useRef({ active: false, endedAt: -Infinity })
  const [attachmentNotice, setAttachmentNotice] = useState("")
  const compactInput = useCompactInput()
  const [referencesExpanded, setReferencesExpanded] = useState(false)
  const referencesId = useId()
  const referencesOpen = !compactInput || referencesExpanded
  useImperativeHandle(inputRef, () => textarea.current!, [])
  const resizeInput = useCallback(() => {
    const node = textarea.current
    if (!node) return
    node.style.height = "0px"
    node.style.height = `${node.scrollHeight}px`
  }, [])
  useLayoutEffect(resizeInput, [draft, resizeInput])
  useEffect(() => {
    const node = textarea.current
    if (!node) return
    let width = node.clientWidth
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(([entry]) => {
      if (!entry || entry.contentRect.width === width) return
      width = entry.contentRect.width
      resizeInput()
    })
    observer?.observe(node)
    window.addEventListener("resize", resizeInput)
    let active = true
    document.fonts?.ready.then(() => { if (active) resizeInput() })
    return () => {
      active = false
      observer?.disconnect()
      window.removeEventListener("resize", resizeInput)
    }
  }, [resizeInput])

  return (
    <div className="composer-stack mx-auto flex min-h-0 min-w-0 w-full max-w-3xl flex-col gap-2" data-compact={compactInput} data-references-open={referencesOpen}>
      {skillSelector || attachments.length > 0 || hasContext ? <div className="composer-references disclosure flex min-h-0 flex-col gap-2" data-open={referencesOpen}>
      {compactInput ? <button type="button" aria-label="上下文与附件" aria-expanded={referencesOpen} aria-controls={referencesId}
        className="disclosure-trigger composer-reference-toggle shrink-0 rounded-lg px-2 text-sm"
        onClick={() => setReferencesExpanded(open => !open)}>
        <ChevronRight aria-hidden="true" size={14} className="disclosure-chevron" />
        <span>上下文与附件</span>
        <span className="ml-auto text-xs text-[var(--muted-foreground)]">{contextItems.length} 引用，{attachments.length} 附件</span>
        {attachmentsBlocked ? <span role="status" className="text-xs text-[var(--status-warning)]">附件{attachments.some(item => item.state === "error") ? "需处理" : "处理中"}</span> : null}
      </button> : null}
      <div id={referencesId} className="disclosure-grid min-h-0" inert={!referencesOpen} aria-hidden={!referencesOpen}>
      <div className="disclosure-clip composer-reference-clip"><div className="disclosure-content grid gap-2">
      {skillSelector}
      {attachments.length ? <ul className="chat-outline composer-attachments grid max-h-44 gap-1 overflow-y-auto bg-[var(--surface)]" aria-label="待发送附件">
        {attachments.map((item) => <li key={item.key} className="flex min-w-0 items-start gap-2 rounded-lg bg-[var(--surface-muted)] p-2 text-xs">
          <FileText size={15} className="shrink-0 text-[var(--primary)]" />
          <div className="min-w-0 flex-1"><p className="font-medium"><FileName path={item.filename} /></p><p role={item.state === "error" ? "alert" : "status"} className="mt-1 text-[10px] text-[var(--muted-foreground)]">{item.state === "uploading" ? "正在上传并校验…" : item.state === "removing" ? "正在移除…" : item.error ?? (item.attachment ? attachmentReadLabel(item.attachment) : "上传失败")}</p></div>
          <button type="button" aria-label={`移除附件 ${item.filename}`} disabled={isPending || item.state === "uploading" || item.state === "removing"} onClick={() => onRemoveAttachment?.(item.key)} className="rounded p-1 disabled:opacity-30"><X size={14} /></button>
        </li>)}
      </ul> : null}
      {hasContext ? (
        <div className="chat-outline composer-context grid gap-2 bg-white text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-[var(--primary)]">待发送上下文</span>
            <button
              aria-label="清除上下文"
              className="inline-flex h-7 items-center gap-1 rounded-full bg-slate-100 px-2.5 font-semibold text-slate-600 transition hover:bg-slate-200"
              onClick={onClearContext}
              type="button"
            >
              <X aria-hidden="true" size={13} />
              清除
            </button>
          </div>
          <ol className="grid gap-2">
            {contextItems.map((item, index) => (
              <li
                className="flex min-w-0 items-start gap-2 rounded-lg bg-[var(--surface-muted)] px-2.5 py-2"
                key={item.id}
              >
                {item.kind === "message" ? (
                  <MessageSquare
                    aria-hidden="true"
                    className="mt-0.5 shrink-0 text-[var(--primary)]"
                    size={14}
                  />
                ) : (
                  <FileText
                    aria-hidden="true"
                    className="mt-0.5 shrink-0 text-[var(--primary)]"
                    size={14}
                  />
                )}
                <div className="min-w-0 flex-1">
                  <p className="truncate font-semibold text-slate-700">
                    {contextItemLabel(item)}
                  </p>
                  {item.summary ? (
                    <p className="mt-1 line-clamp-2 text-[var(--muted-foreground)]">
                      {item.summary}
                    </p>
                  ) : null}
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  <button
                    aria-label={`上移上下文 ${item.title}`}
                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-600 transition hover:bg-slate-50 disabled:opacity-40"
                    disabled={index === 0}
                    onClick={() => onMoveContextItem(item.id, "up")}
                    type="button"
                  >
                    <ArrowUp aria-hidden="true" size={13} />
                  </button>
                  <button
                    aria-label={`下移上下文 ${item.title}`}
                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-600 transition hover:bg-slate-50 disabled:opacity-40"
                    disabled={index === contextItems.length - 1}
                    onClick={() => onMoveContextItem(item.id, "down")}
                    type="button"
                  >
                    <ArrowDown aria-hidden="true" size={13} />
                  </button>
                  <button
                    aria-label={`移除上下文 ${item.title}`}
                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-600 transition hover:bg-slate-50"
                    onClick={() => onRemoveContextItem(item.id)}
                    type="button"
                  >
                    <X aria-hidden="true" size={13} />
                  </button>
                </div>
              </li>
            ))}
          </ol>
        </div>
      ) : null}
      </div></div></div></div> : null}
      <form
        className="composer-surface"
        style={{ padding: "6px 8px", borderRadius: 14, background: "var(--surface)", border: "1px solid var(--border-strong)" }}
        data-region="composer"
        onSubmit={onSubmit}
      >
        <div className="flex min-w-0 items-end gap-1 sm:gap-2" data-region="composer-input-row">
            {onAttach ? <>
              <input ref={fileInput} aria-label="选择附件" type="file" multiple hidden disabled={isPending} accept=".txt,.md,.markdown,.csv,.tsv,.json,.jsonl,.yaml,.yml,.xml,.py,.js,.jsx,.ts,.tsx,.css,.html,.sql,.java,.go,.rs,.c,.cpp,.h,.log,.pdf,.png,.jpg,.jpeg,.webp" onChange={(event) => { const files = Array.from(event.target.files ?? []); const available = Math.max(0, 4 - attachments.length); setAttachmentNotice(files.length > available ? `每条消息最多 4 个附件，本次仅添加前 ${available} 个。` : ""); onAttach(files); event.target.value = "" }} />
              <button type="button" aria-label="添加附件" title="最多 4 个附件，每个不超过 8 MiB；文本不超过 512 KiB" disabled={isPending || attachments.length >= 4} onClick={() => fileInput.current?.click()} className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-[var(--text-muted)] hover:bg-[var(--surface-raised)] disabled:opacity-30"><Paperclip size={17} aria-hidden="true" /></button>
            </> : null}
          <textarea
            ref={textarea}
            aria-label="消息"
            rows={1}
            className="block w-0 min-w-0 flex-1 resize-none bg-transparent text-sm leading-6 outline-none placeholder:text-[var(--text-muted)]"
            style={{ minHeight: 44, padding: "10px 2px" }}
            onCompositionStart={() => { composition.current.active = true }}
            onCompositionEnd={() => { composition.current = { active: false, endedAt: Date.now() } }}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || event.shiftKey) return
              if (composition.current.active || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return
              event.preventDefault()
              if (Date.now() - composition.current.endedAt < 500) return
              if (!isPending && !attachmentsBlocked && draft.trim()) event.currentTarget.form?.requestSubmit()
            }}
            onChange={(event) => onDraftChange(event.target.value)}
            placeholder={placeholder}
            value={draft}
          />
          <Button aria-label="发送" title="发送（Enter）" className="h-11 min-w-11 shrink-0 gap-1.5 rounded-lg px-2 sm:px-3"
            disabled={isPending || attachmentsBlocked || draft.trim().length === 0} type="submit">
            <Send aria-hidden="true" size={17} />
            <span className="hidden sm:inline">发送</span>
          </Button>
        </div>
      </form>
      {attachmentNotice ? <p role="status" className="text-xs text-[var(--muted-foreground)]">{attachmentNotice}</p> : null}
    </div>
  )
}

export function contextItemFromArtifact(artifact: ArtifactPanelItem): ComposerContextItem {
  const latestVersion =
    artifact.kind === "workbench"
      ? (
          artifact.artifact.versions.find(
            (version) => version.version === artifact.artifact.version,
          ) ?? artifact.artifact.versions[artifact.artifact.versions.length - 1]
        )
      : null
  return {
    artifact,
    id: artifact.id,
    kind: artifact.kind === "deployment" ? "deployment" : "artifact",
    summary:
      latestVersion?.summary ||
      artifact.taskTitle ||
      artifact.artifact.title ||
      artifactContextLabel(artifact),
    title: artifact.artifact.title,
  }
}

export function contextItemFromMessage(message: ChatMessage): ComposerContextItem {
  return {
    id: `message:${message.id}`,
    kind: "message",
    message,
    summary: message.contentMd,
    title: senderLabel(message.senderType),
  }
}

export function contextItemFromCode(artifact: ArtifactPanelItem, path: string, text: string): ComposerContextItem {
  return {
    artifact,
    id: `code:${crypto.randomUUID()}`,
    kind: "selected_text",
    selectedText: text,
    metadata: { path, source: "editor_draft" },
    title: `选中代码 · ${path}`,
    summary: `编辑器草稿片段（未自动应用）\n${text}`,
  }
}

export function buildComposerMessageContext(
  contextItems: ComposerContextItem[],
): Record<string, unknown> {
  const context: Record<string, unknown> = {}
  if (contextItems.length > 0) {
    context.contextItems = contextItems.map((item) => contextPayloadItem(item))
  }
  const firstArtifactItem = contextItems.find((item) => item.artifact)
  const firstArtifact = firstArtifactItem?.artifact ?? null
  if (firstArtifact) {
    const latestVersion = latestArtifactVersion(firstArtifact)
    context.selectedArtifactId = firstArtifact.artifact.artifactId
    context.selectedArtifactVersionId = latestVersion?.id ?? null
    if (firstArtifactItem?.selectedText) context.selectedText = firstArtifactItem.selectedText
    context.selectedArtifact = {
      artifactId: firstArtifact.artifact.artifactId,
      kind: firstArtifact.kind,
      safeSummary:
        latestVersion?.summary || firstArtifact.taskTitle || firstArtifact.artifact.title,
      title: firstArtifact.artifact.title,
      type: firstArtifact.artifact.artifactType,
      versionId: latestVersion?.id ?? null,
    }
  }
  const firstMessage = contextItems.find((item) => item.message)?.message ?? null
  if (firstMessage) {
    context.quotedMessage = {
      contentMd: firstMessage.contentMd,
      messageId: firstMessage.id,
      senderType: firstMessage.senderType,
    }
  }
  return context
}

function contextPayloadItem(item: ComposerContextItem) {
  if (item.artifact) {
    const latestVersion = latestArtifactVersion(item.artifact)
    return {
      artifactId: item.artifact.artifact.artifactId,
      artifactVersionId: latestVersion?.id ?? null,
      id: item.id,
      kind: item.kind,
      selectedText: item.selectedText ?? null,
      ...(item.metadata ? { metadata: item.metadata } : {}),
      summary: item.summary,
      title: item.title,
      type: item.artifact.artifact.artifactType,
    }
  }
  if (item.message) {
    return {
      id: item.id,
      kind: "message",
      messageId: item.message.id,
      summary: item.message.contentMd,
      title: senderLabel(item.message.senderType),
    }
  }
  return {
    id: item.id,
    kind: item.kind,
    summary: item.summary,
    title: item.title,
  }
}

function latestArtifactVersion(item: ArtifactPanelItem) {
  if (item.kind !== "workbench") {
    return null
  }
  return (
    item.artifact.versions.find((version) => version.version === item.artifact.version) ??
    item.artifact.versions[item.artifact.versions.length - 1] ??
    null
  )
}

function contextItemLabel(item: ComposerContextItem) {
  if (item.kind === "selected_text") return item.title
  if (item.kind === "message" && item.message) {
    return `引用消息 · ${senderLabel(item.message.senderType)}`
  }
  if (item.artifact) {
    return `${artifactContextLabel(item.artifact)} · ${item.artifact.taskTitle} · run ${item.artifact.taskRunId.slice(0, 8)}`
  }
  return item.title
}

function artifactContextLabel(item: ArtifactPanelItem) {
  const labels: Record<ArtifactPanelItem["kind"], string> = {
    deployment: "部署产物",
    diff: "Diff 产物",
    preview: "预览产物",
    review: "评审产物",
    workbench: "工作台产物",
  }
  return labels[item.kind]
}

function senderLabel(senderType: string) {
  if (senderType === "user") {
    return "用户"
  }
  if (senderType === "orchestrator") {
    return "orchestrator"
  }
  if (senderType === "agent") {
    return "Agent"
  }
  return senderType
}
