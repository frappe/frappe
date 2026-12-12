import { test, expect } from "../support";

// Flow's record screens (list, form, fields, code editor) as /flow shows them from
// @framework/ui. Flow runs only with a provider and a chat model: one is added when missing,
// with a key no provider accepts, and removed after.
const PROVIDER = "deepseek";
const MODEL = "Records spec model";
const SKILL = "Records spec skill";
const added = [];

test.beforeAll(async ({ admin }) => {
	const has = async (doctype, name) =>
		(await admin.get_list(doctype, ["name"], [["name", "=", name]])).data.length > 0;
	if (!(await has("Flow Provider", PROVIDER))) {
		await admin.insert_doc("Flow Provider", {
			provider: PROVIDER,
			api_key: "sk-fake",
			enabled: 1,
		});
		added.unshift(["Flow Provider", PROVIDER]);
	}
	if (!(await has("Flow Model", MODEL))) {
		await admin.insert_doc("Flow Model", {
			title: MODEL,
			provider: PROVIDER,
			model_id: "deepseek/deepseek-chat",
			enabled: 1,
		});
		added.unshift(["Flow Model", MODEL]);
	}
});

test.afterAll(async ({ admin }) => {
	await admin.remove_doc("Flow Skill", SKILL, true);
	for (const [doctype, name] of added) await admin.remove_doc(doctype, name, true);
});

async function openSettings(page, tab) {
	await page.goto("/flow");
	await expect(page.getByRole("button", { name: "New chat" }).first()).toBeVisible();
	await page.keyboard.press("Control+Comma");
	await page.getByRole("dialog").getByText(tab, { exact: true }).first().click();
}

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow settings records, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("a skill is created, saved and deleted from its form", async ({ page }) => {
			await openSettings(page, "Skills");
			const dialog = page.getByRole("dialog");
			await dialog.getByRole("button", { name: "New skill" }).click();
			await dialog.locator('input[type="text"]').first().fill(SKILL);
			await dialog.locator("textarea").nth(0).fill("Answers questions in the spec.");
			await dialog.locator("textarea").nth(1).fill("Say hello.");
			await dialog.getByRole("button", { name: "Create" }).click();
			await expect(page.getByText("Created", { exact: true })).toBeVisible();

			await dialog.locator("textarea").nth(1).fill("Say hello twice.");
			await page.keyboard.press("Control+s");
			await expect(page.getByText("Saved", { exact: true })).toBeVisible();

			await dialog.getByRole("button", { name: "More actions" }).click();
			await page.getByRole("menuitem", { name: "Delete" }).click();
			await page.getByRole("button", { name: "Delete", exact: true }).last().click();
			await expect(page.getByText("Deleted", { exact: true })).toBeVisible();
			await expect(dialog.getByRole("button", { name: "New skill" })).toBeVisible();
			await expect(dialog.getByText(SKILL)).toHaveCount(0);
		});

		test("a new script tool loads its code editor", async ({ page }) => {
			await openSettings(page, "Tools");
			const dialog = page.getByRole("dialog");
			await dialog.getByRole("button", { name: "New tool" }).click();
			await expect(dialog.locator(".cm-editor")).toBeVisible();
		});
	});
}
