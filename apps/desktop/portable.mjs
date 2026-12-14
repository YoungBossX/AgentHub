import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { cpSync, existsSync, mkdirSync, unlinkSync, readFileSync, realpathSync, renameSync, symlinkSync, writeFileSync } from "node:fs";
import path from "node:path";
import { checkPort, parseOptions, projectEnvironment, serviceEnvironments, startService, stopServices, waitReady } from "../../scripts/local-dev.mjs";

export function releaseEnvironment(root, env) {
  const allowed = Object.fromEntries(Object.entries(projectEnvironment(env))
    .filter(([name]) => !/^(NEXT_PUBLIC_|PUBLIC_|VITE_|PATH$|NODE_ENV$|PNPM_|COREPACK_)/i.test(name)));
  return {
    ...allowed, PATH: [path.join(root, "node"), path.join(root, "python"), env.PATH ?? env.Path].filter(Boolean).join(path.delimiter),
    NODE_ENV: "production", NEXT_TELEMETRY_DISABLED: "1",
  };
}

export function scratchDirectory(data) {
  const scratch = path.join(data, "scratch");
  mkdirSync(scratch, { recursive: true });
  if (realpathSync(scratch) !== path.resolve(scratch)) throw new Error("临时目录不能指向其他位置。");
  return scratch;
}

export function provision(root, data, env) {
  const workspace = path.join(data, "workspace");
  const revision = readFileSync(path.join(root, "revision.txt"), "utf8").trim();
  if (!/^[a-f0-9]{40}$/.test(revision)) throw new Error("发行版本标识无效。");
  const git = (cwd, ...args) => execFileSync("git.exe", [
    "-c", "core.hooksPath=NUL", "-c", "commit.gpgSign=false", "-c", "core.autocrlf=false",
    "-c", "user.name=AgentHub", "-c", "user.email=local@agenthub.invalid", ...args,
  ], { cwd, env: { ...env, GIT_CONFIG_NOSYSTEM: "1", GIT_CONFIG_GLOBAL: "NUL" },
    stdio: ["ignore", "pipe", "pipe"], timeout: 30000, windowsHide: true, encoding: "utf8" }).trim();
  mkdirSync(data, { recursive: true });
  try { git(data, "--version"); } catch { throw new Error("请先安装 Git for Windows，并确认 git.exe 在 PATH 中。"); }
  const probe = path.join(data, "link-probe-" + randomUUID());
  try {
    symlinkSync(path.join(root, "seed"), probe, "dir");
    unlinkSync(probe);
  } catch {
    throw new Error("无法在本地配置目录创建符号链接。请启用 Windows 开发者模式并检查目录权限；无需以管理员身份运行。");
  }
  if (existsSync(workspace)) {
    for (const relative of ["node_modules", "apps/demo/node_modules"]) {
      if (realpathSync(path.join(workspace, relative)) !== realpathSync(path.join(root, "deps", relative))) {
        throw new Error("此工作区已绑定其他安装位置，请从原位置启动。");
      }
    }
    if (realpathSync(workspace) !== path.resolve(workspace) ||
        readFileSync(path.join(workspace, ".agenthub-build"), "utf8") !== revision) {
      throw new Error("现有工作区与此版本不匹配。请先备份并迁移，不会覆盖旧数据。");
    }
    if (git(workspace, "rev-parse", "--is-inside-work-tree") !== "true") throw new Error("本地工作区不完整。");
    return workspace;
  }

  const staging = path.join(data, "first-start-" + randomUUID());

  cpSync(path.join(root, "seed"), staging, { recursive: true, force: false, errorOnExist: true });
  git(staging, "init", "--quiet", "--template=", "--initial-branch=workspace");
  git(staging, "add", "--", ".");
  git(staging, "commit", "--quiet", "--no-gpg-sign", "-m", "AgentHub local demo baseline");
  // Never place the interpreter, package cache, API, or desktop executable in a session checkout.
  cpSync(path.join(root, "api"), path.join(staging, "apps/api"), { recursive: true });
  for (const relative of ["node_modules", "apps/demo/node_modules"]) {
    try { symlinkSync(path.join(root, "deps", relative), path.join(staging, relative), "dir"); }
    catch { throw new Error("此版本需要 Windows 符号链接权限。请启用开发者模式后重试，无需管理员身份运行应用。"); }
  }
  writeFileSync(path.join(staging, ".agenthub-build"), revision, { flag: "wx" });
  renameSync(staging, workspace);
  return workspace;
}

export function launchPortable(root, data, system) {
  const options = parseOptions([], {
    AGENTHUB_API_PORT: system.AGENTHUB_API_PORT || "18341", AGENTHUB_WEB_PORT: system.AGENTHUB_WEB_PORT || "18342",
  });
  const env = releaseEnvironment(root, system);
  const services = [];
  let shutdown, reportFailure;
  const failure = new Promise(resolve => { reportFailure = resolve; });
  const stop = () => shutdown ??= stopServices(services);
  const ready = (async () => {
    await checkPort(options.apiPort, "API");
    await checkPort(options.webPort, "Web");
    if (shutdown) throw new Error("Startup cancelled.");
    const workspace = provision(root, data, env);
    // Vite treats '#' in some inherited TEMP paths as a URL fragment.
    // Constrain transient build/preview state to the private profile, outside Git.
    const scratch = scratchDirectory(data);
    const runtime = serviceEnvironments(options, { ...env, TEMP: scratch, TMP: scratch, TMPDIR: scratch });
    // Optional CLI settings go to the API only. Do not import any provider key,
    // database setting or model configuration from the development environment.
    for (const key of ["CODEX_CLI_PATH", "CLAUDE_CODE_CLI_PATH"]) {
      const executable = system[key];
      if (executable && /^[a-z]:[\\/]/i.test(executable) && /\.exe$/i.test(executable)) {
        runtime.api[key] = executable;
      }
    }
    const launchIdentity = randomUUID();
    const apiUrl = "http://127.0.0.1:" + options.apiPort;
    const webUrl = "http://127.0.0.1:" + options.webPort + "/";
    for (const spec of [{
      label: "API", command: path.join(root, "python/python.exe"),
      args: ["-B", "-u", path.join(workspace, "scripts/local-api.py"), "--service", "api", "--port", String(options.apiPort), "--ready-token", launchIdentity, "--verify-launch"],
      cwd: path.join(workspace, "apps/api"), env: runtime.api, url: apiUrl + "/health", healthName: "agenthub-api",
    }, {
      label: "Web", command: path.join(root, "node/node.exe"),
      args: [path.join(root, "web/production-web.cjs"), String(options.webPort)],
      cwd: path.join(root, "web"), env: { ...runtime.web, AGENTHUB_DESKTOP_LAUNCH_ID: launchIdentity }, url: webUrl,
    }]) {
      if (shutdown) throw new Error("Startup cancelled.");
      const service = startService({ ...spec, launchIdentity, readyMarker: "[agenthub-ready:" + launchIdentity + "]", graceful: true }, { quiet: true });
      services.push(service);
      service.exit.then(() => { if (!shutdown) reportFailure(new Error(service.failure)); });
      await waitReady(service, services, () => Boolean(shutdown));
    }
    return { webUrl, apiUrl, launchIdentity };
  })();
  return { ready, failure, stop };
}
