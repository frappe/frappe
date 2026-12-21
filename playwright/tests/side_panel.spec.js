import { test, expect } from "../support";
import doctype_with_html_tabs from "../fixtures/doctype_with_html_tabs";

const doctype_name = doctype_with_html_tabs.name;

test.describe("Side Panel", () => {
	test.beforeAll(async ({ admin }) => {
		await admin.insert_doc("DocType", doctype_with_html_tabs, true);
		await admin.insert_doc(doctype_name, { title: "Parent Entry" }, true);
		await admin.insert_doc(
			doctype_name,
			{ title: "Child Entry", parent_entry: "Parent Entry" },
			true
		);
	});

	test("hides a tab whose only field is an HTML field a form script fills", async ({ page }) => {
		await page.goto(`/desk/List/${doctype_name}/Report`);
		await page
			.locator(".dt-row")
			.filter({ hasText: "Child Entry" })
			.locator(`a[data-doctype="${doctype_name}"][data-name="Parent Entry"]`)
			.click();

		const panel = page.locator(".side-panel-doc:not(.hidden)");
		const tab = (label) =>
			panel.locator(".form-tabs-list .nav-item").filter({ hasText: label });

		await expect(tab("Notes")).toBeVisible();
		await expect(panel.getByText("Static note")).toBeAttached();
		await expect(tab("Overview")).toBeHidden();
		await expect(tab("Pricing")).toBeHidden();
	});
});
