// node --test ui/vite/island/own-state.test.mjs

import assert from "node:assert/strict";
import { test } from "node:test";

import ownState from "./own-state.js";

const SINGLETON =
  "/bench/apps/frappe/island-toolchain/node_modules/frappe-ui/src/utils/moduleSingleton.ts";

async function moduleSingleton(id) {
  const code = ownState().load(id);
  return (await import(`data:text/javascript,${encodeURIComponent(code)}`))
    .moduleSingleton;
}

test("state of frappe-ui stays out of globalThis in an island", async () => {
  const singleton = await moduleSingleton(SINGLETON);
  const stack = singleton("dialog-stack", () => ({ dialogs: [] }));

  assert.deepEqual(stack, { dialogs: [] });
  assert.equal(Symbol.for("frappe-ui.dialog-stack") in globalThis, false);
});

test("a second island does not get the state of the first", async () => {
  const first = (await moduleSingleton(SINGLETON))("dialog-stack", () => ({}));
  const second = (await moduleSingleton(`${SINGLETON}?v=2`))(
    "dialog-stack",
    () => ({}),
  );

  assert.notEqual(first, second);
});

test("other modules load as they are", () => {
  assert.equal(
    ownState().load("/bench/node_modules/frappe-ui/src/utils/dialog.ts"),
    null,
  );
});
