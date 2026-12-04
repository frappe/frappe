import { test, expect } from "../support";

// `.timeline-items` also matches the action bar above the feed
const timeline = ".form-footer .timeline-items:not(.timeline-actions)";

for (const [label, viewport] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Form timeline tags (${label})`, () => {
		test.use({ viewport });

		test("shows one plain row per tag change, live", async ({ page, api }) => {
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

			// give realtime 10s to deliver the rows, then hand only the missing ones to the
			// listener: no hang without realtime, no second copy with it
			await page.evaluate(
				async ({ docs, docname }) => {
					const missing = () => {
						const logs = frappe.model.docinfo.ToDo?.[docname]?.tag_logs || [];
						return docs.filter((doc) => !logs.some((log) => log.name === doc.name));
					};
					for (let i = 0; i < 50 && missing().length; i++) {
						await new Promise((resolve) => setTimeout(resolve, 200));
					}
					const [listener] = frappe.realtime.socket.listeners("docinfo_update");
					missing().forEach((doc) => listener({ doc, key: "tag_logs", action: "add" }));
				},
				{ docs: added, docname: todo.name }
			);

			const row = (text) => feed.locator(".timeline-content", { hasText: text });
			await expect(row(`added tag ${plain}`)).toHaveCount(1, { timeout: 30000 });
			await expect(row(`removed tag ${red}`)).toHaveCount(1);
			await expect(row(`added tag ${red}`)).toHaveCount(1);
		});

		test("orders tag rows around a comment", async ({ page, api }) => {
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
