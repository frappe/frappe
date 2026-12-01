import { test, expect } from "../support";

// `.timeline-items` also matches the action bar above the feed
const timeline = ".form-footer .timeline-items:not(.timeline-actions)";

for (const [label, viewport] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Form timeline tags (${label})`, () => {
		test.use({ viewport });

		test("shows added and removed tags as plain text in one row, live", async ({
			page,
			api,
		}) => {
			const suffix = `${label}-${Date.now()}`;
			const red = `Red ${suffix}`;
			const plain = `Plain ${suffix}`;
			const todo = await api.insert_doc("ToDo", { description: `Tag timeline ${suffix}` });
			await api.call("frappe.desk.doctype.tag.tag.update_document_tags", {
				doctype: "ToDo",
				docname: todo.name,
				app: "frappe",
				added: [{ name: red, color: "Red" }],
			});

			await page.goto(`/desk/todo/${todo.name}`);
			const feed = page.locator(timeline);
			await expect(feed).toContainText(`added tag ${red}`);
			await expect(feed.locator(".timeline-content .indicator")).toHaveCount(0);

			const tag_comments = async () =>
				(
					await api.get_list(
						"Comment",
						["*"],
						[
							["reference_name", "=", todo.name],
							["comment_type", "in", ["Tag", "Tag Removed"]],
						]
					)
				).data;
			const before = new Set((await tag_comments()).map((c) => c.name));
			await api.call("frappe.desk.doctype.tag.tag.update_document_tags", {
				doctype: "ToDo",
				docname: todo.name,
				app: "frappe",
				added: [{ name: plain }],
				removed: [red],
			});
			const added = (await tag_comments()).filter((c) => !before.has(c.name));
			expect(added).toHaveLength(2);

			// hand the rows to the form's docinfo_update listener as the socket would,
			// so the check does not hang on the realtime server being reachable
			await page.evaluate((docs) => {
				const [listener] = frappe.realtime.socket.listeners("docinfo_update");
				docs.forEach((doc) => listener({ doc, key: "tag_logs", action: "add" }));
			}, added);

			// all three changes are by one user within minutes, so they fold into one row
			await expect(feed).toContainText(`added tags ${red}, ${plain} & removed tag ${red}`, {
				timeout: 30000,
			});
			await expect(feed.locator(".timeline-content", { hasText: red })).toHaveCount(1);
		});

		test("does not fold tag changes across a comment", async ({ page, api }) => {
			const suffix = `${label}-${Date.now()}`;
			const todo = await api.insert_doc("ToDo", { description: `Tag order ${suffix}` });
			const tag = (name) =>
				api.call("frappe.desk.doctype.tag.tag.update_document_tags", {
					doctype: "ToDo",
					docname: todo.name,
					app: "frappe",
					added: [{ name }],
				});
			await tag(`First ${suffix}`);
			await api.insert_doc("Comment", {
				comment_type: "Comment",
				reference_doctype: "ToDo",
				reference_name: todo.name,
				content: `Between ${suffix}`,
			});
			await tag(`Second ${suffix}`);

			await page.goto(`/desk/todo/${todo.name}`);
			const rows = page.locator(timeline).locator(".timeline-content", {
				hasText: "added tag",
			});
			await expect(rows).toHaveCount(2);
			await expect(rows.nth(0)).toContainText(`added tag Second ${suffix}`);
			await expect(rows.nth(1)).toContainText(`added tag First ${suffix}`);
		});
	});
}
