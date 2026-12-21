// No provider, application server or network access.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "playwright";

const home = new URL("../index.html", import.meta.url);
const html = readFileSync(home, "utf8");
const data = JSON.parse(html.match(/id="trial-data">([^<]+)<\/script>/)[1]);
assert.equal(Object.keys(data.cases).length, 12);
const readme = readFileSync(new URL("README.md", home), "utf8");
const traces = [
  ["delegate", "agenthub-room-teams", "讨论", ["27.97 秒", "Codex 委派", "Claude Code 答复"]],
  ["consult", "agenthub-continuous-coding", "并行分工与求助", ["51.2 秒", "8/8", "6/6"]],
  ["compare", "agenthub-continuous-coding", "同题择优", ["38.1 秒", "4/4", "3/3"]],
  ["relay", "agenthub-in-session-collaboration", "点名接力", ["拒绝过期结果", "没有产生编码任务"]],
];
const site = "https://youngbossx.github.io/AgentHub/";
const git = "https://github.com/YoungBossX/AgentHub/blob/V1/";
const reportPath = name => "openspec/changes/" + name + "/acceptance.md";
const handoff = readFileSync(new URL(reportPath("agenthub-in-session-collaboration"), home), "utf8");
const task = readFileSync(new URL("apps/api/tests/test_in_session_live.py", home), "utf8");
const samples = readFileSync(new URL("apps/api/app/room_checks.py", home), "utf8");
assert(handoff.includes("联合搜索检查通过") && handoff.includes("原始导入项目未变"));
assert(task.includes("replace s.trimStart() with s.trim()") && task.includes("replace true with a === b"));
assert(samples.includes('(("  code ",), "code")') && samples.includes("((1, 2), False)"));
for (const file of ["handoff.png", "handoff-mobile.png"]) {
  const path = "assets/showcase/" + file;
  assert(readme.includes(path));
  assert.equal(readFileSync(new URL(path, home)).toString("hex", 0, 8), "89504e470d0a1a0a");
}
for (const [id, stage, scenario, facts] of traces) {
  const report = readFileSync(new URL(reportPath(stage), home), "utf8");
  const row = report.split("\n").find(line => line.startsWith("| " + scenario + " |"));
  assert(row, stage + " missing " + scenario);
  for (const fact of facts) {
    // Phase 6 records seconds in a column whose heading carries the unit.
    const value = stage === "agenthub-continuous-coding" && fact.endsWith(" 秒")
      ? "| " + fact.slice(0, -2) + " |" : fact;
    assert(row.includes(value), stage + " missing " + fact);
  }
  assert(readme.includes(site + "?team=" + id + "#collaboration"), "Missing README link to " + id);
  assert(readme.includes(reportPath(stage)));
}

async function checkTeam(page) {
  const map = page.locator("#handoff");
  const flow = page.locator("#collaboration");
  const buttons = flow.locator("button[aria-pressed]");
  const panel = flow.locator("[data-team]:visible");
  assert.deepEqual(await map.locator("del,ins").allTextContents(), ["s.trimStart()", "s.trim()", "true", "a === b"]);
  assert((await map.innerText()).includes("原仓库未改动"));
  assert((await map.locator(".map-note a:visible").getAttribute("href")).startsWith(git + reportPath(traces[3][1])));
  const trial = map.locator("#try-patches");
  const query = map.locator("#use-query");
  const results = map.locator("#use-results");
  const height = await map.evaluate(el => el.offsetHeight);
  await trial.press("Enter");
  assert.equal(await trial.getAttribute("aria-expanded"), "true");
  assert(await query.isChecked());
  assert(!await results.isChecked());
  for (const [trim, gate] of [[true, false], [true, true], [false, true], [false, false]]) {
    await query.setChecked(trim);
    await results.setChecked(gate);
    assert.equal(await map.locator("#query-value").innerText(), trim ? "code" : "code␣");
    assert.equal(await map.locator("#result-value").innerText(), gate ? "拒绝旧结果" : "接受旧结果");
    assert.equal(await map.evaluate(el => el.offsetHeight), height);
    assert(await map.evaluate(el => el.scrollWidth <= el.clientWidth));
  }
  await results.press("Escape");
  assert.equal(await trial.getAttribute("aria-expanded"), "false");
  assert(await trial.evaluate(el => el === document.activeElement));
  assert(await map.locator(".tree").isVisible());
  assert(readme.includes(site + "?patches=try#handoff"));
  assert.equal(await buttons.count(), traces.length);
  async function verify(index) {
    const [id, stage, , facts] = traces[index];
    assert.equal(await panel.count(), 1);
    assert.equal(await panel.getAttribute("data-team"), id);
    assert.equal(await buttons.nth(index).getAttribute("aria-pressed"), "true");
    assert.equal(await flow.locator('[aria-pressed="true"]').count(), 1);
    const text = await panel.innerText();
    for (const fact of facts) assert(text.includes(fact), id + " missing " + fact);
    assert((await panel.locator("a").getAttribute("href")).startsWith(git + reportPath(stage)));
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
  for (let i = 0; i < traces.length; i++) {
    await verify(i);
    await buttons.nth(i).press("ArrowRight");
  }
  await verify(0);
  await buttons.first().press("ArrowLeft");
  await verify(traces.length - 1);
  for (const [i, [id]] of traces.entries()) {
    await page.goto(home.href + "?team=" + id + "#collaboration");
    await verify(i);
  }
  await page.goto(home.href + "?team=unknown#collaboration");
  await verify(0);
  await page.goto(home.href + "?patches=try#handoff");
  assert(await query.isVisible());
  await trial.click();
  assert(!await results.isVisible());
  await flow.locator("#team-evidence summary").click();
  assert((await flow.locator("#team-evidence").innerText()).includes("32.45 秒"));
  for (const stage of new Set(traces.map(row => row[1]))) {
    assert.equal(await flow.locator('#team-evidence a[href^="' + git + reportPath(stage) + '"]').count(), 1);
  }
  await page.goto(home.href);
}

const browser = await chromium.launch({
  channel: process.env.AGENTHUB_VALIDATION_BROWSER_CHANNEL || (process.platform === "win32" ? "msedge" : "chrome"),
  chromiumSandbox: true,
});
const errors = [];
try {
  for (const width of [1440, 820, 390, 320]) {
    const page = await browser.newPage({
      viewport: {width, height: 910}, reducedMotion: "reduce", serviceWorkers: "block",
      colorScheme: width === 390 ? "dark" : "light",
    });
    page.setDefaultTimeout(5000);
    page.on("pageerror", e => errors.push(e.message));
    await page.route("**/*", route => {
      if (route.request().url().startsWith("file:")) return route.continue();
      errors.push("Unexpected network access");
      return route.abort();
    });
    await page.goto(home.href);
    await checkTeam(page);
    const issue = page.locator("#issue");
    const turns = page.locator("#turns button");
    const score = page.locator(".lab-score span");
    const patch = page.locator("#edits");
    assert.equal(await issue.inputValue(), "e02");
    assert(await patch.evaluate(el => el.scrollHeight <= el.clientHeight));
    assert.equal(await page.locator("#strategies tbody tr").count(), 3);
    assert.equal(await page.locator("#breakdown").textContent(), data.breakdown);
    assert.equal(await page.locator("#finding").textContent(), data.finding);
    for (const [i, row] of Object.values(data.totals).entries()) {
      const cells = await page.locator("#strategies tbody tr").nth(i).locator("td").allTextContents();
      assert.deepEqual(cells, [row.passed+" / "+row.tasks, String(row.calls),
        (row.dispatchMs/1000).toFixed(2)+" 秒", row.tokens.toLocaleString("en-US")+(row.unreported?" *":"")]);
    }
    for (const [id, c] of Object.entries(data.cases)) {
      await issue.selectOption(id);
      assert.equal(await page.locator("#symptom").textContent(), c.symptom);
      for (const i of [1, 2, 0]) {
        assert.equal(await turns.nth(i).getAttribute("aria-pressed"), "true");
        const row = c.rows[i-1];
        const count = i === 0 ? c.start : (row?.passed ?? c.rows[0].passed);
        assert((await score.textContent()).includes(count == null ? "无有效交付" : count+" / 64"));
        if (row?.passed != null) {
          assert.deepEqual(await patch.locator("b").allTextContents(), Object.keys(row.edits));
          const lines = Object.values(row.edits).flat().flatMap(([, before, after]) =>
            [...before.map(s => "− "+s.trim()), ...after.map(s => "+ "+s.trim())]);
          assert.deepEqual(await patch.locator("code").allTextContents(), lines);
        } else if (i !== 0) {
          assert.equal(await patch.locator("code").count(), 0);
          if (row?.error) assert((await patch.textContent()).includes(row.error));
        }
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        await turns.nth(i).press("ArrowRight");
      }
    }
    await page.goto(home.href+"?task=e02&step=0#trial");
    assert((await patch.textContent()).includes("[0, 2]"));
    await page.locator('a[href="#parallel"]').click();
    await page.locator("#parallel").waitFor({state: "visible"});
    await page.locator("#parallel .expand").click();
    assert(await page.locator("dialog").isVisible());
    await page.keyboard.press("Escape");
    await page.locator("#diff-history summary").click();
    assert((await page.locator("#diff-history pre").textContent()).includes("---old code\n+++new code"));
    await page.close();
    console.log("Checked four collaboration traces, 12 repair cases, strategy totals and navigation at", width);
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
