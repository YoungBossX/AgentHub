// Isolated Windows x64 executable acceptance. Run from a build checkout only.
import assert from "node:assert/strict";
import { mkdtempSync, existsSync, mkdirSync, realpathSync } from "node:fs";
import { createServer } from "node:net";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { _electron as electron } from "playwright";
import { DatabaseSync } from "node:sqlite";

const [directory, gitDir, root] = process.argv.slice(2);
if (![directory, gitDir, root].every(p => path.isAbsolute(p)) || !existsSync(path.join(gitDir, "git.exe")))
  throw new Error("Specify the candidate directory, Git cmd path and a short scratch parent.");
const data = mkdtempSync(path.join(root, "ah-win-"));
const profile = path.join(data, "profile");
const sentinel = path.join(data, "blocked.sqlite3");
mkdirSync(profile);
const apiPort = 18481, webPort = 18482;
const api = "http://127.0.0.1:" + apiPort;
const web = "http://127.0.0.1:" + webPort;
const checkFree = port => new Promise((ok, fail) => {
  const socket = createServer().once("error", fail);
  socket.listen(port, "127.0.0.1", () => socket.close(ok));
});
const env = Object.fromEntries(Object.entries(process.env).filter(([key]) =>
  /^(APPDATA|COMSPEC|HOME|HOMEDRIVE|HOMEPATH|LOCALAPPDATA|PATHEXT|SYSTEMROOT|TEMP|TMP|USERPROFILE|WINDIR)$/i.test(key)));
Object.assign(env,{ PATH: [gitDir,path.join(process.env.SystemRoot, "System32")].join(";"),
  AGENTHUB_API_PORT: String(apiPort), AGENTHUB_WEB_PORT: String(webPort),
  AGENTHUB_DATABASE_URL: "sqlite:///" + sentinel.replaceAll("\\", "/") });
async function request(route, body) {
  const response = await fetch(api + route, { method: body ? "POST" : "GET",
    headers: { "X-AgentHub-Control": "local-workspace", "Content-Type": "application/json" },
    body: body && JSON.stringify(body), signal: AbortSignal.timeout(60000) });
  if (!response.ok) throw new Error(route + " " + response.status + " " + (await response.text()).slice(0, 500));
  return response.json();
}
let session, run, patch;
async function open(first) {
  await Promise.all([checkFree(apiPort),checkFree(webPort)]);
  const app = await electron.launch({ executablePath: path.join(directory, "AgentHub.exe"),
    cwd: directory, env, args: ["--user-data-dir=" + profile], timeout: 60000, chromiumSandbox: true });
  let port;
  try {
    const actual = await app.evaluate(({app}) => ({ packaged: app.isPackaged, profile: app.getPath("userData") }));
    assert.equal(actual.packaged, true);
    assert.equal(realpathSync(actual.profile), realpathSync(profile));
    const window = await app.firstWindow({ timeout: 90000 });
    await window.waitForURL(web + "/**", { timeout: 45000 });
    await window.locator("body").getByText(/AgentHub/).first().waitFor({ timeout: 30000 });
    assert.ok(existsSync(path.join(profile, "workspace/apps/api/data/agenthub.sqlite3")));
    assert.ok(!existsSync(sentinel));
    console.log("Real packaged workbench visible; private SQLite, no developer PATH.");
    const workspace = await request("/workspaces/demo");
    const base = "/workspaces/" + workspace.id + "/sessions";
    const list = await request(base);
    if (!first) {
      assert.ok(list.some(s => s.id === session));
      const stored = await request("/task-runs/" + run + "/diffs");
      assert.ok(stored.some(diff => diff.patchText === patch));
      console.log("After restart: same session and exact diff persisted.");
      return;
    }
    const created = await request(base, {title:"Windows release rehearsal"});
    session = created.id;
    await request("/sessions/" + session + "/messages", { senderType:"user", contentMd:"@frontend build a login page for the demo app" });
    const getTask = async () => (await request("/sessions/" + session + "/tasks")).find(item => item.assignedAgentRole === "frontend");
    const task = await getTask();
    assert.ok(task, "Expected one frontend task");
    if (!task.taskRuns.length) await request("/tasks/" + task.id + "/runs/force-codex-failure", {});
    async function finish(adapter) {
      for (let attempt=0; attempt<120; ++attempt) {
        const current = (await getTask()).taskRuns.find(item => item.adapterType === adapter);
        if (current && ["completed","failed","interrupted","waiting_approval"].includes(current.state)) return current;
        await delay(500);
      }
      throw new Error("Timed out: " + adapter);
    }
    const failed = await finish("codex");
    assert.equal(failed.state, "failed", failed.errorCode);
    console.log("Missing provider/fixture failure:", failed.errorCode, "using explicit scripted fallback.");
    await request("/task-runs/" + failed.id + "/retry-with-fallback", {});
    const result = await finish("scripted_mock");
    assert.equal(result.state, "completed", result.errorCode + ": " + result.errorMessage);
    run = result.id;
    const db = new DatabaseSync(path.join(profile, "workspace/apps/api/data/agenthub.sqlite3"), { readOnly:true });
    try {
      const row = db.prepare("SELECT payload_json FROM taskrunevent WHERE task_run_id = ? AND event_type = 'validation.completed' ORDER BY sequence DESC LIMIT 1").get(run);
      const validation = JSON.parse(row.payload_json);
      assert.deepEqual(validation.commands.map(c => [c.kind,c.status]), [["check","passed"],["build","passed"],["test","passed"]]);
      assert.equal(validation.status, "passed");
      assert.equal(validation.functional.status, "passed");
      console.log("TypeScript, production build, smoke and browser contract passed.");
    } finally { db.close(); }
    const endpoint = "/task-runs/" + run;
    const diff = (await request(endpoint + "/diffs"))[0] || await request(endpoint + "/diff", {});
    assert.match(diff.patchText, /apps\/demo\/src\/App.tsx/);
    patch = diff.patchText;
    console.log("Persisted scripted Git Diff:", patch.length, "characters.");
    const preview = await request(endpoint + "/preview", {});
    port = preview.port;
    assert.equal(preview.healthStatus, "healthy", preview.statusReason);
    assert.equal(new URL(preview.url).hostname, "127.0.0.1");
    const rendered = await fetch(new URL("/src/App.tsx", preview.url));
    assert.equal(rendered.ok, true);
    assert.match(await rendered.text(), /login/i);
    console.log("Live preview serves transformed login page.");
    await request("/previews/" + preview.id + "/stop", {});
    await checkFree(port);
    await window.goto(web + "/?session=" + session);
    await window.getByText(/build a login page/i).first().waitFor({timeout: 30000});
    console.log("Message visible in Electron.");
  } finally {
    await app.close();
    await Promise.all([checkFree(apiPort),checkFree(webPort)]);
    console.log("Electron exit released both owned services.");
  }
}
console.log("Private test profile:", profile);
await open(true);
await open(false);
