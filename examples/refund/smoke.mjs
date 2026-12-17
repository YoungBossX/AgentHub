import assert from "node:assert/strict";
import { chromium } from "playwright";
import { join } from "node:path";
import { checkReplay } from "./replay.mjs";

const url = process.argv[2];
assert.match(url, /^http:\/\/127\.0\.0\.1:\d+$/);
const browser = await chromium.launch({
  channel: process.env.AGENTHUB_VALIDATION_BROWSER_CHANNEL || (process.platform === "win32" ? "msedge" : "chrome"),
  chromiumSandbox: true,
});
const errors = [];
const button = (page, name) => page.getByRole("button", { name, exact: true });
async function open(width) {
  const page = await browser.newPage({ viewport: { width, height: 660 }, serviceWorkers: "block" });
  page.setDefaultTimeout(5000);
  page.on("pageerror", e => errors.push(e.message));
  await page.route("**/*", route => new URL(route.request().url()).origin === url ? route.continue() : route.abort());
  await page.goto(url);
  await page.locator(".detail").waitFor();
  return page;
}

async function verifyLayout(page, name) {
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  const folder = process.env.REFUND_CAPTURE_DIR;
  if (folder) await page.screenshot({ path: join(folder, name + ".png"), fullPage: true });
}

try {
  const page = await open(1180);
  const mobile = await open(390);
  const input = page.getByRole("textbox");
  for (const amount of ["699.01", "0", "1.001"]) {
    await input.fill(amount);
    assert(await button(page, "提交申请").isDisabled());
  }
  await input.fill("129.00");
  await page.getByText("通过后可退余额 ¥570.00").waitFor();
  await verifyLayout(page, "refund-apply");
  await mobile.getByRole("textbox").fill("129.00");
  await verifyLayout(mobile, "refund-apply-mobile");
  await button(page, "提交申请").click();
  await page.getByText("等待财务审核").waitFor();
  assert.equal(await button(page, "提交申请").count(), 0);
  await button(page, "财务").click();
  await button(page, "通过并模拟退款").waitFor();
  await verifyLayout(page, "refund-review");
  await button(mobile, "↻ 刷新").click();
  await button(mobile, "财务").click();
  await button(mobile, "通过并模拟退款").waitFor();
  await verifyLayout(mobile, "refund-review-mobile");
  await button(page, "通过并模拟退款").click();
  await page.getByText("模拟退款成功").waitFor();
  await page.locator(".totals").getByText("¥570.00").waitFor();
  await verifyLayout(page, "refund-done");
  await button(mobile, "驳回申请").click();
  await mobile.getByText("订单已更新，请刷新后重试").waitFor();
  await button(mobile, "↻ 刷新").click();
  await mobile.getByText("模拟退款成功").waitFor();
  await verifyLayout(mobile, "refund-done-mobile");
  await mobile.getByLabel("选择订单").selectOption("AH-1047");
  await button(mobile, "驳回申请").click();
  await mobile.getByText("申请已驳回").waitFor();
  await button(mobile, "客服").click();
  await mobile.getByRole("textbox").fill("0.01");
  await button(mobile, "提交申请").click();
  await mobile.getByText("等待财务审核").waitFor();
  await mobile.getByText("历史申请（1）").click();
  await mobile.getByText(/RF-1047-01/).waitFor();
  await mobile.getByLabel("选择订单").selectOption("AH-1045");
  await mobile.getByText("订单已全额退款。").waitFor();
  assert.equal(await mobile.getByRole("textbox").count(), 0);
  assert.deepEqual(errors, []);
  await checkReplay(browser);
} finally {
  await browser.close();
}
