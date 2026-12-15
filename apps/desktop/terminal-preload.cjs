const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("sessionTerminal", {
  ready: () => ipcRenderer.send("terminal:ready"),
  panel: action => ipcRenderer.send("terminal:panel", action),
  onTabs: fn => { ipcRenderer.on("terminal:tabs", (_, count, active) => fn(count, active)); },
  onOpen: fn => { ipcRenderer.once("terminal:open", (_, cwd) => fn(cwd)); },
  onOutput: fn => { ipcRenderer.on("terminal:output", (_, data) => fn(data)); },
  onExit: fn => { ipcRenderer.once("terminal:exit", (_, code) => fn(code)); },
  input: value => ipcRenderer.send("terminal:input", value),
  resize: (cols, rows) => ipcRenderer.send("terminal:resize", cols, rows),
  ack: count => ipcRenderer.send("terminal:ack", count),
});
