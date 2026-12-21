import { test, expect } from "../support";

// The launcher's record page (a setup step's form in the chat's place): edit, Save, the route
// takes the saved name, and an action waits for the save. Flow runs only with a provider and a
// chat model: one is added when missing, with a fake key, and removed after. SHOTS=<folder> also
// saves screenshots there.
const PROVIDER = "cerebras";
const CHAT_MODEL = "Record page chat model";
const MODEL = "record-page-spec";
const RENAMED = "record-page-spec-2";
const added = [];

test.beforeAll(async ({ admin }) => {
	const has = async (doctype, filters) =>
		(await admin.get_list(doctype, ["name"], filters)).data.length > 0;
	if (!(await has("Flow Provider", [["name", "=", PROVIDER]]))) {
		await admin.insert_doc("Flow Provider", {
			provider: PROVIDER,
			api_key: "fake",
			enabled: 1,
		});
		added.unshift(["Flow Provider", PROVIDER]);
	}
	if (!(await has("Flow Model", [["enabled", "=", 1]]))) {
		await admin.insert_doc("Flow Model", {
			title: CHAT_MODEL,
			provider: PROVIDER,
			model_id: "cerebras/llama3.1-8b",
			enabled: 1,
		});
		added.unshift(["Flow Model", CHAT_MODEL]);
	}
});

test.beforeEach(async ({ admin }) => {
	for (const name of [MODEL, RENAMED])
		await admin.remove_doc("Flow Model", name, true).catch(() => {});
	await admin.insert_doc("Flow Model", {
		title: MODEL,
		provider: PROVIDER,
		model_id: "cerebras/llama3.1-70b",
		enabled: 0,
	});
});

test.afterAll(async ({ admin }) => {
	for (const name of [MODEL, RENAMED])
		await admin.remove_doc("Flow Model", name, true).catch(() => {});
	// Flow's own agent takes the site's first model and can't be deleted, so that model stays
	for (const [doctype, name] of added)
		await admin.remove_doc(doctype, name, true).catch(() => {});
});

for (const [device, viewport] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test(`edits and saves a model on its page in the panel (${device})`, async ({ page }) => {
		await page.setViewportSize(viewport);
		// the launcher opens on the path it kept
		await page.addInitScript(
			(path) => localStorage.setItem("flow_launcher", JSON.stringify({ open: true, path })),
			`/models/${MODEL}`
		);
		// a Desk page, as flow_launcher.spec.js opens: the test site has no other app
		await page.goto("/desk/todo");
		await page.waitForFunction(() => window.frappe?.app && frappe.request.ajax_count === 0);
		const island = page.locator("flow-launcher .frappe-island");
		await expect(island.getByText(MODEL, { exact: true }).first()).toBeVisible();

		const test_connection = island.getByRole("button", { name: "Test connection" });
		const save = island.getByRole("button", { name: "Save", exact: true });
		await expect(test_connection).toBeEnabled();
		await expect(save).toBeDisabled();

		await island.getByLabel("Title").fill(RENAMED);
		await expect(test_connection).toBeDisabled();
		await expect(test_connection).toHaveAttribute("title", "Save first");
		if (process.env.SHOTS)
			await page.screenshot({
				path: `${process.env.SHOTS}/record-page-dirty-${device}.png`,
			});
		await save.click();

		await expect(save).toBeDisabled();
		await expect(test_connection).toBeEnabled();
		await expect(island.getByText(RENAMED, { exact: true }).first()).toBeVisible();
		await expect
			.poll(() =>
				page.evaluate(() => JSON.parse(localStorage.getItem("flow_launcher")).path)
			)
			.toBe(`/models/${RENAMED}`);
	});
}
