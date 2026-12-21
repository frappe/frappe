import { test, expect } from "../support";
import { shown_dialog } from "../support/shown_dialog";

test("Escape returns focus without retaining dialog listeners", async ({ page }) => {
	await page.goto("/desk/todo/new");
	const priority = page.locator('select[data-fieldname="priority"]:visible');
	await expect(priority).toBeVisible();

	const listeners = () => page.evaluate(() => ($._data(document, "events").escape || []).length);
	const before = await listeners();
	for (const animate of [false, true]) {
		await priority.focus();
		const dialog = await page.evaluateHandle((animate) => {
			const d = new frappe.ui.Dialog({
				title: "Test focus",
				animate,
				fields: [{ fieldtype: "Data", fieldname: "title", label: "Title" }],
			});
			d.show();
			return d;
		}, animate);
		await shown_dialog(dialog);
		const input = page.locator('.modal.show input[data-fieldname="title"]');
		await input.press("Escape");
		await expect(input).toBeHidden();
		await expect(priority).toBeFocused();
		await expect.poll(listeners).toBe(before);
	}
});
