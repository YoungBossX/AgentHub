import { app, BrowserWindow, clipboard, dialog, Menu, screen, shell } from "electron";
import { desktopTools } from "./desktop-tools.mjs";
import { readFileSync, renameSync, statSync, writeFileSync } from "node:fs";
import { createConnection } from "node:net";
import path from "node:path";

import { launchLocal, parseOptions } from "../../scripts/local-dev.mjs";
import { createTerminalMenu } from "./terminal.mjs";
import { launchPortable } from "./portable.mjs";
import { installSystemTray, showWorkbench } from "./system-tray.mjs";
import { createWindowIcon } from "./window-icon.mjs";
import { acceptsWorkbenchDocument, parseWorkbenchBounds, workbenchWindowOptions, webUrl as parseWebUrl } from "./window-policy.mjs";

app.setName(app.isPackaged ? "AgentHub Portable" : "AgentHub Desktop Dev");

let runtime;
let window;
let windowReady = false;
let systemTray;
let quitting = false;
let failed = false;

if (!app.requestSingleInstanceLock()) {
  console.error("[desktop] An AgentHub desktop instance is already open. Close it before launching with new settings.");
  app.exit(1);
} else {
  app.on("second-instance", () => {
    if (windowReady && !quitting && !failed) showWorkbench(window);
  });
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", event => {
    event.preventDefault();
    if (quitting) return;
    quitting = true;
    systemTray?.dispose();
    systemTray = undefined;
    rememberPlacement(window);
    window?.destroy();
    void closeRuntime().finally(() => app.exit(failed ? 1 : 0));
  });
  process.on("SIGINT", () => app.quit());
  process.on("SIGTERM", () => app.quit());
  const controlPath = !app.isPackaged && process.env.AGENTHUB_DESKTOP_CONTROL;
  if (controlPath) {
    const control = createConnection(controlPath);
    control.on("error", error => {
      failed = true;
      console.error(`[desktop] Launcher control: ${error.message}`);
    });
    control.once("close", () => app.quit());
    control.resume();
  }
  void app.whenReady().then(start).catch(showFailure);
}

async function start() {
  if (quitting) return;
  if (app.isPackaged) {
    runtime = launchPortable(path.join(process.resourcesPath, "runtime"), app.getPath("userData"), process.env);
  } else {
    const appPath = app.getAppPath();
    const appArg = process.argv.findIndex((arg, index) => index > 0 && path.relative(appPath, arg) === "");
    if (appArg < 1) throw new Error("Start the development app with pnpm dev:desktop.");
    const options = parseOptions(process.argv.slice(appArg + 1));
    const nodeExecutable = process.env.AGENTHUB_DESKTOP_NODE;
    if (!nodeExecutable || !path.isAbsolute(nodeExecutable)) throw new Error("Start the app with pnpm dev:desktop.");
    runtime = launchLocal(options, process.env, { nodeExecutable, verifyIdentity: true });
  }
  void runtime.failure.then(showFailure);
  const { webUrl, apiUrl, launchIdentity } = await runtime.ready;
  if (quitting || failed) return;

  const origin = new URL(webUrl).origin;
  const placement = readPlacement();
  const display = placement
    ? screen.getDisplayMatching(placement)
    : screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
  const icon = createWindowIcon();
  window = new BrowserWindow({
    title: "AgentHub",
    icon,
    ...workbenchWindowOptions(display.workArea, placement),
    show: false,
    webPreferences: { partition: "persist:agenthub-workbench", nodeIntegration: false, contextIsolation: true, sandbox: true, webviewTag: false },
  });
  window.on("closed", () => { window = undefined; windowReady = false; });
  const contents = window.webContents;
  const allowedWorkbench = url => parseWebUrl(url)?.origin === origin;
  contents.session.webRequest.onHeadersReceived((details, callback) => {
    const cancel = details.resourceType === "mainFrame" && !acceptsWorkbenchDocument(details, origin, launchIdentity);
    callback({ cancel });
  });
  contents.on("will-navigate", (event, legacyUrl) => {
    if (!allowedWorkbench(event.url ?? legacyUrl)) event.preventDefault();
  });
  contents.on("will-redirect", (event, legacyUrl, _inPlace, legacyIsMainFrame) => {
    if ((event.isMainFrame ?? legacyIsMainFrame) && !allowedWorkbench(event.url ?? legacyUrl)) event.preventDefault();
  });
  contents.setWindowOpenHandler(({ url }) => {
    const target = parseWebUrl(url);
    if (target && (target.protocol === "https:" || target.origin === origin || target.origin === apiUrl)) {
      void openInBrowser(target.href);
    }
    return { action: "deny" };
  });
  const canCopy = (requester, permission, requestingOrigin, details) => (
    requester === contents && permission === "clipboard-sanitized-write" && details.isMainFrame && allowedWorkbench(requestingOrigin)
  );
  contents.session.setPermissionRequestHandler((requester, permission, callback, details) =>
    callback(canCopy(requester, permission, details.requestingUrl, details)));
  contents.session.setPermissionCheckHandler(canCopy);
  const terminal = createTerminalMenu(window, {
    apiUrl, launchIdentity, origin,
    nodeExecutable: app.isPackaged ? path.join(process.resourcesPath, "runtime/node/node.exe") : process.env.AGENTHUB_DESKTOP_NODE,
    workspace: app.isPackaged ? path.join(app.getPath("userData"), "workspace") : path.resolve(app.getAppPath(), "../.."),
  });
  const openBrowser = () => {
    const current = window?.webContents.getURL();
    void openInBrowser(allowedWorkbench(current) ? current : webUrl);
  };
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: "AgentHub", submenu: [
      { id: "open-workbench-in-browser", label: "在浏览器打开工作台", click: openBrowser },
      { type: "separator" },
      { label: "退出", role: "quit" },
    ] },
    { label: "编辑", submenu: [
      { label: "撤销", role: "undo" },
      { label: "重做", role: "redo" },
      { type: "separator" },
      { label: "剪切", role: "cut" },
      { label: "复制", role: "copy" },
      { label: "粘贴", role: "paste" },
      { label: "删除", role: "delete" },
      { type: "separator" },
      { label: "全选", role: "selectAll" },
    ] },
    terminal,
    desktopTools(window, { dialog, clipboard }),
    { label: "视图", submenu: [
      { label: "放大", role: "zoomIn" },
      { label: "缩小", role: "zoomOut" },
      { label: "实际大小", role: "resetZoom" },
    ] },
    { label: "窗口", submenu: [{ label: "最小化", role: "minimize" }, { label: "重新载入", role: "reload" }] },
  ]));
  await window.loadURL(webUrl);
  if (!quitting && !failed && window) {
    windowReady = true;
    try {
      systemTray = installSystemTray(window, icon, {
        openBrowser, quit: () => app.quit(), remember: () => rememberPlacement(window),
      });
      console.log("[desktop] System tray ready.");
    } catch (error) {
      window.once("close", () => rememberPlacement(window));
      console.warn(`[desktop] System tray unavailable; closing the window will exit. ${error.message}`);
    }
    window.show();
  }
  console.log(`[desktop] Workbench: ${webUrl}`);
}

function placementFile() { return path.join(app.getPath("userData"), "workbench-window.json"); }

function readPlacement() {
  try {
    const file = placementFile();
    if (statSync(file).size > 1024) return null;
    return parseWorkbenchBounds(JSON.parse(readFileSync(file, "utf8")));
  } catch {
    return null;
  }
}

function rememberPlacement(workbench) {
  if (!windowReady || !workbench || workbench.isDestroyed()) return;
  const bounds = parseWorkbenchBounds(workbench.getNormalBounds());
  if (!bounds) return;
  const file = placementFile();
  try {
    writeFileSync(file + ".next", JSON.stringify(bounds), { encoding: "utf8", mode: 0o600 });
    renameSync(file + ".next", file);
  } catch {
    // Window preferences are optional; never block workspace shutdown.
  }
}

async function openInBrowser(url) {
  try { await shell.openExternal(url); }
  catch (error) { console.error(`[desktop] Could not open browser: ${error.message}`); }
}

async function closeRuntime() {
  try { await runtime?.stop(); }
  catch (error) { failed = true; console.error(`[desktop] ${error.message}`); }
}

async function showFailure(error) {
  if (quitting || failed) return;
  failed = true;
  systemTray?.dispose();
  systemTray = undefined;
  console.error(`[desktop] ${error.message}`);
  window?.hide();
  await closeRuntime();
  if (quitting) return;
  await dialog.showMessageBox({ type: "error", title: "AgentHub", message: "工作台服务未能运行", detail: error.message });
  app.quit();
}
