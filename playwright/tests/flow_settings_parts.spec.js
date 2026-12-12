import { test, expect } from "../support";

// Flow's settings panels in /flow sit on frappe-ui's SettingsHeader, SettingsBody and
// SettingsRow: 4.4rem at the sides on a desktop, 16px on a phone. Flow runs only with a provider
// and a chat model: one is added when missing, with a fake key, and removed after.
// SHOTS=<folder> also saves screenshots there.
const PROVIDER = "cerebras";
const MODEL = "Parts spec model";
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
	const dialog = page.getByRole("dialog");
	await settle(dialog);
	return dialog;
}

// a phone's section slides in; measure once it stops
const settle = (dialog) =>
	dialog.evaluate((el) =>
		Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished.catch(() => {})))
	);

const x = async (locator) => (await locator.boundingBox()).x;

// the left edge of the open panel's body, which the header shares
const bodyOf = (dialog) => dialog.locator("[data-slot=scroll-area]:visible").last();

for (const [viewport, size, side] of [
	["desktop", { width: 1400, height: 960 }, 70.4],
	["phone", { width: 390, height: 844 }, 16],
]) {
	test.describe(`Flow settings frappe-ui parts, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("General: heading and rows keep the side space, rows are frappe-ui's", async ({
			page,
		}) => {
			const dialog = await openTab(page, "General");
			const heading = dialog.getByRole("heading", { name: "General", level: 2 });
			await expect(heading).toBeVisible();
			const edge = await x(bodyOf(dialog));
			expect(Math.abs((await x(heading)) - edge - side)).toBeLessThan(1);

			const description = dialog.getByText("When off, steps are grouped into one line.");
			await expect(description).toBeVisible();
			expect(await description.evaluate((el) => getComputedStyle(el).fontSize)).toBe("14px");
			const row = description.locator("xpath=../..");
			expect(await row.evaluate((el) => getComputedStyle(el).paddingTop)).toBe("14px");
			expect(await row.evaluate((el) => getComputedStyle(el).paddingBottom)).toBe("14px");
			// the title is a label for the switch, so a click on it turns the switch
			const label = dialog.getByText("Show each step separately", { exact: true });
			expect(await label.evaluate((el) => el.tagName)).toBe("LABEL");
			expect(Math.abs((await x(label)) - edge - side)).toBeLessThan(1);

			// the body leaves space under the heading before its first row
			const first = dialog.getByText("Signed in as", { exact: true });
			const head = await heading.boundingBox();
			const desc = await dialog.getByText("Your account and site settings.").boundingBox();
			expect((await first.boundingBox()).y).toBeGreaterThan(
				Math.max(head.y + head.height, desc.y + desc.height) + 16
			);
			await shot(page, `parts-General-${viewport}`);
		});

		test("Models: heading and provider list keep the side space", async ({ page }) => {
			const dialog = await openTab(page, "Models");
			const heading = dialog.getByRole("heading", { name: "Models", level: 2 });
			await expect(heading).toBeVisible();
			await expect(dialog.getByText("Loading…")).toHaveCount(0);
			const edge = await x(bodyOf(dialog));
			expect(Math.abs((await x(heading)) - edge - side)).toBeLessThan(1);
			const section = dialog.locator("section").first();
			await expect(section).toBeVisible();
			expect(Math.abs((await x(section)) - edge - side)).toBeLessThan(1);
			await shot(page, `parts-Models-${viewport}`);
		});

		test("an Agents record keeps the side space", async ({ page }) => {
			const dialog = await openTab(page, "Agents");
			await dialog.locator("ul li > button").first().click();
			const form = dialog.locator("form");
			await expect(form).toBeVisible();
			await settle(dialog);
			const edge = await x(bodyOf(dialog));
			expect(Math.abs((await x(form)) - edge - side)).toBeLessThan(1);
			await shot(page, `parts-Agent-${viewport}`);
		});
	});
}
