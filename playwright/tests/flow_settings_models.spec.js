import { test, expect } from "../support";

// Flow's Models tab and provider setup as /flow shows them from @framework/ui. Nothing here
// sends a key to a provider: connect forms are filled, never submitted.
const PROVIDER = "mistral";
const MODEL = "Models spec model";

const has = async (admin, doctype, name) =>
	(await admin.get_list(doctype, ["name"], [["name", "=", name]])).data.length > 0;

async function openFlow(page) {
	await page.goto("/flow");
	// a site with an AI key of its own asks first; rejecting it leads to the provider list
	const notice = page.getByRole("button", { name: "Reject" });
	const ready = page.getByRole("button", { name: "New chat" }).first();
	// the first run shows the provider list beside New chat, so the union can match two
	await expect(notice.or(ready).or(page.getByText("Choose a provider")).first()).toBeVisible();
}

for (const [viewport, size] of [
	["desktop", { width: 1400, height: 960 }],
	["phone", { width: 390, height: 844 }],
]) {
	test.describe(`Flow models settings, ${viewport}`, () => {
		test.describe.configure({ mode: "serial" });
		test.use({ viewport: size, hasTouch: viewport === "phone" });

		test("the first run offers the providers and a key form", async ({ page, admin }) => {
			// other specs on this site may have added a chat model, which ends the first run
			const models = await admin.get_list("Flow Model", ["name"], []);
			test.skip(models.data.length > 0, "a Flow Model exists, so /flow skips its first run");
			await openFlow(page);
			const reject = page.getByRole("button", { name: "Reject" });
			if (await reject.isVisible()) await reject.click();

			await expect(page.getByText("Choose a provider")).toBeVisible();
			await page.getByRole("button", { name: "More providers" }).click();
			await expect(page.getByRole("button", { name: "Custom provider" })).toBeVisible();

			await page.getByRole("button", { name: /^Claude/ }).click();
			await expect(page.getByText("Connect Claude")).toBeVisible();
			await page.getByRole("button", { name: "Back" }).click();
			await expect(page.getByText("Choose a provider")).toBeVisible();
			// a key that names another provider switches to it. Back is checked before a key only:
			// after a switch the first run keeps the form (existing behaviour, not checked here)
			await page.getByRole("button", { name: /^Claude/ }).click();
			await page.locator('input[type="password"]').fill("sk-or-v1-fake");
			await expect(page.getByText("Connect OpenRouter")).toBeVisible();
		});

		test.describe("with a provider and a model", () => {
			const added = [];
			test.beforeAll(async ({ admin }) => {
				if (!(await has(admin, "Flow Provider", PROVIDER))) {
					await admin.insert_doc("Flow Provider", {
						provider: PROVIDER,
						api_key: "fake-key",
						enabled: 1,
					});
					added.unshift(["Flow Provider", PROVIDER]);
				}
				if (!(await has(admin, "Flow Model", MODEL))) {
					await admin.insert_doc("Flow Model", {
						title: MODEL,
						provider: PROVIDER,
						model_id: "mistral/mistral-small-latest",
						enabled: 1,
					});
					added.unshift(["Flow Model", MODEL]);
				}
			});
			test.afterAll(async ({ admin }) => {
				for (const [doctype, name] of added.splice(0))
					await admin.remove_doc(doctype, name, true);
			});

			async function openModels(page) {
				await openFlow(page);
				await page.keyboard.press("Control+Comma");
				await page
					.getByRole("dialog")
					.getByText("Models", { exact: true })
					.first()
					.click();
				const dialog = page.getByRole("dialog");
				await expect(dialog.getByText(MODEL)).toBeVisible();
				return dialog;
			}

			test("a model's switch saves, after a confirm to turn it off", async ({
				page,
				admin,
			}) => {
				const dialog = await openModels(page);
				await expect(dialog.getByText("Mistral", { exact: true })).toBeVisible();
				const enabled = async () =>
					(await admin.get_doc("Flow Model", MODEL)).data.enabled;
				const toggle = dialog.locator(`[aria-label="${MODEL} on"]`);

				await toggle.click();
				await page.getByRole("button", { name: "Turn off", exact: true }).click();
				await expect.poll(enabled).toBe(0);
				await toggle.click();
				await expect.poll(enabled).toBe(1);
			});

			test("a provider's menu and its delete confirm open over the settings", async ({
				page,
				admin,
			}) => {
				const dialog = await openModels(page);
				await dialog.getByRole("button", { name: "Mistral settings" }).click();
				for (const item of ["Change key", "Turn off", "Delete"])
					await expect(page.getByRole("menuitem", { name: item })).toBeVisible();
				await page.getByRole("menuitem", { name: "Delete" }).click();
				const confirm = page
					.getByRole("dialog")
					.filter({ hasText: "Delete this provider?" });
				await expect(confirm).toBeVisible();
				await expect(
					confirm.getByText("“Mistral” and its 1 model will be permanently removed.")
				).toBeVisible();
				await confirm.getByRole("button", { name: "Cancel" }).click();
				await expect(confirm).toHaveCount(0);
				expect(await has(admin, "Flow Provider", PROVIDER)).toBe(true);
			});

			test("connecting a provider lists every provider and asks for a key", async ({
				page,
			}) => {
				const dialog = await openModels(page);
				await dialog.getByRole("button", { name: "Connect provider" }).click();
				await expect(dialog.getByText("Connect a provider")).toBeVisible();
				// a connected provider's tile is ticked and can't be picked again; the tick names it first
				await expect(dialog.getByRole("button", { name: /Mistral/ })).toBeDisabled();
				await dialog.getByRole("button", { name: /^Groq/ }).click();
				await expect(dialog.getByText("Connect Groq")).toBeVisible();
				await expect(dialog.locator('input[type="password"]')).toBeVisible();

				// a phone shows the way back in the dialog's header, named after the section
				const back =
					viewport === "phone"
						? dialog.locator("header").getByRole("button", { name: "Models" })
						: dialog.getByRole("button", { name: "Back" }).first();
				await back.click();
				await expect(dialog.getByText("Connect a provider")).toBeVisible();
				await back.click();
				await expect(dialog.getByText(MODEL)).toBeVisible();
			});
		});
	});
}
