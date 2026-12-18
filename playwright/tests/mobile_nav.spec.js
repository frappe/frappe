import { test, expect } from "../support";
import { TEST_USER } from "../support/config";

const PHONE = { width: 390, height: 844 };
const TODO_TAG = "mobile-scroll-test";
const TODO_COUNT = 45;

async function open_on_phone(page, desk, path) {
	await page.setViewportSize(PHONE);
	await page.goto(path);
	await desk.ready();
	await page.waitForFunction(() => document.body.classList.contains("has-mobile-nav"));
}

// filters in the URL replace the ones the list saved last time before its first load, so no
// filter change is still on its way when a test scrolls
const SEEDED_TODOS = `/desk/todo?description=${encodeURIComponent(
	JSON.stringify(["like", `${TODO_TAG}%`])
)}`;

test.describe("Phone tab bar", () => {
	// one seeded list for every test, rather than reseeding after each failure
	test.describe.configure({ mode: "serial" });

	const remove_todos = async (admin) => {
		const { message: todos } = await admin.call("frappe.client.get_list", {
			doctype: "ToDo",
			filters: [["description", "like", `${TODO_TAG}%`]],
			limit_page_length: 0,
		});
		for (const todo of todos) await admin.remove_doc("ToDo", todo.name);
	};

	test.beforeAll(async ({ admin, test_user_id: user }) => {
		await remove_todos(admin);
		for (let i = 0; i < TODO_COUNT; i++) {
			await admin.insert_doc("ToDo", {
				description: `${TODO_TAG} ${i}`,
				allocated_to: user,
			});
		}
	});

	test.afterAll(async ({ admin }) => {
		await remove_todos(admin);
	});

	test("a single doctype has the tab bar, not a back button", async ({ page, desk }) => {
		await open_on_phone(page, desk, "/desk/system-settings");
		await expect(page.locator(".page-head .page-back-button")).toBeHidden();
		await expect(page.locator("es-bottom-bar")).toBeVisible();
	});

	test("a document form has a back button instead of the tab bar", async ({ page, desk }) => {
		await open_on_phone(page, desk, "/desk/todo");
		await page.evaluate(() => frappe.set_route("Form", "ToDo", "new-todo-1"));
		await expect(page.locator(".page-head .page-back-button:visible")).toHaveCount(1);
		await expect(page.locator("es-bottom-bar")).toBeHidden();
	});

	test("a list loads the next page as it scrolls", async ({ page, desk }) => {
		await open_on_phone(page, desk, SEEDED_TODOS);
		await expect.poll(() => page.evaluate(() => cur_list.data.length)).toBe(20);
		await expect(page.locator(".frappe-list .list-paging-area")).toBeHidden();

		for (const expected of [40, TODO_COUNT]) {
			await page.locator(".frappe-list .list-end").scrollIntoViewIfNeeded();
			await expect.poll(() => page.evaluate(() => cur_list.data.length)).toBe(expected);
		}
		const names = await page.evaluate(() => cur_list.data.map((d) => d.name));
		expect(new Set(names).size).toBe(TODO_COUNT);
	});

	test("a filter change during a scroll load shows only the filtered rows", async ({
		page,
		desk,
	}) => {
		// hold every scroll load's response until the filter change has gone out and come back
		await page.route("**/api/v2/document/ToDo", async (route) => {
			if (route.request().postDataJSON()?.start > 0) {
				await new Promise((resolve) => setTimeout(resolve, 2000));
			}
			await route.continue();
		});
		// the list end may be on screen as soon as the rows render, starting a load by itself
		const scroll_load = page.waitForRequest(
			(request) =>
				request.url().endsWith("/api/v2/document/ToDo") &&
				request.postDataJSON()?.start > 0
		);
		await open_on_phone(page, desk, SEEDED_TODOS);
		await expect.poll(() => page.evaluate(() => cur_list.data.length)).toBe(20);

		await page.evaluate(() => cur_list.loading_more || cur_list.load_more_on_scroll());
		await scroll_load;
		await page.evaluate((tag) => {
			cur_list.filter_area
				.clear(false)
				.then(() => cur_list.filter_area.add([["ToDo", "description", "=", `${tag} 7`]]));
		}, TODO_TAG);
		// let the held scroll load land after the filtered rows
		await page.waitForTimeout(3000);
		await expect
			.poll(() => page.evaluate(() => cur_list.data.map((d) => d.description)))
			.toEqual([`${TODO_TAG} 7`]);
	});

	test("picking a row in the navigation sheet routes without a reload", async ({
		page,
		desk,
	}) => {
		await open_on_phone(page, desk, "/desk/todo");
		await page.waitForFunction(() => frappe.ui.BottomSheet);
		await page.evaluate(() => (window.__no_reload = true));

		await page.locator(".page-head .navbar-breadcrumbs li:last-child").click();
		const sheet = page.locator(".es-bottom-sheet");
		await expect(sheet).toBeVisible();
		// browsing to another module first is what used to reload the page
		const other_module = sheet.locator(".desk-mobile-sheet-dock-item:not(.active)").first();
		if (await other_module.count()) await other_module.click();

		const row = sheet.locator(".standard-sidebar-item a.item-anchor[href^='/desk/']").first();
		const href = await row.getAttribute("href");
		await row.click();
		await expect(page).toHaveURL(new RegExp(href.replace(/\/$/, "")));
		expect(await page.evaluate(() => window.__no_reload)).toBe(true);
		await expect(sheet).toHaveCount(0);
	});

	test("the Desktop page header keeps only the logo and title", async ({ page, desk }) => {
		await open_on_phone(page, desk, "/desk");
		const header = page.locator(".desktop-navbar");
		await expect(header.locator("#brand-logo")).toBeVisible();
		await expect(header.locator(".desktop-navbar-title")).toHaveText("Desktop");
		await expect(header.locator(".search-widget-wrapper")).toBeHidden();
		await expect(header.locator(".desktop-notifications")).toBeHidden();
		await expect(header.locator(".desktop-avatar")).toBeHidden();
	});

	test("profile settings show when the language name lookup fails", async ({
		page,
		admin,
		test_user_id,
	}) => {
		// with no language set there is no lookup to fail
		await admin.set_value("User", test_user_id, { language: "en" });
		const failed_lookup = page.waitForRequest(/\/api\/v2\/document\/Language\?/);
		await page.route(/\/api\/v2\/document\/Language\?/, (route) =>
			route.fulfill({ status: 500, contentType: "application/json", body: "{}" })
		);

		// not open_on_phone: desk.ready() waits on the standard page body, and a phone
		// page draws into its own
		await page.setViewportSize(PHONE);
		await page.goto("/desk/profile/preferences");
		await failed_lookup;
		await expect(page.locator("button[role='switch']").first()).toBeVisible();
	});

	test("profile loads the name again on return, so a save keeps a change made elsewhere", async ({
		page,
		admin,
		test_user_id,
	}) => {
		const name_fields = ["middle_name", "last_name"];
		const { message: before } = await admin.call("frappe.client.get_value", {
			doctype: "User",
			filters: { email: TEST_USER },
			fieldname: name_fields,
		});
		const field = (label) => page.getByLabel(label);

		try {
			await page.setViewportSize(PHONE);
			await page.goto("/desk/profile/personal");
			await expect(field("First Name")).not.toHaveValue("");

			// desk keeps Profile mounted while another page changes the name
			await page.evaluate(() => frappe.set_route("List", "ToDo"));
			await expect(page).toHaveURL(/\/todo/);
			await page.evaluate(() =>
				frappe.xcall("frappe.client.set_value", {
					doctype: "User",
					name: frappe.session.user,
					fieldname: "last_name",
					value: "Changed Elsewhere",
				})
			);

			await page.evaluate(() => frappe.set_route("profile"));
			await expect(page.getByText(/Changed Elsewhere$/)).toBeVisible();
			await page.evaluate(() => frappe.set_route("profile", "personal"));
			await expect(field("Last Name")).toHaveValue("Changed Elsewhere");
			await field("Middle Name").fill("Middle");
			const saved = page.waitForResponse(
				(r) =>
					r.request().method() === "PATCH" && r.url().includes("/api/v2/document/User/")
			);
			await page.getByRole("button", { name: "Save", exact: true }).click();
			await saved;

			const { message: after } = await admin.call("frappe.client.get_value", {
				doctype: "User",
				filters: { email: TEST_USER },
				fieldname: name_fields,
			});
			expect(after).toEqual({ middle_name: "Middle", last_name: "Changed Elsewhere" });
		} finally {
			await admin.set_value("User", test_user_id, {
				middle_name: before.middle_name || "",
				last_name: before.last_name || "",
			});
		}
	});

	test("a profile section starts at the top after scrolling on a landscape phone", async ({
		page,
	}) => {
		await page.setViewportSize({ width: 568, height: 320 });
		await page.goto("/desk/profile");
		const profile = page.locator(".direct-desk-page [data-slot='profile']");
		const personal = profile.getByText("Personal Info", { exact: true });
		await personal.evaluate((item) => item.scrollIntoView({ block: "start" }));
		expect(await profile.evaluate((panel) => panel.scrollTop)).toBeGreaterThan(0);
		await personal.click();
		await expect(profile.getByRole("button", { name: "Back to Profile" })).toBeInViewport();
		await expect(profile).toHaveJSProperty("scrollTop", 0);
		const field = await profile.getByLabel("First Name").boundingBox();
		const bar = await page.locator("es-bottom-bar:visible").boundingBox();
		expect(field.y + field.height).toBeLessThanOrEqual(bar.y);
	});

	test("Desk waits for Controls before rendering list filters", async ({ page }) => {
		let release;
		const held = new Promise((resolve) => (release = resolve));
		await page.route("**/controls.bundle.js*", async (route) => {
			await held;
			await route.continue();
		});
		try {
			await page.goto("/desk/todo", { waitUntil: "commit" });
			await page.waitForFunction(() => window.frappe?.start_app !== undefined);
			if (await page.evaluate(() => Boolean(frappe.boot.desk_source_modules))) {
				await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 100)));
				expect(await page.evaluate(() => Boolean(frappe.app))).toBe(false);
			}
		} finally {
			release();
		}
		await page.waitForFunction(() => window.cur_list?.doctype === "ToDo");
		await expect(page.getByRole("button", { name: /^Add( To ?Do)?$/i }).first()).toBeVisible();
	});

	test("the icon picker can read the full sprite on the first page", async ({ page }) => {
		await page.setViewportSize(PHONE);
		await page.goto("/desk/todo");
		await page.waitForFunction(() => window.cur_list?.doctype === "ToDo");
		const icons = await page.evaluate(() => {
			frappe.ui.form.ControlIcon.prototype.get_all_icons();
			return frappe.symbols;
		});
		expect(icons).toContain("a-arrow-down");
		expect(icons).toContain("zoom-out");
	});

	test("a direct list opens Quick Entry before the full form", async ({ page }) => {
		const forms = [];
		page.on("request", (request) => {
			if (new URL(request.url()).pathname === "/assets/frappe/js/form.bundle.js")
				forms.push(request.url());
		});
		await page.setViewportSize(PHONE);
		await page.goto("/desk/todo");
		await page
			.getByRole("button", { name: /^Add( To ?Do)?$/i })
			.filter({ visible: true })
			.first()
			.click();
		const edit = page
			.getByText("Edit Full Form", { exact: true })
			.filter({ visible: true })
			.first();
		await expect(edit).toBeVisible();
		const deferred = await page.evaluate(() =>
			frappe.boot.deferred_views?.includes("form.bundle.js")
		);
		if (deferred) expect(forms).toHaveLength(0);
		await edit.click();
		await page.waitForFunction(() => window.cur_frm?.doctype === "ToDo");
		if (deferred) expect(forms).toHaveLength(1);
	});

	test("Profile reuses its first request but reloads settings on return", async ({ page }) => {
		const requests = [];
		page.on("request", (request) => {
			const url = new URL(request.url());
			if (
				url.pathname === "/api/v2/document/User" &&
				url.searchParams.get("fields")?.includes("thread_notify")
			) {
				requests.push(url);
			}
		});
		await page.setViewportSize(PHONE);
		await page.goto("/desk/profile");
		const personal = page.getByText("Personal Info", { exact: true }).last();
		await expect(personal).toBeVisible();
		expect(requests).toHaveLength(1);
		await page.evaluate(() => frappe.set_route("List", "ToDo"));
		await page.waitForFunction(() => window.cur_list?.doctype === "ToDo");
		await expect(personal).toBeHidden();
		await page.evaluate(() => frappe.set_route("profile"));
		await expect(personal).toBeVisible();
		expect(requests).toHaveLength(2);
	});

	test("phone dialogs work before List and Form load", async ({ page }) => {
		const views = [];
		page.on("request", (request) => {
			const path = new URL(request.url()).pathname;
			if (/^\/assets\/frappe\/js\/(list|form)\.bundle\.js$/.test(path)) views.push(path);
		});
		await page.setViewportSize(PHONE);
		await page.goto("/desk/profile");
		await expect(page.getByText("Personal Info", { exact: true }).last()).toBeVisible();
		const deferred = await page.evaluate(() => Boolean(frappe.boot.deferred_views));
		await page.evaluate(() => {
			new frappe.ui.Dialog({
				title: "Test controls",
				fields: [
					{ fieldtype: "Data", fieldname: "name", label: "Test name" },
					{ fieldtype: "Phone", fieldname: "phone", label: "Test phone" },
				],
			}).show();
		});
		const dialog = page.locator(".modal.show").last();
		await dialog.locator('input[data-fieldname="name"]').fill("Test");
		await expect(dialog.locator(".selected-phone")).toBeVisible();
		expect(views).toEqual([]);
		await page.waitForFunction(() => window.cur_dialog?.title === "Test controls");
		await page.evaluate(() => cur_dialog.hide());
		await expect(dialog).toBeHidden();
		await page.evaluate(() => frappe.set_route("List", "ToDo"));
		await page.waitForFunction(() => window.cur_list?.doctype === "ToDo");
		if (deferred)
			expect(views.sort()).toEqual([
				"/assets/frappe/js/form.bundle.js",
				"/assets/frappe/js/list.bundle.js",
			]);
	});

	test("notifications shows a skeleton until its module has mounted", async ({ page }) => {
		let release;
		const held = new Promise((resolve) => (release = resolve));
		await page.route(
			/\/assets\/frappe\/js\/desk_pages\/notifications\.js(?:\?.*)?$/,
			async (route) => {
				await held;
				await route.continue();
			}
		);

		await page.setViewportSize(PHONE);
		const skeleton = page.locator(".island-page-skeleton");
		try {
			await page.goto("/desk/notifications", { waitUntil: "domcontentloaded" });
			await expect(skeleton).toBeVisible();
		} finally {
			release();
		}
		await expect(page.locator(".direct-desk-page [data-slot='notifications']")).toBeVisible();
		await expect(skeleton).toHaveCount(0);
	});

	test("phone pages load directly without page islands", async ({ page }) => {
		const islands = [];
		const page_requests = [];
		page.on("request", (request) => {
			if (request.url().includes("frappe.desk.desk_page.getpage"))
				page_requests.push(request.url());
			if (request.url().includes("/island/pages/")) islands.push(request.url());
		});
		await page.setViewportSize(PHONE);
		await page.goto("/desk/search");
		const body = page.locator(".direct-desk-page:visible");
		await expect(body.getByPlaceholder("Search or type a command")).toBeVisible();
		expect(page_requests).toEqual([]);
		await page.evaluate(() => frappe.set_route("profile"));
		await expect(body.getByText("Personal Info", { exact: true })).toBeVisible();
		await page.evaluate(() => frappe.set_route("notifications"));
		await expect(body.locator("[data-slot='notifications']")).toBeVisible();
		expect(islands).toEqual([]);
	});

	test("a direct list loads Markdown and report scripts only on first use", async ({ page }) => {
		const requested = [];
		page.on("request", (request) => {
			const match = request.url().match(/\/node_modules\/(showdown|frappe-datatable)\//);
			if (match) requested.push(match[1]);
		});
		await page.setViewportSize({ width: 1440, height: 900 });
		await page.goto("/desk/todo");
		await page.waitForFunction(() => window.cur_list?.doctype === "ToDo");
		const lazy = await page.evaluate(() => !!frappe.boot.lazy_desk_scripts);
		if (lazy) expect(requested).toEqual([]);
		await page.evaluate(() => {
			const dialog = new frappe.ui.Dialog({
				title: "Test preview",
				fields: [
					{
						fieldname: "body",
						fieldtype: "Markdown Editor",
						default: "**Preview text**",
					},
				],
			});
			dialog.show();
		});
		await page.locator(".modal.show .markdown-toggle").click();
		await expect(page.locator(".modal.show .markdown-preview strong")).toHaveText(
			"Preview text"
		);
		if (lazy) expect(requested).toEqual(["showdown"]);
		await page.evaluate(() => window.cur_dialog.hide());
		await page.evaluate(() => frappe.set_route("List", "ToDo", "Report"));
		await page.waitForFunction(
			() => window.cur_list?.view_name === "Report" && !!frappe.DataTable
		);
		if (lazy) expect(requested).toEqual(["showdown", "frappe-datatable"]);
	});

	test("Desk reuses module URLs and opens search on demand", async ({ page }) => {
		await page.setViewportSize({ width: 1440, height: 900 });
		const open = async () => {
			await page.goto("/desk/todo");
			await page.waitForFunction(() => window.cur_list?.doctype === "ToDo");
			return page.evaluate(() => {
				if (!frappe.boot.desk_source_modules) return null;
				const { imports } = JSON.parse(
					document.querySelector('script[type="importmap"]').textContent
				);
				return {
					module: imports["/assets/frappe/js/frappe/router.js"],
					map: document.getElementById("desk-assets").src,
					temporary: Object.values(imports).some((url) => url.startsWith("blob:")),
				};
			});
		};
		const first = await open();
		if (first) {
			expect(first.module).toMatch(/router\.js\?v=[a-f0-9]{16}$/);
			expect(first.temporary).toBe(false);
			expect(await open()).toEqual(first);
		}
		await page.evaluate(() => frappe.search.open_global_search_from_navbar_shortcut());
		await expect(page.locator(".search-dialog .search-input:visible")).toBeVisible();
		await page.keyboard.press("Escape");
		await expect(page.locator(".search-dialog .search-input:visible")).toHaveCount(0);
		await page.evaluate(() => frappe.search.open_awesomebar_from_global_search_shortcut());
		await expect(page.locator("#navbar-search:visible")).toBeVisible();
	});

	test("closing Quick Entry releases the dialog and still allows reopening", async ({
		page,
	}) => {
		await page.setViewportSize({ width: 1440, height: 900 });
		await page.goto("/desk/todo");
		await page.waitForFunction(() => window.cur_list?.doctype === "ToDo");
		await page
			.getByRole("button", { name: /^Add( To ?Do)?$/i })
			.first()
			.click();
		await page.waitForFunction(() => window.cur_dialog?.display);
		const dialog = await page.evaluateHandle(() => window.cur_dialog);
		await dialog.evaluate((d) => d.set_value("date", "2026-04-15"));
		for (let i = 0; i < 2; i++) {
			if (i)
				await dialog.evaluate((d) => {
					d.show();
				});
			await expect(page.getByText("Edit Full Form", { exact: true }).first()).toBeVisible();
			await page.waitForFunction((d) => d.display && !d.modal.transitioning, dialog);
			expect(await dialog.evaluate((d) => d.get_value("date"))).toBe("2026-04-15");
			expect(
				await dialog.evaluate((d) =>
					d.fields_dict.date.datepicker.selectedDates[0]?.getDate()
				)
			).toBe(15);
			await dialog.evaluate((d) => d.hide());
			await page.waitForFunction((d) => !d.$wrapper[0].isConnected, dialog);
			expect(await dialog.evaluate((d) => d.fields_dict.date.datepicker)).toBeNull();
		}
		await dialog.dispose();
	});

	test("a hidden Notifications page only refreshes on return", async ({ page }) => {
		await page.setViewportSize(PHONE);
		await page.goto("/desk/profile");
		await expect(page.locator("[data-slot='profile']:visible")).toBeVisible();
		await page.evaluate(() => {
			const on = frappe.realtime.on;
			frappe.realtime.on = function (event, handler) {
				if (event === "notification") window.refreshNotifications = handler;
				return on.call(this, event, handler);
			};
			const xcall = frappe.xcall;
			window.logRequests = 0;
			frappe.xcall = function (method, ...args) {
				if (method.endsWith("get_notification_logs")) {
					window.logRequests++;
					return Promise.resolve({ user_info: {}, notification_logs: [] });
				}
				return xcall.call(this, method, ...args);
			};
		});
		const requests = () => page.evaluate(() => window.logRequests);
		await page.evaluate(() => frappe.set_route("notifications"));
		await expect.poll(requests).toBe(2);
		await page.evaluate(() => window.refreshNotifications());
		await expect.poll(requests).toBe(4);
		await page.evaluate(() => frappe.set_route("profile"));
		await expect(page.locator("[data-slot='profile']:visible")).toBeVisible();
		await page.evaluate(() => window.refreshNotifications());
		expect(await requests()).toBe(4);
		await page.evaluate(() => frappe.set_route("notifications"));
		await expect.poll(requests).toBe(6);
	});

	test("the phone pages send a wide screen to their desktop home", async ({ page, desk }) => {
		await page.goto("/desk/notifications");
		await desk.ready();
		await expect(page).toHaveURL(/\/notification-log/);

		await page.goto("/desk/profile");
		await desk.ready();
		await expect(page).toHaveURL(/\/user\//);

		// desk keeps the page component mounted, so a second visit has to redirect as well
		await page.evaluate(() => frappe.set_route("List", "ToDo"));
		await expect(page).toHaveURL(/\/todo/);
		await page.evaluate(() => frappe.set_route("profile"));
		await expect(page).toHaveURL(/\/user\//);
	});
});
