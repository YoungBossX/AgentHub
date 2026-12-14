import { realpathSync } from "node:fs";
import path from "node:path";
import { projectEnvironment } from "../../scripts/local-dev.mjs";

const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;

export function selectedSession(address, origin) {
  const url = new URL(address);
  const ids = url.searchParams.getAll("session");
  if (url.origin !== origin || url.pathname !== "/" || ids.length !== 1 || !uuid.test(ids[0])) {
    throw new Error("请先从工作台打开一个内置 Demo 会话。");
  }
  return ids[0];
}

export async function readTarget({ apiUrl, launchIdentity, workspace }, id, request = fetch) {
  const response = await request(apiUrl + "/sessions/" + id + "/terminal-context", {
    signal: AbortSignal.timeout(8000), redirect: "error", cache: "no-store",
  });
  if (!launchIdentity || response.headers.get("x-agenthub-launch-id") !== launchIdentity || !response.ok) {
    throw new Error("请检查会话是否空闲、未归档且属于当前工作台。");
  }
  const { sessionId, workspaceId, cwd, head } = await response.json();
  if (!uuid.test(id) || sessionId !== id || typeof workspaceId !== "string" || !uuid.test(workspaceId)
      || typeof head !== "string" || !/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(head)) {
    throw new Error("会话标识无效。");
  }
  const expected = path.join(realpathSync.native(workspace), ".worktrees", workspaceId, id);
  if (cwd !== expected || realpathSync.native(expected) !== expected) {
    throw new Error("工作树位置与当前工作台不符。");
  }
  return { id, cwd, head };
}

export async function confirmTarget(runtime, address, confirm, lookup = readTarget) {
  const selected = () => selectedSession(address(), runtime.origin);
  const id = selected();
  const target = await lookup(runtime, id);
  if (selected() !== id) throw new Error("会话已切换。");
  if (!await confirm(target)) return;
  const current = await lookup(runtime, id);
  if (selected() !== id || target.cwd !== current.cwd || target.head !== current.head) {
    throw new Error("会话或工作树已变化，请重新确认。");
  }
  return current;
}

export function shellEnvironment(source) {
  return Object.fromEntries(Object.entries(projectEnvironment(source)).filter(([name]) =>
    !/^(NEXT_PUBLIC_|PUBLIC_|VITE_|NODE_ENV$|PNPM_)/i.test(name)));
}

export function validSize(cols, rows) {
  return Number.isInteger(cols) && cols >= 2 && cols <= 1000 &&
    Number.isInteger(rows) && rows >= 1 && rows <= 500;
}
