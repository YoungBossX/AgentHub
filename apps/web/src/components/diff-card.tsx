"use client"

import { ChevronDown, ChevronUp, FileCode2 } from "lucide-react"
import { useMemo, useState } from "react"
import { LocalDiffEditor } from "./local-diff-editor"
import { UserCodeEditor } from "./user-code-editor"
import { FileName } from "./file-name"
import { MAX_QUOTED_CODE_CHARS, useCodeQuote } from "./code-quote-context"

import { Button } from "./ui/button"
import type { DiffArtifact } from "@/lib/api"
import { cn } from "@/lib/utils"
import { useTheme } from "./theme-toggle"

type DiffCardProps = {
  diff: DiffArtifact
}

type ParsedFileDiff = {
  path: string
  original: string
  modified: string
  rows: PatchRow[]
}

export function DiffCard({ diff }: DiffCardProps) {
  const theme = useTheme()
  const [expanded, setExpanded] = useState(false)
  const [sideBySide, setSideBySide] = useState(false)
  const parsedFiles = useMemo(() => parseUnifiedDiff(diff.patchText), [diff.patchText])
  const [selectedPath, setSelectedPath] = useState(diff.changedFiles[0] ?? "")
  const selectedFile =
    parsedFiles.find((file) => file.path === selectedPath) ?? parsedFiles[0] ?? null
  const filesChanged = diff.stats.filesChanged || diff.changedFiles.length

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
                loading={<PatchView artifactId={diff.artifactId} file={selectedFile} />}
              />
              </> : <PatchView artifactId={diff.artifactId} file={selectedFile} />}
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

function PatchView({ artifactId, file }: { artifactId: string; file: ParsedFileDiff }) {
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
