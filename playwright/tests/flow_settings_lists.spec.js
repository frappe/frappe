import { test, expect } from "../support";

// Flow's settings lists in /flow and in the Cmd+I panel: the Enabled switch column, its edges,
// and Knowledge's tabs. Flow runs only with a provider and a chat model: one is added when
// missing, with a fake key, and removed after. SHOTS=<folder> also saves screenshots there.
const PROVIDER = "cerebras";
const MODEL = "Lists spec model";
const SKILL = "Lists spec skill";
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
	if (!(await has("Flow Skill", SKILL))) {
		await admin.insert_doc("Flow Skill", {
			title: SKILL,
			description: "Used by the lists spec.",
			instructions: "Say hello.",
			enabled: 1,
		});
		added.unshift(["Flow Skill", SKILL]);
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
	return page.getByRole("dialog");
}

const enabledOf = async (admin) =>
	(await admin.get_list("Flow Skill", ["enabled"], [["name", "=", SKILL]])).data[0].enabled;

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow settings lists, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("a row's switch saves Enabled, which a reload keeps", async ({ page, admin }) => {
			let dialog = await openTab(page, "Skills");
			const toggle = () => dialog.getByRole("switch", { name: `${SKILL} on` });
			await expect(toggle()).toHaveAttribute("aria-checked", "true");
			await shot(page, `Skills-${viewport}`);
			await toggle().click();
			await page.getByRole("button", { name: "Turn off", exact: true }).click();
			await expect.poll(() => enabledOf(admin)).toBe(0);

			dialog = await openTab(page, "Skills");
			await expect(toggle()).toHaveAttribute("aria-checked", "false");
			await toggle().click();
			await expect.poll(() => enabledOf(admin)).toBe(1);
			// the switch is not the row: the list stays
			await expect(dialog.getByRole("heading", { name: "Skills", level: 2 })).toBeVisible();
		});

		test("the column header, rows and dividers keep the heading's edges", async ({ page }) => {
			const dialog = await openTab(page, "Skills");
			const row = dialog.locator("li").filter({ hasText: SKILL });
			await expect(row).toBeVisible();
			await page.waitForTimeout(500); // a phone's section slides in
			const heading = await dialog
				.getByRole("heading", { name: "Skills", level: 2 })
				.boundingBox();
			const name = dialog.getByText("Name", { exact: true });
			const title = await row.getByText(SKILL, { exact: true }).boundingBox();
			const box = await row.boundingBox();
			if (viewport === "desktop") {
				await expect(dialog.getByText("Enabled", { exact: true })).toBeVisible();
				expect(Math.abs((await name.boundingBox()).x - heading.x)).toBeLessThan(1);
			} else {
				// a narrow frame folds the column away: the switch ends the row
				await expect(name).toBeHidden();
			}
			expect(Math.abs(title.x - heading.x)).toBeLessThan(1);
			// the hover reaches past the edges
			expect(box.x).toBeLessThan(heading.x - 4);
		});

		test("Knowledge has three tabs, each with its page", async ({ page }) => {
			const dialog = await openTab(page, "Knowledge");
			await expect(
				dialog.getByRole("heading", { name: "Knowledge", level: 2 })
			).toBeVisible();
			// the dialog's own sections are tabs too
			const tabs = dialog
				.getByRole("tablist")
				.filter({ has: page.getByRole("tab", { name: "Bases" }) });
			await expect(tabs.getByRole("tab")).toHaveText(["Bases", "Sources", "Settings"]);
			await expect(dialog.getByRole("button", { name: "New knowledge base" })).toBeVisible();
			await shot(page, `Knowledge-bases-${viewport}`);
			await tabs.getByRole("tab", { name: "Sources" }).click();
			const create = dialog.getByRole("button", { name: "New source" });
			await expect(create).toBeVisible();
			// hidden tab panels take no room: the open one starts under the tabs
			const tabsEnd = async () => {
				const box = await tabs.boundingBox();
				return box.y + box.height;
			};
			// a short list has no search: the base filter opens the page
			const search = await dialog
				.locator("[role=tabpanel]:not([hidden])")
				.getByRole("combobox")
				.first()
				.boundingBox();
			if (viewport === "desktop") {
				expect(search.y - (await tabsEnd())).toBeLessThan(48);
				// the create action sits on the heading's row
				const heading = await dialog
					.getByRole("heading", { name: "Knowledge", level: 2 })
					.boundingBox();
				expect((await create.boundingBox()).y).toBeLessThan(heading.y + heading.height);
			} else {
				// a phone puts the action above the search, before the list
				expect((await create.boundingBox()).y).toBeLessThan(search.y);
				expect((await create.boundingBox()).y - (await tabsEnd())).toBeLessThan(48);
			}
			await shot(page, `Knowledge-sources-${viewport}`);
			await tabs.getByRole("tab", { name: "Settings" }).click();
			const panel = await dialog
				.locator("[role=tabpanel]:not([hidden])")
				.last()
				.boundingBox();
			expect(panel.y - (await tabsEnd())).toBeLessThan(48);
			await expect(dialog.getByRole("button", { name: "New source" })).toHaveCount(0);
			await expect(
				dialog.getByRole("heading", { name: "Knowledge", level: 2 })
			).toBeVisible();
			await shot(page, `Knowledge-settings-${viewport}`);
		});
	});
}

test.describe("Flow settings lists in the Cmd+I panel", () => {
	// /settings opens a 6xl dialog, so only a narrow window makes the list narrow
	test.use({ viewport: { width: 700, height: 900 } });
	test("the switch column folds away beside the page", async ({ page }) => {
		// a Desk page, as flow_launcher.spec.js opens: the test site has no other app
		await page.goto("/desk/todo");
		await page.waitForFunction(() => window.frappe?.app && frappe.request.ajax_count === 0);
		await expect(page.locator("flow-launcher")).toBeAttached();
		await page.keyboard.press("Control+i");
		const island = page.locator("flow-launcher .frappe-island");
		await expect(island.getByRole("button", { name: "Close", exact: true })).toBeVisible();
		await island.getByRole("textbox").first().fill("/settings");
		await page.keyboard.press("Enter");
		const dialog = page.getByRole("dialog");
		for (const tab of ["Agents", "Skills", "Tools", "Triggers", "Memories", "Knowledge"]) {
			await tabButton(page, tab).click();
			await expect(dialog.getByRole("heading", { name: tab, exact: true })).toBeVisible();
			await shot(page, `${tab}-panel`);
		}
		await tabButton(page, "Skills").click();
		await expect(dialog.getByRole("switch", { name: `${SKILL} on` })).toBeVisible();
		await expect(dialog.getByText("Name", { exact: true })).toBeHidden();
	});
});

// a list of 10 rows takes a search; each run makes its own skills and removes them after
const SEARCH_SKILLS = Array.from(
	{ length: 10 },
	(_, i) => `Lists spec search ${String(i + 1).padStart(2, "0")}`
);

test.describe("Flow settings list search, desktop", () => {
	test.use({ viewport: { width: 1400, height: 960 } });

	test.beforeAll(async ({ admin }) => {
		for (const title of SEARCH_SKILLS) {
			await admin.remove_doc("Flow Skill", title, true).catch(() => {});
			await admin.insert_doc("Flow Skill", {
				title,
				description: "Used by the lists spec.",
				instructions: "Say hello.",
				enabled: 1,
			});
		}
	});

	test.afterAll(async ({ admin }) => {
		for (const title of SEARCH_SKILLS)
			await admin.remove_doc("Flow Skill", title, true).catch(() => {});
	});

	test("a long list searches, says when nothing matches, and clears with its x", async ({
		page,
	}) => {
		const dialog = await openTab(page, "Skills");
		const search = dialog.getByPlaceholder("Search");
		await expect(dialog.getByText(SEARCH_SKILLS[0], { exact: true })).toBeVisible();

		await search.fill("zz-no-such-skill");
		await expect(dialog.getByText("No skills found", { exact: true })).toBeVisible();
		await expect(dialog.getByText("Try a different search.", { exact: true })).toBeVisible();
		await dialog.getByRole("button", { name: "Clear search" }).click();
		await expect(search).toHaveValue("");
		await expect(dialog.getByText(SEARCH_SKILLS[0], { exact: true })).toBeVisible();

		// the x clears by keyboard and gives the focus back to the search
		await search.fill(SEARCH_SKILLS[0]);
		await expect(dialog.getByText(SEARCH_SKILLS[1], { exact: true })).toBeHidden();
		await search.press("Tab");
		await expect(dialog.getByRole("button", { name: "Clear search" })).toBeFocused();
		await page.keyboard.press("Enter");
		await expect(search).toHaveValue("");
		await expect(search).toBeFocused();
		await expect(dialog.getByText(SEARCH_SKILLS[1], { exact: true })).toBeVisible();
	});

	test("a record shows Unsaved after an edit", async ({ page }) => {
		const dialog = await openTab(page, "Skills");
		await dialog.getByText(SEARCH_SKILLS[1], { exact: true }).click();
		await expect(dialog.getByRole("button", { name: "Save", exact: true })).toBeVisible();
		await expect(dialog.getByText("Unsaved", { exact: true })).toBeHidden();
		await dialog.getByRole("switch", { name: "Enabled", exact: true }).click();
		await expect(dialog.getByText("Unsaved", { exact: true })).toBeVisible();
	});

	// last: it deletes skills
	test("the search goes once a delete leaves 9 rows", async ({ page, admin }) => {
		const others = (
			await admin.get_list(
				"Flow Skill",
				["name"],
				[["name", "not like", "Lists spec search%"]]
			)
		).data.length;
		test.skip(others > 8, "the site has too many other skills to make a list of 10");
		for (const title of SEARCH_SKILLS.slice(10 - others))
			await admin.remove_doc("Flow Skill", title, true);
		const dialog = await openTab(page, "Skills");
		const search = dialog.getByPlaceholder("Search");
		await expect(search).toBeVisible();
		await dialog.getByText(SEARCH_SKILLS[0], { exact: true }).click();
		await dialog.getByRole("button", { name: "More actions" }).click();
		await page.getByRole("menuitem", { name: "Delete" }).click();
		await page.getByRole("button", { name: "Delete", exact: true }).last().click();
		await expect(dialog.getByText(SEARCH_SKILLS[1], { exact: true })).toBeVisible();
		await expect(search).toBeHidden();
	});
});
