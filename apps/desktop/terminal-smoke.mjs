// Local acceptance only. Use an isolated directory and a simulated owned API.
// No shell command, executable, session identifier or path comes from arguments.
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, realpathSync } from "node:fs";
import os from "node:os";
import { execFileSync } from "node:child_process";
import path from "node:path";
import { randomUUID } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";
import { app, BrowserWindow, dialog } from "electron";
import { createTerminalMenu } from "./terminal.mjs";

const workspace = realpathSync.native(mkdtempSync(path.join(os.tmpdir(), "agenthub-terminal-")));
app.setPath("userData", workspace);
const workspaceId = randomUUID(), sessionId = randomUUID(), launchIdentity = randomUUID();
const cwd = path.join(workspace, ".worktrees", workspaceId, sessionId);
mkdirSync(cwd, { recursive: true });
const origin = "http://127.0.0.1:18721";
const apiUrl = "http://127.0.0.1:18722";
const head = "a".repeat(40);
globalThis.fetch = async address => {
  assert.equal(address, apiUrl + "/sessions/" + sessionId + "/terminal-context");
  return Response.json({ workspaceId, sessionId, cwd, head }, { headers: { "x-agenthub-launch-id": launchIdentity } });
};
async function until(check, label) {
  for (let i = 0; i < 120; i++) {
    const result = await check();
    if (result) return result;
    await delay(100);
  }
  for (const w of BrowserWindow.getAllWindows()) {
    for (const wc of [w.webContents, ...w.contentView.children.map(v => v.webContents)]) {
      if (!wc.isDestroyed()) console.error(label, await wc.executeJavaScript(`[
        document.visibilityState, document.hasFocus(), document.activeElement?.tagName,
        document.querySelector("#status")?.textContent, document.querySelector(".xterm-rows")?.childElementCount,
        document.querySelector(".xterm-rows")?.textContent.trim().length
      ]`));
    }
  }
  throw new Error("Timeout: " + label);
}
async function main() {
  const owner = new BrowserWindow({ show: true });
  await owner.loadURL("about:blank");
  owner.webContents.session.webRequest.onBeforeRequest({ urls: [origin + "/*"] }, (_r, cb) => cb({ cancel: true }));
  const nodeExecutable = execFileSync("node.exe", ["-p", "process.execPath"], { encoding: "utf8", windowsHide: true }).trim();
  const menu = createTerminalMenu(owner, { workspace, launchIdentity, apiUrl, origin, nodeExecutable });
  assert.ok(menu.submenu.some(item => item.id === "dock-new"), "dock launch available");
  const open = menu.submenu[0].click;
  // Only the window selection and user confirmation are simulated.
  let selected = sessionId;
  owner.webContents.getURL = () => origin + "/?session=" + selected;
  let choice = 0;
  dialog.showMessageBox = async (_owner, options) => {
    assert.equal(options.type, "warning", options.detail);
    assert.ok(options.detail.includes(cwd));
    return { response: choice };
  };
  await open();
  assert.equal(BrowserWindow.getAllWindows().length, 1);
  choice = 1;
  async function launch() {
    await open();
    const child = BrowserWindow.getAllWindows().find(w => w !== owner);
    assert.ok(child);
    const wc = child.webContents;
    wc.on("console-message", details => {
      if (details.level === "error") console.error(details.message.slice(0, 140));
    });
    await until(() => child.isVisible(), "visible");
    const read = () => wc.executeJavaScript('document.querySelector(".xterm-rows")?.textContent || ""');
    const status = () => wc.executeJavaScript('document.getElementById("status").textContent');
    await until(async () => {
      if ((await status()).includes("不可用")) throw new Error("PTY startup failed");
      return /PS\s/.test(await read());
    }, "PowerShell prompt");
    assert.equal(await wc.executeJavaScript('document.querySelector("#path").textContent'), cwd);
    assert.equal(await wc.executeJavaScript('typeof require + ":" + typeof process'), "undefined:undefined");
    async function type(command) {
      await wc.insertText(command);
      wc.sendInputEvent({ type: "keyDown", keyCode: "Enter" });
      wc.sendInputEvent({ type: "keyUp", keyCode: "Enter" });
    }
    await type('Write-Output ("SMOKE_" + $PID + "_" + (Get-Location).Path.Split("\\")[-1].Substring(0,8))');
    const pid = await until(async () => {
      const match = (await read()).match(/SMOKE_(\d+)_([a-f0-9]{8})/);
      return match && match[2] === sessionId.slice(0, 8) && Number(match[1]);
    }, "shell identity");
    return { child, pid, read, type, status };
  }
  const first = await launch();
  await open();
  assert.equal(BrowserWindow.getAllWindows().length, 2);
  first.child.setSize(620, 380);
  await delay(350);
  await first.type('Write-Output ("WIDTH_" + $Host.UI.RawUI.WindowSize.Width)');
  await until(async () => /WIDTH_[3-8]\d(?!\d)/.test(await first.read()), "resize");
  await first.type("Start-Sleep -Seconds 25");
  await delay(350);
  first.child.webContents.sendInputEvent({ type: "keyDown", modifiers: ["control"], keyCode: "C" });
  first.child.webContents.sendInputEvent({ type: "keyUp", modifiers: ["control"], keyCode: "C" });
  await delay(250);
  await first.type('Write-Output ("AFTER_" + "INTERRUPT")');
  await until(async () => (await first.read()).includes("AFTER_INTERRUPT"), "Ctrl+C");
  await first.type("exit 7");
  await until(async () => (await first.status()).includes("退出码 7"), "exit");
  first.child.close();
  await until(() => first.child.isDestroyed(), "close first window");
  async function waitForCleanup(second) {
    await until(() => {
      try { process.kill(second.pid, 0); return false; } catch (error) { return error.code === "ESRCH"; }
    }, "PowerShell cleanup");
  }
  const second = await launch();
  second.child.close();
  await waitForCleanup(second);
  const dock = menu.submenu.find(item => item.id === "dock-new");
  assert.ok(dock, "dock launch available");
  const toggle = menu.submenu.find(item => item.id === "dock-toggle");
  async function openDock() {
    await dock.click();
    const view = owner.contentView.children.at(-1);
    const wc = view.webContents;
    await until(() => view.getVisible(), "panel visible");
    wc.focus();
    await until(async () => /PS\s/.test(await wc.executeJavaScript('document.querySelector(".xterm-rows")?.textContent || ""')), "dock prompt");
    await wc.insertText('Write-Output ("DOCK_" + $PID)');
    wc.sendInputEvent({ type: "keyDown", keyCode: "Enter" });
    wc.sendInputEvent({ type: "keyUp", keyCode: "Enter" });
    const pid = await until(async () => {
      const match = (await wc.executeJavaScript('document.querySelector(".xterm-rows")?.innerText || ""')).match(/DOCK_(\d+)/);
      return match && Number(match[1]);
    }, "docked PTY");
    return { view, pid, wc };
  }
  owner.show();
  const a = await openDock();
  const b = await openDock();
  assert.notEqual(a.pid, b.pid);
  assert.equal(await owner.webContents.executeJavaScript('typeof window.sessionTerminal'), "undefined");
  assert.equal(await b.wc.executeJavaScript('document.querySelectorAll("#tabs button").length'), 2);
  await b.wc.executeJavaScript('document.querySelector("#tabs button").click()');
  await until(() => a.view.getVisible() && !b.view.getVisible(), "dock switch");
  await toggle.click();
  assert.equal(a.view.getVisible(), false);
  await toggle.click();
  await until(() => a.view.getVisible(), "dock restore");
  selected = randomUUID();
  await owner.webContents.executeJavaScript('location.hash = "another-session"');
  await until(() => !a.view.getVisible() && !b.view.getVisible(), "hide on session change");
  selected = sessionId;
  await toggle.click();
  await until(() => a.view.getVisible(), "dock session restore");
  await a.wc.executeJavaScript('document.querySelector("#close").click()');
  await waitForCleanup(a);
  await until(() => b.view.getVisible(), "dock fallback");
  const third = await launch();
  owner.destroy();
  await waitForCleanup(third);
  await waitForCleanup(b);
  console.log("PASS: cancel, cwd, input/output, focus, resize, Ctrl+C, exit 7, dock switch/restore, cleanup");
}

app.on("window-all-closed", () => {});
app.whenReady().then(main).then(() => app.exit(0)).catch(error => {
  console.error(error);
  for (const w of BrowserWindow.getAllWindows()) w.destroy();
  app.exit(1);
});
