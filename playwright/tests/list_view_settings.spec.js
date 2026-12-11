import { test, expect } from "../support";

const SETTINGS = ["Disable Count", "Disable Comment Count"];

// the Modern List View moves List Settings from the ··· menu into the gear
async function click_list_settings(page, desk) {
	if (await page.evaluate(() => cur_list.has_view_settings_gear?.())) {
		await page.locator(".list-group-selector .es-button").first().click();
		await page.locator(".es-popover .es-menu__item", { hasText: "List Settings" }).click();
	} else {
		await desk.click_menu_button("List Settings");
	}
}

async function save_list_settings(page, desk, { disabled }) {
	await click_list_settings(page, desk);
	await expect(page.locator(".modal-dialog:visible")).toContainText(
		"DocType List View Settings"
	);
	for (const label of SETTINGS) {
		await page.getByLabel(label, { exact: true }).setChecked(disabled);
	}
	const saved = page.waitForResponse((res) =>
		res
			.url()
			.includes(
				"frappe.desk.doctype.list_view_settings.list_view_settings.save_listview_settings"
			)
	);
	await page.getByRole("button", { name: "Save", exact: true }).click();
	await saved;
}

test.describe("List View Settings", () => {
	test.beforeEach(async ({ page, desk }) => {
		await page.goto("/desk/List/DocType/List");
		await desk.ready();
		await desk.clear_filters();
		await save_list_settings(page, desk, { disabled: false });
		await page.reload();
	});

	test("Default settings", async ({ page }) => {
		await expect(page.locator(".list-count")).toContainText("20 of");
	});

	test("disable count and comment count then verify", async ({ page, desk }) => {
		await expect(page.locator(".list-count")).toContainText("20 of");
		await expect(page.locator(".frappe-list .comment-count svg.icon").first()).toBeVisible();
		await save_list_settings(page, desk, { disabled: true });

		await page.reload();
		await desk.ready();

		await expect(page.locator(".list-count")).toBeEmpty();
		await expect(page.locator(".frappe-list .comment-count")).toHaveCount(0);

		await save_list_settings(page, desk, { disabled: false });
	});
});
