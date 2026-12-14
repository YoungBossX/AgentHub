// Only run from the packaged, previously built Web root. No development routes.
const { createServer } = require("node:http");
const next = require("next");

const token = process.env.AGENTHUB_DESKTOP_LAUNCH_ID;
const port = Number(process.argv[2]);
if (!/^[a-f0-9-]{36}$/.test(token ?? "") || !Number.isInteger(port) || port < 1024 || port > 65535) {
  throw new Error("Invalid local launch parameters.");
}
const app = next({ dev: false, hostname: "127.0.0.1", port, dir: __dirname });
const handle = app.getRequestHandler();
let stopping = false;
const server = createServer((req, res) => {
  if (req.headers.host !== "127.0.0.1:" + port) {
    res.writeHead(400).end();
    return;
  }
  res.setHeader("X-AgentHub-Launch-Id", token);
  handle(req, res).catch(() => {
    if (!res.headersSent) res.writeHead(500);
    res.end();
  });
});
function stop() {
  if (stopping) return;
  stopping = true;
  server.close();
  server.closeAllConnections();
  const deadline = setTimeout(() => process.exit(1), 5000);
  deadline.unref();
  app.close().then(() => process.exit(0), () => process.exit(1));
}
process.stdin.on("end", stop);
process.stdin.on("data", data => { if (String(data).trim() === "stop") stop(); });
process.stdin.resume();
app.prepare().then(() => {
  if (!stopping) server.listen(port, "127.0.0.1", () => console.log("[agenthub-ready:" + token + "]"));
}).catch(error => { console.error(error); process.exit(1); });
