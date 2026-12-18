import { test, expect } from "../support";

// The Link field with the combobox setting on, driven through its panel.
test.describe("Control Link (combobox)", () => {
	let todo;
	let todo_stamp;
	// a second ToDo, for the one test that moves between rows
	let other_todo;

	let original_setting;

	test.beforeAll(async ({ admin }) => {
		const settings = (await admin.get_doc("System Settings", "System Settings")).data;
		original_setting = settings.enable_combobox_link_field;
		await admin.set_value("System Settings", "System Settings", {
			enable_combobox_link_field: 1,
		});
	});

	test.afterAll(async ({ admin }) => {
		await admin.set_value("System Settings", "System Settings", {
			enable_combobox_link_field: original_setting,
		});
	});

	// a fresh ToDo per test, found by its stamp: other specs leave ToDos with the same words
	test.beforeEach(async ({ page, desk, api }) => {
		todo_stamp = String(Date.now());
		[todo] = await api.create_records({
			doctype: "ToDo",
			description: `this is a test todo for link ${todo_stamp}`,
		});
		await page.goto("/desk/website");
		await desk.ready();
	});

	test.afterEach(async ({ admin }) => {
		await admin.remove_doc("ToDo", todo, true);
		if (other_todo) await admin.remove_doc("ToDo", other_todo, true);
		other_todo = null;
	});

	const panel = (page) => page.locator(".es-combobox__panel[data-state='open']");
	const search = (page) => page.locator("input.es-combobox__value:focus");
	const rows = (page) => panel(page).locator(".es-combobox__list [role='option']");
	const value_of = (dialog, fieldname) => dialog.evaluate((d, f) => d.get_value(f), fieldname);
	const link_dialog = (desk, fieldname, options) =>
		desk.dialog({
			title: "Link",
			fields: [{ label: options, fieldname, fieldtype: "Link", options }],
		});

	test("picks a row, clears it, and is driven from the keyboard", async ({
		page,
		desk,
		api,
	}) => {
		// a second row for ArrowDown to move to, as other specs may have removed every other
		// ToDo; made before the dialog, whose first (empty) search is cached for a minute
		[other_todo] = await api.create_records({
			doctype: "ToDo",
			description: "another test todo to move to",
		});
		const dialog = await link_dialog(desk, "link", "ToDo");
		const field = page.locator(".modal.show .frappe-control[data-fieldname=link] input");

		// the first field of a dialog gets focus with its list closed; typing searches, Enter picks the match
		await expect(field).toBeFocused();
		await expect(panel(page)).toHaveCount(0);
		await field.pressSequentially(todo_stamp, { delay: 50 });
		await expect(rows(page)).toHaveCount(1);
		await search(page).press("Enter");
		await expect(panel(page)).toHaveCount(0);
		await expect.poll(() => value_of(dialog, "link")).toBe(todo);

		// emptying the field opens the list; Escape keeps it empty
		await field.press("ControlOrMeta+a");
		await field.press("Backspace");
		await expect(panel(page)).toBeVisible();
		await search(page).press("Escape");
		await expect(panel(page)).toHaveCount(0);
		await expect.poll(() => value_of(dialog, "link")).toBe("");
		await expect(field).toBeFocused();

		// ArrowDown opens it and moves through the rows; Tab leaves without picking
		await field.press("ArrowDown");
		await expect(search(page)).toBeFocused();
		await expect(rows(page).nth(1)).toBeVisible();
		await search(page).press("ArrowDown");
		await search(page).press("Tab");
		await expect(panel(page)).toHaveCount(0);
		await expect.poll(() => value_of(dialog, "link")).toBe("");

		// Enter picks the row moved to
		await field.click();
		await expect(rows(page).nth(1)).toBeVisible();
		await search(page).press("ArrowDown");
		const moved_to = await page.evaluate(
			() => cur_dialog.get_field("link").combobox.highlighted.option.value
		);
		await search(page).press("Enter");
		await expect(panel(page)).toHaveCount(0);
		await expect.poll(() => value_of(dialog, "link")).toBe(moved_to);
	});

	test("an Enter pressed while rows load still picks after a quick Tab", async ({
		page,
		desk,
	}) => {
		const dialog = await link_dialog(desk, "link", "ToDo");
		const field = page.locator(".modal.show .frappe-control[data-fieldname=link] input");
		// a slow server: Enter and Tab land before the rows
		await page.route("**/api/method/frappe.desk.search.search_link*", async (route) => {
			await new Promise((resolve) => setTimeout(resolve, 800));
			await route.continue();
		});
		await field.pressSequentially(todo_stamp);
		await field.press("Enter");
		await field.press("Tab");
		await expect.poll(() => value_of(dialog, "link")).toBe(todo);
	});

	test("Select mode lists everything without a search box and jumps by letter", async ({
		page,
		desk,
	}) => {
		await page.evaluate(() => {
			frappe.boot.link_settings = {
				...(frappe.boot.link_settings || {}),
				Role: { display_mode: "Select" },
			};
		});
		const dialog = await link_dialog(desk, "role", "Role");
		const field = page.locator(".modal.show .frappe-control[data-fieldname=role] input");
		await field.click();

		await expect(rows(page).first()).toBeVisible();
		// the field is read-only: typing jumps to a row and leaves the text as it is
		await expect(field).toHaveAttribute("aria-readonly", "true");
		await page.keyboard.type("system m");
		await expect(field).toHaveValue("");
		await expect(panel(page).locator("[role='option'][data-highlighted]")).toContainText(
			"System Manager"
		);
		await page.keyboard.press("Tab");
		await expect(panel(page)).toHaveCount(0);
		await expect.poll(() => value_of(dialog, "role")).toBe("System Manager");
	});

	test("pages a long list on scroll, and map_options groups the rows", async ({
		page,
		desk,
	}) => {
		const dialog = await link_dialog(desk, "dt", "DocType");
		await page.locator(".modal.show .frappe-control[data-fieldname=dt] input").click();
		const list = panel(page).locator(".es-combobox__list");
		const scroll_down = () => list.evaluate((el) => (el.scrollTop = el.scrollHeight));

		// a page at a time, the next one fetched on scroll
		await expect(rows(page)).toHaveCount(10);
		await scroll_down();
		await expect.poll(() => rows(page).count()).toBeGreaterThan(10);
		await search(page).press("Escape");
		await expect(panel(page)).toHaveCount(0);

		// every page returns both groups: later rows join the group with that label
		await dialog.evaluate((d) => {
			d.get_field("dt").map_options = (rows) => [
				{ group: "Recently used", options: [rows[0]] },
				{ group: "All", options: rows },
			];
		});
		await page.locator(".modal.show .frappe-control[data-fieldname=dt] .es-combobox").click();
		const labels = panel(page).locator(".es-menu__group-label");
		await expect(labels).toHaveCount(2);
		await expect(labels.first()).toContainText("Recently used");
		await scroll_down();
		await expect.poll(() => rows(page).count()).toBeGreaterThan(11);
		await expect(labels).toHaveCount(2);
	});
});
