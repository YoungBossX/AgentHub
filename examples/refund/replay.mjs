import assert from "node:assert/strict";

export async function checkReplay(browser) {
  const home = new URL("../../index.html", import.meta.url);
  const errors = [];
  for (const width of [1280, 360]) {
    const page = await browser.newPage({
      viewport: { width, height: 840 },
      reducedMotion: "reduce",
      colorScheme: width === 360 ? "dark" : "light",
      serviceWorkers: "block",
    });
    page.setDefaultTimeout(5000);
    page.on("pageerror", error => errors.push(error.message));
    await page.route("**/*", route => {
      const path = new URL(route.request().url());
      if (path.protocol !== "file:") return route.abort();
      return route.continue();
    });
    const box = page.locator("#replay");
    const phases = box.locator(".progress button");
    const branch = box.locator(".branches .node").last();
    const session = box.locator(".session");
    for (const scenario of ["conflict", "retry"]) {
      const conflict = scenario === "conflict";
      await page.goto(home.href + (conflict ? "" : "?case=retry") + "#replay");
      assert.equal(await box.locator(".switch [aria-pressed=true]").getAttribute("data-case"), scenario);
      assert((await box.locator("h3").innerText()).includes(conflict ? "不能合并" : "重跑"));
      assert.equal(await phases.nth(1).getAttribute("aria-pressed"), "true");
      assert.equal(await session.locator("b").innerText(), "会话未变");
      assert.equal(await branch.locator("code").innerText(), conflict ? "match.ts + latest.ts" : "未交付文件");
      await box.locator("summary").click();
      const record = await box.locator("pre").innerText();
      assert(record.includes(conflict ? "文件冲突 · latest.ts" : "TASK_RUN_NO_CHANGES"));
      assert(record.includes("+7  latest.ts") && record.includes("+10  match.ts"));
      await phases.nth(1).press("ArrowRight");
      assert.equal(await session.locator("b").innerText(), "已合入会话");
      assert.equal(await branch.locator("em").innerText(), conflict ? "返工完成" : "重试完成");
      assert.deepEqual(await box.locator(".branches small").allTextContents(), ["执行 1 次", "执行 2 次"]);
      assert.equal(await box.locator(".outcome code").innerText(), "✓ check ✓ build ✓ test");
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await box.locator(".advance").click();
      assert.equal(await phases.first().getAttribute("aria-pressed"), "true");
      assert.equal(await branch.locator("em").innerText(), "执行中");
      await box.locator(".switch [aria-pressed=true]").press("ArrowLeft");
      assert.equal(await phases.nth(1).getAttribute("aria-pressed"), "true");
      assert.equal(await branch.locator("em").innerText(), conflict ? "无改动" : "已完成");
      assert.equal(await session.locator("b").innerText(), "会话未变");
    }
    await page.close();
  }
  assert.deepEqual(errors, []);
}
