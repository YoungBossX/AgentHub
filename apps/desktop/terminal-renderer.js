(() => {
  const bridge = window.sessionTerminal;
  const status = document.getElementById("status");
  const host = document.querySelector("main");
  const terminal = new Terminal({
    fontFamily: 'Consolas, "Microsoft YaHei UI", monospace', fontSize: 15,
    cursorBlink: true, scrollback: 5000, allowProposedApi: false,
    theme: { background: "#101722", foreground: "#e6edf7", cursor: "#70ddba" },
  });
  const fit = new FitAddon.FitAddon();
  terminal.loadAddon(fit);
  terminal.open(host);
  const observer = new ResizeObserver(() => fit.fit());
  terminal.onResize(({ cols, rows }) => bridge.resize(cols, rows));
  terminal.onData(data => {
    for (let i = 0; i < data.length; i += 32768) bridge.input(data.slice(i, i + 32768));
  });
  document.getElementById("clear").onclick = () => { terminal.clear(); terminal.focus(); };
  bridge.onTabs((count, active) => {
    document.getElementById("panel").hidden = false;
    const tabs = document.getElementById("tabs");
    tabs.replaceChildren();
    for (let i = 0; i < count; i++) {
      const tab = document.createElement("button");
      tab.textContent = "终端 " + (i + 1);
      tab.setAttribute("aria-pressed", String(i === active));
      tab.onclick = () => bridge.panel(i);
      tabs.append(tab);
    }
    requestAnimationFrame(() => { fit.fit(); terminal.focus(); });
  });
  for (const action of ["new", "hide", "close"]) {
    document.getElementById(action).onclick = () => bridge.panel(action);
  }
  bridge.onOpen(cwd => {
    const label = document.getElementById("path");
    label.textContent = label.title = cwd;
    observer.observe(host);
    fit.fit();
    terminal.focus();
    status.textContent = "运行中";
  });
  bridge.onOutput(data => terminal.write(data, () => bridge.ack(data.length)));
  bridge.onExit(code => {
    terminal.options.disableStdin = true;
    terminal.options.cursorBlink = false;
    status.className = "stopped";
    status.textContent = code === null ? "终端不可用，请重新打开会话并检查依赖" : "进程已退出 · 退出码 " + code;
  });
  bridge.ready();
})();
