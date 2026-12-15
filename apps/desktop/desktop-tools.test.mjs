import assert from "node:assert/strict";
import test from "node:test";
import { deviceNames, desktopTools } from "./desktop-tools.mjs";

test("only local regular AVD configuration names are eligible", () => {
  const list = ["Pixel_7.ini", "../x.ini", "-flag.ini", "name.ini.bak", "Phone.ini", "a b.ini", "alias.ini"];
  assert.deepEqual(deviceNames(list.map(name => ({ name, isFile: () => name !== "alias.ini" }))), ["Phone", "Pixel_7"]);
});

test("desktop actions wait for confirmation and speech never auto-pastes", async () => {
  const effects = [];
  const decisions = [1, 1, 1, 0, 1, 0, 0, 0, 0];
  const owner = { isDestroyed: () => false, webContents: { capturePage: async () => ({ isEmpty: () => false }) } };
  const menu = desktopTools(owner, {
    dialog: { showMessageBox: async () => ({ response: decisions.shift() }) },
    clipboard: { writeImage: () => effects.push("image"), writeText: text => effects.push(text) },
    recognize: async () => { effects.push("listen"); return "草稿"; },
    devices: ["Pixel_7"], launch: name => effects.push(name),
  });
  const [photo, voice, android] = menu.submenu;
  for (const item of [photo, voice, android.submenu[0]]) await item.click();
  assert.deepEqual(effects, []);
  await voice.click();
  assert.deepEqual(effects, ["listen"]);
  await voice.click();
  await photo.click();
  await android.submenu[0].click();
  assert.deepEqual(effects, ["listen", "listen", "草稿", "image", "Pixel_7"]);
});
