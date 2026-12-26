import { test, expect } from "../support";

const LIST_URL = "/desk/todo";
const tab = (page, label) => page.locator(".list-layout-tabs").getByRole("tab", { name: label });
const tab_labels = (page) =>
	page
		.locator(".list-layout-tabs [role=tab]")
		.evaluateAll((tabs) => tabs.map((el) => el.textContent.trim()));

test.describe("List View — Layout tabs", () => {
	let original_style;
	let original_setter;
	const PROPERTY_SETTER = "ToDo-main-show_list_layouts_as_tabs";

	test.beforeAll(async ({ admin }) => {
		original_style = (await admin.get_doc("System Settings", "System Settings")).data
			.list_view_style;
		if (original_style !== "Modern List View")
			await admin.set_value("System Settings", "System Settings", {
				list_view_style: "Modern List View",
			});
		original_setter = (
			await admin.get_list("Property Setter", ["value"], [["name", "=", PROPERTY_SETTER]])
		).data[0];
		if (original_setter)
			await admin.set_value("Property Setter", PROPERTY_SETTER, { value: "1" });
		else
			await admin.insert_doc("Property Setter", {
				doctype_or_field: "DocType",
				doc_type: "ToDo",
				property: "show_list_layouts_as_tabs",
				property_type: "Check",
				value: "1",
			});
	});

	test.afterAll(async ({ admin }) => {
		if (original_setter)
			await admin.set_value("Property Setter", PROPERTY_SETTER, {
				value: original_setter.value,
			});
		else await admin.remove_doc("Property Setter", PROPERTY_SETTER, true);
		if (original_style !== "Modern List View")
			await admin.set_value("System Settings", "System Settings", {
				list_view_style: original_style || "Classic List View",
			});
	});

	test.beforeEach(async ({ api, page, desk }) => {
		await api.call("frappe.tests.ui_test_helpers.clear_list_layout_test_layouts");
		await api.call("frappe.tests.ui_test_helpers.reset_list_layout_test_user_settings", {
			clear_filters: 1,
		});
		for (const status of ["Open", "Closed"]) {
			await api.call("frappe.tests.ui_test_helpers.create_list_layout_test_layout", {
				layout_name: `_test_layout_${status.toLowerCase()}`,
				filters: JSON.stringify([["ToDo", "status", "=", status]]),
			});
		}
		await page.setViewportSize({ width: 1400, height: 900 });
		await page.goto(LIST_URL);
		await desk.ready();
		await expect(tab(page, "_test_layout_open")).toBeVisible();
	});

	test.afterEach(async ({ api }) => {
		await api.call("frappe.tests.ui_test_helpers.clear_list_layout_test_layouts");
		await api.call("frappe.tests.ui_test_helpers.reset_list_layout_test_user_settings", {
			clear_filters: 1,
		});
	});

	test("a tab applies its layout and All goes back", async ({ page }) => {
		await tab(page, "_test_layout_open").click();
		await expect(tab(page, "_test_layout_open")).toHaveAttribute("aria-selected", "true");
		await expect
			.poll(() => page.evaluate(() => cur_list.filter_area.get().map((f) => f.slice(1))))
			.toEqual([["status", "=", "Open"]]);

		await tab(page, "All").click();
		await expect(tab(page, "All")).toHaveAttribute("aria-selected", "true");
		await expect.poll(() => page.evaluate(() => cur_list.filter_area.get().length)).toBe(0);
	});

	test("a tab leaves the All list alone after a visit to another page", async ({
		page,
		desk,
	}) => {
		await page.evaluate(() => cur_list.filter_area.add([["ToDo", "priority", "=", "High"]]));
		const first = await page.evaluateHandle(() => cur_list.list_filter);
		await page.evaluate(() => frappe.set_route("List", "User"));
		await expect.poll(() => page.evaluate(() => cur_list.doctype)).toBe("User");
		await page.evaluate(() => frappe.set_route("List", "ToDo"));
		await expect
			.poll(() => page.evaluate((old) => cur_list.list_filter !== old, first))
			.toBe(true);
		await desk.ready();

		await tab(page, "_test_layout_open").click();
		const fields = () => page.evaluate(() => cur_list.filter_area.get().map((f) => f[1]));
		await expect.poll(fields).toEqual(["status"]);
		await tab(page, "All").click();
		await expect.poll(fields).toEqual(["priority"]);
	});

	test("Manage layouts keeps the user's own order", async ({ page, desk }) => {
		const mine = (await tab_labels(page)).filter((l) => l.startsWith("_test_layout_"));
		expect(mine).toHaveLength(2);
		await page.evaluate(() => cur_list.list_filter.open_manage_layouts_dialog());
		const dialog = page.locator(".modal.show");
		// it takes focus once it has faded in
		await expect(dialog).toBeFocused();

		const grip = dialog.locator(
			`.list-tab-order-grip[data-name="${await page.evaluate(
				(label) => cur_list.list_filter.filters.find((l) => l.filter_name === label).name,
				mine[1]
			)}"]`
		);
		await grip.focus();
		const saved = page.waitForResponse((r) =>
			r.url().includes("frappe.model.utils.user_settings.save")
		);
		await page.keyboard.press("ArrowUp");
		await saved;
		await expect(grip).toBeFocused();
		const moved = [mine[1], mine[0]];
		await expect
			.poll(async () => (await tab_labels(page)).filter((l) => mine.includes(l)))
			.toEqual(moved);

		await page.reload();
		await desk.ready();
		await expect
			.poll(async () => (await tab_labels(page)).filter((l) => mine.includes(l)))
			.toEqual(moved);
	});
});
