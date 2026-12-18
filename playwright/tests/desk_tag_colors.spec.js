import { test, expect } from "../support";

// the computed colour of a token, to compare with a pill's background
const token_color = (page, token) =>
	page.evaluate((token) => {
		const probe = document.createElement("div");
		probe.style.backgroundColor = `var(${token})`;
		document.body.appendChild(probe);
		const color = getComputedStyle(probe).backgroundColor;
		probe.remove();
		return color;
	}, token);

// phones keep the form sidebar behind Menu > Toggle Sidebar
async function open_form(page, name, label) {
	await page.goto(`/desk/todo/${name}`);
	if (label === "phone") {
		await page.locator(".menu-more-button").first().click();
		await page.getByRole("menuitem", { name: "Toggle Sidebar" }).click();
	}
}

const background = (locator) => locator.evaluate((el) => getComputedStyle(el).backgroundColor);

for (const [label, viewport] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Desk tag colours (${label})`, () => {
		test.use({ viewport });

		let todo, red, plain, list_settings;

		test.beforeEach(async ({ api, admin }) => {
			const suffix = `${label}-${Date.now()}`;
			red = `Red ${suffix}`;
			plain = `Plain ${suffix}`;
			todo = await api.insert_doc("ToDo", { description: `Tag colours ${suffix}` });
			// a tag added through an app's picker: Desk still shows it
			await api.call("frappe.desk.doctype.tag.tag.update_document_tags", {
				doctype: "ToDo",
				docname: todo.name,
				app: "frappe",
				added: [{ name: red, color: "Red" }],
			});
			await admin.insert_doc("Tag", { name: plain });
			await api.call("frappe.desk.doctype.tag.tag.add_tag", {
				tag: plain,
				dt: "ToDo",
				dn: todo.name,
			});

			const { message } = await admin.call("frappe.client.get_value", {
				doctype: "List View Settings",
				filters: { name: "ToDo" },
				fieldname: ["name", "show_tags"],
			});
			list_settings = message?.name ? message : null;
			if (list_settings)
				await admin.set_value("List View Settings", "ToDo", { show_tags: 1 });
			else await admin.insert_doc("List View Settings", { name: "ToDo", show_tags: 1 });
		});

		test.afterEach(async ({ admin }) => {
			if (list_settings) {
				await admin.set_value("List View Settings", "ToDo", {
					show_tags: list_settings.show_tags,
				});
			} else {
				await admin.remove_doc("List View Settings", "ToDo", true);
			}
		});

		test("form sidebar shows a tag in its stored colour", async ({ page }) => {
			await open_form(page, todo.name, label);
			const red_pill = page.locator(`.form-tag[title="${red}"]`);
			const plain_pill = page.locator(`.form-tag[title="${plain}"]`);
			await expect(red_pill).toBeVisible();
			await expect
				.poll(() => background(red_pill))
				.toBe(await token_color(page, "--surface-red-2"));
<<<<<<< HEAD
			// no stored colour: the hashed badge theme stays
=======
			await expect(plain_pill).toBeVisible();
			// no stored colour: the hashed theme stays
>>>>>>> b79d05e (feat(desk): show tags with the Tag component everywhere in the desk)
			await expect(plain_pill).toHaveAttribute("data-theme", /.+/);
			await expect(plain_pill).not.toHaveAttribute("style", /surface/);
		});

		test("form sidebar draws a tag in its stored colour before all colours load", async ({
			page,
		}) => {
			test.skip(label === "phone", "one viewport covers the first paint");
			// hold back the page-wide colours, so only the form's docinfo can give the colour
			await page.route("**/frappe.desk.doctype.tag.tag.get_tag_colors*", () => {});
			await open_form(page, todo.name, label);
			const red_pill = page.locator(`.form-tag[title="${red}"]`);
			await expect(red_pill).toBeVisible();
			await expect(red_pill).toHaveAttribute("style", /--surface-red-2/);
			await expect(red_pill).not.toHaveAttribute("data-theme", /.+/);
		});

		test("form sidebar paints a new tag in its colour", async ({ page }) => {
			const fresh = `Fresh ${label}-${Date.now()}`;
			await open_form(page, todo.name, label);
			await page.locator(".add-tags-btn").click();
<<<<<<< HEAD
			await page.locator("input.tags-input").fill(fresh);
			await page.locator("input.tags-input").press("Enter");
			// add_tag stores the hashed badge colour, so the pill keeps the look it had before
			const theme = await page.evaluate(
				(fresh) => frappe.ui.Tags.prototype.get_tag_theme(fresh),
				fresh
			);
			await expect(page.locator(`.form-tag[title="${fresh}"]`)).toHaveAttribute(
=======
			const input = page.locator("input.tags-input:visible, .tags-combobox input");
			await input.fill(fresh);
			await input.press("Enter");
			// add_tag stores the hashed colour, so the tag keeps the look it had before
			const theme = await page.evaluate((fresh) => frappe.tags.theme(fresh), fresh);
			await expect(tag_pill(page, fresh)).toHaveAttribute(
>>>>>>> b79d05e (feat(desk): show tags with the Tag component everywhere in the desk)
				"style",
				new RegExp(`--surface-${theme}-2`)
			);
		});

		test("form sidebar repaints a tag after its Tag colour changes", async ({ page }) => {
			await open_form(page, todo.name, label);
			const red_pill = page.locator(`.form-tag[title="${red}"]`);
			await expect
				.poll(() => background(red_pill))
				.toBe(await token_color(page, "--surface-red-2"));
			// edit the Tag without a reload, so a page-long colour cache would go stale
			await page.evaluate((red) => frappe.set_route("Form", "Tag", red), red);
			await page.waitForFunction((red) => cur_frm?.docname === red, red);
			await page.evaluate(async () => {
				await cur_frm.set_value("color", "Blue");
				await cur_frm.save();
			});
			await page.evaluate((name) => frappe.set_route("Form", "ToDo", name), todo.name);
			await expect
				.poll(() => background(red_pill))
				.toBe(await token_color(page, "--surface-blue-2"));
		});

		test("list view shows a tag in its stored colour", async ({ page }) => {
			test.skip(label === "phone", "the list hides the tag column on phones");
			await page.goto(`/desk/todo?name=${encodeURIComponent(todo.name)}`);
			const red_pill = page.locator(`.list-row .es-tag[title="${red}"]`);
			await expect(red_pill).toBeVisible();
			await expect
				.poll(() => background(red_pill))
				.toBe(await token_color(page, "--surface-red-2"));
			// no stored colour: the same hashed theme as the form sidebar
			await expect(page.locator(`.list-row .es-tag[title="${plain}"]`)).toHaveAttribute(
				"data-theme",
				/.+/
			);
		});

		test("legacy Kanban card shows a tag in its stored colour", async ({ page, admin }) => {
			test.skip(label === "phone", "one viewport covers the Kanban card");
			const board = `Tag colours ${Date.now()}`;
			await admin.insert_doc("Kanban Board", {
				kanban_board_name: board,
				reference_doctype: "ToDo",
				field_name: "status",
				columns: [{ column_name: "Open" }, { column_name: "Closed" }],
			});
			// new boards start on Kanban v2; only older boards still use this engine
			await admin.set_value("Kanban Board", board, { use_kanban_v2: 0 });
			await page.goto(`/desk/todo/view/kanban/${encodeURIComponent(board)}`);
			const red_pill = page.locator(`.kanban-card .tag-pill[title="${red}"]`);
			await expect(red_pill).toBeVisible();
			// the stored colour, not a hashed one that happens to be red
			await expect(red_pill).toHaveAttribute("style", /--surface-red-2/);
		});

		test("Kanban v2 card shows a tag in its stored colour", async ({ page, admin }) => {
			test.skip(label === "phone", "one viewport covers the Kanban card");
			const board = `Tag colours v2 ${Date.now()}`;
			await admin.insert_doc("Kanban Board", {
				kanban_board_name: board,
				reference_doctype: "ToDo",
				field_name: "status",
				show_tags_on_card: 1,
				columns: [{ column_name: "Open" }, { column_name: "Closed" }],
			});
			await page.goto(`/desk/todo/view/kanban/${encodeURIComponent(board)}`);
			const red_pill = page.locator(`.es-tag[title="${red}"]`).first();
			await expect(red_pill).toBeVisible();
			// the stored colour, not a hashed one that happens to be red
			await expect(red_pill).toHaveAttribute("style", /--surface-red-2/);
		});
	});
}
