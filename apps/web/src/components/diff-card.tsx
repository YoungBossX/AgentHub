"use client"

import { ChevronDown, ChevronUp, FileCode2 } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { LocalDiffEditor } from "./local-diff-editor"
import { UserCodeEditor } from "./user-code-editor"
import { FileName } from "./file-name"
import { MAX_QUOTED_CODE_CHARS, useCodeQuote } from "./code-quote-context"

import { Button } from "./ui/button"
import type { DiffArtifact } from "@/lib/api"
import { diffReviewKey, MAX_DIFF_REVIEW_NOTES, restoreDiffReview, saveDiffReview, type DiffReviewNote } from "@/lib/diff-review-drafts"
import { cn } from "@/lib/utils"
import { useTheme } from "./theme-toggle"

type DiffCardProps = {
  diff: DiffArtifact
  initiallyExpanded?: boolean
}

type ParsedFileDiff = {
  path: string
  original: string
  modified: string
  rows: PatchRow[]
}

type ReviewVersion = { identity: string; patch: string; key: string | null }
type ReviewDraft = { version: ReviewVersion; notes: DiffReviewNote[]; editing?: DiffReviewNote; storageFailed?: boolean }

export function DiffCard({ diff, initiallyExpanded = false }: DiffCardProps) {
  const theme = useTheme()
  const [expanded, setExpanded] = useState(initiallyExpanded)
  const [review, setReview] = useState<ReviewDraft | null>(null)
  const quote = useCodeQuote()
  const [sideBySide, setSideBySide] = useState(false)
  const parsedFiles = useMemo(() => parseUnifiedDiff(diff.patchText), [diff.patchText])
  const [selectedPath, setSelectedPath] = useState(diff.changedFiles[0] ?? "")
  const selectedFile =
    parsedFiles.find((file) => file.path === selectedPath) ?? parsedFiles[0] ?? null
  const filesChanged = diff.stats.filesChanged || diff.changedFiles.length
  const identity = JSON.stringify([diff.id, diff.artifactId, diff.taskRunId, diff.baseRef, diff.headRef])
  const [version, setVersion] = useState<ReviewVersion | null>(null)
  const ready = version?.identity === identity && version.patch === diff.patchText
  const stale = Boolean(review && (review.version.identity !== identity || review.version.patch !== diff.patchText))
  const canReview = Boolean(quote && ready && !stale)
  const reviewEnabled = Boolean(quote)
  const patch = diff.patchText

  useEffect(() => {
    if (!expanded || !reviewEnabled) return
    let active = true
    void diffReviewKey(identity, patch).then((key) => {
      if (!active) return
      const loaded = { identity, patch, key }
      const notes = key ? restoreDiffReview(key) : []
      setVersion(loaded)
      if (notes.length > 0) setReview((prior) => prior ?? { version: loaded, notes })
    })
    return () => { active = false }
  }, [expanded, identity, patch, reviewEnabled])
  const fileNotes = review?.notes.filter((note) => note.path === selectedFile?.path) ?? []
  const editing = review?.editing?.path === selectedFile?.path ? review?.editing : undefined
  const batch = fileNotes.map((note) => `${note.anchor}：${note.body}`).join("\n")

  function startNote(anchor: string) {
    if (!selectedFile || !canReview || !version) return
    const path = selectedFile.path
    setReview((prior) => ({
      version, notes: prior?.notes ?? [], storageFailed: prior?.storageFailed,
      editing: prior?.notes.find((note) => note.path === path && note.anchor === anchor) ?? { path, anchor, body: "" },
    }))
  }

  const atNoteLimit = Boolean(review && editing && review.notes.length >= MAX_DIFF_REVIEW_NOTES &&
    !review.notes.some((note) => note.path === editing.path && note.anchor === editing.anchor))

  function saveNotes(draft: ReviewDraft, notes: DiffReviewNote[]) {
    const key = draft.version.key
    const saved = key ? saveDiffReview(key, notes) : false
    setReview({ ...draft, editing: undefined, notes, storageFailed: !saved })
  }

  function saveNote() {
    if (!review || !editing || !editing.body.trim() || stale || atNoteLimit) return
    saveNotes(review, [...review.notes.filter((note) => note.anchor !== editing.anchor || note.path !== editing.path),
      { ...editing, body: editing.body.trim() }])
  }

  return (
    <article className="chat-outline diff-surface min-w-0 bg-white p-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="flex items-center gap-1 text-xs font-medium uppercase tracking-normal text-[var(--muted-foreground)]">
            <FileCode2 aria-hidden="true" size={14} />
            Diff 产物
          </p>
          <h4 className="mt-1 text-sm font-semibold">
            {diff.title === "Git diff" ? "Git Diff" : diff.title}
          </h4>
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">
            {formatFilesChanged(filesChanged)} · {shortRef(diff.baseRef)} 到{" "}
            {shortRef(diff.headRef)}
          </p>
        </div>
        <div className="flex shrink-0 gap-2 text-xs font-semibold">
          <span className="rounded-sm bg-emerald-50 px-2 py-1 text-emerald-700">
            +{diff.stats.additions}
          </span>
          <span className="rounded-sm bg-rose-50 px-2 py-1 text-rose-700">
            -{diff.stats.deletions}
          </span>
        </div>
      </div>

      <ul className="mt-3 grid gap-1" aria-label="变更文件">
        {diff.changedFiles.map((file) => (
          <li
            className="min-w-0 rounded-lg bg-slate-50 px-2 py-1 text-xs"
            key={file}
          >
            <FileName path={file} />
          </li>
        ))}
      </ul>

      <Button
        className="mt-3 h-8 px-3 text-xs"
        onClick={() => setExpanded((current) => !current)}
        type="button"
        variant="secondary"
      >
        {expanded ? <ChevronUp aria-hidden="true" size={14} /> : <ChevronDown aria-hidden="true" size={14} />}
        {expanded ? "收起 Diff" : "展开 Diff"}
      </Button>

      {expanded ? (
        <div className="mt-3 grid gap-3">
          {parsedFiles.length > 1 ? (
            <div className="flex flex-wrap gap-2" aria-label="Diff 文件">
              {parsedFiles.map((file) => (
                <button
                  className={cn(
                    "min-w-0 max-w-full rounded-lg px-2 py-1 text-xs",
                    file.path === selectedFile?.path
                      ? "bg-blue-50 text-blue-700"
                      : "bg-white text-[var(--muted-foreground)]",
                  )}
                  key={file.path}
                  onClick={() => setSelectedPath(file.path)}
                  type="button"
                >
                  <FileName path={file.path} />
                </button>
              ))}
            </div>
          ) : null}

          {selectedFile ? (
            <div className="overflow-hidden rounded-lg">
              <div className="border-b border-[var(--border)] bg-slate-50 px-3 py-2 text-xs font-medium">
                <FileName path={selectedFile.path} />
                <div className="mt-2 flex gap-2">
                  <button aria-pressed={!sideBySide} className="rounded border border-slate-200 bg-white px-2 py-1" onClick={() => setSideBySide(false)}>补丁</button>
                  <button aria-pressed={sideBySide} className="rounded border border-slate-200 bg-white px-2 py-1" onClick={() => setSideBySide(true)}>并排对比</button>
                </div>
              </div>
              {sideBySide ? <>
              <p className="px-3 py-2 text-[10px] text-slate-400">并排内容为 Diff 片段，不是完整源文件。</p>
              <LocalDiffEditor
                height="320px"
                language={languageForPath(selectedFile.path)}
                modified={selectedFile.modified}
                original={selectedFile.original}
                options={{
                  minimap: { enabled: false },
                  readOnly: true,
                  renderSideBySide: true,
                  scrollBeyondLastLine: false,
                }}
                theme={theme === "dark" ? "vs-dark" : "vs"}
                loading={<PatchView artifactId={diff.artifactId} file={selectedFile} onNote={canReview ? startNote : undefined} />}
              />
              </> : <PatchView artifactId={diff.artifactId} file={selectedFile} onNote={canReview ? startNote : undefined} />}
              {stale ? <div className="space-y-2 border-t border-[var(--border-strong)] p-3 text-xs">
                <p role="status">Diff 已更新，旧评注不会带入新版本。{review?.storageFailed ? " 无法清除该标签页的旧记录。" : ""}</p>
                <button type="button" className="underline" onClick={() => {
                  if (review?.version.key && !saveDiffReview(review.version.key, [])) {
                    setReview({ ...review, storageFailed: true })
                    return
                  }
                  const notes = ready && version?.key ? restoreDiffReview(version.key) : []
                  setReview(ready && version && notes.length > 0 ? { version, notes } : null)
                }}>清除旧评注</button>
              </div> : <>
                {editing ? <div className="space-y-2 border-t border-[var(--border-strong)] p-3 text-xs">
                  <p>{editing.anchor}</p>{atNoteLimit ? <p>该 Diff 的评注已达上限，请先删除不需要的评注。</p> : null}
                  <textarea aria-label="评注意见" rows={2} maxLength={400} value={editing.body}
                    onChange={(event) => {
                      const body = event.target.value
                      setReview((prior) => prior?.editing ? { ...prior, editing: { ...prior.editing, body } } : prior)
                    }}
                    className="w-full rounded border border-[var(--border-strong)] bg-[var(--surface)] p-2" />
                  <div className="flex gap-2">
                    <Button type="button" className="h-8 px-2 text-xs" disabled={!editing.body.trim() || atNoteLimit} onClick={saveNote}>保存评注</Button>
                    <Button type="button" className="h-8 px-2 text-xs" variant="secondary"
                      onClick={() => setReview((prior) => prior && { ...prior, editing: undefined })}>取消</Button>
                  </div>
                </div> : null}
                {fileNotes.length && quote ? <div className="space-y-2 border-t border-[var(--border-strong)] p-3 text-xs">
                  <ul className="space-y-1">
                    {fileNotes.map((note) => <li key={note.anchor} className="flex min-w-0 items-baseline gap-2">
                      <span className="min-w-0 flex-1 break-words">{note.anchor}：{note.body}</span>
                      <button type="button" className="shrink-0 underline"
                        onClick={() => review && saveNotes(review, review.notes.filter((item) => item !== note))}>删除</button>
                    </li>)}
                  </ul>
                  <Button type="button" className="h-8 px-2 text-xs" variant="secondary" disabled={Array.from(batch).length > MAX_QUOTED_CODE_CHARS}
                    onClick={() => quote({ artifactId: diff.artifactId, path: selectedFile.path, text: batch })}>
                    把 {fileNotes.length} 条评注带入对话
                  </Button>
                  <p>{review?.storageFailed ? "此浏览器无法保存评注，刷新会丢失当前修改。" : "评注保存在当前标签页，刷新可恢复。"}</p>
                  <p>{Array.from(batch).length > MAX_QUOTED_CODE_CHARS ? "评注过长，请拆成多批。" : "只填入会话草稿，不会自动发送。"}</p>
                </div> : null}
              </>}
            </div>
          ) : (
            <pre className="max-h-80 overflow-auto rounded-md bg-slate-950 p-3 text-xs leading-5 text-slate-50">
              {diff.patchText}
            </pre>
          )}
        </div>
      ) : null}
      <UserCodeEditor artifactId={diff.artifactId} paths={diff.changedFiles} />
    </article>
  )
}

type PatchRow = {
  text: string
  kind: "meta" | "context" | "add" | "remove"
  oldLine?: number
  newLine?: number
}

function readPatchRows(patch: string): PatchRow[] {
  let oldLine = 0, newLine = 0, oldRemaining = 0, newRemaining = 0
  return patch.split("\n").map((text) => {
    const hunk = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(text)
    if (hunk) {
      oldLine = Number(hunk[1])
      oldRemaining = Number(hunk[2] ?? 1)
      newLine = Number(hunk[3])
      newRemaining = Number(hunk[4] ?? 1)
    } else if (text[0] === " " && oldRemaining > 0 && newRemaining > 0) {
      oldRemaining--
      newRemaining--
      return { text, kind: "context", oldLine: oldLine++, newLine: newLine++ }
    } else if (text[0] === "+" && newRemaining > 0) {
      newRemaining--
      return { text, kind: "add", newLine: newLine++ }
    } else if (text[0] === "-" && oldRemaining > 0) {
      oldRemaining--
      return { text, kind: "remove", oldLine: oldLine++ }
    }
    return { text, kind: "meta" }
  })
}

function PatchView({ artifactId, file, onNote }: { artifactId: string; file: ParsedFileDiff; onNote?: (anchor: string) => void }) {
  const quote = useCodeQuote()
  return <div aria-label="代码补丁" className="max-h-96 overflow-auto whitespace-pre bg-white py-2 font-mono text-[11px] leading-5">
    {file.rows.map((row, index) => {
      const line = row.newLine === undefined ? row.oldLine : row.newLine
      const label = `${row.newLine === undefined ? "旧" : "新"}文件第 ${line} 行`
      const excerpt = `${label}\n${row.text.slice(1)}`
      return <div key={index} className={cn("flex min-w-max items-baseline gap-2 px-3",
        row.kind === "add" ? "bg-emerald-50 text-emerald-800" : row.kind === "remove" ? "bg-red-50 text-red-800" : row.text.startsWith("@@") ? "bg-blue-50 text-blue-600" : "text-slate-500")}>
        <span className="w-9 shrink-0 select-none text-right" aria-label={row.oldLine === undefined ? undefined : `旧文件第 ${row.oldLine} 行`}>{row.oldLine}</span>
        <span className="w-9 shrink-0 select-none text-right" aria-label={row.newLine === undefined ? undefined : `新文件第 ${row.newLine} 行`}>{row.newLine}</span>
        <span>{row.text || " "}</span>
        {quote && line !== undefined && Array.from(excerpt).length <= MAX_QUOTED_CODE_CHARS ? (
          <button type="button" aria-label={`引用${label}`} className="rounded px-1 underline" onClick={() => quote({ artifactId, path: file.path, text: excerpt })}>引用</button>
        ) : null}
        {onNote && line !== undefined ? <button type="button" aria-label={`评注${label}`}
          className="rounded px-1 underline" onClick={() => onNote(label)}>评注</button> : null}
      </div>
    })}
  </div>
}

export function parseUnifiedDiff(patchText: string): ParsedFileDiff[] {
  return patchText.split(/(?=^diff --git )/m).flatMap((patch) => {
    if (!patch.startsWith("diff --git ")) return []
    const path = /^diff --git a\/(.+) b\/(.+)$/.exec(patch.split("\n", 1)[0])?.[2] ?? "changed-file"
    const rows = readPatchRows(patch)
    return [{
      path,
      rows,
      original: rows.flatMap((row) => row.oldLine === undefined ? [] : [`${row.text.slice(1)}\n`]).join(""),
      modified: rows.flatMap((row) => row.newLine === undefined ? [] : [`${row.text.slice(1)}\n`]).join(""),
    }]
  })
}

function formatFilesChanged(filesChanged: number) {
  return filesChanged === 1 ? "1 个文件变更" : `${filesChanged} 个文件变更`
}

function shortRef(ref: string) {
  return ref.length > 12 ? ref.slice(0, 12) : ref
}

function languageForPath(path: string) {
  if (path.endsWith(".tsx") || path.endsWith(".ts")) {
    return "typescript"
  }
  if (path.endsWith(".jsx") || path.endsWith(".js")) {
    return "javascript"
  }
  if (path.endsWith(".css")) {
    return "css"
  }
  if (path.endsWith(".json")) {
    return "json"
  }
  return "plaintext"
}
