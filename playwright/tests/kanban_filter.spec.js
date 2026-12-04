import { test, expect } from "../support";

// The list view's filter on a v2 board: its quick filter chips are rows in the panel, as on a list.

const BOARD = "_Test Filter Kanban";

const board_filters = (page) =>
	page.evaluate(() => cur_list._kanban.get_effective_filters().map((f) => f.slice(1, 4)));
const chip = (page, label) => page.locator(`.es-filter-chip[aria-label="${label}"]`);

test.describe("Kanban filter", () => {
	test.beforeAll(async ({ admin }) => {
		await admin.insert_doc(
			"Kanban Board",
			{
				kanban_board_name: BOARD,
				reference_doctype: "ToDo",
				field_name: "status",
				use_kanban_v2: 1,
				columns: [
					{ column_name: "Open", status: "Active", indicator: "Gray" },
					{ column_name: "Closed", status: "Active", indicator: "Gray" },
				],
				group_by_fields: [{ fieldname: "priority" }],
			},
			true
		);
	});

	test.afterAll(async ({ admin }) => {
		await admin.remove_doc("Kanban Board", BOARD, true);
	});

	test("keeps a chip's filter as a panel row, also while its field is the swimlane", async ({
		page,
		desk,
	}) => {
		await page.goto(`/desk/todo/view/kanban/${BOARD}`);
		await expect(page.locator(".kanban-v2-container")).toBeAttached();
		// the columns already split the cards by status
		await expect(chip(page, "Status")).toHaveCount(0);

		await chip(page, "Priority").locator(".es-filter-chip__main").click();
		await page
			.locator(".es-filter-picker .es-menu__item")
			.filter({ has: page.locator(".es-menu__label", { hasText: /^Medium/ }) })
			.first()
			.click();
		await page.keyboard.press("Escape");
		await expect(page.locator(".filter-selector .filter-label")).toHaveText("1");
		await expect.poll(() => board_filters(page)).toEqual([["priority", "=", "Medium"]]);

		await desk.open_list_filter();
		await expect(page.locator(".filter-popover .filter-field select")).toHaveValue("Medium");
		await desk.close_list_filter();

		// the swimlane field keeps its chip and its filter
		await page.evaluate(() => cur_list._kanban.set_group_by("priority"));
		await expect(page.locator(".filter-selector .filter-label")).toHaveText("1");
		await expect(chip(page, "Priority")).toContainText("Medium");
		expect(await board_filters(page)).toEqual([["priority", "=", "Medium"]]);

		await page.evaluate(() => cur_list._kanban.set_group_by(null));
		expect(await board_filters(page)).toEqual([["priority", "=", "Medium"]]);
		await expect(chip(page, "Priority")).toContainText("Medium");
	});
});
