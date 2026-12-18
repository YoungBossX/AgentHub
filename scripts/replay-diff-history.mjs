// Run from a clone containing the two original Git objects. No checkout or provider.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { chromium } from "playwright";

const ts = createRequire(new URL("../apps/demo/package.json", import.meta.url))("typescript");
const file = "apps/web/src/components/diff-card.tsx";
const git = (...args) => execFileSync("git", ["--no-replace-objects", ...args], { encoding: "utf8" });
const commits = [
  ["5b76b1cf4629e437d0644843026220dbe81f0dc4", "b615c308861455d0feca8c6b95a6f035b6bf0a2c"],
  ["bf1456069d3f32f602cbd3353122adbaa17556d0", "d32b4cc1f6221f1d6a5d1cca8e2bdb73d70d6c57"],
];
const programs = commits.map(([commit, blob]) => {
  assert.equal(git("rev-parse", commit + ":" + file).trim(), blob);
  const code = git("cat-file", "blob", blob);
  const source = ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true);
  const functions = source.statements.filter(s => ts.isFunctionDeclaration(s) &&
    ["readPatchRows", "parseUnifiedDiff"].includes(s.name.text));
  const input = functions.map(f => f.getText(source)).join("\n");
  return ts.transpileModule(input, {
    compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext},
  }).outputText;
});

const patch = [
  "diff --git a/example.txt b/example.txt", "--- a/example.txt", "+++ b/example.txt",
  "@@ -19,2 +20,2 @@", " keep", "---old code", "+++new code",
  "diff --git a/other.txt b/other.txt", "--- a/other.txt", "+++ b/other.txt",
  "@@ -7 +9 @@", "-before", "+after", "",
].join("\n");
const browser = await chromium.launch({
  channel: process.env.AGENTHUB_VALIDATION_BROWSER_CHANNEL || (process.platform === "win32" ? "msedge" : "chrome"),
  chromiumSandbox: true,
});
try {
  const page = await browser.newPage({serviceWorkers: "block", offline: true});
  const [before, after] = await page.evaluate(async ([programs, patch]) => {
    return Promise.all(programs.map(async text => {
      const url = URL.createObjectURL(new Blob([text], {type:"text/javascript"}));
      try {
        return (await import(url)).parseUnifiedDiff(patch);
      } finally {
        URL.revokeObjectURL(url);
      }
    }));
  }, [programs, patch]);
  for (const parsed of [before, after]) {
    assert.deepEqual(parsed.map(f => f.path), ["example.txt", "other.txt"]);
    assert.equal(parsed[1].original, "before\n");
    assert.equal(parsed[1].modified, "after\n");
  }
  assert.equal(before[0].original, "keep\n");
  assert.equal(before[0].modified, "keep\n");
  assert.equal(after[0].original, "keep\n--old code\n");
  assert.equal(after[0].modified, "keep\n++new code\n");
  assert.equal(after[0].rows.find(r => r.kind === "remove").oldLine, 20);
  assert.equal(after[0].rows.find(r => r.kind === "add").newLine, 21);
  assert.equal(after[1].rows.find(r => r.kind === "add").newLine, 9);
  console.log("Historical Diff replay verified: two lost lines restored, old 20 / new 21, adjacent file intact.");
} finally {
  await browser.close();
}
