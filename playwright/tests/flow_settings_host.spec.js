import { test, expect } from "../support";

// /flow's settings dialog, each tab drawn by @framework/ui's FlowSettingsPanel. Flow runs only
// with a provider and a chat model: one is added when missing, with a fake key, and removed after.
// SHOTS=<folder> also saves a screenshot of every tab there.
const PROVIDER = "cerebras";
const MODEL = "Host spec model";
const TABS = [
	"General",
	"Models",
	"Agents",
	"Skills",
	"Tools",
	"Triggers",
	"Knowledge",
	"Memories",
];
const added = [];

test.beforeAll(async ({ admin }) => {
	const has = async (doctype, name) =>
		(await admin.get_list(doctype, ["name"], [["name", "=", name]])).data.length > 0;
	// a site with a chat model already runs Flow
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

// the dialog's nav on a mouse, the list of sections on a phone; a group may share a tab's name
const tabButton = (page, label) =>
	page
		.getByRole("dialog")
		.locator("button, [role=tab]")
		.filter({ hasText: new RegExp(`^\\s*${label}\\s*$`) })
		.first();

async function openSettings(page) {
	await page.goto("/flow");
	await expect(page.getByRole("button", { name: "New chat" }).first()).toBeVisible();
	await page.keyboard.press("Control+Comma");
	await expect(page.getByRole("dialog")).toBeVisible();
}

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow settings tabs, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("every tab shows its heading", async ({ page }) => {
			await openSettings(page);
			for (const tab of TABS) {
				await tabButton(page, tab).click();
				const dialog = page.getByRole("dialog");
				await expect(
					dialog.getByRole("heading", { name: tab, exact: true })
				).toBeVisible();
				await shot(page, `${tab}-${viewport}`);
				// a phone opens each section as a page of its own, with a way back
				if (viewport === "phone") await dialog.locator("header button").first().click();
			}
		});

		test("General shows the user, the theme and the steps switch", async ({ page, admin }) => {
			await openSettings(page);
			await tabButton(page, "General").click();
			const dialog = page.getByRole("dialog");
			await expect(dialog.getByText("Signed in as")).toBeVisible();
			await expect(dialog.getByText("Theme", { exact: true })).toBeVisible();

			const prefs = async () =>
				(await admin.call("frappe.flow.api.api.boot")).message.prefs.separateToolCalls ??
				false;
			const before = await prefs();
			const steps = dialog.getByRole("switch", { name: "Show each step separately" });
			await steps.click();
			await expect.poll(prefs).toBe(!before);
			await steps.click();
			await expect.poll(prefs).toBe(before);
		});

		test("Knowledge switches between bases, sources and settings", async ({ page }) => {
			await openSettings(page);
			await tabButton(page, "Knowledge").click();
			const dialog = page.getByRole("dialog");
			for (const tab of ["Sources", "Settings", "Bases"]) {
				await dialog.getByRole("radio", { name: tab, exact: true }).click();
				await expect(dialog.getByRole("heading", { name: "Knowledge" })).toBeVisible();
			}
			await expect(dialog.getByRole("button", { name: "New knowledge base" })).toBeVisible();
		});
	});
}

test.describe("Flow settings in the Cmd+I panel", () => {
	test("tabs show, and the theme is left to the page", async ({ page }) => {
		// an app's page, since this site's Desk still asks for its setup
		await page.goto("/helpdesk");
		await expect(page.locator("flow-launcher")).toBeAttached();
		await page.keyboard.press("Control+i");
		const island = page.locator("flow-launcher .frappe-island");
		await expect(island.getByRole("button", { name: "Close", exact: true })).toBeVisible();
		// the panel has no gear: its message box's /settings opens them
		await island.getByRole("textbox").first().fill("/settings");
		await page.keyboard.press("Enter");
		const dialog = page.getByRole("dialog");
		for (const tab of TABS) {
			await tabButton(page, tab).click();
			await expect(dialog.getByRole("heading", { name: tab, exact: true })).toBeVisible();
			await shot(page, `${tab}-panel`);
		}
		await tabButton(page, "General").click();
		await expect(dialog.getByText("Signed in as")).toBeVisible();
		await expect(dialog.getByText("Theme", { exact: true })).toHaveCount(0);
	});
});
