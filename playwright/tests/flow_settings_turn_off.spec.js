import { test, expect } from "../support";

// An Enabled switch asks once before it turns a record off, and never before it turns one on:
// in a list, on the Models tab, in a provider's menu, and in the Cmd+I panel. Flow runs only
// with a provider and a chat model, so the spec adds its own with a fake key and removes them.
// SHOTS=<folder> also saves screenshots there.
const PROVIDER = "openrouter";
const MODEL = "Turn off spec model";
const AGENT = "Turn off spec agent";
const added = [];

const has = async (admin, doctype, name) =>
	(await admin.get_list(doctype, ["name"], [["name", "=", name]])).data.length > 0;
const enabledOf = async (admin, doctype, name) =>
	(await admin.get_list(doctype, ["enabled"], [["name", "=", name]])).data[0].enabled;

test.beforeAll(async ({ admin }) => {
	const seed = [
		["Flow Provider", PROVIDER, { provider: PROVIDER, api_key: "fake", enabled: 1 }],
		[
			"Flow Model",
			MODEL,
			{
				title: MODEL,
				provider: PROVIDER,
				model_id: "openrouter/meta-llama/llama-3.1-8b-instruct",
				enabled: 1,
			},
		],
		["Flow Agent", AGENT, { title: AGENT, model: MODEL, instructions: "Say hello." }],
	];
	for (const [doctype, name, doc] of seed) {
		if (await has(admin, doctype, name)) continue;
		await admin.insert_doc(doctype, doc);
		added.unshift([doctype, name]);
	}
});

test.beforeEach(async ({ admin }) => {
	await admin.update_doc("Flow Provider", PROVIDER, { enabled: 1 });
	await admin.update_doc("Flow Model", MODEL, { enabled: 1 });
	await admin.update_doc("Flow Agent", AGENT, { enabled: 1 });
});

test.afterAll(async ({ admin }) => {
	// Flow's own agent may link the site's first model, which then can't go: it is turned off
	for (const [doctype, name] of added)
		await admin
			.remove_doc(doctype, name, true)
			.catch(() => admin.update_doc(doctype, name, { enabled: 0 }));
});

async function shot(page, name) {
	if (!process.env.SHOTS) return;
	await page.waitForTimeout(400); // the confirm fades in
	await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` });
}

const tabButton = (page, label) =>
	page
		.getByRole("dialog")
		.locator("button, [role=tab]")
		.filter({ hasText: new RegExp(`^\\s*${label}\\s*$`) })
		.first();

async function openTab(page, tab) {
	await page.goto("/flow");
	await expect(page.getByRole("button", { name: "New chat" }).first()).toBeVisible();
	await page.keyboard.press("Control+Comma");
	await tabButton(page, tab).click();
	const dialog = page.getByRole("dialog").first();
	await expect(dialog.getByRole("heading", { name: tab, exact: true })).toBeVisible();
	return dialog;
}

const confirmOf = (page, title) =>
	page.getByRole("dialog").filter({ has: page.getByRole("heading", { name: title }) });

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Turning a Flow record off, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("an agent's switch asks first; cancel keeps it on, Turn off saves", async ({
			page,
			admin,
		}) => {
			const dialog = await openTab(page, "Agents");
			const toggle = dialog.getByRole("switch", { name: `${AGENT} on` });
			const confirm = confirmOf(page, `Turn off ${AGENT}`);
			await expect(toggle).toHaveAttribute("aria-checked", "true");

			await toggle.click();
			await expect(confirm).toBeVisible();
			await expect(
				confirm.getByText("This agent stops answering until you turn it on again.")
			).toBeVisible();
			await expect(toggle).toHaveAttribute("aria-checked", "true");
			await shot(page, `turn-off-agent-${viewport}`);
			await confirm.getByRole("button", { name: "Cancel" }).click();
			await expect(confirm).toHaveCount(0);
			await expect(toggle).toHaveAttribute("aria-checked", "true");

			await toggle.click();
			await expect(confirm).toBeVisible();
			await page.keyboard.press("Escape");
			await expect(confirm).toHaveCount(0);
			await expect(toggle).toHaveAttribute("aria-checked", "true");
			expect(await enabledOf(admin, "Flow Agent", AGENT)).toBe(1);

			await toggle.click();
			await confirm.getByRole("button", { name: "Turn off" }).click();
			await expect(confirm).toHaveCount(0);
			await expect(toggle).toHaveAttribute("aria-checked", "false");
			await expect.poll(() => enabledOf(admin, "Flow Agent", AGENT)).toBe(0);

			// turning on asks nothing
			await toggle.click();
			await expect.poll(() => enabledOf(admin, "Flow Agent", AGENT)).toBe(1);
			await expect(confirm).toHaveCount(0);
		});

		test("a model's switch and a provider's Turn off ask first", async ({ page, admin }) => {
			const dialog = await openTab(page, "Models");
			const toggle = dialog.getByRole("switch", { name: `${MODEL} on` });
			const modelConfirm = confirmOf(page, `Turn off ${MODEL}`);
			await toggle.click();
			await expect(
				modelConfirm.getByText("This model stops answering until you turn it on again.")
			).toBeVisible();
			await modelConfirm.getByRole("button", { name: "Cancel" }).click();
			await expect(toggle).toHaveAttribute("aria-checked", "true");
			expect(await enabledOf(admin, "Flow Model", MODEL)).toBe(1);
			await toggle.click();
			await modelConfirm.getByRole("button", { name: "Turn off" }).click();
			await expect.poll(() => enabledOf(admin, "Flow Model", MODEL)).toBe(0);
			await toggle.click();
			await expect.poll(() => enabledOf(admin, "Flow Model", MODEL)).toBe(1);

			const menu = dialog.getByRole("button", { name: "OpenRouter settings" });
			const providerConfirm = page
				.getByRole("dialog")
				.filter({ hasText: "Its models stop answering until you turn it on again." });
			await menu.click();
			await page.getByRole("menuitem", { name: "Turn off" }).click();
			await expect(providerConfirm).toBeVisible();
			await shot(page, `turn-off-provider-${viewport}`);
			await providerConfirm.getByRole("button", { name: "Cancel" }).click();
			await expect(providerConfirm).toHaveCount(0);
			expect(await enabledOf(admin, "Flow Provider", PROVIDER)).toBe(1);

			await menu.click();
			await page.getByRole("menuitem", { name: "Turn off" }).click();
			await providerConfirm.getByRole("button", { name: "Turn off" }).click();
			await expect.poll(() => enabledOf(admin, "Flow Provider", PROVIDER)).toBe(0);
			await menu.click();
			await page.getByRole("menuitem", { name: "Turn on" }).click();
			await expect.poll(() => enabledOf(admin, "Flow Provider", PROVIDER)).toBe(1);
			await expect(providerConfirm).toHaveCount(0);
		});
	});
}

for (const [viewport, size] of [
	["desktop", { width: 1440, height: 900 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Turning a Flow record off in the Cmd+I panel, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });
		test("the confirm opens in the panel's shadow root", async ({ page, admin }) => {
			// a Desk page, as flow_launcher.spec.js opens: the test site has no other app
			await page.goto("/desk/todo");
			await page.waitForFunction(
				() => window.frappe?.app && frappe.request.ajax_count === 0
			);
			await expect(page.locator("flow-launcher")).toBeAttached();
			await page.keyboard.press("Control+i");
			const island = page.locator("flow-launcher .frappe-island");
			await expect(island.getByRole("button", { name: "Close", exact: true })).toBeVisible();
			await island.getByRole("textbox").first().fill("/settings");
			await page.keyboard.press("Enter");
			await tabButton(page, "Agents").click();
			const toggle = page.getByRole("dialog").getByRole("switch", { name: `${AGENT} on` });
			await toggle.click();
			const confirm = confirmOf(page, `Turn off ${AGENT}`);
			await expect(confirm).toBeVisible();
			expect(await confirm.evaluate((el) => el.getRootNode() instanceof ShadowRoot)).toBe(
				true
			);
			await shot(page, `turn-off-agent-panel-${viewport}`);
			await confirm.getByRole("button", { name: "Cancel" }).click();
			await expect(confirm).toHaveCount(0);
			await expect(toggle).toHaveAttribute("aria-checked", "true");
			expect(await enabledOf(admin, "Flow Agent", AGENT)).toBe(1);
		});
	});
}
