import { BrowserWindow, dialog } from "electron";
import { fork } from "node:child_process";
import { realpathSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { confirmTarget, selectedSession, shellEnvironment, validSize } from "./terminal-policy.mjs";

const local = file => fileURLToPath(new URL(file, import.meta.url));
const page = local("terminal.html");
const pageUrl = pathToFileURL(page).href;

export function createTerminalMenu(owner, runtime) {
  const windows = new Map();
  let opening = false;
  owner.once("closed", () => {
    for (const child of windows.values()) child.destroy();
  });

  async function open() {
    if (opening || owner.isDestroyed()) return;
    opening = true;
    try {
      const address = () => owner.webContents.getURL();
      const target = await confirmTarget(runtime, address, async ({ id, cwd }) => {
        const existing = windows.get(id);
        if (existing) {
          if (existing.isMinimized()) existing.restore();
          existing.focus();
          return false;
        }
        const result = await dialog.showMessageBox(owner, {
          type: "warning", title: "AgentHub · 会话终端",
          message: "在此会话工作树中打开 Windows PowerShell？",
          detail: cwd + "\n\n终端拥有当前 Windows 用户的完整权限，可访问此目录之外的文件。命令无需 Bot 审批。请避免与运行中的任务同时修改文件。",
          buttons: ["取消", "打开终端"], defaultId: 0, cancelId: 0, noLink: true,
        });
        return result.response === 1;
      });
      if (!target || owner.isDestroyed()) return;
      const child = openTerminal(owner, target, runtime);
      windows.set(target.id, child);
      child.once("closed", () => windows.delete(target.id));
    } catch (error) {
      if (!owner.isDestroyed()) await dialog.showMessageBox(owner, {
        type: "error", message: "无法打开会话终端",
        detail: error.message.startsWith("请") ? error.message : "请重新打开会话并检查本机服务和终端依赖。",
      });
    } finally {
      opening = false;
    }
  }

  return { label: "终端", submenu: [
    { id: "session-terminal", label: "打开会话终端", accelerator: "Ctrl+Alt+T", click: open },
  ] };
}

function openTerminal(owner, target, runtime) {
  const child = new BrowserWindow({
    title: "PowerShell · " + target.id.slice(0, 8), parent: owner, show: false,
    width: 920, height: 570, minWidth: 420, minHeight: 260, backgroundColor: "#101722",
    webPreferences: {
      preload: local("terminal-preload.cjs"), partition: "agenthub-terminal",
      nodeIntegration: false, contextIsolation: true, sandbox: true, webviewTag: false, devTools: false,
    },
  });
  child.removeMenu();
  const contents = child.webContents;
  contents.session.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
  contents.session.setPermissionCheckHandler(() => false);
  contents.setWindowOpenHandler(() => ({ action: "deny" }));
  contents.on("will-navigate", event => event.preventDefault());
  contents.on("will-attach-webview", event => event.preventDefault());
  contents.once("render-process-gone", () => child.destroy());
  // Keep native ConPTY lifetime independent of the Electron main process.
  let host;
  function send(message) {
    if (host?.connected) host.send(message, () => {});
  }
  function dispose() {
    if (host?.connected) host.disconnect();
    host = null;
  }
  function stopped(code) {
    dispose();
    if (!contents.isDestroyed()) contents.send("terminal:exit", code);
  }
  child.once("closed", dispose);
  const trusted = event => event.senderFrame === contents.mainFrame && event.senderFrame?.url === pageUrl;
  contents.ipc.on("terminal:input", (event, data) => {
    if (trusted(event) && typeof data === "string" && data.length <= 65536) send({ data });
  });
  contents.ipc.on("terminal:resize", (event, cols, rows) => {
    if (trusted(event) && validSize(cols, rows)) send({ cols, rows });
  });
  contents.ipc.on("terminal:ack", (event, ack) => {
    if (trusted(event) && Number.isSafeInteger(ack) && ack > 0) send({ ack });
  });
  // Wait for the isolated renderer to install its handlers before creating a shell.
  const timer = setTimeout(() => {
    if (!child.isDestroyed()) child.destroy();
    if (!owner.isDestroyed()) void dialog.showMessageBox(owner, { type: "error", message: "终端组件未能启动，请检查桌面依赖。" });
  }, 15000);
  child.once("closed", () => clearTimeout(timer));
  contents.ipc.once("terminal:ready", event => {
    if (!trusted(event)) return;
    clearTimeout(timer);
    child.show();
    try {
      if (owner.isDestroyed() || selectedSession(owner.webContents.getURL(), runtime.origin) !== target.id ||
          realpathSync.native(target.cwd) !== target.cwd || !path.isAbsolute(runtime.nodeExecutable)) {
        throw new Error("Terminal context changed");
      }
      host = fork(local("terminal-host.cjs"), [], {
        execPath: runtime.nodeExecutable, execArgv: [], cwd: target.cwd, windowsHide: true,
        env: shellEnvironment(process.env), stdio: ["ignore", "ignore", "ignore", "ipc"],
      });
      host.on("message", message => {
        if (!host || contents.isDestroyed()) return;
        if (message.ready) contents.send("terminal:open", target.cwd);
        else if (typeof message.output === "string") contents.send("terminal:output", message.output);
        else stopped(message.code ?? null);
      });
      host.once("error", () => stopped(null));
      host.once("exit", () => { if (host) stopped(null); });
    } catch {
      stopped(null);
    }
  });
  void child.loadFile(page).catch(() => {
    if (!child.isDestroyed()) child.destroy();
    if (!owner.isDestroyed()) void dialog.showMessageBox(owner, { type: "error", message: "无法加载本地终端页面。" });
  });
  return child;
}
