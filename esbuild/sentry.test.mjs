import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { test } from "node:test";

test("Desk uses the same Sentry release with and without bundling", () => {
  const read = (file) => readFileSync(new URL("../" + file, import.meta.url));
  const { version } = JSON.parse(
    read("node_modules/@sentry/browser/package.json")
  );
  const file = "lib/sentry/" + version + ".min.js";
  assert.ok(read("frappe/www/desk.html").includes("/assets/frappe/js/" + file));
  // https://github.com/getsentry/sentry-release-registry/blob/master/packages/npm/@sentry/browser/7.119.1.json
  const hash = createHash("sha384")
    .update(read("frappe/public/js/" + file))
    .digest("base64");
  assert.equal(
    hash,
    "/QMi910dQBZ6JxaGAURwf41Q46cW3JNnNvli1Kytno4MeSJbBx7l7xLjl0g7D6CL"
  );
});
