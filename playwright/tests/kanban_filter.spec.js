import { test, expect } from "../support";

// The list view's filter on a v2 board: its quick filter boxes are rows in the panel, as on a list.

const BOARD = "_Test Filter Kanban";

const board_filters = (page) =>
	page.evaluate(() => cur_list._kanban.get_effective_filters().map((f) => f.slice(1, 4)));
const priority_box = (page) =>
	page.locator('.kanban-v2-quick-filters select[data-fieldname="priority"]');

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

	test("keeps a quick filter as a panel row, also while its field is the swimlane", async ({
		page,
		desk,
	}) => {
		await page.goto(`/desk/todo/view/kanban/${BOARD}`);
		await expect(page.locator(".kanban-v2-container")).toBeAttached();

		await priority_box(page).selectOption("Medium");
		await expect(page.locator(".filter-selector .filter-label")).toHaveText("1");
		await expect.poll(() => board_filters(page)).toEqual([["priority", "=", "Medium"]]);

		await desk.open_list_filter();
		await expect(page.locator(".filter-popover .filter-field select")).toHaveValue("Medium");
		await desk.close_list_filter();

		// the swimlane field has no box, so its filter stays in the panel
		await page.evaluate(() => cur_list._kanban.set_group_by("priority"));
		await expect(priority_box(page)).toHaveCount(0);
		await expect(page.locator(".filter-selector .filter-label")).toHaveText("1");
		expect(await board_filters(page)).toEqual([["priority", "=", "Medium"]]);

		// and goes back to the box once the board is not grouped by it
		await page.evaluate(() => cur_list._kanban.set_group_by(null));
		await expect(priority_box(page)).toHaveValue("Medium");
		expect(await board_filters(page)).toEqual([["priority", "=", "Medium"]]);
	});

	test.describe("with the Modern List View", () => {
		let original;
		const set_list_view_style = (admin, value) =>
			admin.set_value("System Settings", "System Settings", { list_view_style: value });
		const chip = (page, label) => page.locator(`.es-filter-chip[aria-label="${label}"]`);

		test.beforeAll(async ({ admin }) => {
			original = (await admin.get_doc("System Settings", "System Settings")).data
				.list_view_style;
			if (original !== "Modern List View")
				await set_list_view_style(admin, "Modern List View");
		});

		test.afterAll(async ({ admin }) => {
			if (original !== "Modern List View")
				await set_list_view_style(admin, original || "Classic List View");
		});

		test("keeps a chip's filter as a panel row, also while its field is the swimlane", async ({
			page,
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

			// the chip's filter is a row of the board's filter list
			expect(
				await page.evaluate(() =>
					cur_list._kanban.filter_group.get_filters().map((f) => f.slice(1, 4))
				)
			).toEqual([["priority", "=", "Medium"]]);

			// the swimlane field keeps its chip and its filter
			await page.evaluate(() => cur_list._kanban.set_group_by("priority"));
			await expect(page.locator(".filter-selector .filter-label")).toHaveText("1");
			await expect(chip(page, "Priority")).toContainText("Medium");
			expect(await board_filters(page)).toEqual([["priority", "=", "Medium"]]);

			await page.evaluate(() => cur_list._kanban.set_group_by(null));
			expect(await board_filters(page)).toEqual([["priority", "=", "Medium"]]);
			await expect(chip(page, "Priority")).toContainText("Medium");

			// the × beside the Filter button clears the chips too
			await page.locator(".filter-selector .filter-x-button").click();
			await expect.poll(() => board_filters(page)).toEqual([]);
			await expect(chip(page, "Priority")).toHaveAttribute("data-state", "empty");
		});
	});
});
