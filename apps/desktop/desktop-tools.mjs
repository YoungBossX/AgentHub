import { execFile, spawn } from "node:child_process";
import { readdirSync, realpathSync, statSync } from "node:fs";
import path from "node:path";
import { promisify } from "node:util";
import { shellEnvironment } from "./terminal-policy.mjs";

export function deviceNames(entries) {
  return entries.filter(entry => entry.isFile() && /^[a-z0-9][a-z0-9._-]{0,79}\.ini$/i.test(entry.name))
    .map(entry => entry.name.slice(0, -4)).sort().slice(0, 32);
}

function emulator() {
  const executable = path.join(process.env.LOCALAPPDATA, "Android/Sdk/emulator/emulator.exe");
  if (!path.isAbsolute(executable) || path.relative(executable, realpathSync(executable))
    || !statSync(executable).isFile()) throw new Error("未找到本地模拟器");
  return executable;
}

function installed() {
  try {
    emulator();
    return deviceNames(readdirSync(path.join(process.env.USERPROFILE, ".android/avd"), { withFileTypes: true }));
  } catch { return []; }
}

async function launchDevice(name) {
  if (!installed().includes(name)) throw new Error("配置已变更");
  const file = emulator();
  const child = spawn(file, ["-avd", name, "-read-only", "-no-snapshot"], {
    stdio: "ignore", cwd: path.dirname(file), env: shellEnvironment(process.env), detached: true,
  });
  await new Promise((resolve, reject) => {
    child.once("spawn", resolve);
    child.once("error", reject);
  });
  child.unref();
}

// Fixed local Windows recognizer. Never interpolate UI content into the program.
const dictation = `
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new()
try {
  $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
  $engine.SetInputToDefaultAudioDevice()
  $result = $engine.Recognize([TimeSpan]::FromSeconds(8))
  if ($result) { [Console]::Write($result.Text) }
} finally { $engine.Dispose() }`;

async function recognizeLocal() {
  const file = path.join(process.env.SystemRoot, "System32/WindowsPowerShell/v1.0/powershell.exe");
  const { stdout } = await promisify(execFile)(file, ["-NoProfile", "-NonInteractive", "-Command", dictation], {
    cwd: path.dirname(file), env: shellEnvironment(process.env), windowsHide: true, timeout: 20000, maxBuffer: 8192,
  });
  return stdout.trim();
}

export function desktopTools(owner, { dialog, clipboard, recognize = recognizeLocal, devices = installed(), launch = launchDevice }) {
  const confirm = async (message, detail, action) => !owner.isDestroyed() && (await dialog.showMessageBox(owner, {
    message, detail, buttons: [action, "取消"], defaultId: 1, cancelId: 1,
  })).response === 0 && !owner.isDestroyed();
  const notify = message => !owner.isDestroyed() && dialog.showMessageBox(owner, { message, buttons: ["知道了"] });
  let busy = false;
  function action(label, run, failure) {
    return { label, click: async () => {
      if (busy || owner.isDestroyed()) return;
      busy = true;
      try { await run(); }
      catch { await notify(failure); }
      finally { busy = false; }
    } };
  }
  const missing = "未找到可启动的模拟器。请检查本机默认 Android SDK 和用户目录下的 .android/avd 配置，然后重启客户端。";
  return { label: "辅助工具", submenu: [
    action("复制工作台截图…", async () => {
      if (!await confirm("复制当前工作台页面？", "截图可能包含敏感信息，会覆盖系统剪贴板。请留意剪贴板同步设置。", "复制截图")) return;
      const image = await owner.webContents.capturePage();
      if (image.isEmpty()) throw new Error("截图为空");
      if (!owner.isDestroyed()) clipboard.writeImage(image);
    }, "无法截取工作台页面。"),
    action("本机语音听写…", async () => {
      if (!await confirm("开始后请说话", "将使用麦克风和 Windows 本机语音识别，最多 20 秒。识别后可预览文字，不会自动发送。", "开始听写")) return;
      const text = await recognize();
      if (!text) { await notify("未识别到内容。"); return; }
      if (await confirm("复制到系统剪贴板？请留意剪贴板同步设置。", text, "复制文字")) clipboard.writeText(text);
    }, "听写失败或超时。请检查默认麦克风权限和 Windows 本机语音识别语言包。"),
    { label: "Android 模拟器", submenu: devices.length ? devices.map(name =>
      action(name, async () => {
        if (await confirm("启动 " + name + "？",
          "将以当前用户权限启动本机默认 Android SDK 的模拟器，设备可能联网。退出 AgentHub 后设备仍会运行，请自行关闭。", "启动设备")) await launch(name);
      }, "模拟器启动失败，请检查本机 SDK 和设备配置。"))
      : [{ label: "未检测到设备…", click: () => notify(missing) }] },
  ] };
}
