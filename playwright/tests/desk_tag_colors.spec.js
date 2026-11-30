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
			// a tag of another app only: Desk still shows it
			await api.call("frappe.desk.doctype.tag.tag.update_document_tags", {
				doctype: "ToDo",
				docname: todo.name,
				app: "helpdesk",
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
			// no stored colour: the hashed badge theme stays
			await expect(plain_pill).toHaveAttribute("data-theme", /.+/);
			await expect(plain_pill).not.toHaveAttribute("style", /surface/);
		});

		test("form sidebar paints a new tag in its colour", async ({ page }) => {
			const fresh = `Fresh ${label}-${Date.now()}`;
			await open_form(page, todo.name, label);
			await page.locator(".add-tags-btn").click();
			await page.locator("input.tags-input").fill(fresh);
			await page.locator("input.tags-input").press("Enter");
			// add_tag gives a new Tag Gray, which the cache picks up after the call
			await expect(page.locator(`.form-tag[title="${fresh}"]`)).toHaveAttribute(
				"style",
				/--surface-gray-2/
			);
		});

		test("list view shows a tag in its stored colour", async ({ page }) => {
			test.skip(label === "phone", "the list hides the tag column on phones");
			await page.goto(`/desk/todo?name=${encodeURIComponent(todo.name)}`);
			const red_pill = page.locator(`.list-row .tag-pill[title="${red}"]`);
			await expect(red_pill).toBeVisible();
			expect(await background(red_pill)).toBe(await token_color(page, "--surface-red-2"));
			await expect(page.locator(`.list-row .tag-pill[title="${plain}"]`)).toHaveAttribute(
				"style",
				/avatar-bg/
			);
		});
	});
}
