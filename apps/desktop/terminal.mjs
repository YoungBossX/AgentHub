import { BrowserWindow, WebContentsView, dialog } from "electron";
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
  const panels = new Set();
  let active, remembered, css, layout = 0;
  let opening = false;
  owner.once("closed", () => {
    for (const child of windows.values()) child.destroy();
    for (const entry of panels) entry.contents.close();
  });

  function current() {
    try { return selectedSession(owner.webContents.getURL(), runtime.origin); }
    catch { return null; }
  }
  const tabs = () => Array.from(panels).filter(entry => entry.id === current());
  function arrange() {
    if (owner.isDestroyed()) return;
    const generation = ++layout;
    const parent = owner.webContents;
    if (css) { void parent.removeInsertedCSS(css).catch(() => {}); css = undefined; }
    if (!active) return;
    const [width, height] = owner.getContentSize();
    const size = Math.max(150, Math.round(height * 0.38));
    active.view.setBounds({ x: 0, y: height - size, width, height: size });
    const offset = Math.round(size / parent.getZoomFactor());
    void parent.insertCSS(`.workspace-viewport {height:calc(100dvh - ${offset}px)!important}
      dialog[aria-label="工作台命令"] {max-height:calc(88dvh - ${offset}px)!important;bottom:auto!important}`).then(key => {
      if (layout === generation) css = key;
      else if (!parent.isDestroyed()) return parent.removeInsertedCSS(key);
    }).catch(() => {});
  }
  function show(next) {
    if (owner.isDestroyed()) return;
    if (active && !active.contents.isDestroyed()) active.view.setVisible(false);
    active = next;
    if (next) {
      remembered = next;
      next.view.setVisible(true);
      next.contents.send("terminal:tabs", tabs().length, tabs().indexOf(next));
      next.contents.focus();
    } else owner.webContents.focus();
    arrange();
  }
  owner.on("resize", arrange);
  owner.webContents.on("zoom-changed", arrange);
  owner.webContents.on("did-start-navigation", (event, _url, samePage, mainFrame) => {
    if ((event.isMainFrame ?? mainFrame) && !(event.isSameDocument ?? samePage) && active) show();
  });
  owner.webContents.on("did-navigate-in-page", (event, _url, mainFrame) => {
    if ((event.isMainFrame ?? mainFrame) && active && active.id !== current()) show();
  });

  function dock(target) {
    const view = new WebContentsView({ webPreferences: terminalPreferences() });
    const contents = view.webContents;
    const entry = { id: target.id, cwd: target.cwd, view, contents };
    view.setVisible(false);
    owner.contentView.addChildView(view);
    panels.add(entry);
    contents.once("destroyed", () => {
      panels.delete(entry);
      if (remembered === entry) remembered = undefined;
      if (owner.isDestroyed()) return;
      owner.contentView.removeChildView(view);
      if (active === entry) show(tabs().at(-1));
      else if (active?.id === entry.id) show(active);
    });
    contents.ipc.on("terminal:panel", (event, action) => {
      if (entry !== active || !trusted(contents, event) || entry.id !== current()) return;
      if (action === "close") contents.close();
      else if (action === "hide") show();
      else if (action === "new") void open(true);
      else if (Number.isInteger(action) && tabs()[action]) show(tabs()[action]);
    });
    attachShell(owner, target, runtime, contents, () => show(entry), () => contents.close(),
      () => active === entry && entry.id === current());
  }
  async function open(embedded = false, restore = false) {
    if (opening || owner.isDestroyed()) return;
    opening = true;
    try {
      const address = () => owner.webContents.getURL();
      const target = await confirmTarget(runtime, address, async ({ id, cwd }) => {
        const existing = !embedded && windows.get(id);
        if (existing) {
          if (existing.isMinimized()) existing.restore();
          existing.focus();
          return false;
        }
        if (restore) {
          const entry = tabs().includes(remembered) ? remembered : tabs().at(-1);
          if (entry && entry.cwd === cwd) { show(entry); return false; }
        }
        if (embedded && (tabs().length >= 6 || panels.size >= 12)) {
          throw new Error("请先关闭部分终端。每个会话最多 6 个内嵌终端，桌面合计最多 12 个。");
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
      if (embedded) return dock(target);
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
    { id: "session-terminal", label: "打开会话终端", accelerator: "Ctrl+Alt+T", click: () => open() },
    { id: "dock-toggle", label: "显示或隐藏内嵌终端", accelerator: "Ctrl+`", click: () => active ? show() : open(true, true) },
    { id: "dock-new", label: "新建内嵌终端", accelerator: "Ctrl+Shift+`", click: () => open(true) },
    { label: "关闭全部内嵌终端…", click: async () => {
      if (owner.isDestroyed() || !panels.size) return;
      const snapshot = Array.from(panels);
      const { response } = await dialog.showMessageBox(owner, {
        type: "warning", message: "结束所有会话的 " + snapshot.length + " 个内嵌终端？",
        detail: "正在运行的命令会中断。独立终端窗口不受影响。",
        buttons: ["取消", "全部结束"], cancelId: 0, defaultId: 0,
      });
      if (response === 1) for (const entry of snapshot) if (panels.has(entry)) entry.contents.close();
    } },
  ] };
}

function terminalPreferences() {
  return {
    preload: local("terminal-preload.cjs"), partition: "agenthub-terminal",
    nodeIntegration: false, contextIsolation: true, sandbox: true, webviewTag: false, devTools: false,
  };
}

function openTerminal(owner, target, runtime) {
  const child = new BrowserWindow({
    title: "PowerShell · " + target.id.slice(0, 8), parent: owner, show: false,
    width: 920, height: 570, minWidth: 420, minHeight: 260, backgroundColor: "#101722",
    webPreferences: terminalPreferences(),
  });
  child.removeMenu();
  attachShell(owner, target, runtime, child.webContents, () => child.show(), () => child.destroy(), () => true);
  return child;
}

function trusted(contents, event) {
  return event.senderFrame === contents.mainFrame && event.senderFrame?.url === pageUrl;
}

function attachShell(owner, target, runtime, contents, reveal, close, acceptsInput) {
  contents.session.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));
  contents.session.setPermissionCheckHandler(() => false);
  contents.setWindowOpenHandler(() => ({ action: "deny" }));
  contents.on("will-navigate", event => event.preventDefault());
  contents.on("will-attach-webview", event => event.preventDefault());
  contents.once("render-process-gone", close);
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
  contents.once("destroyed", dispose);
  contents.ipc.on("terminal:input", (event, data) => {
    if (trusted(contents, event) && acceptsInput() && typeof data === "string" && data.length <= 65536) send({ data });
  });
  contents.ipc.on("terminal:resize", (event, cols, rows) => {
    if (trusted(contents, event) && validSize(cols, rows)) send({ cols, rows });
  });
  contents.ipc.on("terminal:ack", (event, ack) => {
    if (trusted(contents, event) && Number.isSafeInteger(ack) && ack > 0) send({ ack });
  });
  // Wait for the isolated renderer to install its handlers before creating a shell.
  const timer = setTimeout(() => {
    if (!contents.isDestroyed()) close();
    if (!owner.isDestroyed()) void dialog.showMessageBox(owner, { type: "error", message: "终端组件未能启动，请检查桌面依赖。" });
  }, 15000);
  contents.once("destroyed", () => clearTimeout(timer));
  contents.ipc.once("terminal:ready", event => {
    if (!trusted(contents, event)) return;
    clearTimeout(timer);
    try {
      if (owner.isDestroyed() || selectedSession(owner.webContents.getURL(), runtime.origin) !== target.id ||
          realpathSync.native(target.cwd) !== target.cwd || !path.isAbsolute(runtime.nodeExecutable)) {
        throw new Error("Terminal context changed");
      }
      reveal();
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
      if (!contents.isDestroyed()) close();
    }
  });
  void contents.loadFile(page).catch(() => {
    if (!contents.isDestroyed()) close();
    if (!owner.isDestroyed()) void dialog.showMessageBox(owner, { type: "error", message: "无法加载本地终端页面。" });
  });
}
