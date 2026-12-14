import { test, expect } from "../support";

// The frame of Flow's settings pages in /flow: the page header and General's rows.
// Flow runs only with a provider and a chat model: one is added when missing, with a fake key,
// and removed after. SHOTS=<folder> also saves screenshots there.
const PROVIDER = "cerebras";
const MODEL = "Shell spec model";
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
	// Flow's own agent takes the site's first model and can't be deleted, so that model stays
	for (const [doctype, name] of added)
		await admin.remove_doc(doctype, name, true).catch(() => {});
});

async function shot(page, name) {
	if (!process.env.SHOTS) return;
	await page.waitForTimeout(500); // a phone's section slides in
	await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` });
}

async function openTab(page, tab) {
	await page.goto("/flow");
	await expect(page.getByRole("button", { name: "New chat" }).first()).toBeVisible();
	await page.keyboard.press("Control+Comma");
	await page
		.getByRole("dialog")
		.locator("button, [role=tab]")
		.filter({ hasText: new RegExp(`^\\s*${tab}\\s*$`) })
		.first()
		.click();
	return page.getByRole("dialog");
}

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow settings page frame, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("General has its header and the same rows", async ({ page }) => {
			const dialog = await openTab(page, "General");
			await expect(dialog.getByRole("heading", { name: "General", level: 2 })).toBeVisible();
			await expect(dialog.getByText("Your account and site settings.")).toBeVisible();
			await expect(dialog.getByText("Signed in as")).toBeVisible();
			await expect(dialog.getByText("Theme", { exact: true })).toBeVisible();
			await expect(
				dialog.getByRole("switch", { name: "Show each step separately" })
			).toBeVisible();
			await expect(dialog.getByText("Helper model")).toBeVisible();
			await shot(page, `General-${viewport}`);
		});

		test("a page's action sits beside its heading, or after the page on a phone", async ({
			page,
		}) => {
			const dialog = await openTab(page, "Models");
			const heading = dialog.getByRole("heading", { name: "Models", level: 2 });
			const connect = dialog.getByRole("button", { name: "Connect provider" });
			await expect(heading).toBeVisible();
			await expect(connect).toBeVisible();
			const top = async (locator) => (await locator.boundingBox()).y;
			if (viewport === "desktop")
				expect(Math.abs((await top(connect)) - (await top(heading)))).toBeLessThan(16);
			else expect(await top(connect)).toBeGreaterThan((await top(heading)) + 40);
			await shot(page, `Models-${viewport}`);
		});

		test("Knowledge keeps its action at one height across its tabs", async ({ page }) => {
			test.skip(viewport === "phone", "a phone puts the action after the page");
			const dialog = await openTab(page, "Knowledge");
			const create = dialog.getByRole("button", { name: "New knowledge base" });
			await expect(create).toBeVisible();
			const createTop = (await create.boundingBox()).y;
			await dialog.getByRole("tab", { name: "Settings" }).click();
			const save = dialog.getByRole("button", { name: "Save", exact: true });
			await expect(save).toBeVisible();
			expect(Math.abs((await save.boundingBox()).y - createTop)).toBeLessThan(1);
		});

		test("a record's page has its own heading and a way back", async ({ page }) => {
			const dialog = await openTab(page, "Skills");
			await expect(
				dialog.getByText("Instructions agents can use for specific tasks.")
			).toBeVisible();
			await dialog.getByRole("button", { name: "New skill" }).click();
			await expect(
				dialog.getByRole("heading", { name: "New skill", level: 2 })
			).toBeVisible();
			await shot(page, `Skill-new-${viewport}`);
			// a phone leads back from its own header, a wider frame from the page's
			const back =
				viewport === "phone"
					? dialog.locator("header button").first()
					: dialog.getByRole("button", { name: "Back: New skill" });
			await back.click();
			await expect(dialog.getByRole("heading", { name: "Skills", level: 2 })).toBeVisible();
		});
	});
}
