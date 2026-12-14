import { Menu, Tray } from "electron";

export function showWorkbench(window) {
  if (!window || window.isDestroyed()) return;
  if (window.isMinimized()) window.restore();
  window.show();
  window.focus();
}

// Attach the close handler only after the icon and its exit menu are usable.
export function installSystemTray(window, icon, { openBrowser, quit, remember }) {
  if (icon.isEmpty()) throw new Error("Missing AgentHub tray icon");
  const tray = new Tray(icon.resize({ width: 32, height: 32, quality: "best" }));
  let endingSession = false;
  let notified = false;
  const show = () => showWorkbench(window);
  const hide = () => {
    if (window.isDestroyed() || tray.isDestroyed()) return;
    remember();
    window.hide();
    if (!notified) {
      notified = true;
      try {
        tray.displayBalloon({
          title: "AgentHub 正在后台运行",
          content: "点击托盘图标恢复窗口，右键选择「退出 AgentHub」可停止服务。",
          silent: true,
        });
      } catch { /* Windows may disable notifications. */ }
    }
  };
  function onClose(event) {
    if (endingSession || tray.isDestroyed()) return;
    event.preventDefault();
    hide();
  }
  function dispose() {
    window.removeListener("close", onClose);
    if (!tray.isDestroyed()) tray.destroy();
  }
  try {
    const menu = Menu.buildFromTemplate([
      { id: "show", label: "显示工作台", click: show },
      { id: "hide", label: "隐藏到托盘", click: hide },
      { id: "browser", label: "在浏览器打开工作台", click: openBrowser },
      { type: "separator" },
      { id: "quit", label: "退出 AgentHub", click: quit },
    ]);
    tray.setToolTip("AgentHub · 点击显示工作台，右键打开菜单");
    tray.setContextMenu(menu);
    tray.on("click", show);
    tray.on("double-click", show);
    tray.on("balloon-click", show);
    window.once("query-session-end", () => { endingSession = true; });
    window.on("close", onClose);
    window.once("closed", dispose);
    return { tray, menu, dispose };
  } catch (error) {
    dispose();
    throw error;
  }
}
