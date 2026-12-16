import { test, expect } from "../support";

// /flow's settings for a user who reads German: a list heading and a field label from the shared
// specs show in German. Both get a site translation: a stable branch's de.po may not have "Agents".
// The spec adds its own user, model and translations and removes them after; a provider the site
// already has is only turned on. SHOTS=<folder> also saves screenshots there.
const USER = "flow-settings-de@example.com";
const PASSWORD = "Flow-settings-de-7q!"; // the site refuses a common one
const PROVIDER = "cerebras";
const MODEL = "Translate spec model";
const LABEL = ["Helper model", "Hilfsmodell"];
const HEADING = ["Agents", "Agenten"];
const added = [];
const translations = [];

// a user's ID is random, not their email
const dropUser = async (admin) => {
	for (const { name } of (await admin.get_list("User", ["name"], [["email", "=", USER]])).data)
		await admin.remove_doc("User", name, true);
};

test.use({
	storageState: async ({ playwright, baseURL }, use) => {
		const request = await playwright.request.newContext({ baseURL });
		await request.post("/api/method/login", { data: { usr: USER, pwd: PASSWORD } });
		await use(await request.storageState());
		await request.dispose();
	},
});

test.beforeAll(async ({ admin }) => {
	await dropUser(admin);
	await admin.insert_doc("User", {
		email: USER,
		first_name: "Flow DE",
		language: "de",
		new_password: PASSWORD,
		send_welcome_email: 0,
		roles: [{ role: "System Manager" }],
	});
	const [provider] = (
		await admin.get_list("Flow Provider", ["enabled"], [["name", "=", PROVIDER]])
	).data;
	if (!provider) {
		await admin.insert_doc("Flow Provider", {
			provider: PROVIDER,
			api_key: "fake",
			enabled: 1,
		});
		added.unshift(["Flow Provider", PROVIDER, true]);
	} else if (!provider.enabled) {
		await admin.update_doc("Flow Provider", PROVIDER, { enabled: 1 });
		added.unshift(["Flow Provider", PROVIDER, false]);
	}
	await admin.remove_doc("Flow Model", MODEL, true);
	await admin.insert_doc("Flow Model", {
		title: MODEL,
		provider: PROVIDER,
		model_id: "cerebras/llama3.1-8b",
		api_key: "fake",
		enabled: 1,
	});
	added.unshift(["Flow Model", MODEL, true]);
	for (const [source_text, translated_text] of [LABEL, HEADING])
		translations.push(
			(
				await admin.insert_doc("Translation", {
					language: "de",
					source_text,
					translated_text,
				})
			).name
		);
});

test.afterAll(async ({ admin }) => {
	for (const name of translations) await admin.remove_doc("Translation", name, true);
	await dropUser(admin);
	// Flow's own agent may link the added model, which blocks the delete: then turn it off
	for (const [doctype, name, inserted] of added) {
		const turnOff = () => admin.update_doc(doctype, name, { enabled: 0 });
		await (inserted ? admin.remove_doc(doctype, name, true).catch(turnOff) : turnOff());
	}
});

const item = (dialog, label) =>
	dialog
		.locator("button, [role=tab]")
		.filter({ hasText: new RegExp(`^\\s*${label}\\s*$`) })
		.first();

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow settings in German, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("a list heading and a field label show in German", async ({ page }) => {
			await page.goto("/flow");
			await expect(page.getByRole("button", { name: "New chat" }).first()).toBeVisible();
			await page.keyboard.press("Control+Comma");
			const dialog = page.getByRole("dialog");

			await item(dialog, HEADING[1]).click();
			await expect(
				dialog.getByRole("heading", { name: HEADING[1], exact: true })
			).toBeVisible();
			if (process.env.SHOTS) {
				await page.waitForTimeout(500); // a phone's section slides in
				await page.screenshot({ path: `${process.env.SHOTS}/agents-${viewport}.png` });
			}

			// a phone leads back to the list of tabs from its own header
			if (viewport === "phone") await dialog.locator("header button").first().click();
			await item(dialog, "Allgemein").click();
			await expect(dialog.getByText(LABEL[1], { exact: true })).toBeVisible();
			await expect(dialog.getByText(LABEL[0], { exact: true })).toHaveCount(0);
			if (process.env.SHOTS) {
				await page.waitForTimeout(500);
				await page.screenshot({ path: `${process.env.SHOTS}/general-${viewport}.png` });
			}
		});
	});
}
