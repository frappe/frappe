import { test, expect } from "../support";

test.describe("Form menu sheet", () => {
	test.use({ viewport: { width: 390, height: 844 } });

	let todo;

	test.beforeEach(async ({ api }) => {
		todo = await api.insert_doc("ToDo", { description: `Menu sheet ${Date.now()}` });
	});

	const open_section = async (page, label) => {
		await page.locator(".menu-more-button:visible").click();
		const toggle = page.locator(".form-menu-sheet__toggle").filter({
			has: page.locator(".form-menu-sheet__label", { hasText: new RegExp(`^${label}$`) }),
		});
		await toggle.click();
		return toggle;
	};

	test("an attachment can be removed", async ({ page, api }) => {
		const file_name = `menu-sheet-${Date.now()}.txt`;
		await api.insert_doc("File", {
			file_name,
			content: "menu sheet",
			attached_to_doctype: "ToDo",
			attached_to_name: todo.name,
		});
		await page.goto(`/desk/todo/${todo.name}`);
		await open_section(page, "Attachments");
		await page.getByRole("button", { name: `Remove ${file_name}`, exact: true }).click();

		const removed = page.waitForResponse((res) =>
			res.url().includes("frappe.desk.form.utils.remove_attach")
		);
		await page.locator(".modal:visible").getByRole("button", { name: "Yes" }).click();
		expect((await removed).ok()).toBe(true);
		await expect
			.poll(() => page.evaluate(() => cur_frm.attachments.get_attachments().length))
			.toBe(0);
		await open_section(page, "Attachments");
		await expect(page.getByText("No files attached.")).toBeVisible();
	});

	test("a share with everyone is shown and can be removed", async ({ page, api }) => {
		await api.call("frappe.share.add", {
			doctype: "ToDo",
			name: todo.name,
			everyone: 1,
			read: 1,
		});
		await page.goto(`/desk/todo/${todo.name}`);
		const toggle = await open_section(page, "Shared With");
		await expect(toggle).toContainText("Everyone");
		await page.getByRole("button", { name: "Remove Everyone", exact: true }).click();
		await expect(page.getByText("Only people with the role can see this.")).toBeVisible();
	});
});
