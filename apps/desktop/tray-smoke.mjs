// Native Windows acceptance with a blank window, no runtime or workspace data.
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { app, BrowserWindow, nativeImage } from "electron";
import { installSystemTray } from "./system-tray.mjs";
import { createWindowIcon } from "./window-icon.mjs";

app.setPath("userData", mkdtempSync(path.join(os.tmpdir(), "agenthub-tray-")));
app.on("window-all-closed", () => {});

async function until(check, message) {
  for (let i = 0; i < 100; i++) {
    if (check()) return;
    await delay(40);
  }
  assert.fail(message);
}

async function smoke() {
  const options = { show: false, width: 400, height: 240, webPreferences: { sandbox: true } };
  const fallback = new BrowserWindow(options);
  assert.throws(() => installSystemTray(fallback, nativeImage.createEmpty(), {}), /Missing/);
  fallback.close();
  await until(() => fallback.isDestroyed(), "missing tray must allow closing");

  const win = new BrowserWindow(options);
  await win.loadURL("about:blank");
  let remembered = 0, opened = 0, notices = 0;
  const control = installSystemTray(win, createWindowIcon(), {
    remember: () => remembered++,
    openBrowser: () => opened++,
    quit: () => app.quit(),
  });
  const { tray, menu } = control;
  tray.displayBalloon = () => notices++;
  const click = id => menu.getMenuItemById(id).click();
  const visible = () => win.isVisible() && !win.isMinimized();
  win.showInactive();
  await until(visible, "initial window");
  for (const event of ["click", "double-click"]) {
    win.close();
    await until(() => !win.isVisible(), "close to tray");
    assert.ok(!win.isDestroyed() && !tray.isDestroyed());
    tray.emit(event);
    await until(visible, "restore from tray");
  }
  click("hide");
  await until(() => !win.isVisible(), "hide menu");
  assert.equal(remembered, 3);
  assert.equal(notices, 1);
  click("show");
  await until(visible, "show menu");
  win.minimize();
  await until(() => win.isMinimized(), "minimize");
  tray.emit("click");
  await until(visible, "restore minimized window");
  click("browser");
  assert.equal(opened, 1);
  click("hide");
  app.once("before-quit", () => control.dispose());
  app.once("will-quit", () => {
    assert.ok(tray.isDestroyed() && win.isDestroyed());
    console.log("PASS native tray: close, restore, minimize, menu, notice, fallback, quit");
  });
  click("quit");
}

app.whenReady().then(smoke).catch(error => {
  console.error(error);
  app.exit(1);
});
