// node --test ui/vite/island/toolchain.test.mjs

import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

import { installToolchain, toolchainResolver } from "./toolchain.js";

test("the island lockfile covers the linked @framework/ui dependencies", () => {
  const ui = new URL("../../package.json", import.meta.url);
  const lock = new URL("../../../island-toolchain/yarn.lock", import.meta.url);
  const { dependencies } = JSON.parse(fs.readFileSync(ui, "utf8"));
  // Yarn Classic can finish a frozen install with a missing linked dependency.
  // Its next integrity check then fails and reinstalls the entire toolchain.
  const selectors = new Set(
    fs
      .readFileSync(lock, "utf8")
      .split("\n")
      .filter((line) => /^\S.*:$/.test(line))
      .flatMap((line) => line.slice(0, -1).replaceAll('"', "").split(", "))
  );
  for (const [name, range] of Object.entries(dependencies)) {
    assert.ok(
      selectors.has(`${name}@${range}`),
      `Missing ${name}@${range} in island-toolchain/yarn.lock`
    );
  }
});

test("a node_modules from an older lockfile installs again", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "island-toolchain-"));
  fs.writeFileSync(
    path.join(root, "package.json"),
    JSON.stringify({ name: "toolchain", version: "0.0.0", private: true })
  );
  fs.writeFileSync(path.join(root, "yarn.lock"), "");
  fs.mkdirSync(path.join(root, "node_modules"));

  installToolchain(root);

  assert.ok(fs.existsSync(path.join(root, "node_modules", ".yarn-integrity")));
  fs.rmSync(root, { recursive: true });
});

test("an island in an app linked into apps/ resolves against the toolchain", () => {
  const tmp = fs.realpathSync(
    fs.mkdtempSync(path.join(os.tmpdir(), "island-link-"))
  );
  const source = path.join(tmp, "src", "page");
  fs.mkdirSync(source, { recursive: true });
  fs.symlinkSync(path.join(tmp, "src"), path.join(tmp, "linked"));

  const plugin = toolchainResolver([path.join(tmp, "linked", "page")]);
  plugin.configResolved({ root: "/toolchain" });
  const resolved = plugin.resolveId.call(
    { resolve: (id, importer) => ({ id, importer }) },
    "@framework/ui/island",
    path.join(source, "page.island.js")
  );

  assert.deepEqual(resolved, {
    id: "@framework/ui/island",
    importer: path.join("/toolchain", "index.html"),
  });
  fs.rmSync(tmp, { recursive: true });
});
