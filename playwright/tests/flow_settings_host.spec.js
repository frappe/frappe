import { test, expect } from "../support";

// /flow's settings dialog, each tab drawn by @framework/ui's FlowSettingsPanel. Flow runs only
// with a provider and a chat model: each is turned on when missing, with a fake key, and off after.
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

// adds or turns on a seed row, and notes it to turn off after
async function turnOn(admin, doctype, name, doc) {
	const [row] = (await admin.get_list(doctype, ["name", "enabled"], [["name", "=", name]])).data;
	if (row?.enabled) return;
	if (row) await admin.update_doc(doctype, name, { enabled: 1 });
	else await admin.insert_doc(doctype, { ...doc, enabled: 1 });
	added.unshift([doctype, name, !row]);
}

test.beforeAll(async ({ admin }) => {
	// a site with a chat model already runs Flow
	if ((await admin.get_list("Flow Model", ["name"], [["enabled", "=", 1]])).data.length) return;
	await turnOn(admin, "Flow Provider", PROVIDER, { provider: PROVIDER, api_key: "fake" });
	await turnOn(admin, "Flow Model", MODEL, {
		title: MODEL,
		provider: PROVIDER,
		model_id: "cerebras/llama3.1-8b",
	});
});

test.afterAll(async ({ admin }) => {
	// Flow's own agent links the site's first model, so a delete can fail: turn it off instead
	for (const [doctype, name, inserted] of added) {
		const turnOff = () => admin.update_doc(doctype, name, { enabled: 0 });
		await (inserted ? admin.remove_doc(doctype, name, true).catch(turnOff) : turnOff());
	}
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

		test("General shows the user, the theme and the steps switch", async ({ page }) => {
			await openSettings(page);
			await tabButton(page, "General").click();
			const dialog = page.getByRole("dialog");
			await expect(dialog.getByText("Signed in as")).toBeVisible();
			await expect(dialog.getByText("Theme", { exact: true })).toBeVisible();

			// the page's own user: prefs are per user, and /flow has no desk CSRF token for a POST
			const prefs = async () =>
				(await (await page.request.get("/api/method/frappe.flow.api.api.boot")).json())
					.message.prefs.separateToolCalls ?? false;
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
				await dialog.getByRole("tab", { name: tab, exact: true }).click();
				await expect(dialog.getByRole("heading", { name: "Knowledge" })).toBeVisible();
			}
			await expect(dialog.getByRole("button", { name: "New knowledge base" })).toBeVisible();
		});
	});
}

test.describe("Flow settings in the Cmd+I panel", () => {
	test("tabs show, and the theme is left to the page", async ({ page }) => {
		// a Desk page, as flow_launcher.spec.js opens: the test site has no other app
		await page.goto("/desk/todo");
		await page.waitForFunction(() => window.frappe?.app && frappe.request.ajax_count === 0);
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
		// desk shows who is signed in, and owns the theme
		await tabButton(page, "General").click();
		await expect(dialog.getByText("Show each step separately")).toBeVisible();
		await expect(dialog.getByText("Signed in as")).toHaveCount(0);
		await expect(dialog.getByText("Theme", { exact: true })).toHaveCount(0);
	});
});
