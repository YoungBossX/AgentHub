// Fixed offline compiler host. Candidate bytes never become modules in this process.
"use strict"
const fs = require("node:fs")
const path = require("node:path")
const ts = require(process.argv[2])
const { files, before } = JSON.parse(fs.readFileSync(0, "utf8"))
const options = {
  strict: true, skipLibCheck: true, allowJs: true, checkJs: true,
  target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
  moduleResolution: ts.ModuleResolutionKind.Bundler, jsx: ts.JsxEmit.Preserve,
  types: [], typeRoots: [], outDir: "/out", noEmitOnError: false,
}
const sources = new Map(Object.entries(files).map(([file, body]) => ["/work/" + file, body]))
const libs = path.dirname(ts.getDefaultLibFilePath(options))
const knownLibs = new Set(fs.readdirSync(libs).filter(f => /^lib\.[a-z0-9.]+\.d\.ts$/i.test(f)))
function read(name) {
  if (sources.has(name)) return sources.get(name)
  const base = path.posix.basename(name)
  if (name === "/libs/" + base && knownLibs.has(base)) return fs.readFileSync(path.join(libs, base), "utf8")
  return undefined
}
const host = {
  fileExists: f => read(f) !== undefined,
  readFile: read,
  getSourceFile(name, version) {
    const text = read(name)
    if (text !== undefined) return ts.createSourceFile(name, text, version, true)
  },
  getCurrentDirectory: () => "/work",
  getCanonicalFileName: x => x,
  getDefaultLibFileName: () => "/libs/lib.es2022.full.d.ts",
  getDirectories: () => [],
  getNewLine: () => "\n",
  useCaseSensitiveFileNames: () => true,
  writeFile() {},
}
const program = ts.createProgram([...sources.keys()], options, host)
const errors = ds => ds.filter(d => d.category === ts.DiagnosticCategory.Error)
const syntax = errors(program.getSyntacticDiagnostics())
const semantic = errors(program.getSemanticDiagnostics())
const emitted = program.emit()
const compile = [...syntax, ...errors(emitted.diagnostics)]
const problems = ds => ds.slice(0, 12).map(d => {
  const name = d.file?.fileName
  const position = d.file && d.start != null ? d.file.getLineAndCharacterOfPosition(d.start) : null
  return { file: sources.has(name) ? name.slice(6) : "", line: position ? position.line + 1 : 0, code: "TS" + d.code }
})

// Translate only a single pure named function to a tiny data tree. No eval, vm,
// import of user files, project tsconfig, transformer, or on-disk output.
function tree(n, names, depth = 0) {
  if (!n || depth > 12) throw Error()
  const inner = x => tree(x, names, depth + 1)
  if (ts.isParenthesizedExpression(n)) return inner(n.expression)
  if (ts.isIdentifier(n) && names.includes(n.text)) return ["arg", names.indexOf(n.text)]
  if (n.kind === ts.SyntaxKind.TrueKeyword || n.kind === ts.SyntaxKind.FalseKeyword)
    return ["bool", n.kind === ts.SyntaxKind.TrueKeyword]
  if (ts.isCallExpression(n) && !n.arguments.length && ts.isPropertyAccessExpression(n.expression)) {
    const op = n.expression.name.text
    if (["trim","trimStart","trimEnd","toUpperCase","toLowerCase"].includes(op))
      return [op, inner(n.expression.expression)]
  }
  if (ts.isBinaryExpression(n)) {
    const op = n.operatorToken.getText()
    if (["===", "!==", "<=", "<", ">=", ">"].includes(op)) return [op, inner(n.left), inner(n.right)]
  }
  throw Error()
}
function expression(sf, name) {
  if (!name || sf.statements.length !== 1) return
  const statement = sf.statements[0]
  if (!statement.modifiers?.some(m => m.kind === ts.SyntaxKind.ExportKeyword)
    || statement.modifiers.some(m => m.kind !== ts.SyntaxKind.ExportKeyword)) return
  let fn
  if (ts.isFunctionDeclaration(statement) && statement.name?.text === name && !statement.asteriskToken) {
    fn = statement
  } else if (ts.isVariableStatement(statement) && statement.declarationList.declarations.length === 1) {
    const d = statement.declarationList.declarations[0]
    if (d.name.text === name && d.initializer && ts.isArrowFunction(d.initializer) && !d.initializer.modifiers?.length)
      fn = d.initializer
  }
  if (!fn?.body || fn.parameters.length !== (name === "query" ? 1 : 2)) return
  if (fn.parameters.some(p => !ts.isIdentifier(p.name) || p.initializer || p.dotDotDotToken || p.modifiers?.length)) return
  const names = fn.parameters.map(p => p.name.text)
  if (new Set(names).size !== names.length) return
  let body = fn.body
  if (ts.isBlock(body)) {
    if (body.statements.length !== 1 || !ts.isReturnStatement(body.statements[0])) return
    body = body.statements[0].expression
  }
  try { return tree(body, names) } catch { return undefined }
}
function api(sf) {
  const names = new Set()
  for (const st of sf.statements) {
    if (ts.isExportDeclaration(st)) {
      if (st.exportClause && ts.isNamedExports(st.exportClause)) {
        st.exportClause.elements.forEach(e => names.add(e.name.text))
      }
    } else if (st.modifiers?.some(m => m.kind === ts.SyntaxKind.ExportKeyword)) {
      if (st.modifiers.some(m => m.kind === ts.SyntaxKind.DefaultKeyword)) names.add("default")
      else if (ts.isVariableStatement(st))
        st.declarationList.declarations.forEach(d => { if (ts.isIdentifier(d.name)) names.add(d.name.text) })
      else if (st.name && ts.isIdentifier(st.name)) names.add(st.name.text)
    }
  }
  return [...names].sort()
}
const forms = {}, removed = []
for (const [file, text] of Object.entries(files)) {
  const source = program.getSourceFile("/work/" + file)
  const name = /^src\/(query|results)\.[jt]s$/.exec(file)?.[1]
  if (name) forms[file] = expression(source, name === "query" ? "query" : "accepts")
  if (Object.hasOwn(before, file)) {
    const old = ts.createSourceFile(file, before[file], options.target)
    const next = api(source)
    if (api(old).some(x => !next.includes(x))) removed.push(file)
  }
}
process.stdout.write(JSON.stringify({
  compiler: "TypeScript " + ts.version,
  compile: problems(compile), types: problems(semantic), forms, removed,
  missing: semantic.length > 0 && semantic.every(d => [2307, 2688, 2792, 7016].includes(d.code)),
}))
