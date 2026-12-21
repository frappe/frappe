// node --test esbuild/assets_json.test.mjs

import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

const { update_assets_json, merge_island_assets } = createRequire(
  import.meta.url
)("./assets_json.js");

function assets_json(contents) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "assets-json-"));
  const file = path.join(dir, "assets.json");
  fs.writeFileSync(file, JSON.stringify(contents));
  return file;
}

test("a write waits for the one holding the lock, and keeps its keys", async () => {
  const file = assets_json({ "desk.bundle.js": "/old.js" });
  fs.mkdirSync(file + ".lock");

  const island = update_assets_json(file, (current) => ({
    ...current,
    "x.island.js": "/x.js",
  }));
  await new Promise((resolve) => setTimeout(resolve, 100));
  assert.deepEqual(JSON.parse(fs.readFileSync(file, "utf-8")), {
    "desk.bundle.js": "/old.js",
  });

  fs.writeFileSync(file, JSON.stringify({ "desk.bundle.js": "/new.js" }));
  fs.rmSync(file + ".lock", { recursive: true });
  await island;

  assert.deepEqual(JSON.parse(fs.readFileSync(file, "utf-8")), {
    "desk.bundle.js": "/new.js",
    "x.island.js": "/x.js",
  });
  assert.equal(fs.existsSync(file + ".lock"), false);
});

test("a failed update frees the lock", async () => {
  const file = assets_json({});
  await assert.rejects(
    update_assets_json(file, () => {
      throw new Error("taken");
    }),
    /taken/
  );
  assert.equal(fs.existsSync(file + ".lock"), false);
});

test("a missing file starts empty, and an unreadable one is left as it is", async () => {
  const file = path.join(
    fs.mkdtempSync(path.join(os.tmpdir(), "assets-json-")),
    "assets.json"
  );
  const { previous } = await update_assets_json(file, () => ({
    "a.js": "a.1.js",
  }));
  assert.deepEqual(previous, {});

  fs.writeFileSync(file, "{");
  await assert.rejects(
    update_assets_json(file, () => ({})),
    SyntaxError
  );
  assert.equal(fs.readFileSync(file, "utf-8"), "{");
  assert.equal(fs.existsSync(file + ".lock"), false);
});

test("an island build replaces its own keys and keeps the rest", () => {
  const existing = {
    "desk.bundle.js": "/assets/frappe/dist/js/desk.bundle.A.js",
    "beta.chart.island.js": "/assets/beta/dist/island/beta.chart.island.B.js",
    "alpha.old.island.js": "/assets/alpha/dist/island/alpha.old.island.C.js",
  };

  assert.deepEqual(
    merge_island_assets(existing, "/assets/alpha/dist/island/", {
      "alpha.new.island.js": "/assets/alpha/dist/island/alpha.new.island.D.js",
    }),
    {
      "desk.bundle.js": "/assets/frappe/dist/js/desk.bundle.A.js",
      "beta.chart.island.js": "/assets/beta/dist/island/beta.chart.island.B.js",
      "alpha.new.island.js": "/assets/alpha/dist/island/alpha.new.island.D.js",
    }
  );
});

test("an island key another build registers is an error", () => {
  const existing = {
    "shared.island.js": "/assets/beta/dist/island/shared.island.B.js",
  };

  assert.throws(
    () =>
      merge_island_assets(existing, "/assets/alpha/dist/island/", {
        "shared.island.js": "/assets/alpha/dist/island/shared.island.A.js",
      }),
    /already registers "shared.island.js"/
  );
});

test("an island build keeps the keys of a build in its subdirectory", () => {
  const existing = {
    "alpha.old.island.js": "/assets/alpha/dist/island/alpha.old.island.C.js",
    "alpha.page.one.island.js":
      "/assets/alpha/dist/island/pages/alpha.page.one.island.E.js",
  };

  assert.deepEqual(
    merge_island_assets(existing, "/assets/alpha/dist/island/", {
      "alpha.new.island.js": "/assets/alpha/dist/island/alpha.new.island.D.js",
    }),
    {
      "alpha.page.one.island.js":
        "/assets/alpha/dist/island/pages/alpha.page.one.island.E.js",
      "alpha.new.island.js": "/assets/alpha/dist/island/alpha.new.island.D.js",
    }
  );
});
