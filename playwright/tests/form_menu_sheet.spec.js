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

	test("removing an attachment keeps another with the same name", async ({ page, api }) => {
		const file_name = `menu-sheet-${Date.now()}.txt`;
		for (const folder of ["first", "second"]) {
			await api.insert_doc("File", {
				file_name,
				file_url: `https://example.com/${folder}/${file_name}`,
				attached_to_doctype: "ToDo",
				attached_to_name: todo.name,
			});
		}
		await page.goto(`/desk/todo/${todo.name}`);
		await open_section(page, "Attachments");
		const remove = page.getByRole("button", { name: `Remove ${file_name}`, exact: true });
		await expect(remove).toHaveCount(2);
		await remove.first().click();

		const removed = page.waitForResponse((res) =>
			res.url().includes("frappe.desk.form.utils.remove_attach")
		);
		await page.locator(".modal:visible").getByRole("button", { name: "Yes" }).click();
		expect((await removed).ok()).toBe(true);
		await expect
			.poll(() => page.evaluate(() => cur_frm.attachments.get_attachments().length))
			.toBe(1);
		await open_section(page, "Attachments");
		await expect(remove).toHaveCount(1);
	});

	test("tags show as text, four until more are asked for", async ({ page, api }) => {
		const tags = ["One", "Two", "Three", "Four", "Five", "Six"].map(
			(word) => `${word} ${Date.now()}`
		);
		for (const tag of tags) {
			await api.call("frappe.desk.doctype.tag.tag.add_tag", {
				tag,
				dt: "ToDo",
				dn: todo.name,
			});
		}
		await page.goto(`/desk/todo/${todo.name}`);
		const toggle = await open_section(page, "Tags");
		await expect(toggle).toContainText("6 tags");
		const text = page.locator(".form-menu-sheet__tag-text");
		await expect(text).toContainText(tags.slice(0, 4).join(", "));
		await expect(text).not.toContainText(tags[4]);
		await text.getByRole("button", { name: "2 more" }).click();
		await expect(text).toContainText(tags.join(", "));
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
