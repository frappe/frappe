// The ⋯ under an email shows and hides its quoted text.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, type App } from "vue";
import EmailContent from "../EmailContent.vue";

let apps: App[] = [];

// without IntersectionObserver every row counts as near the view
beforeEach(() => vi.stubGlobal("IntersectionObserver", undefined));

afterEach(() => {
	apps.forEach((app) => app.unmount());
	apps = [];
	document.body.innerHTML = "";
	vi.unstubAllGlobals();
});

async function render(content: string) {
	const host = document.createElement("div");
	document.body.appendChild(host);
	const app = createApp({ render: () => h(EmailContent, { content }) });
	app.mount(host);
	apps.push(app);
	await nextTick();
	return host;
}

const REPLY = '<p>Sure</p><p class="reply-to-content"></p><blockquote>On Mon, Ada wrote: Hi</blockquote>';

describe("EmailContent quoted text", () => {
	it("has no toggle when the email quotes nothing", async () => {
		const host = await render("<p>Hello</p>");
		expect(host.querySelector("[data-email-quote-toggle]")).toBeNull();
	});

	it("waits, as the iframe does, until its row nears the view", async () => {
		vi.stubGlobal(
			"IntersectionObserver",
			class {
				observe() {}
				disconnect() {}
			}
		);
		const host = await render(REPLY);
		expect(host.querySelector("[data-email-quote-toggle]")).toBeNull();
	});

	it("starts hidden and flips on each click", async () => {
		const host = await render(REPLY);
		const toggle = host.querySelector<HTMLButtonElement>("[data-email-quote-toggle]")!;
		expect(toggle.getAttribute("aria-expanded")).toBe("false");
		expect(toggle.getAttribute("aria-label")).toBe("Show quoted text");

		toggle.click();
		await nextTick();
		expect(toggle.getAttribute("aria-expanded")).toBe("true");
		expect(toggle.getAttribute("aria-label")).toBe("Hide quoted text");

		toggle.click();
		await nextTick();
		expect(toggle.getAttribute("aria-expanded")).toBe("false");
	});
});
