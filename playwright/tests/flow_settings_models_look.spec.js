import { test, expect } from "../support";

// Flow's Models tab in the settings look: providers ruled like a list's header, rows on the
// page's edges, and the model page, provider page and connect flow headed like a record's page.
// A provider and its models are added with a fake key and removed after; no key is ever checked.
// SHOTS=<folder> saves screenshots there, THEME=dark takes them in dark.
const PROVIDER = "xai";
const CHAT = "Models look chat";
const EMBED = "Models look embedding";
const OWN = "Models look own key";
const added = [];

test.beforeAll(async ({ admin }) => {
	const has = async (doctype, name) =>
		(await admin.get_list(doctype, ["name"], [["name", "=", name]])).data.length > 0;
	const add = async (doctype, name, doc) => {
		if (await has(doctype, name)) return;
		await admin.insert_doc(doctype, doc);
		added.unshift([doctype, name]);
	};
	await add("Flow Provider", PROVIDER, { provider: PROVIDER, api_key: "fake", enabled: 1 });
	await add("Flow Model", CHAT, {
		title: CHAT,
		provider: PROVIDER,
		model_id: "xai/grok-3-mini",
		enabled: 1,
	});
	await add("Flow Model", EMBED, {
		title: EMBED,
		provider: PROVIDER,
		model_id: "xai/grok-3",
		embedding: 1,
		enabled: 1,
	});
	await add("Flow Model", OWN, {
		title: OWN,
		model_id: "openai/gpt-4o-mini",
		api_key: "fake",
		enabled: 1,
	});
});

test.afterAll(async ({ admin }) => {
	// Flow's own agent may take a model added here as the site's first, and then keeps it
	for (const [doctype, name] of added)
		await admin.remove_doc(doctype, name, true).catch(() => {});
});

const THEME = process.env.THEME === "dark" ? "dark" : "light";
test.use({ colorScheme: THEME });

async function shot(page, name) {
	if (!process.env.SHOTS) return;
	await page.waitForTimeout(500); // a phone's section slides in
	await page.screenshot({ path: `${process.env.SHOTS}/${name}-${THEME}.png` });
}

// As Helpdesk's EmptyState: the empty state sits in the middle of the whole page, 22px down
// from its top, and fits in it.
async function expectCentred(dialog) {
	const at = await dialog.locator("[data-empty-state]").evaluate((el) => {
		const page = el.parentElement.offsetParent.getBoundingClientRect();
		const kids = [...el.children].map((kid) => kid.getBoundingClientRect());
		return {
			top: page.top,
			bottom: page.bottom,
			first: kids[0].top,
			last: kids.at(-1).bottom,
		};
	});
	expect(Math.abs((at.first + at.last) / 2 - (at.top + 22 + at.bottom) / 2)).toBeLessThan(4);
	expect(at.first).toBeGreaterThanOrEqual(at.top);
	expect(at.last).toBeLessThanOrEqual(at.bottom);
}

// a solid button turns dark on light and light on dark; the default stays near the page
async function expectNotSolid(button) {
	const [bg, ink] = await button.evaluate((el) => {
		const lum = (color) =>
			color
				.match(/[\d.]+/g)
				.slice(0, 3)
				.reduce((sum, value) => sum + Number(value), 0);
		const style = getComputedStyle(el);
		return [lum(style.backgroundColor), lum(style.color)];
	});
	expect(bg > ink).toBe(THEME === "light");
}

function stubNoProviders(page) {
	// Flow stays on only while a model exists, so the empty provider list is stubbed
	return page.route("**/api/method/frappe.flow.api.setup.services*", (route) =>
		route.fulfill({ json: { message: { services: [], other: [] } } })
	);
}

async function openModels(page, { panel = false, empty = false } = {}) {
	if (panel) {
		// an app's page, since this site's Desk still asks for its setup
		await page.goto("/helpdesk");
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
	const dialog = page.getByRole("dialog");
	await dialog
		.locator("button, [role=tab]")
		.filter({ hasText: /^\s*Models\s*$/ })
		.first()
		.click();
	if (!empty) await expect(dialog.getByText(CHAT, { exact: true })).toBeVisible();
	return dialog;
}

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow models settings look, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("with no provider, a round badge says so and offers to connect one", async ({
			page,
		}) => {
			await stubNoProviders(page);
			const dialog = await openModels(page, { empty: true });
			await expect(dialog.getByText("No providers yet", { exact: true })).toBeVisible();
			await expect(
				dialog.getByText("Connect a provider, then add the models chats can use.", {
					exact: true,
				})
			).toBeVisible();
			const circle = dialog.locator(".lucide-server").last().locator("..");
			await expect(circle).toHaveCSS("border-top-left-radius", "9999px");
			await expect(circle).toHaveCSS("width", "58px");
			// as in Helpdesk: in the middle of the page, with a default button, not a solid one
			await page.waitForTimeout(500); // a phone's section slides in
			await expectCentred(dialog);
			const connect = dialog.getByRole("button", { name: "Connect provider" });
			await expectNotSolid(connect);
			await shot(page, `Models-empty-${viewport}`);
			await connect.click();
			// on a desktop the heading is the way back
			await expect(
				dialog.getByRole("heading", { name: /^(Back: )?Connect a provider$/ })
			).toBeVisible();
			await expect(dialog.getByText("No providers yet", { exact: true })).toBeHidden();
		});

		test("providers and their rows keep the heading's edges", async ({ page }) => {
			const dialog = await openModels(page);
			const heading = dialog.getByRole("heading", { name: "Models", level: 2 });
			const row = dialog.locator("li").filter({ hasText: CHAT });
			const title = row.getByText(CHAT, { exact: true });
			const x = async (locator) => (await locator.boundingBox()).x;
			// polled, since a phone's section is still sliding in
			await expect
				.poll(async () => Math.abs((await x(title)) - (await x(heading))))
				.toBeLessThan(1);
			// the hover reaches past the edges
			expect(await x(row)).toBeLessThan((await x(heading)) - 4);
			await expect(dialog.getByRole("switch", { name: `${CHAT} on` })).toBeVisible();
			await expect(
				dialog
					.locator("li")
					.filter({ hasText: EMBED })
					.getByText("Embedding", { exact: true })
			).toBeVisible();
			await expect(dialog.getByText("With their own key")).toBeVisible();
			await expect(
				dialog
					.locator("section")
					.filter({ hasText: CHAT })
					.getByRole("button", { name: "Add model" })
			).toBeVisible();
			await shot(page, `Models-${viewport}`);
		});

		test("a row's keyboard focus is the row's rounded box", async ({ page }) => {
			const dialog = await openModels(page);
			const row = dialog.locator("li").filter({ hasText: CHAT });
			await row.getByRole("switch").focus();
			await page.keyboard.press("Shift+Tab");
			const open = row.locator("> button");
			await expect(open).toBeFocused();
			// Tailwind 3 hides the outline with a transparent one
			await expect(open).toHaveCSS("outline-color", "rgba(0, 0, 0, 0)");
			await expect(row).not.toHaveCSS("box-shadow", "none");
			expect(
				parseFloat(await row.evaluate((el) => getComputedStyle(el).borderRadius))
			).toBeGreaterThan(0);
			await shot(page, `Focus-${viewport}`);
		});

		test("a model's page is headed like a record", async ({ page }) => {
			const dialog = await openModels(page);
			await dialog.getByText(CHAT, { exact: true }).click();
			await expect(dialog.getByRole("button", { name: "Save", exact: true })).toBeVisible();
			await expect(dialog.getByRole("button", { name: "More actions" })).toBeVisible();
			await shot(page, `Model-page-${viewport}`);
		});

		test("a provider's key changes in the connect flow", async ({ page }) => {
			const dialog = await openModels(page);
			await dialog.getByRole("button", { name: "xAI settings" }).click();
			// a provider of a listed service changes its key in the connect flow
			await page.getByRole("menuitem", { name: "Change key" }).click();
			await expect(dialog.getByText("New key for Grok")).toBeVisible();
			await expect(dialog.locator('input[type="password"]')).toBeVisible();
			await shot(page, `Change-key-${viewport}`);
		});

		test("the connect flow is headed like a record and lists providers as tiles", async ({
			page,
		}) => {
			const dialog = await openModels(page);
			await dialog.getByRole("button", { name: "Connect provider" }).click();
			await expect(dialog.getByText("Connect a provider")).toBeVisible();
			const tile = dialog.getByRole("button", { name: /^Groq/ });
			await expect(tile).toBeVisible();
			// a tile is a rounded box
			expect(await tile.evaluate((el) => getComputedStyle(el).borderRadius)).not.toBe("0px");
			await expect(dialog.getByRole("button", { name: /Grok/ })).toBeDisabled();
			await shot(page, `Connect-${viewport}`);
			await dialog.getByRole("button", { name: "Custom provider" }).click();
			await expect(dialog.getByRole("heading", { name: "Custom provider" })).toBeVisible();
			await expect(
				dialog.getByRole("button", { name: "Create", exact: true })
			).toBeVisible();
			await shot(page, `Provider-page-${viewport}`);
		});
	});
}

test("the Cmd+I panel shows no providers in its middle, with a default button", async ({
	page,
}) => {
	await stubNoProviders(page);
	const dialog = await openModels(page, { panel: true, empty: true });
	await expect(dialog.getByText("No providers yet", { exact: true })).toBeVisible();
	await expectCentred(dialog);
	await expectNotSolid(dialog.getByRole("button", { name: "Connect provider" }));
	await shot(page, "Models-empty-panel");
});

test("the Cmd+I panel shows the models, their menu and the connect flow", async ({ page }) => {
	const dialog = await openModels(page, { panel: true });
	await expect(dialog.getByRole("switch", { name: `${CHAT} on` })).toBeVisible();
	await shot(page, "Models-panel");
	// the menu portals into the panel's shadow root, over the settings
	await dialog.getByRole("button", { name: "xAI settings" }).click();
	await expect(page.getByRole("menuitem", { name: "Turn off" })).toBeVisible();
	await shot(page, "Provider-menu-panel");
	await page.keyboard.press("Escape");
	await dialog.getByRole("button", { name: "Connect provider" }).click();
	await expect(dialog.getByText("Connect a provider")).toBeVisible();
	await shot(page, "Connect-panel");
});
