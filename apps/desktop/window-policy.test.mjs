import assert from "node:assert/strict";
import test from "node:test";

import { acceptsWorkbenchDocument, workbenchWindowOptions, parseWorkbenchBounds } from "./window-policy.mjs";

test("desktop documents must come from this launch on the fixed Web origin", () => {
  const origin = "http://127.0.0.1:3000";
  const headers = { "x-agenthub-launch-id": ["current-launch"] };
  for (const responseHeaders of [{}, { "x-agenthub-launch-id": ["old-launch"] },
    { "x-agenthub-launch-id": ["current-launch", "other"] }]) {
    assert.equal(acceptsWorkbenchDocument({ url: origin + "/", responseHeaders }, origin, "current-launch"), false);
  }
  assert.equal(acceptsWorkbenchDocument({ url: "http://127.0.0.1:5173/", responseHeaders: headers }, origin, "current-launch"), false);
  assert.equal(acceptsWorkbenchDocument({ url: origin + "/settings/agents", responseHeaders: headers }, origin, "current-launch"), true);
});

test("first launch fits a small working area without covering the taskbar", () => {
  assert.deepEqual(workbenchWindowOptions({ x: 20, y: 30, width: 1024, height: 700 }), {
    x: 20, y: 30, width: 1024, height: 700, minWidth: 420, minHeight: 360,
  });
});

test("restores size while keeping a saved offscreen window on its current display", () => {
  const saved = { x: -1600, y: -22, width: 700, height: 500 };
  assert.deepEqual(workbenchWindowOptions({ x: 0, y: 40, width: 900, height: 600 }, saved), {
    x: 0, y: 40, width: 700, height: 500, minWidth: 420, minHeight: 360,
  });
});

test("invalid preferences do not affect placement and tiny displays remain usable", () => {
  assert.equal(parseWorkbenchBounds({ x: 0, y: 0, width: -1, height: 500 }), null);
  assert.equal(parseWorkbenchBounds({ x: "0", y: 0, width: 400, height: 500 }), null);
  assert.deepEqual(workbenchWindowOptions({ x: 0, y: 0, width: 360, height: 300 }), {
    x: 0, y: 0, width: 360, height: 300, minWidth: 360, minHeight: 300,
  });
});
