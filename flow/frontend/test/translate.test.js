import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { JSDOM } from "jsdom";

const dom = new JSDOM("<body></body>", { url: "http://localhost/flow" });
for (const name of ["window", "document", "Element", "HTMLElement", "Node"])
	globalThis[name] = dom.window[name];
// /flow's page puts its messages on the window before the island loads, and no global __
globalThis.translatedMessages = { Agents: "Agenten" };

const { loadModule } = await import("./helpers/components.js");

test("settings text that is translated at load uses /flow's messages", async () => {
	await loadModule("translateGlobal.js");
	const { SPECS } = await loadModule("@framework/ui/components/FlowSettings/specs.ts");
	assert.equal(SPECS.agents.label, "Agenten");
});

test("island.js sets the global __ before any other module runs", async () => {
	const source = await readFile(new URL("../src/island.js", import.meta.url), "utf8");
	assert.match(source, /^import "\.\/translateGlobal\.js";/);
});
