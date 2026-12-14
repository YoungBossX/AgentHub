// Private desktop child. Both cwd and environment come from the main process.
const path = require("node:path");
const pty = require("node-pty");

if (!process.send || process.platform !== "win32") throw new Error("Desktop IPC required");
const executable = path.join(process.env.SystemRoot, "System32/WindowsPowerShell/v1.0/powershell.exe");
const shell = pty.spawn(executable, ["-NoLogo", "-NoProfile"], {
  cwd: process.cwd(), env: process.env, cols: 100, rows: 28, useConpty: true, useConptyDll: true,
});
let pending = 0;
let paused = false;
let finished = false;
function notify(message) {
  if (process.connected) process.send(message, () => {});
}
process.once("disconnect", () => {
  if (!finished) shell.kill();
  setTimeout(() => process.exit(0), 1500).unref();
});
shell.onExit(({ exitCode }) => {
  finished = true;
  notify({ code: exitCode });
});
shell.onData(output => {
  pending += output.length;
  if (pending > 256000 && !paused) { paused = true; shell.pause(); }
  notify({ output });
});
process.on("message", ({ data, cols, rows, ack }) => {
  if (finished) return;
  if (data) shell.write(data);
  else if (cols && rows) shell.resize(cols, rows);
  else if (ack && ack <= pending) {
    pending -= ack;
    if (paused && pending < 64000) { paused = false; shell.resume(); }
  }
});
notify({ ready: true });
