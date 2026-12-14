import test from "node:test";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdtempSync, mkdirSync, realpathSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { confirmTarget, readTarget, selectedSession, shellEnvironment, validSize } from "./terminal-policy.mjs";

const origin = "http://127.0.0.1:3000";
const id = randomUUID();
const address = origin + "/?session=" + id;

test("requires exactly one session on the owned workbench", () => {
  assert.equal(selectedSession(address, origin), id);
  for (const url of [origin, address + "&session=" + id, origin + "/?session=../abc",
    address.replace("3000", "8000"), address.replace("/?", "/settings?")]) {
    assert.throws(() => selectedSession(url, origin));
  }
});

test("refuses stale sessions, changed heads and changed worktrees after consent", async () => {
  const initial = { id, cwd: "workspace", head: "a" };
  let current = initial;
  let url = address;
  const invoke = confirm => confirmTarget({ origin }, () => url, confirm, async () => current);
  assert.equal(await invoke(() => false), undefined);
  assert.deepEqual(await invoke(() => true), initial);
  for (const patch of [{ cwd: "other" }, { head: "b" }]) {
    current = initial;
    await assert.rejects(invoke(() => { current = { ...initial, ...patch }; return true; }));
  }
  await assert.rejects(invoke(() => { url = origin + "/?session=" + randomUUID(); return true; }));
});

test("reads only a verified local API target with an exact canonical directory", async () => {
  const workspace = realpathSync.native(mkdtempSync(path.join(os.tmpdir(), "agenthub-target-")));
  const workspaceId = randomUUID();
  const cwd = path.join(workspace, ".worktrees", workspaceId, id);
  mkdirSync(cwd, { recursive: true });
  const runtime = { workspace, apiUrl: "http://127.0.0.1:8000", launchIdentity: randomUUID() };
  const head = "e".repeat(40);
  const load = (patch, identity = runtime.launchIdentity) => readTarget(runtime, id, async (url, options) => {
    assert.equal(url, runtime.apiUrl + "/sessions/" + id + "/terminal-context");
    assert.equal(options.redirect, "error");
    return Response.json({ cwd, head, sessionId: id, workspaceId, ...patch },
      { headers: { "x-agenthub-launch-id": identity } });
  });
  assert.deepEqual(await load({}), { id, cwd, head });
  await assert.rejects(load({}, "other"));
  for (const patch of [{ cwd: workspace }, { sessionId: randomUUID() }, { workspaceId: ".." }, { head: "" }]) {
    await assert.rejects(load(patch));
  }
});

test("bounds PTY dimensions and excludes API, web and launcher settings", () => {
  assert.ok(validSize(120, 30));
  for (const n of [0, -1, NaN, Infinity, 1.1, 1100, "100"]) {
    assert.ok(!validSize(n, 20) && !validSize(80, n));
  }
  assert.deepEqual(shellEnvironment({ SystemRoot: "win", Path: "bin", OPENAI_API_KEY: "test",
    AGENTHUB_DESKTOP_CONTROL: "pipe", NODE_OPTIONS: "test", NEXT_PUBLIC_VALUE: "test",
    ANTHROPIC_AUTH_TOKEN: "test", AGENTHUB_GITHUB_TOKEN: "test" }), { SystemRoot: "win", Path: "bin" });
});
