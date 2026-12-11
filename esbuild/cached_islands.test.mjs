// node --test esbuild/cached_islands.test.mjs

import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

const { get_cached_island_assets } = createRequire(import.meta.url)(
  "./cached_islands.js"
);

function dist(files) {
  const dist_path = fs.mkdtempSync(path.join(os.tmpdir(), "cached-islands-"));
  for (const file of files) {
    const file_path = path.join(dist_path, file);
    fs.mkdirSync(path.dirname(file_path), { recursive: true });
    fs.writeFileSync(file_path, "");
  }
  return dist_path;
}

test("every island gets its entry and the app's stylesheet", async () => {
  const dist_path = dist([
    "island/erpnext.project_overview.island.CEFyzp4c.js",
    "island/erpnext.bom_browser.island.Q-MiEYiU.js",
    "island/erpnext.island.DDv1UC3z.css",
    "island/chunks/index.Bx1.js",
    "js/desk.bundle.AB12CD34.js",
  ]);

  assert.deepEqual(
    await get_cached_island_assets(dist_path, "/assets/erpnext/dist"),
    {
      island: {
        "erpnext.project_overview.island.js":
          "/assets/erpnext/dist/island/erpnext.project_overview.island.CEFyzp4c.js",
        "erpnext.project_overview.island.css":
          "/assets/erpnext/dist/island/erpnext.island.DDv1UC3z.css",
        "erpnext.bom_browser.island.js":
          "/assets/erpnext/dist/island/erpnext.bom_browser.island.Q-MiEYiU.js",
        "erpnext.bom_browser.island.css":
          "/assets/erpnext/dist/island/erpnext.island.DDv1UC3z.css",
      },
    }
  );
});

test("islands in another output directory register under it", async () => {
  const dist_path = dist([
    "flow/frappe.flow.chat.island.Bx-kju1j.js",
    "flow/frappe.island.B7JkXRUu.css",
  ]);

  assert.deepEqual(
    await get_cached_island_assets(dist_path, "/assets/frappe/dist"),
    {
      flow: {
        "frappe.flow.chat.island.js":
          "/assets/frappe/dist/flow/frappe.flow.chat.island.Bx-kju1j.js",
        "frappe.flow.chat.island.css":
          "/assets/frappe/dist/flow/frappe.island.B7JkXRUu.css",
      },
    }
  );
});

test("an app without islands registers none", async () => {
  const dist_path = fs.mkdtempSync(path.join(os.tmpdir(), "cached-islands-"));

  assert.deepEqual(
    await get_cached_island_assets(dist_path, "/assets/hrms/dist"),
    {}
  );
});

test("page islands in a folder inside the islands' folder register under it", async () => {
  const dist_path = dist([
    "island/erpnext.bom_browser.island.Q-MiEYiU.js",
    "island/erpnext.island.DDv1UC3z.css",
    "island/chunks/index.Bx1.island.Cc.js",
    "island/pages/erpnext.page.bom_creator_tool.island.Aa.js",
    "island/pages/erpnext.island.Bb.css",
    "island/pages/chunks/vue.Dd.js",
  ]);

  assert.deepEqual(
    await get_cached_island_assets(dist_path, "/assets/erpnext/dist"),
    {
      island: {
        "erpnext.bom_browser.island.js":
          "/assets/erpnext/dist/island/erpnext.bom_browser.island.Q-MiEYiU.js",
        "erpnext.bom_browser.island.css":
          "/assets/erpnext/dist/island/erpnext.island.DDv1UC3z.css",
      },
      "island/pages": {
        "erpnext.page.bom_creator_tool.island.js":
          "/assets/erpnext/dist/island/pages/erpnext.page.bom_creator_tool.island.Aa.js",
        "erpnext.page.bom_creator_tool.island.css":
          "/assets/erpnext/dist/island/pages/erpnext.island.Bb.css",
      },
    }
  );
});
