import { test, expect } from "../support";

// The list view's filter: a panel of rows on desktop, a bottom sheet of rows on a phone.

const applied = (page) =>
	page.evaluate(() => cur_list.filter_area.get().map((f) => f.slice(1, 4)));
const box_value = (page, fieldname) =>
	page.evaluate((fieldname) => cur_list.page.fields_dict[fieldname].get_value(), fieldname);
// no request still on its way, so a filter that would apply has applied
const settled = (page) => page.waitForFunction(() => frappe.request.ajax_count === 0);

test.describe("List filter", () => {
	// saved list filters would carry over to the specs that open these lists next
	test.afterEach(async ({ page, api }) => {
		const doctype = await page.evaluate(() => window.cur_list?.doctype);
		if (!doctype) return;
		await page.evaluate(() => cur_list.filter_area.clear());
		await settled(page);
		await api.call("frappe.model.utils.user_settings.save", {
			doctype,
			user_settings: JSON.stringify({ List: { filters: [] } }),
		});
	});

	test.describe("panel", () => {
		test("applies a filter as soon as it is complete", async ({ page, desk }) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();

			await desk.open_list_filter();
			await desk.pick_filter_field("Status");
			await page.locator(".filter-popover .filter-field select").selectOption("Closed");

			await expect(page.locator(".filter-selector .filter-label")).toHaveText("1");
			await expect.poll(() => applied(page)).toContainEqual(["status", "=", "Closed"]);
			await expect(page.locator(".filter-popover .apply-filters")).toHaveCount(0);
			// Status has a box in the toolbar, so the filter shows there too
			await expect.poll(() => box_value(page, "status")).toBe("Closed");
		});

		test("opens an empty row on its field picker, with every field listed", async ({
			page,
			desk,
		}) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			await desk.open_list_filter();

			const picker = page.locator(".es-combobox__panel[data-state='open']");
			const search = page.locator(
				".filter-popover .fieldname-select-area input.es-combobox__value"
			);
			const field = page.locator(".filter-popover .fieldname-select-area .es-combobox");
			const field_value = () =>
				page.evaluate(() =>
					cur_list.filter_area.filter_list.filters[0].fieldselect.get_value()
				);

			await expect(search).toBeFocused();
			await expect(search).toHaveValue("");
			await expect(
				picker.getByRole("option", { name: "Status", exact: true })
			).toBeVisible();

			await search.pressSequentially("Status");
			await search.press("Enter");
			await expect(picker).toHaveCount(0);
			await expect(search).toHaveValue("Status");

			// opened again, the picker marks the current field, and Tab keeps it
			await field.click();
			await expect(picker.locator("[data-highlighted]")).toHaveText("Status");
			await search.press("Tab");
			await expect(picker).toHaveCount(0);
			expect(await field_value()).toBe("ToDo.status");
		});

		test("keeps a row's field when its picker is cleared with Backspace", async ({
			page,
			desk,
		}) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			await page.evaluate(() => cur_list.filter_area.add([["ToDo", "role", "=", "Guest"]]));
			await expect.poll(() => applied(page)).toEqual([["role", "=", "Guest"]]);
			await desk.open_list_filter();

			const field = page.locator(
				".filter-popover .fieldname-select-area input.es-combobox__value"
			);
			await field.focus();
			// emptying it opens the list; closed without a pick, the field stays
			await page.keyboard.press("ControlOrMeta+a");
			await page.keyboard.press("Backspace");
			const picker = page.locator(".es-combobox__panel[data-state='open']");
			await expect(picker).toHaveCount(1);
			await page.keyboard.press("Escape");
			await expect(picker).toHaveCount(0);
			await expect(field).toHaveValue("Role");
			expect(await applied(page)).toEqual([["role", "=", "Guest"]]);
		});

		test("finds a child table's fields by the table's name", async ({ page, desk }) => {
			await desk.go_to_list("User");
			await desk.clear_filters();
			await desk.open_list_filter();

			const picker = page.locator(".es-combobox__panel[data-state='open']");
			await page.locator("input.es-combobox__value:focus").fill("Roles Assigned");
			await expect(picker.getByRole("option", { name: "Role", exact: true })).toBeVisible();
		});

		test("focuses the panel, not a saved filter, and keeps focus in it", async ({
			page,
			desk,
		}) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			await page.evaluate(() =>
				cur_list.filter_area.add([["ToDo", "owner", "like", "%example.com%"]])
			);
			await desk.open_list_filter();

			const panel = page.locator(".filter-popover");
			const field = panel.locator(".fieldname-select-area input.es-combobox__value").first();
			const button = page.locator(".filter-section .filter-button");
			await expect(field).toHaveValue("Created By");
			await expect(panel).toBeFocused();

			// keyboard users reach the first field with Tab
			await page.keyboard.press("Tab");
			await expect(field).toBeFocused();

			// Escape outside a field closes the panel and returns focus to the button
			await panel.locator(".remove-filter").first().focus();
			await page.keyboard.press("Escape");
			await expect(panel).toHaveCount(0);
			await expect(button).toBeFocused();
			expect(await applied(page)).toEqual([["owner", "like", "%example.com%"]]);

			// removing a row keeps focus in the panel, so Escape still closes it
			await page.keyboard.press("Enter");
			await expect(panel).toBeFocused();
			await panel.locator(".remove-filter").first().focus();
			await page.keyboard.press("Enter");
			await expect(panel).toBeFocused();
			await page.keyboard.press("Escape");
			await expect(panel).toHaveCount(0);
		});

		test("keeps an edit to a toolbar filter's row when the panel closes", async ({
			page,
			desk,
		}) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			await page.evaluate(() => cur_list.page.fields_dict.name.set_value("first"));

			await desk.open_list_filter();
			const value = page.locator(
				'.filter-popover .filter-field input[data-fieldname="name"]'
			);
			await expect(value).toHaveValue("first");
			await value.fill("second");
			await desk.close_list_filter();

			await expect.poll(() => box_value(page, "name")).toBe("second");
		});

		test("leaves the wildcards typed in a like box as they are", async ({ page, desk }) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			// ends with "todo", not contains it
			await page.evaluate(() => cur_list.page.fields_dict.description.set_value("%todo"));
			await expect
				.poll(() => applied(page))
				.toContainEqual(["description", "like", "%todo"]);

			await desk.open_list_filter();
			await expect(
				page.locator('.filter-popover .filter-field input[data-fieldname="description"]')
			).toHaveValue("%todo");
			await desk.close_list_filter();

			await settled(page);
			expect(await box_value(page, "description")).toBe("%todo");
			expect(await applied(page)).toContainEqual(["description", "like", "%todo"]);
		});

		test("clearing a toolbar date box drops its filter", async ({ page, desk }) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			await page.evaluate(() =>
				cur_list.page.fields_dict.date.set_value(frappe.datetime.get_today())
			);
			const url = () => page.evaluate(() => location.search);
			await expect.poll(url).toContain("date=");

			const box = page.locator('.standard-filter-section input[data-fieldname="date"]');
			await box.fill("");
			await box.blur();
			await expect.poll(url).not.toContain("date=");
		});

		test("Escape closes a Link field's list before the panel", async ({ page, desk }) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			// the classic Link list for this page only
			await page.evaluate(() => (frappe.sys_defaults.enable_combobox_link_field = 0));
			await desk.open_list_filter();
			await desk.pick_filter_field("Assigned By");

			const value = page.locator(
				'.filter-popover .filter-field input[data-fieldname="assigned_by"]'
			);
			const list = page.locator(".filter-popover .awesomplete > ul:not([hidden])");
			await value.pressSequentially("adm");
			await expect(list).toBeVisible();

			await value.press("Escape");
			await expect(list).toHaveCount(0);
			await expect(page.locator(".filter-popover")).toBeVisible();
			await expect(value).toBeFocused();
			await settled(page);
			expect(await page.evaluate(() => location.search)).not.toContain("assigned_by");
		});

		test("a URL value that looks like a list is a plain value", async ({ page }) => {
			await page.goto("/desk/todo/view/report?description=%5BA%5D");
			await page.waitForFunction(
				() => window.cur_list?.view_name === "Report" && cur_list.filter_area
			);
			await expect.poll(() => applied(page)).toContainEqual(["description", "=", "[A]"]);
		});

		test("a Check field filters only once Yes or No is chosen", async ({ page, desk }) => {
			await desk.go_to_list("Web Page");
			await desk.clear_filters();

			await desk.open_list_filter();
			await desk.pick_filter_field("Published");
			const select = page.locator(".filter-popover .filter-field select");
			await expect(select).toHaveValue("");
			await settled(page);
			expect(await applied(page)).toHaveLength(0);

			await select.selectOption("No");
			await expect.poll(() => applied(page)).toContainEqual(["published", "=", 0]);
		});
	});

	test.describe("Link in, with the combobox", () => {
		const panel = (page) => page.locator(".es-combobox__panel[data-state='open']");
		const search = (page) => panel(page).locator("input.es-combobox__input:focus");

		for (const condition of ["in", "not in"]) {
			test(`${condition}: search text that is no record is not a value`, async ({
				page,
				desk,
			}) => {
				await desk.go_to_list("ToDo");
				await desk.clear_filters();
				// the combobox for this page only: other tests run with the setting as it is
				await page.evaluate(() => (frappe.sys_defaults.enable_combobox_link_field = 1));
				await page.evaluate(
					(condition) =>
						cur_list.filter_area.add([
							["ToDo", "reference_type", condition, ["ToDo"]],
						]),
					condition
				);
				const kept = [["reference_type", condition, ["ToDo"]]];
				await expect.poll(() => applied(page)).toEqual(kept);
				await desk.open_list_filter();
				const value = page.locator(".filter-popover .filter-field .es-combobox");

				// Tab straight away, while the rows may still be loading
				await value.click();
				await search(page).pressSequentially("Not");
				await search(page).press("Tab");
				await expect(panel(page)).toHaveCount(0);
				await settled(page);
				expect(await applied(page)).toEqual(kept);

				// the "Use …" row is gone, and a click away drops the text too
				await value.click();
				await search(page).pressSequentially("Not");
				await expect(panel(page).getByText('Use "Not"')).toHaveCount(0);
				await desk.close_list_filter();
				await expect(panel(page)).toHaveCount(0);
				await settled(page);
				expect(await applied(page)).toEqual(kept);

				// an exact name still picks its record (core DocTypes: no app is installed in CI)
				await desk.open_list_filter();
				await value.click();
				await search(page).pressSequentially("Note");
				// the rows have loaded the exact name, so Tab picks it
				await expect
					.poll(() =>
						page.evaluate(
							() =>
								!!cur_list.filter_area.filter_list.filters
									.find((f) => f.field)
									.field.combobox.match_option("Note")
						)
					)
					.toBe(true);
				await search(page).press("Tab");
				await expect
					.poll(() => applied(page))
					.toEqual([["reference_type", condition, ["ToDo", "Note"]]]);
			});
		}
	});

	test('an "in" pick on a Select field applies while its list is open', async ({
		page,
		desk,
	}) => {
		await desk.go_to_list("ToDo");
		await desk.clear_filters();
		// the combobox for this page only: other tests run with the setting as it is
		await page.evaluate(() => (frappe.sys_defaults.enable_combobox_link_field = 1));
		await page.evaluate(() =>
			cur_list.filter_area.add([["ToDo", "priority", "in", ["High"]]])
		);
		// the list has loaded with it, so a later refresh can only come from the pick
		const url = () => page.evaluate(() => decodeURIComponent(location.search));
		await expect.poll(url).toContain("High");
		await settled(page);
		await desk.open_list_filter();

		await page.locator(".filter-popover .filter-field .es-combobox").click();
		const picker = page.locator(".es-combobox__panel[data-state='open']");
		await picker.getByRole("option", { name: "Medium", exact: true }).click();
		// the list refreshes with the pick, not only once the panel closes
		await expect.poll(url).toContain("Medium");
		await expect(picker).toHaveCount(1);
	});

	test.describe("quick filter chips", () => {
		let original;
		const set_list_view_style = (admin, value) =>
			admin.set_value("System Settings", "System Settings", { list_view_style: value });
		const chip = (page, label) => page.locator(`.es-filter-chip[aria-label="${label}"]`);
		const panel = (page) => page.locator(".es-filter-panel");
		const row = (list, label) =>
			list
				.locator(".es-menu__item")
				.filter({ has: list.page().locator(".es-menu__label", { hasText: label }) });
		const open_field = async (page, label) => {
			await page.locator(".filter-selector .filter-button").click();
			await row(panel(page).locator(".es-filter-panel__list"), label).click();
		};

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

		test("a typed chip's row holds its pattern, and × clears a date chip", async ({
			page,
			desk,
		}) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			await page.evaluate(() => cur_list.page.fields_dict.name.set_value("first"));
			// a chip's text is matched anywhere: its row holds the pattern
			await expect.poll(() => applied(page)).toEqual([["name", "like", "%first%"]]);

			await page.evaluate(() =>
				cur_list.page.fields_dict.date.set_value(frappe.datetime.get_today())
			);
			const url = () => page.evaluate(() => location.search);
			await expect.poll(url).toContain("date=");
			const label = await page.evaluate(() => __(frappe.meta.get_label("ToDo", "date")));
			await chip(page, label).locator(".es-filter-chip__remove").click();
			await expect.poll(url).not.toContain("date=");
		});

		test("a chip filters the list, and × clears it", async ({ page, desk }) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			const status = chip(page, "Status");

			await status.locator(".es-filter-chip__main").click();
			await row(page.locator(".es-filter-chip__panel"), /^Closed$/).click();
			await expect.poll(() => applied(page)).toEqual([["status", "=", "Closed"]]);
			await expect(status).toHaveAttribute("data-state", "applied");
			await expect(status.locator(".es-filter-chip__value")).toHaveText("Closed");

			await page.keyboard.press("Escape");
			await status.locator(".es-filter-chip__remove").click();
			await expect.poll(() => applied(page)).toEqual([]);
			await expect(status).toHaveAttribute("data-state", "empty");
		});

		test("the Default layout clears the chips with the rows", async ({ page, desk }) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			await page.evaluate(() =>
				cur_list.filter_area.add([["ToDo", "status", "=", "Closed"]])
			);
			await expect(chip(page, "Status")).toHaveAttribute("data-state", "applied");

			await page.evaluate(() => cur_list.list_filter.apply_default_layout());
			await expect.poll(() => applied(page)).toEqual([]);
			await expect(chip(page, "Status")).toHaveAttribute("data-state", "empty");
		});

		test("a link's filters, and saved ones, are on the chips from their first frame", async ({
			page,
		}) => {
			// the state the Status chip is first drawn with, before any later sync
			const first_state = async () =>
				(
					await page.waitForFunction(
						() =>
							document.querySelector('.es-filter-chip[aria-label="Status"]')?.dataset
								.state
					)
				).jsonValue();

			await page.goto("/desk/todo?status=Closed");
			expect(await first_state()).toBe("applied");
			await expect.poll(() => applied(page)).toEqual([["status", "=", "Closed"]]);
			await settled(page);
			// the list keeps its filters for next time once it has saved them
			await expect
				.poll(() =>
					page.evaluate(() =>
						JSON.stringify(frappe.get_user_settings("ToDo", "List")?.filters || [])
					)
				)
				.toContain("Closed");

			// opened from inside the desk, with no link filters, it starts with its saved ones
			await page.goto("/desk");
			await page.waitForFunction(() => window.frappe?.router?.current_route);
			await page.evaluate(() => frappe.set_route("List", "ToDo"));
			expect(await first_state()).toBe("applied");
			await expect.poll(() => applied(page)).toEqual([["status", "=", "Closed"]]);
		});

		test("the panel's picker shows a change made in Advanced filters", async ({
			page,
			desk,
		}) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			await page.evaluate(() => cur_list.filter_area.add([["ToDo", "status", "=", "Open"]]));
			await expect.poll(() => applied(page)).toEqual([["status", "=", "Open"]]);

			await open_field(page, /^Status$/);
			await panel(page).locator(".es-filter-panel__footer .es-menu__item").click();
			await panel(page).locator(".filter-field select").selectOption("Closed");
			await panel(page).locator(".es-filter-panel__back").click();

			const values = panel(page).locator(".es-filter-picker__list");
			await expect(row(values, /^Closed$/)).toHaveAttribute("aria-selected", "true");
			await row(values, /^Cancelled$/).click();
			await expect
				.poll(() => applied(page))
				.toEqual([["status", "in", ["Closed", "Cancelled"]]]);
		});

		test("a typed From day and a clicked To day make one range", async ({ page, desk }) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
			await open_field(page, /^Due Date$/);
			const day_20 = panel(page).locator(
				".air-datepicker-cell.-day-[data-date='20']:not(.-other-month-)"
			);
			// a From day in the month before the one on show, so the calendar would turn to it
			const days = await day_20.evaluate((cell) => {
				const to = moment([+cell.dataset.year, +cell.dataset.month, 20]);
				const from = to.clone().subtract(1, "month").date(5);
				return {
					typed: frappe.datetime.str_to_user(from.format("YYYY-MM-DD")),
					from: from.format("YYYY-MM-DD"),
					to: to.format("YYYY-MM-DD"),
					month: cell.dataset.month,
				};
			});

			const from_box = panel(page).locator(".es-filter-picker__input").first();
			await from_box.click();
			await from_box.pressSequentially(days.typed);
			await day_20.click();

			await expect
				.poll(() => applied(page))
				.toEqual([["date", "Between", [days.from, days.to]]]);
			await expect(day_20).toHaveAttribute("data-month", days.month);
		});
	});

	test.describe("sheet on a phone", () => {
		test.use({ viewport: { width: 402, height: 800 } });

		const open_sheet = async (page) => {
			await page.locator(".filter-selector .filter-button").click();
			await expect(page.locator(".es-bottom-sheet")).toBeAttached();
		};
		const footer_button = (page, label) =>
			page.locator(".es-bottom-sheet__footer button", { hasText: label });
		const title = (page) => page.locator(".es-bottom-sheet__title");

		test.beforeEach(async ({ desk }) => {
			await desk.go_to_list("ToDo");
			await desk.clear_filters();
		});

		test("lists filters as rows and applies them on Apply", async ({ page }) => {
			await open_sheet(page);
			await expect(page.locator(".es-bottom-sheet")).toContainText("No filters applied");

			await footer_button(page, "Add filter").click();
			await expect(title(page)).toHaveText("New filter");
			await page.locator(".filter-sheet-edit .fieldname-select-area .es-combobox").click();
			await page.locator(".es-bottom-sheet__subheader input").fill("Status");
			await page
				.locator(".es-bottom-sheet__option:visible", { hasText: /^Status$/ })
				.click();
			await page.locator(".filter-sheet-edit .filter-field select").selectOption("Closed");
			await footer_button(page, "Done").click();

			const rows = page.locator(".filter-sheet-row");
			await expect(rows).toHaveCount(1);
			await expect(rows).toContainText("Status");
			await expect(rows).toContainText("Closed");
			expect(await applied(page)).toHaveLength(0);

			await footer_button(page, "Apply").click();
			await expect(page.locator(".es-bottom-sheet")).toHaveCount(0);
			await expect.poll(() => applied(page)).toContainEqual(["status", "=", "Closed"]);
		});

		test("picks a date and time in a calendar step, set on Done", async ({ page }) => {
			await page.evaluate(() =>
				cur_list.filter_area.add([["ToDo", "creation", ">", "2026-01-01 00:00:00"]])
			);

			await open_sheet(page);
			await page.locator(".filter-sheet-row__edit").click();
			const value = page.locator(".filter-sheet-edit .filter-field input");
			const before = await value.inputValue();
			await value.click();

			await expect(title(page)).toHaveText("Choose date and time");
			await expect(
				page.locator(".air-datepicker-global-container .air-datepicker.-active-")
			).toHaveCount(0);
			await page.locator(".filter-calendar .air-datepicker-button").click();
			await footer_button(page, "Done").click();

			await expect(title(page)).toHaveText("Edit filter");
			await expect(value).not.toHaveValue(before);
			await expect(value).not.toHaveValue("");
		});

		test("clears every filter on Apply, and keeps them when closed without it", async ({
			page,
		}) => {
			await page.evaluate(() => cur_list.page.fields_dict.status.set_value("Closed"));
			await page.evaluate(() => cur_list.filter_area.add([["ToDo", "role", "=", "Guest"]]));
			await expect.poll(() => applied(page)).toHaveLength(2);
			const rows = page.locator(".filter-sheet-row");

			await open_sheet(page);
			await page.locator(".filter-sheet-clear").click();
			await expect(rows).toHaveCount(0);
			await page.locator(".es-bottom-sheet").dispatchEvent("keydown", { key: "Escape" });
			await expect(page.locator(".es-bottom-sheet")).toHaveCount(0);
			await settled(page);
			expect(await applied(page)).toHaveLength(2);

			await open_sheet(page);
			await expect(rows).toHaveCount(2);
			await page.locator(".filter-sheet-clear").click();
			await footer_button(page, "Apply").click();
			await expect.poll(() => applied(page)).toHaveLength(0);
			await expect.poll(() => box_value(page, "status")).toBeFalsy();
		});

		test("shows option labels, forgets an abandoned filter and discards edits without Apply", async ({
			page,
		}) => {
			await page.evaluate(() =>
				cur_list.filter_area.add([["ToDo", "creation", "Timespan", "last 7 days"]])
			);

			await open_sheet(page);
			const rows = page.locator(".filter-sheet-row");
			await expect(rows).toHaveCount(1);
			await expect(rows).toContainText("Last 7 Days");

			await footer_button(page, "Add filter").click();
			await page.locator(".es-bottom-sheet__back").click();
			await page.locator(".filter-sheet-row__edit").click();
			await expect(page.locator(".filter-sheet-edit .filter-box")).toHaveCount(1);
			await page.locator(".es-bottom-sheet__back").click();

			await page.locator(".filter-sheet-row .es-button").click();
			await expect(page.locator(".es-bottom-sheet")).toContainText("No filters applied");
			await page.locator(".es-bottom-sheet").dispatchEvent("keydown", { key: "Escape" });
			await expect(page.locator(".es-bottom-sheet")).toHaveCount(0);
			await expect
				.poll(() => applied(page))
				.toContainEqual(["creation", "Timespan", "last 7 days"]);
		});
	});
});
