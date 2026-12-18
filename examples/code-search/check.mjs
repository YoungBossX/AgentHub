import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium } from "playwright";

const demo = createRequire(new URL("../../apps/demo/package.json", import.meta.url));
const ts = demo("typescript");
const home = new URL("../../index.html", import.meta.url);
const html = readFileSync(home, "utf8").replaceAll("\r\n", "\n");
assert(!/退款|金额|订单|refund/i.test(html));
for (const name of ["latest", "match"]) {
  const source = readFileSync(new URL("./" + name + ".ts", import.meta.url), "utf8");
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: {
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.ESNext,
      newLine: ts.NewLineKind.LineFeed,
    },
  });
  assert(html.includes(outputText.trim()), name + ".ts differs from the homepage");
}

const browser = await chromium.launch({
  channel: process.env.AGENTHUB_VALIDATION_BROWSER_CHANNEL || (process.platform === "win32" ? "msedge" : "chrome"),
  chromiumSandbox: true,
});
const errors = [];
try {
  for (const width of [1280, 390, 320]) {
    const page = await browser.newPage({
      viewport: { width, height: 900 },
      colorScheme: width === 390 ? "dark" : "light",
      reducedMotion: "reduce",
      serviceWorkers: "block",
    });
    page.setDefaultTimeout(5000);
    page.on("pageerror", e => errors.push(e.message));
    await page.route("**/*", route => {
      if (route.request().url().startsWith("file:")) return route.continue();
      errors.push("Unexpected network request");
      return route.abort();
    });
    await page.goto(home.href + "#search");
    const input = page.getByRole("searchbox");
    const panels = page.locator(".search-pane");
    const original = panels.first();
    const fixed = panels.last();
    const matches = pane => pane.locator("mark").allTextContents();
    assert.deepEqual(await matches(original), ["fetch", "fetch", "fetch"]);
    assert.deepEqual(await matches(fixed), ["fetchUser(", "fetchUser("]);
    await page.locator("#repeat-search").click();
    assert.deepEqual(await matches(original), await matches(fixed));
    await original.getByText("旧结果覆盖").waitFor();
    assert.equal((await matches(original)).length, 3);
    assert.equal((await matches(fixed)).length, 2);
    for (const [query, count] of [["users[", 2], ["user.id", 2], ["fetch", 3], ["<b>", 0], ["", 0]]) {
      await input.fill(query);
      assert.deepEqual(await matches(fixed), Array(count).fill(query));
      assert.equal(await fixed.locator(".search-hits b").count(), 0);
    }
    await page.locator("#repeat-search").click();
    await page.locator(".search-examples button").last().click();
    assert.deepEqual(await matches(fixed), ["users[", "users["]);
    assert((await fixed.innerText()).includes("src/cache.ts"));
    await page.locator(".search-fix summary").click();
    assert(await page.locator(".search-fix ins").first().isVisible());
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    console.log("PASS code search", width);
    await page.close();
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
