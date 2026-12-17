import { test, expect } from "../support";

// A Flow settings record's page in /flow: its name as the way back, Save and its actions in the
// header, Delete in a "..." menu, and its fields in two columns where there is room. Flow runs
// only with a provider and a chat model: one is added when missing, with a fake key, and removed
// after. SHOTS=<folder> also saves screenshots there.
const PROVIDER = "cerebras";
const MODEL = "Record spec model";
const SKILL = "Record spec skill";
const added = [];

test.beforeAll(async ({ admin }) => {
	const has = async (doctype, name) =>
		(await admin.get_list(doctype, ["name"], [["name", "=", name]])).data.length > 0;
	if ((await admin.get_list("Flow Model", ["name"], [["enabled", "=", 1]])).data.length) return;
	if (!(await has("Flow Provider", PROVIDER))) {
		await admin.insert_doc("Flow Provider", {
			provider: PROVIDER,
			api_key: "fake",
			enabled: 1,
		});
		added.unshift(["Flow Provider", PROVIDER]);
	}
	if (!(await has("Flow Model", MODEL))) {
		await admin.insert_doc("Flow Model", {
			title: MODEL,
			provider: PROVIDER,
			model_id: "cerebras/llama3.1-8b",
			enabled: 1,
		});
		added.unshift(["Flow Model", MODEL]);
	}
});

test.afterAll(async ({ admin }) => {
	await admin.remove_doc("Flow Skill", SKILL, true).catch(() => {});
	await admin.remove_doc("Flow Model", EMBEDDING, true).catch(() => {});
	// Flow's own agent takes the site's first model and can't be deleted, so that model stays
	for (const [doctype, name] of added)
		await admin.remove_doc(doctype, name, true).catch(() => {});
});

async function addSkill(admin) {
	await admin.remove_doc("Flow Skill", SKILL, true).catch(() => {});
	await admin.insert_doc("Flow Skill", {
		title: SKILL,
		description: "Answers questions in the spec.",
		instructions: "Say hello.",
	});
}

// THEME=dark takes the screenshots in dark
const THEME = process.env.THEME === "dark" ? "dark" : "light";
test.use({ colorScheme: THEME });

async function shot(page, name) {
	if (!process.env.SHOTS) return;
	await page.waitForTimeout(500); // a phone's section slides in
	await page.screenshot({ path: `${process.env.SHOTS}/${name}-${THEME}.png` });
}

async function openSettings(page, tab, { panel = false } = {}) {
	if (panel) {
		// a Desk page, as flow_launcher.spec.js opens: the test site has no other app
		await page.goto("/desk/todo");
		await page.waitForFunction(() => window.frappe?.app && frappe.request.ajax_count === 0);
		await expect(page.locator("flow-launcher")).toBeAttached();
		await page.keyboard.press("Control+i");
		const island = page.locator("flow-launcher .frappe-island");
		await expect(island.getByRole("button", { name: "Close", exact: true })).toBeVisible();
		await island.getByRole("textbox").first().fill("/settings");
		await page.keyboard.press("Enter");
	} else {
		await page.goto("/flow");
		await expect(page.getByRole("button", { name: "New chat" }).first()).toBeVisible();
		await page.keyboard.press("Control+Comma");
	}
	await page
		.getByRole("dialog")
		.locator("button, [role=tab]")
		.filter({ hasText: new RegExp(`^\\s*${tab}\\s*$`) })
		.first()
		.click();
	return page.getByRole("dialog");
}

const top = async (locator) => (await locator.boundingBox()).y;

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow settings record page, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("a saved record is headed by its name, saves from the header, and is deleted from its menu", async ({
			page,
			admin,
		}) => {
			await addSkill(admin);
			const dialog = await openSettings(page, "Skills");
			await dialog.getByText(SKILL, { exact: true }).first().click();
			await expect(dialog.getByRole("heading", { name: SKILL })).toBeVisible();
			const save = dialog.getByRole("button", { name: "Save", exact: true });
			await expect(save).toBeDisabled();
			// Enabled is the header's switch, before Save, and not a field of the form
			const enabled = dialog.getByRole("switch", { name: "Enabled", exact: true });
			await expect(enabled).toBeVisible();
			await expect(dialog.locator("form").getByText("Enabled", { exact: true })).toHaveCount(
				0
			);
			if (viewport === "desktop")
				expect((await enabled.boundingBox()).x).toBeLessThan((await save.boundingBox()).x);
			await shot(page, `saved-${viewport}`);

			await dialog.locator("textarea").first().fill("Answers questions in the spec, twice.");
			await expect(dialog.getByText("Unsaved", { exact: true })).toBeVisible();
			await expect(save).toBeEnabled();
			await page.keyboard.press("Control+s");
			await expect(page.getByText("Saved", { exact: true })).toBeVisible();
			await expect(dialog.getByText("Unsaved", { exact: true })).toHaveCount(0);

			await dialog.getByRole("button", { name: "More actions" }).click();
			await expect(page.getByRole("menuitem", { name: "Delete" })).toBeVisible();
			await shot(page, `menu-${viewport}`);
			await page.getByRole("menuitem", { name: "Delete" }).click();
			await page.getByRole("button", { name: "Delete", exact: true }).last().click();
			await expect(page.getByText("Deleted", { exact: true })).toBeVisible();
			await expect(dialog.getByRole("button", { name: "New skill" })).toBeVisible();
			await expect(dialog.getByText(SKILL)).toHaveCount(0);
		});

		test("a new record is headed by the page's title, has no menu, and fits its fields to the width", async ({
			page,
		}) => {
			const dialog = await openSettings(page, "Tools");
			await dialog.getByRole("button", { name: "New tool" }).click();
			await expect(dialog.getByRole("heading", { name: "New tool" })).toBeVisible();
			await expect(
				dialog.getByRole("button", { name: "Create", exact: true })
			).toBeVisible();
			await expect(dialog.getByRole("button", { name: "More actions" })).toHaveCount(0);
			const title = dialog.locator("form input[type=text]").nth(0);
			const fn = dialog.locator("form input[type=text]").nth(1);
			if (viewport === "desktop") expect(await top(fn)).toBe(await top(title));
			else expect(await top(fn)).toBeGreaterThan(await top(title));
			// the code editor takes the full width
			const code = dialog.locator(".cm-editor");
			await expect(code).toBeVisible();
			const form = await dialog.locator("form").boundingBox();
			expect((await code.boundingBox()).width).toBeGreaterThan(form.width * 0.9);
			await shot(page, `new-${viewport}`);
		});

		test("a record that comes with an app says so in a banner", async ({ page }) => {
			const dialog = await openSettings(page, "Agents");
			await dialog.getByText("frappe/Flow", { exact: true }).first().click();
			await expect(
				dialog.getByRole("status").filter({ hasText: "Comes with an app" })
			).toBeVisible();
			await shot(page, `locked-${viewport}`);
		});
	});
}

test("leaving a record with unsaved edits asks first", async ({ page, admin }) => {
	await addSkill(admin);
	const dialog = await openSettings(page, "Skills");
	await dialog.getByText(SKILL, { exact: true }).first().click();
	await dialog.locator("textarea").first().fill("Changed.");
	await dialog.getByRole("button", { name: `Back: ${SKILL}` }).click();
	await expect(page.getByText("Unsaved changes", { exact: true })).toBeVisible();
	await page.getByRole("button", { name: "Cancel", exact: true }).last().click();
	await expect(dialog.getByRole("heading", { name: SKILL })).toBeVisible();
	await dialog.getByRole("button", { name: `Back: ${SKILL}` }).click();
	await page.getByRole("button", { name: "Confirm", exact: true }).last().click();
	await expect(dialog.getByRole("button", { name: "New skill" })).toBeVisible();
});

test.describe("Flow settings record page in the Cmd+I panel", () => {
	test("a record opened from the panel's settings has its header and menu", async ({
		page,
		admin,
	}) => {
		await addSkill(admin);
		const dialog = await openSettings(page, "Tools", { panel: true });
		await dialog.getByRole("button", { name: "New tool" }).click();
		await expect(dialog.getByRole("heading", { name: "New tool" })).toBeVisible();
		await shot(page, "new-panel");
		await dialog.getByText("Skills", { exact: true }).first().click();
		await dialog.getByText(SKILL, { exact: true }).first().click();
		await expect(dialog.getByRole("heading", { name: SKILL })).toBeVisible();
		await dialog.getByRole("button", { name: "More actions" }).click();
		await expect(page.getByRole("menuitem", { name: "Delete" })).toBeVisible();
		await shot(page, "menu-panel");
	});
});

// each island build keeps its own frappe-ui dialog stack, so on an app's page the record's
// confirms open in the panel's shadow root, not in the host's
const inShadow = (locator) => locator.evaluate((el) => el.getRootNode() instanceof ShadowRoot);
const confirmOf = (page, title) =>
	page.getByRole("dialog").filter({ has: page.getByRole("heading", { name: title }) });
const EMBEDDING = "Record spec embedding model";
const skillExists = async (admin) =>
	(await admin.get_list("Flow Skill", ["name"], [["title", "=", SKILL]])).data.length > 0;

for (const [viewport, size] of [
	["desktop", { width: 1440, height: 900 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow settings record confirms in the Cmd+I panel, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("Delete asks in the panel; cancel keeps the record, Delete removes it", async ({
			page,
			admin,
		}) => {
			await addSkill(admin);
			const dialog = await openSettings(page, "Skills", { panel: true });
			await dialog.getByText(SKILL, { exact: true }).first().click();
			await expect(dialog.getByRole("heading", { name: SKILL })).toBeVisible();
			const confirm = confirmOf(page, "Delete this skill?");

			await dialog.getByRole("button", { name: "More actions" }).click();
			await page.getByRole("menuitem", { name: "Delete" }).click();
			await expect(confirm).toBeVisible();
			expect(await inShadow(confirm)).toBe(true);
			await shot(page, `delete-panel-${viewport}`);
			await confirm.getByRole("button", { name: "Cancel" }).click();
			await expect(confirm).toHaveCount(0);
			await expect(dialog.getByRole("heading", { name: SKILL })).toBeVisible();
			expect(await skillExists(admin)).toBe(true);

			await dialog.getByRole("button", { name: "More actions" }).click();
			await page.getByRole("menuitem", { name: "Delete" }).click();
			await confirm.getByRole("button", { name: "Delete", exact: true }).click();
			await expect(confirm).toHaveCount(0);
			await expect(dialog.getByRole("button", { name: "New skill" })).toBeVisible();
			await expect(dialog.getByText(SKILL)).toHaveCount(0);
			await expect.poll(() => skillExists(admin)).toBe(false);
		});

		test("going back from a changed record asks in the panel; cancel keeps the edit, Confirm drops it", async ({
			page,
			admin,
		}) => {
			await addSkill(admin);
			const dialog = await openSettings(page, "Skills", { panel: true });
			await dialog.getByText(SKILL, { exact: true }).first().click();
			await expect(dialog.getByRole("heading", { name: SKILL })).toBeVisible();
			const field = dialog.locator("textarea").first();
			await field.fill("Changed.");
			// a phone's way back is the panel dialog's header
			const back =
				viewport === "phone"
					? dialog.locator("header button").first()
					: dialog.getByRole("button", { name: `Back: ${SKILL}` });
			const confirm = confirmOf(page, "Unsaved changes");

			await back.click();
			await expect(confirm).toBeVisible();
			expect(await inShadow(confirm)).toBe(true);
			await shot(page, `unsaved-panel-${viewport}`);
			await confirm.getByRole("button", { name: "Cancel", exact: true }).click();
			await expect(confirm).toHaveCount(0);
			await expect(field).toHaveValue("Changed.");

			await back.click();
			await confirm.getByRole("button", { name: "Confirm", exact: true }).click();
			await expect(dialog.getByRole("button", { name: "New skill" })).toBeVisible();
			const { data } = await admin.get_list(
				"Flow Skill",
				["description"],
				[["title", "=", SKILL]]
			);
			expect(data[0].description).toBe("Answers questions in the spec.");
		});

		test("a save that asks first asks in the panel, and cancel saves nothing", async ({
			page,
			admin,
		}) => {
			// the question needs an embedding model already set; a real one would be probed with
			// the fake key, so the panel is shown one in the loaded record only
			const OLD = "Record spec old embedding model";
			// the pick is one of this spec's, since other runs add and remove the site's models;
			// the search lists enabled embedding models only. Saving the first one calls it, so its
			// address refuses
			await admin.remove_doc("Flow Model", EMBEDDING, true).catch(() => {});
			await admin.insert_doc("Flow Model", {
				title: EMBEDDING,
				model_id: "openai/text-embedding-3-small",
				base_url: "http://127.0.0.1:9/v1",
				embedding: 1,
				enabled: 1,
			});
			await page.route("**/api/method/frappe.client.get", async (route) => {
				if (!route.request().postData()?.includes("Flow Knowledge Settings"))
					return route.continue();
				const response = await route.fetch();
				const body = await response.json();
				body.message.embedding_model = OLD;
				await route.fulfill({ response, json: body });
			});
			const saves = [];
			page.on("request", (request) => {
				if (request.url().includes("frappe.client.save")) saves.push(request);
			});
			const embeddingModel = async () =>
				(await admin.get_doc("Flow Knowledge Settings", "Flow Knowledge Settings")).data
					.embedding_model;
			const before = await embeddingModel();

			const dialog = await openSettings(page, "Knowledge", { panel: true });
			await dialog.getByRole("tab", { name: "Settings" }).click();
			const model = dialog.getByRole("combobox").first();
			await expect(model).toHaveValue(OLD);
			await model.fill(EMBEDDING);
			await page.getByRole("option", { name: EMBEDDING }).click();
			await dialog.getByRole("button", { name: "Save", exact: true }).click();
			const confirm = confirmOf(page, "Change the embedding model?");
			await expect(confirm).toBeVisible();
			expect(await inShadow(confirm)).toBe(true);
			await shot(page, `confirm-save-panel-${viewport}`);
			await confirm.getByRole("button", { name: "Cancel" }).click();
			await expect(confirm).toHaveCount(0);
			await expect(dialog.getByText("Unsaved", { exact: true })).toBeVisible();
			expect(saves).toHaveLength(0);
			expect(await embeddingModel()).toBe(before);
		});
	});
}
