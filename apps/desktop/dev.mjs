import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { once } from "node:events";
import { access, readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { createServer } from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { checkPort, parseOptions } from "../../scripts/local-dev.mjs";

const usage = "pnpm dev:desktop [--api-port 8000] [--web-port 3000] [--demo-api]";
const require = createRequire(import.meta.url);

try {
  const options = parseOptions(process.argv.slice(2));
  if (options.help) {
    console.log(usage);
  } else {
    if (options.doctor) throw new Error("Use pnpm doctor:local to check the development environment.");
    await launch(options);
  }
} catch (error) {
  console.error(`[desktop] ${error.message}`);
  process.exitCode = 1;
}

async function launch(options) {
  if (process.platform !== "win32" || process.arch !== "x64") {
    throw new Error("Desktop development currently requires Windows x64.");
  }
  const [major, minor] = process.versions.node.split(".").map(Number);
  if (!(major === 22 && minor >= 12) && major < 24) {
    throw new Error("Desktop development requires Node ^22.12.0 or >=24.0.0.");
  }

  let executable;
  try {
    // Reading the installed binary path avoids the npm wrapper's lazy download.
    const electronDir = path.dirname(require.resolve("electron"));
    const installedName = (await readFile(path.join(electronDir, "path.txt"), "utf8")).trim();
    if (installedName !== "electron.exe") throw new Error("Unexpected Electron binary path");
    executable = path.join(electronDir, "dist", installedName);
    await access(executable);
  } catch {
    throw new Error("Electron is not installed. Run pnpm install --frozen-lockfile and pnpm setup:desktop.");
  }

  const ports = [[options.apiPort, "API"], [options.webPort, "Web"]];
  if (options.demoApi) ports.push([5174, "Demo API"]);
  const checks = await Promise.allSettled(ports.map(([port, label]) => checkPort(port, label)));
  const problems = checks.filter(result => result.status === "rejected");
  if (problems.length) {
    throw new Error(`${problems.map(result => result.reason.message).join("\n")}\n如果浏览器版正从同一项目运行，请先正常退出它再启动桌面版。当前程序不会关闭已有服务。`);
  }

  const desktopDir = fileURLToPath(new URL(".", import.meta.url));
  const args = [desktopDir, "--api-port", String(options.apiPort), "--web-port", String(options.webPort)];
  if (options.demoApi) args.push("--demo-api");
  const controlPath = `\\\\.\\pipe\\agenthub-desktop-${randomUUID()}`;
  const env = { ...process.env, AGENTHUB_DESKTOP_NODE: process.execPath, AGENTHUB_DESKTOP_CONTROL: controlPath };
  delete env.ELECTRON_RUN_AS_NODE;

  // A Windows GUI process does not reliably receive an inherited stdin pipe.
  let control;
  let stopping = false;
  const server = createServer(socket => {
    control = socket;
    socket.on("error", () => socket.destroy());
    if (stopping) socket.end();
  });
  server.maxConnections = 1;
  await once(server.listen(controlPath), "listening");
  const requestStop = () => {
    stopping = true;
    control?.end();
  };
  const onInput = chunk => { if (String(chunk).trim() === "stop") requestStop(); };
  process.on("SIGINT", requestStop);
  process.on("SIGTERM", requestStop);
  process.stdin.on("data", onInput);
  process.stdin.resume();
  try {
    const child = spawn(executable, args, { env, shell: false, stdio: ["ignore", "inherit", "inherit"] });
    process.exitCode = await new Promise((resolve, reject) => {
      child.once("error", reject);
      child.once("exit", (code) => resolve(code ?? 1));
    });
  } finally {
    process.removeListener("SIGINT", requestStop);
    process.removeListener("SIGTERM", requestStop);
    process.stdin.removeListener("data", onInput);
    process.stdin.pause();
    control?.destroy();
    server.close();
  }
}
