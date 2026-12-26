import { test, expect } from "../support";

const WITH_TITLE = "Test Delete Dialog Title";
const WITHOUT_TITLE = "Test Delete Dialog Name";

const TITLE = `R&D &amp; &lt;b&gt; 1 < 2 > 0 "double" 'single'`;
const NAME = `R&D &lt;b&gt; "double" 'single'`;

test.describe("Delete dialog", () => {
	test.beforeAll(async ({ admin }) => {
		const doctype = {
			module: "Custom",
			custom: 1,
			permissions: [{ role: "System Manager", read: 1, write: 1, create: 1, delete: 1 }],
		};
		await admin.insert_doc(
			"DocType",
			{
				...doctype,
				name: WITH_TITLE,
				autoname: "hash",
				title_field: "subject",
				fields: [{ fieldname: "subject", fieldtype: "Data", label: "Subject" }],
			},
			true
		);
		await admin.insert_doc(
			"DocType",
			{
				...doctype,
				name: WITHOUT_TITLE,
				autoname: "prompt",
				fields: [{ fieldname: "note", fieldtype: "Data", label: "Note" }],
			},
			true
		);
	});

	async function expect_title_as_text({ page, desk, admin }, { doctype, name, title }) {
		const route = doctype.toLowerCase().replace(/ /g, "-");
		await page.goto(`/desk/${route}/${encodeURIComponent(name)}`);
		await desk.ready();

		await desk.click_menu_button("Delete");
		const message = page.locator(".frappe-confirm-message:visible");
		await expect(message).toBeVisible();
		await expect.soft(message, "dialog text").toHaveText(`Permanently delete ${title}?`);

		let release;
		const held = new Promise((resolve) => (release = resolve));
		await page.route("**/api/v2/document/**", async (route) => {
			if (route.request().method() === "DELETE") await held;
			await route.continue();
		});
		await desk.click_modal_primary_button("Delete");

		const freeze = page.locator("#freeze .freeze-message");
		await expect(freeze).toBeVisible();
		await expect.soft(freeze, "freeze text").toHaveText(`Deleting ${title}...`);

		release();
		await expect
			.poll(async () => (await admin.get_list(doctype, ["name"], { name })).data.length)
			.toBe(0);
	}

	test("shows a title with special characters as text", async ({ page, desk, admin }) => {
		const doc = await admin.insert_doc(WITH_TITLE, { subject: TITLE });
		expect(doc.subject).toBe(TITLE);
		await expect_title_as_text(
			{ page, desk, admin },
			{
				doctype: WITH_TITLE,
				name: doc.name,
				title: `${TITLE} (${doc.name})`,
			}
		);
	});

	test("shows the name of a record without a title field as text", async ({
		page,
		desk,
		admin,
	}) => {
		await admin.remove_doc(WITHOUT_TITLE, encodeURIComponent(NAME), true);
		const doc = await admin.insert_doc(WITHOUT_TITLE, { name: NAME });
		expect(doc.name).toBe(NAME);
		await expect_title_as_text(
			{ page, desk, admin },
			{
				doctype: WITHOUT_TITLE,
				name: NAME,
				title: NAME,
			}
		);
	});
});
