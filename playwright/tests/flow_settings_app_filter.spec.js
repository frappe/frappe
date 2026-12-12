import { test, expect } from "../support";

// /flow gives FlowSettingsPanel no `app`, so Agents lists every app's agents and the site's.
// Flow runs only with a provider and a chat model: each is turned on when missing, with a fake
// key, and off after. SHOTS=<folder> also saves a screenshot of the list there.
const PROVIDER = "cerebras";
const MODEL = "App filter spec model";
const AGENTS = [
	["App filter helpdesk agent", "helpdesk"],
	["App filter site agent", null],
	["App filter other agent", "app_filter_other"],
];
const added = [];

async function turnOn(admin, doctype, name, doc) {
	const [row] = (await admin.get_list(doctype, ["name", "enabled"], [["name", "=", name]])).data;
	if (row?.enabled) return;
	if (row) await admin.update_doc(doctype, name, { enabled: 1 });
	else await admin.insert_doc(doctype, { ...doc, enabled: 1 });
	added.unshift([doctype, name, !row]);
}

test.beforeAll(async ({ admin }) => {
	const res = await admin.request.get("/api/method/frappe.flow.api.is_enabled", {
		headers: await admin.headers(),
	});
	if (!(await res.json()).message) {
		await turnOn(admin, "Flow Provider", PROVIDER, { provider: PROVIDER, api_key: "fake" });
		await turnOn(admin, "Flow Model", MODEL, {
			title: MODEL,
			provider: PROVIDER,
			model_id: "cerebras/llama3.1-8b",
		});
	}
	const [{ name: modelName }] = (
		await admin.get_list("Flow Model", ["name"], [["enabled", "=", 1]])
	).data;
	// only an app's own code sets `app`: the test helper inserts as the app would
	for (const [title, app] of AGENTS) {
		await admin.remove_doc("Flow Agent", title, true);
		await admin.create_records({
			doctype: "Flow Agent",
			title,
			app,
			model: modelName,
			instructions: "Say hello.",
			enabled: 1,
		});
	}
});

test.afterAll(async ({ admin }) => {
	for (const [title] of AGENTS) await admin.remove_doc("Flow Agent", title, true);
	// Flow's own agent links the site's first model, so a delete can fail: turn it off instead
	for (const [doctype, name, inserted] of added) {
		const turnOff = () => admin.update_doc(doctype, name, { enabled: 0 });
		await (inserted ? admin.remove_doc(doctype, name, true).catch(turnOff) : turnOff());
	}
});

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow settings with no app, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("Agents lists every app's agents and the site's", async ({ page }) => {
			await page.goto("/flow");
			await expect(page.getByRole("button", { name: "New chat" }).first()).toBeVisible();
			await page.keyboard.press("Control+Comma");
			const dialog = page.getByRole("dialog");
			await dialog
				.locator("button, [role=tab]")
				.filter({ hasText: /^\s*Agents\s*$/ })
				.first()
				.click();
			await expect(
				dialog.getByRole("heading", { name: "Agents", exact: true })
			).toBeVisible();
			for (const [title] of AGENTS) await expect(dialog.getByText(title)).toBeVisible();
			if (!process.env.SHOTS) return;
			await page.waitForTimeout(500); // a phone's section slides in
			await page.screenshot({ path: `${process.env.SHOTS}/agents-${viewport}.png` });
		});
	});
}
