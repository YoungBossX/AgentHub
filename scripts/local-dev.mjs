import { spawn, execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { lstatSync, realpathSync } from "node:fs";
import { access, constants } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { browserBlockedPorts, checkLocalPort as checkPort } from "./local-port-check.mjs";

export { checkPort };

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const host = "127.0.0.1";
const LAUNCH_ID_HEADER = "X-AgentHub-Launch-Id";
const systemKeys = new Set([
  "APPDATA", "CI", "COLORTERM", "COMSPEC", "COREPACK_HOME", "FORCE_COLOR",
  "HOME", "HOMEDRIVE", "HOMEPATH", "LANG", "LC_ALL", "LC_CTYPE", "LOCALAPPDATA",
  "NODE_ENV", "NO_COLOR", "PATH", "PATHEXT", "PNPM_HOME", "PNPM_STORE_PATH",
  "SHELL", "SYSTEMROOT", "TEMP", "TERM", "TMP", "TMPDIR", "TZ", "USERPROFILE", "WINDIR",
]);

export function parseOptions(args, env = process.env) {
  const options = {
    apiPort: env.AGENTHUB_API_PORT || "8000",
    webPort: env.AGENTHUB_WEB_PORT || "3000",
    demoApi: false, doctor: false, help: false,
  };
  for (let index = 0; index < args.length; index += 1) {
    const arg = args[index];
    if (arg === "--") continue; // pnpm run forwarding separator
    if (arg === "--demo-api") options.demoApi = true;
    else if (arg === "--doctor") options.doctor = true;
    else if (arg === "--help" || arg === "-h") options.help = true;
    else if (arg === "--api-port" || arg === "--web-port") {
      if (!args[index + 1] || args[index + 1].startsWith("--")) {
        throw new Error(`${arg} requires a numeric port.`);
      }
      options[arg === "--api-port" ? "apiPort" : "webPort"] = args[++index];
    } else throw new Error("Unsupported option. Run pnpm dev:local --help.");
  }
  if (options.help) return options;
  for (const key of ["apiPort", "webPort"]) {
    const raw = String(options[key]);
    if (!/^\d+$/.test(raw) || Number(raw) < 1024 || Number(raw) > 65535) {
      throw new Error(`${key}: use a port between 1024 and 65535.`);
    }
    options[key] = Number(raw);
    if (browserBlockedPorts.has(options[key])) {
      throw new Error(`${key}: this port is blocked by browsers; use 3001 or 8001 instead.`);
    }
  }
  const ports = [options.apiPort, options.webPort, ...(options.demoApi ? [5174] : [])];
  if (new Set(ports).size !== ports.length) throw new Error("Selected service ports must be distinct.");
  return options;
}

export function projectEnvironment(env) {
  return Object.fromEntries(Object.entries(env).filter(([key]) =>
    systemKeys.has(key.toUpperCase()) || /^(NEXT_PUBLIC_|PUBLIC_|VITE_)/i.test(key)));
}

function nativeFile(file) {
  try {
    return lstatSync(file, { throwIfNoEntry: false })?.isFile() &&
      realpathSync.native(file).toLowerCase() === file.toLowerCase();
  } catch { return false; }
}

function findWindowsCodex(env, { platform = process.platform, arch = process.arch, isFile = nativeFile }) {
  if (platform !== "win32" || env.CODEX_CLI_PATH !== undefined) return;
  const cpu = { x64: "x86_64", arm64: "aarch64" }[arch];
  for (const entry of (env.PATH ?? env.Path ?? "").split(";")) {
    const dir = path.win32.normalize(entry.trim().replace(/^"(.+)"$/, "$1"));
    if (!/^[a-z]:\\/i.test(dir) || /\\(node_modules|\.worktrees)(\\|$)/i.test(dir)) continue;
    const lower = dir.toLowerCase();
    if ([repoRoot, process.cwd()].some(root => lower === root.toLowerCase() ||
        lower.startsWith(root.toLowerCase() + "\\"))) continue;
    const direct = path.win32.join(dir, "codex.exe");
    if (isFile(direct)) return direct;
    // A global npm shim indicates a package layout. Never execute the shim.
    if (!cpu || !isFile(path.win32.join(dir, "codex.cmd"))) continue;
    const pkg = path.win32.join(dir, "node_modules/@openai/codex");
    const vendor = "vendor/" + cpu + "-pc-windows-msvc/bin/codex.exe";
    for (const root of [path.win32.join(pkg, "node_modules/@openai/codex-win32-" + arch), pkg]) {
      const file = path.win32.join(root, vendor);
      if (isFile(file)) return file;
    }
  }
}

export function serviceEnvironments(options, env = process.env, runtime = {}) {
  const codex = findWindowsCodex(env, runtime);
  return {
    api: { ...env, ...(codex ? { CODEX_CLI_PATH: codex } : {}),
      AGENTHUB_FRONTEND_ORIGIN: `http://${host}:${options.webPort}`,
      AGENTHUB_MCP_GATEWAY_ORIGIN: `http://${host}:${options.apiPort}`, PYTHONIOENCODING: "utf-8" },
    web: { ...projectEnvironment(env), BACKEND_URL: `http://${host}:${options.apiPort}`, NEXT_TELEMETRY_DISABLED: "1" },
    demoApi: { ...projectEnvironment(env), PYTHONIOENCODING: "utf-8" },
  };
}

function commandOutput(command, args, options = {}) {
  return new Promise((resolve, reject) => {
    execFile(command, args, { timeout: 15000, maxBuffer: 65536, windowsHide: true, ...options }, (error, stdout) => {
      if (error) reject(new Error("Command failed or timed out."));
      else resolve(stdout.trim());
    });
  });
}

async function executable(candidate) {
  try {
    await access(candidate, process.platform === "win32" ? constants.F_OK : constants.X_OK);
    return true;
  } catch { return false; }
}

export async function resolvePython(root, env = process.env) {
  if (env.AGENTHUB_PYTHON_BIN) {
    const override = path.resolve(root, env.AGENTHUB_PYTHON_BIN);
    if (!await executable(override)) throw new Error("AGENTHUB_PYTHON_BIN is not executable. Set it to an installed Python 3.11+ interpreter.");
    return override;
  }
  const candidates = [path.join(root, ".venv/bin/python"), path.join(root, ".venv/Scripts/python.exe")];
  try {
    const common = await commandOutput("git", ["-C", root, "rev-parse", "--git-common-dir"]);
    const commonRoot = path.dirname(path.resolve(root, common));
    candidates.push(path.join(commonRoot, ".venv/bin/python"), path.join(commonRoot, ".venv/Scripts/python.exe"));
  } catch { /* Git diagnostics below report a missing command separately. */ }
  if (env.CONDA_PREFIX) candidates.push(path.join(env.CONDA_PREFIX, "bin/python"), path.join(env.CONDA_PREFIX, "python.exe"));
  for (const candidate of candidates) if (await executable(candidate)) return candidate;
  throw new Error("Missing Python environment. Create .venv, activate Conda, or set AGENTHUB_PYTHON_BIN; see docs/local-usage.md.");
}

async function checkDatabase(python, root, env) {
  // Match the API's config and relative SQLite paths. Never invoke startup or migration here.
  const { code, output } = await new Promise(resolve => {
    execFile(python, ["-B", "-m", "app.db_migrations", "status"], {
      cwd: path.join(root, "apps/api"), env: { ...env, PYTHONIOENCODING: "utf-8" },
      timeout: 15000, maxBuffer: 65536, windowsHide: true,
    }, (error, stdout) => resolve({ code: error ? error.code : 0, output: stdout }));
  });
  // Never propagate raw configuration errors, SQLite paths or untrusted schema names.
  let report;
  try { report = JSON.parse(output); } catch { /* Fail closed below. */ }
  if (code === 0 && report?.state === "empty") return "empty";
  if (code === 0 && report?.state === "current" && report.head && report.head === report.revision) return "current";
  if (code === 2 && ["legacy-compatible", "upgrade-required"].includes(report?.state)) {
    throw new Error("数据库需要升级。请先运行 pnpm db:status，停止服务后按 docs/database-migrations.md 使用 pnpm db:migrate --backup-dir <新的外部目录> 离线备份并升级。");
  }
  if (code === 1 && report?.state === "incompatible") {
    throw new Error("数据库结构不兼容。请运行 pnpm db:status 核对结构和备份，保留原库。");
  }
  throw new Error("无法核验数据库。请检查 API 配置、文件访问权限和依赖，运行 pnpm db:status 查看详情。");
}

export async function preflight(options, root = repoRoot, env = process.env) {
  const [major, minor] = process.versions.node.split(".").map(Number);
  if (!((major === 20 && minor >= 19) || (major === 22 && minor >= 12) || major >= 24)) {
    throw new Error("Node must match ^20.19.0 || ^22.12.0 || >=24.0.0.");
  }
  try { await commandOutput("git", ["-C", root, "rev-parse", "--show-toplevel"]); }
  catch { throw new Error("Git is missing from PATH or this directory is not a Git checkout."); }
  let nextCli;
  try {
    const webRequire = createRequire(path.join(root, "apps/web/package.json"));
    nextCli = webRequire.resolve("next/dist/bin/next");
    for (const name of ["react", "react-dom", "@tailwindcss/postcss"]) webRequire.resolve(name);
    const demoRequire = createRequire(path.join(root, "apps/demo/package.json"));
    for (const name of ["vite", "react", "react-dom"]) demoRequire.resolve(name);
  } catch { throw new Error("Missing Web/Demo dependencies. Run the documented pnpm install/setup commands explicitly first."); }
  const python = await resolvePython(root, env);
  let version;
  try {
    version = await commandOutput(python, ["-c", "import sys; assert sys.version_info >= (3, 11); import fastapi, uvicorn, sqlmodel, pydantic_settings, httpx; from pypdf import apply_configuration; from PIL import Image, ImageOps; print('.'.join(map(str, sys.version_info[:3])))"], { cwd: root, env });
  } catch { throw new Error("Python must be 3.11+ with apps/api/requirements.txt installed in the selected environment. No packages were installed."); }
  // Do not import app.main: doctor must not create SQLite or run startup workers.
  await checkPort(options.apiPort, "API", { launchOptions: options });
  await checkPort(options.webPort, "Web", { launchOptions: options });
  if (options.demoApi) await checkPort(5174, "Demo API", { launchOptions: options });
  const databaseState = await checkDatabase(python, root, env);
  return { python, nextCli, pythonVersion: version, databaseState };
}

export function startService(spec, { quiet = false } = {}) {
  const child = spawn(spec.command, spec.args, {
    cwd: spec.cwd, env: spec.env, shell: false, windowsHide: true,
    detached: process.platform !== "win32", stdio: ["pipe", "pipe", "pipe"],
  });
  const service = { ...spec, child, ready: false, ended: false, failure: null };
  let tail = "";
  child.stdout.on("data", data => {
    if (!quiet) process.stdout.write(data);
    tail = (tail + data.toString()).slice(-4096).replace(/\x1b\[[0-9;]*m/g, "");
    if (tail.includes(spec.readyMarker)) service.ready = true;
  });
  child.stderr.on("data", data => { if (!quiet) process.stderr.write(data); });
  child.stdin.on("error", () => {}); // A child may exit before a stop write.
  service.exit = new Promise(resolve => {
    child.once("error", () => {
      service.failure = `${spec.label} could not start.`;
      service.ended = true;
      resolve();
    });
    child.once("close", (code, signal) => {
      service.failure ||= `${spec.label} exited (${signal || code}).`;
      service.ended = true;
      resolve();
    });
  });
  return service;
}

export async function waitReady(service, services, cancelled = () => false, timeoutMs = 90000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (cancelled()) throw new Error("Startup cancelled.");
    const failed = services.find(item => item.ended);
    if (failed) throw new Error(failed.failure);
    if (service.ready) {
      let foreign = false;
      try {
        const response = await fetch(service.url, { signal: AbortSignal.timeout(1500), redirect: "error" });
        if (response.ok) {
          foreign = Boolean(service.launchIdentity && response.headers.get(LAUNCH_ID_HEADER) !== service.launchIdentity);
          const matches = !service.healthName || (await response.json()).service === service.healthName;
          await response.body?.cancel().catch(() => {});
          if (!foreign && matches && !cancelled() && !services.some(item => item.ended)) return;
        } else await response.body?.cancel();
      } catch { /* Wait for our own service to finish initializing. */ }
      if (foreign) throw new Error(`${service.label} responded with the wrong launch identity.`);
    }
    await delay(100);
  }
  throw new Error(`${service.label} did not become ready in ${Math.round(timeoutMs / 1000)}s. Check its startup log; spawned services will be stopped.`);
}

async function forceTree(service) {
  // Never act on a cached PID after its owned child handle has exited.
  if (service.ended || service.child.exitCode !== null || service.child.signalCode !== null) return;
  if (process.platform === "win32") {
    await commandOutput("taskkill", ["/PID", String(service.child.pid), "/T", "/F"]);
  } else process.kill(-service.child.pid, "SIGKILL");
}

export async function stopServices(services, graceMs = 15000) {
  const errors = [];
  for (const service of services) {
    if (service.ended) continue;
    if (service.graceful) service.child.stdin.end("stop\n");
    else {
      try {
        if (process.platform === "win32") await forceTree(service);
        else process.kill(-service.child.pid, "SIGTERM");
      } catch { if (!service.ended) errors.push(`${service.label} stop signal failed.`); }
    }
  }
  await Promise.all(services.map(async service => {
    if (service.ended) return;
    // Cancel the timer on normal exit so it does not hold the launcher open.
    const timer = new AbortController();
    await Promise.race([service.exit, delay(graceMs, null, { signal: timer.signal }).catch(() => {})]);
    timer.abort();
    if (!service.ended) {
      try { await forceTree(service); }
      catch { if (!service.ended) errors.push(`${service.label} forced cleanup failed.`); }
      await Promise.race([service.exit, delay(1000)]);
    }
    if (!service.ended) errors.push(`${service.label} is still running; inspect the owned process.`);
  }));
  if (errors.length) throw new Error(errors.join(" "));
}

export function launchLocal(options, env = process.env, { nodeExecutable = process.execPath, verifyIdentity = false } = {}) {
  const services = [];
  let stopping = false;
  let cleanup;
  let reportFailure;
  const failure = new Promise(resolve => { reportFailure = resolve; });
  function stop() {
    stopping = true;
    return cleanup ??= stopServices(services);
  }

  const ready = (async () => {
    const installed = await preflight(options, repoRoot, env);
    const database = installed.databaseState === "current" ? "数据库版本已就绪" : "空库，首次启动时初始化";
    console.log(`[local] 依赖和端口检查通过，Node ${process.versions.node}，Python ${installed.pythonVersion}，${database}。`);
    if (options.doctor) return;
    if (stopping) throw new Error("Startup cancelled.");
    const environments = serviceEnvironments(options, env);
    const token = randomUUID();
    const identityArgs = verifyIdentity ? ["--verify-launch"] : [];
    const launchIdentity = verifyIdentity ? token : undefined;
    const webUrl = `http://${host}:${options.webPort}/`;
    const specs = [{
      label: "API", command: installed.python, cwd: path.join(repoRoot, "apps/api"), env: environments.api,
      args: ["-u", path.join(repoRoot, "scripts/local-api.py"), "--service", "api", "--port", String(options.apiPort), "--ready-token", token, ...identityArgs],
      launchIdentity,
      readyMarker: `[agenthub-ready:${token}]`, healthName: "agenthub-api", graceful: true,
      url: `http://${host}:${options.apiPort}/health`,
    }];
    if (options.demoApi) specs.push({
      label: "Demo API", command: installed.python, cwd: path.join(repoRoot, "apps/demo-api"), env: environments.demoApi,
      args: ["-u", path.join(repoRoot, "scripts/local-api.py"), "--service", "demo-api", "--port", "5174", "--ready-token", token, ...identityArgs],
      launchIdentity,
      readyMarker: `[agenthub-ready:${token}]`, healthName: "agenthub-demo-api", graceful: true,
      url: `http://${host}:5174/health`,
    });
    specs.push({
      label: "Web", command: nodeExecutable, cwd: path.join(repoRoot, "apps/web"),
      env: verifyIdentity ? { ...environments.web, AGENTHUB_DESKTOP_LAUNCH_ID: token } : environments.web,
      args: [installed.nextCli, "dev", "--hostname", host, "--port", String(options.webPort)],
      launchIdentity, readyMarker: "Ready in", graceful: false, url: webUrl,
    });
    for (const spec of specs) {
      if (stopping) throw new Error("Startup cancelled.");
      console.log(`[local] Starting ${spec.label}.`);
      const service = startService(spec);
      services.push(service);
      service.exit.then(() => { if (!stopping) reportFailure(new Error(service.failure)); });
      await waitReady(service, services, () => stopping);
    }
    return { webUrl, apiUrl: `http://${host}:${options.apiPort}`, launchIdentity };
  })();

  return { ready, failure, stop, get hasServices() { return services.length > 0; } };
}

export async function runLocal(args, env = process.env) {
  const options = parseOptions(args, env);
  if (options.help) {
    console.log("pnpm dev:local [--api-port 8000] [--web-port 3000] [--demo-api]\npnpm doctor:local [same port options]\nOnly 127.0.0.1; demo API uses 5174. Ctrl+C stops owned services. See docs/local-usage.md.");
    return;
  }
  const runtime = launchLocal(options, env);
  let stopping = false;
  let wake;
  let exitCode = 0;
  const stopped = new Promise(resolve => { wake = resolve; });
  const requestStop = () => { stopping = true; void runtime.stop().catch(() => {}); wake(); };
  const input = data => { if (data.toString().split(/\r?\n/).some(line => line.trim() === "stop")) requestStop(); };
  runtime.failure.then(error => {
    if (stopping) return;
    exitCode = 1;
    console.error(`[local] ${error.message}`);
    requestStop();
  });
  if (!options.doctor) {
    process.on("SIGINT", requestStop);
    process.on("SIGTERM", requestStop);
    process.stdin.on("data", input);
    process.stdin.on("end", requestStop);
    process.stdin.resume();
  }
  try {
    const endpoints = await runtime.ready;
    if (options.doctor) return;
    if (!stopping) {
      console.log(`[local] Ready: ${endpoints.webUrl} (API ${endpoints.apiUrl})`);
      if (options.demoApi) console.log(`[local] Demo API: http://${host}:5174`);
      console.log("[local] Ctrl+C to stop. API source changes require a restart; dev:api retains reload mode.");
      await stopped;
    }
  } catch (error) {
    if (!stopping) { exitCode = 1; console.error(`[local] ${error.message}`); }
  } finally {
    stopping = true;
    let cleaned = false;
    try { await runtime.stop(); cleaned = true; }
    catch (error) { exitCode = 1; console.error(`[local] ${error.message}`); }
    if (runtime.hasServices && cleaned) console.log("[local] Owned services stopped. Sessions and worktrees retained.");
    process.removeListener("SIGINT", requestStop);
    process.removeListener("SIGTERM", requestStop);
    process.stdin.removeListener("data", input);
    process.stdin.removeListener("end", requestStop);
    if (!options.doctor) process.stdin.pause();
    process.exitCode = exitCode;
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  runLocal(process.argv.slice(2)).catch(error => { console.error(`[local] ${error.message}`); process.exitCode = 1; });
}
