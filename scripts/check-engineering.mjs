// No provider, application server or network access.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "playwright";

const home = new URL("../index.html", import.meta.url);
const html = readFileSync(home, "utf8");
const data = JSON.parse(html.match(/id="trial-data">([^<]+)<\/script>/)[1]);
assert.equal(Object.keys(data.cases).length, 12);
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
    console.log("Checked all 12 cases, strategy totals and navigation at", width);
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
