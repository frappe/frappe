import { test, expect } from "../support";

test.describe("Form menu sheet", () => {
	test.use({ viewport: { width: 390, height: 844 } });

	let todo;

	test.beforeEach(async ({ api }) => {
		todo = await api.insert_doc("ToDo", { description: `Menu sheet ${Date.now()}` });
	});

	const open_tab = async (page, label) => {
		await page.locator(".menu-more-button:visible").click();
		const tab = page.getByRole("tab", { name: label, exact: true });
		await tab.click();
		return page.getByRole("tabpanel", { name: label });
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
		await open_tab(page, "Files");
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
		await open_tab(page, "Files");
		await expect(remove).toHaveCount(1);
	});

	test("tags of other records are a tap away, with how many records carry them", async ({
		page,
		api,
	}) => {
		const [mine, theirs] = ["Mine", "Theirs"].map((word) => `${word} ${Date.now()}`);
		const other = await api.insert_doc("ToDo", { description: `Other ${Date.now()}` });
		await api.call("frappe.desk.doctype.tag.tag.add_tag", {
			tag: mine,
			dt: "ToDo",
			dn: todo.name,
		});
		await api.call("frappe.desk.doctype.tag.tag.add_tag", {
			tag: theirs,
			dt: "ToDo",
			dn: other.name,
		});
		await page.goto(`/desk/todo/${todo.name}`);
		const panel = await open_tab(page, "Tags");
		await expect(panel.locator(".form-menu-sheet__tag", { hasText: mine })).toContainText("1");
		const suggested = panel.getByRole("button", { name: `Add ${theirs}`, exact: true });
		await expect(suggested).toContainText("1");

		await suggested.click();
		await expect
			.poll(() => page.evaluate(() => cur_frm.doc._user_tags.split(",").filter(Boolean)))
			.toEqual([mine, theirs]);
		await expect(panel.locator(".form-menu-sheet__tag", { hasText: theirs })).toContainText(
			"2"
		);
		await expect(suggested).toHaveCount(0);
	});

	test("a share with everyone is shown and can be removed", async ({ page, api }) => {
		await api.call("frappe.share.add", {
			doctype: "ToDo",
			name: todo.name,
			everyone: 1,
			read: 1,
		});
		await page.goto(`/desk/todo/${todo.name}`);
		const panel = await open_tab(page, "Shared");
		await expect(panel.locator(".form-menu-sheet__summary")).toHaveText("Everyone");
		await page.getByRole("button", { name: "Remove Everyone", exact: true }).click();
		await expect(page.getByText("Only people with the role can see this.")).toBeVisible();
	});

	test("a search opens on top of the menu, which steps back until it closes", async ({
		page,
	}) => {
		await page.goto(`/desk/todo/${todo.name}`);
		const panel = await open_tab(page, "Assigned");
		const menu = page.locator(".es-bottom-sheet", { has: panel });
		await panel.getByRole("button", { name: "Assign", exact: true }).click();

		const search = page.getByRole("dialog", { name: "Assign To" });
		await expect(search).toBeVisible();
		await expect(menu).toHaveAttribute("data-behind", "");

		await page.keyboard.press("Escape");
		await expect(search).toHaveCount(0);
		await expect(menu).not.toHaveAttribute("data-behind");
		await expect(page.getByRole("tab", { name: "Assigned" })).toHaveAttribute(
			"aria-selected",
			"true"
		);
	});
});
