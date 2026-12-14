import { test, expect } from "../support";

// Flow's settings lists and record pages match Helpdesk's SLA policies. Flow needs a chat model:
// one is added when none is on, and removed after. SHOTS=<folder> saves screenshots.
const PROVIDER = "cerebras";
const MODEL = "Look spec model";
const SKILLS = Array.from(
	{ length: 10 },
	(_, i) => `Look spec skill ${String(i + 1).padStart(2, "0")}`
);
const SKILL = SKILLS[0];
// pushes the Unsaved badge past a narrow panel's edge unless the title truncates
const LONG = "Look spec skill with a long title that runs well past the width of the narrow panel";
SKILLS.push(LONG);
const added = [];

test.beforeAll(async ({ admin }) => {
	const has = async (doctype, name) =>
		(await admin.get_list(doctype, ["name"], [["name", "=", name]])).data.length > 0;
	if (!(await admin.get_list("Flow Model", ["name"], [["enabled", "=", 1]])).data.length) {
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
	}
	for (const title of SKILLS) {
		await admin.remove_doc("Flow Skill", title, true).catch(() => {});
		await admin.insert_doc("Flow Skill", {
			title,
			description: "Used by the look spec.",
			instructions: "Say hello.",
			enabled: 1,
		});
	}
});

test.afterAll(async ({ admin }) => {
	for (const title of SKILLS) await admin.remove_doc("Flow Skill", title, true).catch(() => {});
	// Flow's own agent takes the site's first model and can't be deleted, so that model stays
	for (const [doctype, name] of added)
		await admin.remove_doc(doctype, name, true).catch(() => {});
});

async function shot(page, name) {
	if (!process.env.SHOTS) return;
	await page.waitForTimeout(500); // a phone's section slides in
	await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` });
}

async function openTab(page, tab, { panel = false } = {}) {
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
	await page
		.getByRole("dialog")
		.locator("button, [role=tab]")
		.filter({ hasText: new RegExp(`^\\s*${tab}\\s*$`) })
		.first()
		.click();
	return page.getByRole("dialog", panel ? { name: "Settings" } : {});
}

// the header wraps instead of running past the page's right edge
async function expectInside(dialog, locators) {
	const frame = await dialog.boundingBox();
	for (const locator of locators) {
		const box = await locator.boundingBox();
		expect(box.x + box.width).toBeLessThanOrEqual(frame.x + frame.width);
	}
}

// the badge sits right after the title, however long the title is
async function expectBadgeAfter(title, badge) {
	const t = await title.boundingBox();
	const b = await badge.boundingBox();
	expect(b.x).toBeGreaterThan(t.x + t.width - 1);
	expect(b.x - (t.x + t.width)).toBeLessThan(24);
}

// As Helpdesk's EmptyState: the empty state sits in the middle of the whole page, 22px down
// from its top, and fits in it. Across, it centres on the panel with the heading, not the sidebar.
async function expectCentred(dialog) {
	const at = await dialog.locator("[data-empty-state]").evaluate((el) => {
		const page = el.parentElement.offsetParent.getBoundingClientRect();
		let panel = el;
		while (!panel.querySelector("h2")) panel = panel.parentElement;
		const across = panel.getBoundingClientRect();
		const kids = [...el.children].map((kid) => kid.getBoundingClientRect());
		return {
			top: page.top,
			bottom: page.bottom,
			first: kids[0].top,
			last: kids.at(-1).bottom,
			centre: (kids[0].left + kids[0].right) / 2,
			panelCentre: (across.left + across.right) / 2,
		};
	});
	expect(Math.abs((at.first + at.last) / 2 - (at.top + 22 + at.bottom) / 2)).toBeLessThan(4);
	expect(Math.abs(at.centre - at.panelCentre)).toBeLessThan(4);
	expect(at.first).toBeGreaterThanOrEqual(at.top);
	expect(at.last).toBeLessThanOrEqual(at.bottom);
}

// Flow's own agent can't be deleted, so the empty agent list is stubbed
function stubNoAgents(page, doctype = "Flow Agent") {
	return page.route("**/api/method/frappe.client.get_list*", (route) =>
		(route.request().postData() ?? "").includes(doctype)
			? route.fulfill({ json: { message: [] } })
			: route.fallback()
	);
}

const middle = (box) => box.y + box.height / 2;
const fontSize = (locator) => locator.evaluate((el) => getComputedStyle(el).fontSize);
const enabledOf = async (admin) =>
	(await admin.get_list("Flow Skill", ["enabled"], [["name", "=", SKILL]])).data[0].enabled;

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow settings look, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("a long list searches across the page, says when nothing matches, and clears with its x", async ({
			page,
		}) => {
			const dialog = await openTab(page, "Skills");
			const search = dialog.getByPlaceholder("Search");
			await expect(search).toBeVisible();
			await expect(dialog.getByText(SKILL, { exact: true })).toBeVisible();
			await page.waitForTimeout(500); // a phone's section slides in
			const heading = await dialog
				.getByRole("heading", { name: "Skills", level: 2 })
				.boundingBox();
			const box = await search.boundingBox();
			expect(Math.abs(box.x - heading.x)).toBeLessThan(1);
			// across the page: it ends where the rows' text does
			const row = await dialog.locator("li").first().boundingBox();
			expect(Math.abs(box.x + box.width - (row.x + row.width - 8))).toBeLessThan(2);
			await shot(page, `look-search-${viewport}`);

			await search.fill("zz-no-such-skill");
			await expect(dialog.getByText("No skills found", { exact: true })).toBeVisible();
			await expect(
				dialog.getByText("Try a different search.", { exact: true })
			).toBeVisible();
			const circle = dialog.locator(".lucide-book-open").last().locator("..");
			await expect(circle).toHaveCSS("border-top-left-radius", "9999px");
			await expectCentred(dialog);
			await shot(page, `look-no-match-${viewport}`);

			await dialog.getByRole("button", { name: "Clear search" }).click();
			await expect(search).toHaveValue("");
			await expect(dialog.getByText(SKILL, { exact: true })).toBeVisible();

			// a long search stops before the x, and the x clears by keyboard back into the search
			await search.fill(LONG);
			const clear = dialog.getByRole("button", { name: "Clear search" });
			await shot(page, `look-long-search-${viewport}`);
			const end = await search.evaluate(
				(el) =>
					el.getBoundingClientRect().right -
					parseFloat(getComputedStyle(el).paddingRight)
			);
			expect(end).toBeLessThanOrEqual((await clear.boundingBox()).x + 1);
			// the x's hover and focus ring leave the field's border showing on every side;
			// boundingBox() leaves out the outline, so the ring's reach past the box is added
			await search.press("Tab");
			await expect(clear).toBeFocused();
			const ring = await clear.evaluate((el) => {
				const s = getComputedStyle(el);
				if (s.outlineStyle === "none") return 0;
				return Math.max(0, parseFloat(s.outlineWidth) + parseFloat(s.outlineOffset));
			});
			const x = await clear.boundingBox();
			const field = await search.boundingBox();
			expect(x.height).toBe(24);
			expect(x.y - ring).toBeGreaterThan(field.y + 1);
			expect(x.y + x.height + ring).toBeLessThan(field.y + field.height - 1);
			expect(x.x + x.width + ring).toBeLessThan(field.x + field.width - 1);
			await clear.press("Enter");
			await expect(search).toHaveValue("");
			await expect(search).toBeFocused();

			// the rows still hold the narrowed result while the cleared search reloads
			await search.fill(SKILL);
			await expect(dialog.getByText(SKILLS[1], { exact: true })).toBeHidden();
			await search.press("Control+a");
			await search.press("Backspace");
			await expect(search).toBeFocused();
			await expect(dialog.getByText(SKILLS[1], { exact: true })).toBeVisible();
		});

		test("an empty list says so with its icon, and has no search", async ({ page, admin }) => {
			const triggers = await admin.get_list("Flow Trigger", ["name"], []);
			test.skip(triggers.data.length > 0, "the site has triggers, so no list is empty");
			const dialog = await openTab(page, "Triggers");
			await expect(dialog.getByText("No triggers found", { exact: true })).toBeVisible();
			await expect(
				dialog.getByText("Add one to get started.", { exact: true })
			).toBeVisible();
			await expect(dialog.locator(".lucide-workflow").last()).toBeVisible();
			await expect(dialog.getByPlaceholder("Search")).toHaveCount(0);
			await shot(page, `look-empty-${viewport}`);
		});

		test("an empty list sits in the middle of the page", async ({ page }) => {
			await stubNoAgents(page);
			const dialog = await openTab(page, "Agents");
			await expect(dialog.getByText("No agents found", { exact: true })).toBeVisible();
			await page.waitForTimeout(500); // a phone's section slides in
			await expectCentred(dialog);
			await shot(page, `look-agents-empty-${viewport}`);
		});

		test("an empty list under tabs sits in the middle of the page", async ({ page }) => {
			await stubNoAgents(page, "Flow Knowledge Base");
			const dialog = await openTab(page, "Knowledge");
			await expect(
				dialog.getByText("No knowledge bases found", { exact: true })
			).toBeVisible();
			await page.waitForTimeout(500); // a phone's section slides in
			await expectCentred(dialog);
			await shot(page, `look-knowledge-empty-${viewport}`);
		});

		test("a record's heading is as big as a list's, Enabled sits before Save, and Unsaved follows the heading", async ({
			page,
			admin,
		}) => {
			const dialog = await openTab(page, "Skills");
			const listTitle = dialog.getByRole("heading", { name: "Skills", level: 2 });
			await expect(listTitle).toBeVisible();
			await page.waitForTimeout(500); // a phone's section slides in
			const listMiddle = middle(await listTitle.boundingBox());
			const listSize = await fontSize(listTitle);
			await dialog.getByText(SKILL, { exact: true }).click();

			const heading =
				viewport === "desktop"
					? dialog.getByRole("button", { name: `Back: ${SKILL}` })
					: dialog.getByRole("heading", { name: SKILL, level: 2 });
			await expect(heading).toBeVisible();
			expect(await fontSize(heading)).toBe(listSize);
			// the record's title sits where the list's title was
			await expect
				.poll(async () => Math.abs(middle(await heading.boundingBox()) - listMiddle))
				.toBeLessThan(2);
			const enabled = dialog.getByRole("switch", { name: "Enabled", exact: true });
			const save = dialog.getByRole("button", { name: "Save", exact: true });
			await expect(enabled).toHaveAttribute("aria-checked", "true");
			await expect(save).toBeDisabled();
			await expect(dialog.locator("form").getByText("Enabled", { exact: true })).toHaveCount(
				0
			);
			await shot(page, `look-record-${viewport}`);

			await enabled.click();
			const unsaved = dialog.getByText("Unsaved", { exact: true });
			await expect(unsaved).toBeVisible();
			await expectBadgeAfter(heading, unsaved);
			const title = await heading.boundingBox();
			const badge = await unsaved.boundingBox();
			expect(
				Math.abs(badge.y + badge.height / 2 - (title.y + title.height / 2))
			).toBeLessThan(3);
			if (viewport === "desktop")
				expect((await enabled.boundingBox()).x).toBeLessThan((await save.boundingBox()).x);
			await expectInside(dialog, [enabled, save]);
			await shot(page, `look-record-dirty-${viewport}`);

			await save.click();
			await expect(unsaved).toHaveCount(0);
			await expect.poll(() => enabledOf(admin)).toBe(0);
			await admin.update_doc("Flow Skill", SKILL, { enabled: 1 });
		});
	});
}

test.describe("Flow settings look in the Cmd+I panel", () => {
	// /settings opens a 6xl dialog, so only a narrow window makes the panel narrow
	test.use({ viewport: { width: 700, height: 900 } });
	test("an empty list sits in the middle of the narrow panel", async ({ page }) => {
		await stubNoAgents(page);
		const dialog = await openTab(page, "Agents", { panel: true });
		await expect(dialog.getByText("No agents found", { exact: true })).toBeVisible();
		await expectCentred(dialog);
		await shot(page, "look-agents-empty-panel");
	});

	test("a record's header wraps in the narrow panel", async ({ page }) => {
		const dialog = await openTab(page, "Skills", { panel: true });
		await dialog.getByText(LONG, { exact: true }).click();
		const enabled = dialog.getByRole("switch", { name: "Enabled", exact: true });
		await expect(enabled).toBeVisible();
		await enabled.click();
		await expect(dialog.getByText("Unsaved", { exact: true })).toBeVisible();
		await expectBadgeAfter(
			dialog.getByRole("heading", { name: LONG, level: 2 }),
			dialog.getByText("Unsaved", { exact: true })
		);
		await expectInside(dialog, [
			enabled,
			dialog.getByRole("button", { name: "Save", exact: true }),
			dialog.getByRole("button", { name: "More actions" }),
			dialog.getByText("Unsaved", { exact: true }),
		]);
		await shot(page, "look-record-panel");
	});
});

test.describe("Flow settings look with a long title, desktop", () => {
	test.use({ viewport: { width: 1440, height: 900 } });
	test("Unsaved follows a long title, and Enabled and Save stay on its row", async ({
		page,
	}) => {
		const dialog = await openTab(page, "Skills");
		await dialog.getByText(LONG, { exact: true }).click();
		const heading = dialog.getByRole("button", { name: `Back: ${LONG}` });
		const enabled = dialog.getByRole("switch", { name: "Enabled", exact: true });
		await enabled.click();
		const unsaved = dialog.getByText("Unsaved", { exact: true });
		await expect(unsaved).toBeVisible();
		await expectBadgeAfter(heading, unsaved);
		const row = await heading.boundingBox();
		const save = await dialog.getByRole("button", { name: "Save", exact: true }).boundingBox();
		expect(Math.abs(save.y + save.height / 2 - (row.y + row.height / 2))).toBeLessThan(3);
		await shot(page, "look-long-dirty-desktop");
	});

	// last: it deletes skills
	test("the search goes once a delete leaves 9 rows", async ({ page, admin }) => {
		const others = (
			await admin.get_list(
				"Flow Skill",
				["name"],
				[["name", "not like", "Look spec skill%"]]
			)
		).data.length;
		test.skip(others > 8, "the site has too many other skills to make a list of 10");
		// keeps LONG and SKILL, and as many more as make 10 rows
		for (const title of SKILLS.slice(9 - others, 10))
			await admin.remove_doc("Flow Skill", title, true);
		const dialog = await openTab(page, "Skills");
		const search = dialog.getByPlaceholder("Search");
		await expect(search).toBeVisible();
		await dialog.getByText(SKILL, { exact: true }).click();
		await dialog.getByRole("button", { name: "More actions" }).click();
		await page.getByRole("menuitem", { name: "Delete" }).click();
		await page.getByRole("button", { name: "Delete", exact: true }).last().click();
		await expect(dialog.getByText(LONG, { exact: true })).toBeVisible();
		await expect(search).toBeHidden();
	});
});
