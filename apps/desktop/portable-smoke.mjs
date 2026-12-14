// Run only from a build checkout against a separate, freshly unpacked candidate.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, existsSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve, isAbsolute } from "node:path";
import { pathToFileURL } from "node:url";

const [directory, gitDir] = process.argv.slice(2);
if (!isAbsolute(directory) || !isAbsolute(gitDir) || !existsSync(join(gitDir, "git.exe"))) throw new Error("Specify candidate root and Git cmd directory.");
const root = resolve(directory, "resources/runtime");
const { launchPortable } = await import(pathToFileURL(resolve(directory, "resources/app/apps/desktop/portable.mjs")));
const scratch = mkdtempSync(join(tmpdir(), "ahrc-"));
const first = join(scratch, "a"), second = join(scratch, "b");
for (const folder of [first, second]) mkdirSync(folder);
const env = { ...process.env, PATH: gitDir + ";" + join(process.env.SystemRoot, "System32"),
  AGENTHUB_API_PORT: "18387", AGENTHUB_WEB_PORT: "18388" };
delete env.Path;
const checkFree = port => new Promise((ok, fail) => {
  const socket = createServer().once("error", fail);
  socket.listen(Number(port), "127.0.0.1", () => socket.close(ok));
});
async function probe(data, sessionId, create) {
  const runtime = launchPortable(root, data, env);
  try {
    const { webUrl, apiUrl, launchIdentity } = await Promise.race([runtime.ready, runtime.failure.then(error => { throw error; })]);
    async function request(url, body) {
      const response = await fetch(url, { method: body ? "POST" : "GET",
        headers: { "X-AgentHub-Control": "local-workspace", "Content-Type": "application/json" },
        body: body && JSON.stringify(body), signal: AbortSignal.timeout(30000) });
      assert.equal(response.status < 400, true, url + ": " + response.status);
      assert.equal(response.headers.get("X-AgentHub-Launch-Id"), launchIdentity);
      return response;
    }
    const home = await (await request(webUrl)).text();
    assert.match(home, /AgentHub/);
    const workspace = await (await request(apiUrl + "/workspaces/demo")).json();
    const sessionsUrl = apiUrl + "/workspaces/" + workspace.id + "/sessions";
    const sessions = await (await request(sessionsUrl)).json();
    if (create) {
      const current = await (await request(sessionsUrl, { title: "Portable smoke fixture" })).json();
      assert.ok(current.id);
      const chat = await (await request(webUrl + "?session=" + current.id)).text();
      assert.ok(chat.includes(current.id));
      console.log("New profile: API / Web identities, worktree creation, chat route OK.");
      return current.id;
    }
    assert.equal(sessions.some(session => session.id === sessionId), data === first);
    console.log(data === first ? "Reopen: session restored." : "Independent profile: no session leak.");
  } finally {
    await runtime.stop();
    await Promise.all([checkFree(env.AGENTHUB_API_PORT), checkFree(env.AGENTHUB_WEB_PORT)]);
    console.log("Both owned ports released.");
  }
}
const session = await probe(first, null, true);
await probe(first, session, false);
await probe(second, session, false);
