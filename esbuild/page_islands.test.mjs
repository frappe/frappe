// node --test esbuild/page_islands.test.mjs

import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

const { build_page_islands, retire_legacy_page_islands } = createRequire(
  import.meta.url
)("./page_islands.js");

test("the page build runs for the apps it is given", async () => {
  const commands = [];
  const passed = await build_page_islands(["frappe", "erpnext"], {
    production: true,
    run: async (command) => commands.push(command),
    warn: () => assert.fail("a passing build does not warn"),
  });

  assert.equal(passed, true);
  assert.match(
    commands[0],
    /build-pages\.js" --apps frappe,erpnext --production$/
  );
});

test("a failed page build warns and does not throw", async () => {
  const warnings = [];
  const failure = new Error("exit code 1");
  const passed = await build_page_islands(["erpnext"], {
    production: false,
    run: async () => {
      throw failure;
    },
    warn: (message, error) => warnings.push([message, error]),
  });

  assert.equal(passed, false);
  assert.match(warnings[0][0], /page-island build failed/);
  assert.equal(warnings[0][1], failure);
});

test("retiring the bench-wide build drops its folder and keys only", async () => {
  const bench = fs.mkdtempSync(path.join(os.tmpdir(), "page-islands-"));
  process.env.FRAPPE_DOCKER_BUILD = "1";
  const legacy = path.join(bench, "sites/assets/frappe/dist/page-island");
  fs.mkdirSync(legacy, { recursive: true });
  fs.writeFileSync(path.join(legacy, "erpnext.page.bom.island.A.js"), "");
  fs.writeFileSync(
    path.join(bench, "sites/assets/assets.json"),
    JSON.stringify({
      "erpnext.page.bom.island.js":
        "/assets/frappe/dist/page-island/erpnext.page.bom.island.A.js",
      "frappe.chart.island.js":
        "/assets/frappe/dist/island/frappe.chart.island.B.js",
    })
  );

  assert.equal(await retire_legacy_page_islands(bench), true);
  assert.equal(fs.existsSync(legacy), false);
  assert.deepEqual(
    JSON.parse(fs.readFileSync(path.join(bench, "sites/assets/assets.json"))),
    {
      "frappe.chart.island.js":
        "/assets/frappe/dist/island/frappe.chart.island.B.js",
    }
  );
  assert.equal(await retire_legacy_page_islands(bench), false);
});
