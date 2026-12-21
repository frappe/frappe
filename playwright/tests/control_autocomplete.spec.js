import { test, expect } from "../support";

test.describe("Control Autocomplete", () => {
	const get_dialog_with_autocomplete = async (page, desk, fieldname, options) => {
		await page.goto("/desk");
		await desk.ready();
		return desk.dialog({
			title: "Autocomplete",
			fields: [
				{
					label: "Select an option",
					fieldname: fieldname,
					fieldtype: "Autocomplete",
					options: options,
				},
			],
		});
	};

	const select_second_option = async (page, fieldname) => {
		const input = page.locator(
			`.control-input > .awesomplete > input[data-fieldname=${fieldname}]`
		);
		await input.pressSequentially("2");
		await expect(input.locator("xpath=..").locator("li")).toHaveText("Option 2");
		await input.press("Enter");
	};

	test("should set the valid value", async ({ page, desk }) => {
		const fieldname = "autocomplete_1";
		const dialog = await get_dialog_with_autocomplete(page, desk, fieldname, [
			"Option 1",
			"Option 2",
			"Option 3",
		]);
		await select_second_option(page, fieldname);
		await expect
			.poll(() => dialog.evaluate((d, fieldname) => d.get_value(fieldname), fieldname))
			.toBe("Option 2");
		await dialog.evaluate((d) => {
			d.clear();
			d.hide();
		});
	});

	test("should set the valid value with different label", async ({ page, desk }) => {
		const fieldname = "autocomplete_2";
		const dialog = await get_dialog_with_autocomplete(page, desk, fieldname, [
			{ label: "Option 1", value: "option_1" },
			{ label: "Option 2", value: "option_2" },
		]);
		await select_second_option(page, fieldname);
		await expect
			.poll(() => dialog.evaluate((d, fieldname) => d.get_value(fieldname), fieldname))
			.toBe("option_2");
		await dialog.evaluate((d) => {
			d.clear();
			d.hide();
		});
	});

	test("keeps a list filter on an app when the page opens with it", async ({ page, desk }) => {
		await page.goto("/desk/flow-skill?app=frappe");
		await desk.ready();
		await page.waitForFunction(() => window.cur_list?.data?.length);
		expect(await page.evaluate(() => window.cur_list.filter_area.get())).toEqual([
			["Flow Skill", "app", "=", "frappe"],
		]);
		expect(page.url()).toContain("app=frappe");
	});

	test("should keep typed text when the window loses focus", async ({ page, desk }) => {
		const fieldname = "autocomplete_3";
		await get_dialog_with_autocomplete(page, desk, fieldname, ["Option 1", "Option 2"]);

		const input = page.locator(
			`.control-input > .awesomplete > input[data-fieldname=${fieldname}]`
		);
		await input.pressSequentially("Opt");
		await input.evaluate(async (el) => {
			document.hasFocus = () => false;
			el.dispatchEvent(new Event("change", { bubbles: true }));
			el.dispatchEvent(new FocusEvent("blur"));
			await new Promise((resolve) => setTimeout(resolve));
		});

		await expect(input).toHaveValue("Opt");
	});

	test("should keep the set value when options share a label", async ({ page, desk }) => {
		const fieldname = "autocomplete_4";
		const dialog = await get_dialog_with_autocomplete(page, desk, fieldname, [
			{ label: "Option 1", value: "option_1" },
			{ label: "Option 1", value: "option_1_copy" },
		]);
		const value = await dialog.evaluate(async (d, fieldname) => {
			await d.set_value(fieldname, "option_1_copy");
			return d.get_value(fieldname);
		}, fieldname);
		expect(value).toBe("option_1_copy");
	});

	test("passes the form to a get_query function", async ({ page, desk }) => {
		await desk.new_form("ToDo");
		const form_passed = await page.evaluate(() => {
			const frm = cur_frm;
			let query_frm;
			const control = frappe.ui.form.make_control({
				parent: $("<div>"),
				df: {
					fieldtype: "Autocomplete",
					fieldname: "autocomplete_query",
					get_query: (doc, cdt, cdn, form) => {
						query_frm = form;
						return {};
					},
				},
				frm: frm,
				render_input: true,
			});

			control.execute_query_if_exists("");
			return query_frm === frm;
		});
		expect(form_passed).toBe(true);
	});
});
