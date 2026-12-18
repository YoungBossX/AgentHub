// Recompute the public subset from versioned, historical receipts. No live CLI.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "playwright";

const root = new URL("../", import.meta.url);
const read = path => readFileSync(new URL(path, root), "utf8");
const json = path => JSON.parse(read(path));
const changes = "openspec/changes/";

function planEvidence() {
  const log = json("docs/evidence/group-result-summary/runtime.json");
  const [writer, reviewer] = log.tasks;
  assert.equal(log.tasks.length, 2);
  assert.deepEqual(reviewer.dependsOnTaskIds, [writer.id]);
  assert.deepEqual(writer.dependsOnTaskIds, []);
  for (const task of log.tasks) {
    const planner = task.planJson.plannerEvidence;
    assert.equal(planner.plannerSource, "real_llm");
    assert.equal(planner.providerType, "claude_cli");
    assert.equal(planner.validationResult, "passed");
    const run = log.runs.find(r => r.taskId === task.id);
    assert.equal(run.adapterType, "claude_code");
    assert.equal(run.state, "completed");
  }
  const path = "apps/demo/src/App.tsx";
  const [diff] = log.diffs;
  assert.equal(log.diffs.length, 1);
  assert.equal(diff.taskRunId, log.runs.find(r => r.taskId === writer.id).id);
  assert.equal(log.review.taskRunId, log.runs.find(r => r.taskId === reviewer.id).id);
  assert.deepEqual(diff.changedFiles, [path]);
  assert.equal(diff.stats.additions, 1);
  assert.equal(diff.stats.deletions, 1);
  assert.match(diff.patchText, /\n- +Continue\r?\n\+ +Group Summary 20261008\r?\n/);
  const review = log.review.nativeReceipt;
  assert.equal(review.files[path].sha256, log.afterFiles[path]);
  assert.equal(log.review.status, "passed");
  assert.equal(review.validation, "not_run");
  const summary = log.summaryMessage.groupSummary;
  assert.equal(summary.source, "native_model");
  assert.equal(summary.state, "completed");
  assert.equal(summary.validation, "not_run");
  const rationale = reviewer.planJson.rationale;
  assert.equal(rationale, "用户要求选定的评审者独立评估最终文件且不写文件、不运行测试，因此作为只读评审任务在前端任务完成后执行。");
  return { rationale, fileHash: log.afterFiles[path].slice(0, 12) };
}

function scheduleEvidence() {
  const { rows } = json(changes + "agenthub-workflow-evaluation/adaptive-native.json");
  const chosen = rows.filter(r => r.mode === "adaptive").sort((a, b) => a.case - b.case);
  assert.deepEqual(chosen.map(row => row.case), [1, 2, 3, 4, 5, 6]);
  assert.deepEqual(chosen.map(row => row.execution), ["single", "single", "serial", "serial", "parallel", "parallel"]);
  return chosen.map(row => {
    assert.equal(row.source, "native");
    assert(row.passed && row.exact && row.checks === "passed");
    assert.equal(row.providers.length, row.execution === "single" ? 1 : 2);
    assert.equal(row.providers.length, row.intervalsMs.length);
    const calls = row.providers.map((id, index) => {
      const [start, end] = row.intervalsMs[index];
      assert(["codex", "claude_code"].includes(id));
      assert(0 <= start && start < end && end <= row.elapsedMs);
      return [id === "codex" ? "Codex" : "Claude Code", start, end];
    });
    if (calls.length === 2) {
      assert.equal(calls[0][2] > calls[1][1], row.execution === "parallel");
    }
    return { mode: row.execution, duration: row.elapsedMs, calls };
  });
}

function repairEvidence() {
  const supplement = json(changes + "agenthub-coding-v5/paired/r07-supplement.json");
  assert.deepEqual(supplement.inputs.slice(0, 3), [[1, 1], [1, 0], [1, -1]]);
  assert.deepEqual(supplement.values.reference.slice(0, 3), ["NaN", "1", "NaN"]);
  const extra = supplement.inputs.length;
  assert.equal(extra, 7);
  let previous;
  return ["budget", "round2", "round3"].map(round => {
    const archive = json(changes + "agenthub-eval-recovery/claude-" + round + "-replay.json");
    const matches = archive.deliveries.filter(r => r.id === "r07" && r.provider === "claude_code");
    assert.equal(matches.length, 1);
    const [row] = matches;
    assert.equal(row.state, "completed");
    assert.equal(row.launches, 1);
    assert.equal(row.fixedPassed, 64);
    assert.equal(row.fixedRun, 64);
    assert.match(row.candidate, /^[a-f0-9]{64}$/);
    if (previous) {
      assert.equal(row.previousCandidate, previous.candidate);
      assert.equal(row.priorDifferences.precision, previous.differences.precision);
      assert.equal(row.newFixedFailures + row.newSupplementalFailures, 0);
      assert(row.feedback.length > 0);
    }
    previous = row;
    return { passed: extra - row.differences.precision, files: row.changedFiles, hash: row.candidate.slice(0, 12) };
  });
}

const data = { plan: planEvidence(), schedule: scheduleEvidence(), repair: repairEvidence() };
assert.deepEqual(data.repair.map(r => r.passed), [4, 5, 7]);
if (process.argv[2] === "--print") {
  console.log(JSON.stringify(data));
  process.exit(0);
}
const html = read("index.html");
const records = [...html.matchAll(/<script type="application\/json" id="decision-data">([^<]+)<\/script>/g)];
assert.equal(records.length, 1);
assert.deepEqual(JSON.parse(records[0][1]), data);
console.log("Verified planner, review, six scheduling cases and linked repair rounds.");

// Exercise the published controls without consulting a provider or network.
const browser = await chromium.launch({
  channel: process.env.AGENTHUB_VALIDATION_BROWSER_CHANNEL || (process.platform === "win32" ? "msedge" : "chrome"),
  chromiumSandbox: true,
});
const errors = [];
try {
  for (const width of [1280, 390, 320]) {
    const page = await browser.newPage({
      viewport: { width, height: 920 }, colorScheme: width === 390 ? "dark" : "light",
      reducedMotion: "reduce", serviceWorkers: "block",
    });
    page.setDefaultTimeout(5000);
    page.on("pageerror", error => errors.push(error.message));
    await page.route("**/*", route => {
      if (route.request().url().startsWith("file:")) return route.continue();
      errors.push("Unexpected network request");
      return route.abort();
    });
    const home = new URL("index.html", root);
    const box = page.locator("#decisions");
    const panel = box.locator(".decision-panel:visible");
    async function checkVisible(story) {
      assert.equal(await panel.getAttribute("data-story"), story);
      assert.equal(await box.locator(".decision-tabs [aria-pressed=true]").getAttribute("data-view"), story);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
    await page.goto(home.href + "#decisions");
    await checkVisible("fix");
    const rounds = panel.locator(".switch button");
    for (const i of [2, 0, 1]) {
      const row = data.repair[i];
      assert.equal(await rounds.nth(i).getAttribute("aria-pressed"), "true");
      assert.equal(await panel.locator("strong").textContent(), String(64 + row.passed));
      assert.equal(await panel.locator(".met").count(), row.passed);
      assert((await panel.locator("[data-hash]").textContent()).endsWith(row.hash));
      assert((await panel.locator("[data-round-link]").getAttribute("href")).endsWith(
        "claude-" + ["budget", "round2", "round3"][i] + "-replay.json"));
      await rounds.nth(i).press("ArrowRight");
    }
    await box.locator("[data-view=fix]").press("ArrowRight");
    await checkVisible("plan");
    assert.equal(await panel.locator("blockquote").textContent(), data.plan.rationale);
    assert.equal(await panel.locator("[data-review-hash]").textContent(), data.plan.fileHash);
    assert((await panel.innerText()).includes("未运行测试"));
    await box.locator("[data-view=route]").click();
    await checkVisible("route");
    for (const [index, entry] of data.schedule.entries()) {
      await panel.locator("select").selectOption({ index });
      assert.equal(await panel.locator("strong").textContent(), (entry.duration / 1000).toFixed(3));
      assert.equal(await panel.locator(".route-track").count(), entry.calls.length);
      const expected = ["1 次", "1 次", "没有重叠", "没有重叠", "4.500", "5.219"][index];
      assert((await panel.locator("[data-overlap]").textContent()).includes(expected));
      for (const [i, [name, start, end]] of entry.calls.entries()) {
        const lane = panel.locator(".route-lanes .proof-rule").nth(i);
        const label = await lane.textContent();
        assert(label.includes(name) && label.includes((start / 1000).toFixed(3)) && label.includes((end / 1000).toFixed(3)));
      }
      await checkVisible("route");
    }
    for (const story of ["route", "plan", "unknown"]) {
      await page.goto(home.href + "?decision=" + story + "#decisions");
      await checkVisible(story === "unknown" ? "fix" : story);
    }
    await page.close();
    console.log("Verified decision views at", width);
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
