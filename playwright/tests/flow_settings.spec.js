import { test, expect } from "../support";

// /flow's settings from @framework/ui/FlowSettings: the tabs, a record's way back, a row's switch,
// a record's menu and actions. Flow runs only with a provider and a chat model, so the spec adds
// its own, with a fake key, and removes them after. Nothing here sends the key anywhere.
const PROVIDER = "groq";
const MODEL = "Settings spec model";
const PROBE = "Settings spec probe model";
const SKILL = "Settings spec skill";
const added = [];

const has = async (admin, doctype, name) =>
	(await admin.get_list(doctype, ["name"], [["name", "=", name]])).data.length > 0;

// a row the site already has is only turned on, so its key and fields stay as they were
async function add(admin, doctype, name, doc) {
	const inserted = !(await has(admin, doctype, name));
	if (inserted) await admin.insert_doc(doctype, doc);
	else await admin.update_doc(doctype, name, { enabled: 1 });
	added.unshift([doctype, name, inserted]);
}

test.beforeAll(async ({ admin }) => {
	const [provider] = (
		await admin.get_list("Flow Provider", ["enabled"], [["name", "=", PROVIDER]])
	).data;
	if (!provider?.enabled)
		await add(admin, "Flow Provider", PROVIDER, {
			provider: PROVIDER,
			api_key: "fake",
			enabled: 1,
		});
	for (const title of [MODEL, PROBE])
		await add(admin, "Flow Model", title, {
			title,
			provider: PROVIDER,
			model_id: "groq/llama-3.1-8b-instant",
			enabled: 1,
		});
});

test.beforeEach(async ({ admin }) => {
	await admin.remove_doc("Flow Skill", SKILL, true);
	await admin.insert_doc("Flow Skill", {
		title: SKILL,
		description: "Answers questions in the spec.",
		instructions: "Say hello.",
		enabled: 1,
	});
});

test.afterAll(async ({ admin }) => {
	await admin.remove_doc("Flow Skill", SKILL, true);
	// Flow's own agent may link a model it found first: that one is turned off instead
	for (const [doctype, name, inserted] of added) {
		const turnOff = () => admin.update_doc(doctype, name, { enabled: 0 });
		await (inserted ? admin.remove_doc(doctype, name, true).catch(turnOff) : turnOff());
	}
});

// the dialog's nav on a mouse, the list of sections on a phone; a group may share a tab's name
const tabButton = (dialog, label) =>
	dialog
		.locator("button, [role=tab]")
		.filter({ hasText: new RegExp(`^\\s*${label}\\s*$`) })
		.first();

async function openSettings(page) {
	await page.goto("/flow");
	await expect(page.getByRole("button", { name: "New chat" }).first()).toBeVisible();
	await page.keyboard.press("Control+Comma");
	const dialog = page.getByRole("dialog");
	await expect(dialog).toBeVisible();
	return dialog;
}

async function openTab(page, tab) {
	const dialog = await openSettings(page);
	await tabButton(dialog, tab).click();
	await expect(dialog.getByRole("heading", { name: tab, exact: true })).toBeVisible();
	return dialog;
}

const skillEnabled = async (admin) => (await admin.get_doc("Flow Skill", SKILL)).data.enabled;

// group names and their tabs, as /flow had them before the move
const NAV = [
	"Chat",
	"General",
	"Models",
	"Agents",
	"Agents",
	"Skills",
	"Tools",
	"Triggers",
	"Knowledge",
	"Knowledge",
	"Memories",
];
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

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	const phone = viewport === "phone";

	test.describe(`Flow settings, ${viewport}`, () => {
		test.use({ viewport: size, hasTouch: phone });

		test("every tab opens, in the same groups and order", async ({ page }) => {
			const dialog = await openSettings(page);
			// the sidebar is the dialog's first tablist; a phone lists the sections in a nav
			const nav = phone ? dialog.locator("nav") : dialog.getByRole("tablist").first();
			const lines = (await nav.innerText())
				.split("\n")
				.map((line) => line.trim())
				.filter(Boolean);
			// a group's label may be drawn upper case
			expect(lines.map((line) => line.toLowerCase())).toEqual(
				NAV.map((line) => line.toLowerCase())
			);
			for (const tab of TABS) {
				await tabButton(dialog, tab).click();
				await expect(
					dialog.getByRole("heading", { name: tab, exact: true })
				).toBeVisible();
				if (phone) await dialog.locator("header button").first().click();
			}
		});

		test("Theme sets the page's colour scheme", async ({ page }) => {
			const dialog = await openTab(page, "General");
			const theme = dialog
				.getByRole("combobox")
				.filter({ hasText: /^\s*(System|Light|Dark)\s*$/ });
			for (const [label, scheme] of [
				["Dark", "dark"],
				["Light", "light"],
			]) {
				await theme.click();
				await page.getByRole("option", { name: label, exact: true }).click();
				await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
				await expect(theme).toHaveText(label);
			}
		});

		const backOf = (dialog) =>
			phone
				? dialog.locator("header button").first()
				: dialog.getByRole("button", { name: `Back: ${SKILL}` });

		test("back goes back to the list", async ({ page }) => {
			const dialog = await openTab(page, "Skills");
			await dialog.getByText(SKILL, { exact: true }).first().click();
			await expect(dialog.getByRole("heading", { name: SKILL })).toBeVisible();
			await backOf(dialog).click();
			await expect(dialog.getByRole("button", { name: "New skill" })).toBeVisible();
			// as in Helpdesk lists: the page names the doctype, so the button only says New
			await expect(dialog.getByRole("button", { name: "New skill" })).toHaveText("New");
		});

		test("back asks first when there are unsaved changes", async ({ page }) => {
			const dialog = await openTab(page, "Skills");
			const back = backOf(dialog);
			const list = dialog.getByRole("button", { name: "New skill" });
			await dialog.getByText(SKILL, { exact: true }).first().click();
			await dialog.locator("textarea").first().fill("Changed.");
			await back.click();
			await expect(page.getByText("Unsaved changes", { exact: true })).toBeVisible();
			await page.getByRole("button", { name: "Cancel", exact: true }).last().click();
			await expect(dialog.getByRole("heading", { name: SKILL })).toBeVisible();
			await back.click();
			await page.getByRole("button", { name: "Confirm", exact: true }).last().click();
			await expect(list).toBeVisible();
		});

		test("a failed create shows its error in view", async ({ page }) => {
			// short enough that the form scrolls
			await page.setViewportSize({ ...size, height: 640 });
			const dialog = await openTab(page, "Skills");
			await dialog.getByRole("button", { name: "New skill" }).click();
			const form = dialog.locator("form");
			await form.locator("input").first().fill("Settings spec no description");
			// scroll to the end: showing only the last field can leave the form top in view
			await form
				.locator("textarea, .cm-editor")
				.last()
				.evaluate((field) => field.scrollIntoView({ block: "start" }));
			// a phone's form fits; the desktop one scrolls its top away
			if (!phone) await expect(form.locator("input").first()).not.toBeInViewport();
			await dialog.getByRole("button", { name: "Create", exact: true }).click();
			await expect(form.getByText(/Value missing/)).toBeInViewport();
		});

		test("a row's switch saves, and a reload keeps it", async ({ page, admin }) => {
			let dialog = await openTab(page, "Skills");
			const toggle = () => dialog.getByRole("switch", { name: `${SKILL} on` });
			await expect(toggle()).toHaveAttribute("aria-checked", "true");
			await toggle().click();
			await page.getByRole("button", { name: "Turn off", exact: true }).click();
			await expect.poll(() => skillEnabled(admin)).toBe(0);
			// the switch is not the row: the list stays
			await expect(dialog.getByRole("button", { name: "New skill" })).toBeVisible();

			dialog = await openTab(page, "Skills");
			await expect(toggle()).toHaveAttribute("aria-checked", "false");
		});

		test("Delete is in the record's menu and asks first", async ({ page, admin }) => {
			const dialog = await openTab(page, "Skills");
			await dialog.getByText(SKILL, { exact: true }).first().click();
			await expect(dialog.getByRole("heading", { name: SKILL })).toBeVisible();
			const remove = page.getByRole("button", { name: "Delete", exact: true });

			await dialog.getByRole("button", { name: "More actions" }).click();
			await page.getByRole("menuitem", { name: "Delete" }).click();
			await expect(remove.last()).toBeVisible();
			await page.getByRole("button", { name: "Cancel", exact: true }).last().click();
			await expect(remove).toHaveCount(0);
			expect(await has(admin, "Flow Skill", SKILL)).toBe(true);

			await dialog.getByRole("button", { name: "More actions" }).click();
			await page.getByRole("menuitem", { name: "Delete" }).click();
			await remove.last().click();
			await expect(page.getByText("Deleted", { exact: true })).toBeVisible();
			await expect(dialog.getByRole("button", { name: "New skill" })).toBeVisible();
			expect(await has(admin, "Flow Skill", SKILL)).toBe(false);
		});

		test("Test connection waits for the record to be saved", async ({ page, admin }) => {
			await admin.update_doc("Flow Model", PROBE, { embedding: 0 });
			const dialog = await openTab(page, "Models");
			await dialog.getByText(PROBE, { exact: true }).first().click();
			await expect(dialog.getByRole("heading", { name: PROBE })).toBeVisible();
			const action = dialog.getByRole("button", { name: "Test connection" });
			await expect(action).toBeEnabled();

			await dialog.getByRole("switch", { name: /Embedding model/ }).click();
			await expect(action).toBeDisabled();
			await dialog.getByRole("button", { name: "Save", exact: true }).click();
			await expect(page.getByText("Saved", { exact: true })).toBeVisible();
			await expect(action).toBeEnabled();
			expect((await admin.get_doc("Flow Model", PROBE)).data.embedding).toBe(1);
		});
	});
}

test.describe("Flow settings at phone width", () => {
	test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

	test("a tab opens, a record opens, and back leads to the tab, then the list", async ({
		page,
	}) => {
		const dialog = await openTab(page, "Skills");
		const back = dialog.locator("header button").first();
		await dialog.getByText(SKILL, { exact: true }).first().click();
		await expect(dialog.getByRole("heading", { name: SKILL })).toBeVisible();
		await expect(back).toHaveText("Skills");

		await back.click();
		await expect(dialog.getByRole("heading", { name: "Skills", exact: true })).toBeVisible();
		await expect(back).toHaveText("Settings");

		await back.click();
		await expect(tabButton(dialog, "General")).toBeVisible();
		await expect(dialog.getByRole("heading", { name: "Skills", exact: true })).toHaveCount(0);
	});
});
