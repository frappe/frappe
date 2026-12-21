import { test, expect } from "../support";

test.describe("Form overview on a phone", () => {
	test.use({ viewport: { width: 390, height: 844 } });

	const in_preview = ["date", "priority"];

	test.beforeAll(async ({ admin }) => {
		for (const fieldname of in_preview) {
			await admin.insert_doc(
				"Property Setter",
				{
					doctype_or_field: "DocField",
					doc_type: "ToDo",
					field_name: fieldname,
					property: "in_preview",
					property_type: "Check",
					value: "1",
				},
				true
			);
		}
	});

	test.afterAll(async ({ admin }) => {
		for (const fieldname of in_preview) {
			await admin.remove_doc("Property Setter", `ToDo-${fieldname}-in_preview`, true);
		}
	});

	const status = (page) => page.locator(".page-head .page-indicator-pill:visible");
	const page_title = (page) =>
		page.locator(".page-head .es-breadcrumbs li:last-child .es-breadcrumbs__label:visible");
	const overview = (page) => page.locator(".form-mobile-overview:visible");
	const labels = (page) => overview(page).locator("dt");

	test("the top bar shows the status by name, and the title and key values sit above the tabs", async ({
		page,
		api,
	}) => {
		const description = `Overview ${Date.now()}`;
		const todo = await api.insert_doc("ToDo", {
			description,
			priority: "High",
			date: "2030-01-15",
		});
		await page.goto(`/desk/todo/${todo.name}`);

		await expect(page_title(page)).toHaveText("ToDo");
		await expect(status(page)).toHaveText("Open");
		await expect(overview(page).locator(".form-mobile-overview__title")).toHaveText(
			description
		);
		await expect(labels(page)).toHaveText(["Priority", "Due Date"]);
		await expect(overview(page).locator("dd").first()).toHaveText("High");
		await expect(page.locator(".form-mobile-overview")).toHaveCount(1);
	});

	test("key values follow edits and hidden fields, and the status stays put", async ({
		page,
		api,
	}) => {
		const todo = await api.insert_doc("ToDo", { description: `Edits ${Date.now()}` });
		await page.goto(`/desk/todo/${todo.name}`);
		await expect(overview(page).locator("dd").first()).toHaveText("Medium");

		await page.evaluate(() => cur_frm.set_value("priority", "High"));
		await expect(overview(page).locator("dd").first()).toHaveText("High");
		await expect(status(page)).toHaveText("Open");

		await page.evaluate(() => cur_frm.toggle_display("date", false));
		await expect(labels(page)).toHaveText(["Priority"]);
	});

	test("a record named after its title shows the name in the top bar only", async ({
		page,
		admin,
	}) => {
		await admin.call("frappe.tests.ui_test_helpers.setup_tree_doctype");
		await page.goto("/desk/custom-tree/Child Node");

		await expect(page_title(page)).toHaveText("Child Node");
		await expect(overview(page).locator(".form-mobile-overview__title")).toHaveCount(0);
	});
});
