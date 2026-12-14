import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { mkdtempSync, realpathSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { releaseEnvironment, scratchDirectory } from "./portable.mjs";

test("bundled runtime wins over external runtimes and cannot inherit app data or build-time settings", () => {
  const root = path.resolve("test-runtime");
  const env = releaseEnvironment(root, { Path: "existing", NODE_ENV: "dev", USERPROFILE: "safe", NODE_OPTIONS: "no",
    AGENTHUB_DATABASE_URL: "private", OPENAI_API_KEY: "no", VITE_TOKEN: "no", NEXT_PUBLIC_HOST: "no" });
  assert.equal(env.NODE_ENV, "production");
  assert.equal(env.USERPROFILE, "safe");
  assert.deepEqual(env.PATH.split(path.delimiter), [path.join(root, "node"), path.join(root, "python"), "existing"]);
  for (const key of ["AGENTHUB_DATABASE_URL", "NODE_OPTIONS", "OPENAI_API_KEY", "VITE_TOKEN", "NEXT_PUBLIC_HOST"]) {
    assert.ok(!Object.hasOwn(env, key));
  }
});

test("temporary validation files live under the isolated desktop profile, not inherited TEMP", () => {
  const data = realpathSync(mkdtempSync(path.join(tmpdir(), "ah-portable-test-")));
  const temp = scratchDirectory(data);
  assert.equal(temp, path.join(data, "scratch"));
  assert.equal(existsSync(temp), true);
  assert.equal(scratchDirectory(data), temp);
});
