import { test, expect } from "../support";

test.describe("Msgprint", () => {
	test.beforeEach(async ({ page, desk }) => {
		await page.goto("/app");
		await desk.ready();
	});

<<<<<<< HEAD
=======
	test("preserves special characters in server errors", async ({ page }) => {
		await page.evaluate(() => {
			const responseText = JSON.stringify({
				exc: JSON.stringify(["Traceback\nValueError: Expected <name> & address"]),
				_exc_source: "Contacts <classic>",
			});
			frappe.request.report_error({ responseText }, {});
		});

		const dialog = page.locator(".msgprint-dialog:visible");
		await expect(dialog).toContainText("ValueError: Expected <name> & address");
		await expect(dialog).toContainText("Possible source of error: Contacts <classic>");
	});

	test("keeps an open message when the response carries only toasts", async ({ page }) => {
		await page.evaluate(() => {
			frappe.msgprint({ message: "client message", title: "client title" });
			frappe.request.cleanup(
				{},
				{
					_server_messages: JSON.stringify([
						JSON.stringify({ message: "Saved", alert: 1 }),
					]),
				}
			);
		});
		await expect(page.locator(".msgprint-dialog")).toBeVisible();
		await expect(page.locator(".msgprint")).toContainText("client message");
	});

	test("clears an open message before showing a server message", async ({ page }) => {
		await page.evaluate(() => {
			frappe.msgprint({ message: "client message", title: "client title" });
			frappe.request.cleanup(
				{},
				{
					_server_messages: JSON.stringify([
						JSON.stringify({ message: "server message" }),
					]),
				}
			);
		});
		await expect(page.locator(".msgprint")).toContainText("server message");
		await expect(page.locator(".msgprint")).not.toContainText("client message");
	});

>>>>>>> 920b3b2 (fix: preserve special characters in the Server Error dialog)
	test("keeps the primary action of an earlier message in the same response", async ({
		page,
	}) => {
		await page.evaluate(() => {
			frappe.request.cleanup(
				{},
				{
					_server_messages: JSON.stringify([
						JSON.stringify({
							message: "Newly created user has no roles enabled.",
							primary_action: { label: "Add Roles" },
						}),
						JSON.stringify({ message: "Welcome email sent" }),
					]),
				}
			);
		});
		await expect(
			page.locator(".msgprint-dialog").getByRole("button", { name: "Add Roles" })
		).toBeVisible();
	});
});
