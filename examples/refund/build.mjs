import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

// Reuse the pinned demo dependencies without changing the original validation target.
const demo = createRequire(new URL("../../apps/demo/package.json", import.meta.url));
const { build } = await import(pathToFileURL(demo.resolve("vite")));
if (!process.argv[2]) throw new Error("Expected temporary output directory");
await build({
  root: fileURLToPath(new URL(".", import.meta.url)),
  configFile: false,
  envFile: false,
  publicDir: false,
  resolve: { alias: [
    { find: /^react$/, replacement: demo.resolve("react") },
    { find: /^react-dom\/client$/, replacement: demo.resolve("react-dom/client") },
  ] },
  build: { outDir: process.argv[2], emptyOutDir: false },
});
