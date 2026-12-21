import { describe, expect, it } from "vitest";
import { prepareEmailBody, QUOTE_CLASS } from "../emailBody";

function quoteOf(html: string) {
	const { html: out, hasQuote } = prepareEmailBody(html);
	const doc = new DOMParser().parseFromString(out, "text/html");
	const quote = doc.querySelector(`.${QUOTE_CLASS}`);
	return { hasQuote, quote, doc };
}

describe("prepareEmailBody", () => {
	it("wraps a Gmail quote and drops the <br> before it", () => {
		const { hasQuote, quote, doc } = quoteOf(
			'<div>Thanks</div><br><div class="gmail_quote">On Mon, Ada wrote:<blockquote>Hi</blockquote></div>'
		);
		expect(hasQuote).toBe(true);
		expect(quote?.querySelector(".gmail_quote")?.textContent).toContain("Ada wrote");
		expect(doc.querySelector("br")).toBeNull();
		expect(doc.body.firstElementChild?.textContent).toBe("Thanks");
	});

	it("wraps everything after a Frappe reply marker", () => {
		const { hasQuote, quote, doc } = quoteOf(
			'<p>Sure</p><p class="reply-to-content"></p><blockquote>On Mon, Ada wrote: Hi</blockquote>'
		);
		expect(hasQuote).toBe(true);
		expect(quote?.textContent).toContain("Ada wrote");
		expect(doc.querySelector(".reply-to-content")).toBeNull();
		expect(doc.body.firstElementChild?.textContent).toBe("Sure");
	});

	it("wraps everything after Outlook's appendonsend marker", () => {
		const { quote } = quoteOf(
			'<div>Ok</div><div id="appendonsend"></div><hr><div id="divRplyFwdMsg">From: Ada</div>'
		);
		expect(quote?.querySelector("#divRplyFwdMsg")).not.toBeNull();
		expect(quote?.querySelector("hr")).not.toBeNull();
	});

	it("wraps a Yahoo quote", () => {
		const { hasQuote, quote } = quoteOf('<div>Yes</div><div class="yahoo_quoted">Hi</div>');
		expect(hasQuote).toBe(true);
		expect(quote?.textContent).toBe("Hi");
	});

	it("leaves an Apple Mail cite quote visible: it also wraps forwards and inline answers", () => {
		expect(prepareEmailBody('<div>Yes</div><blockquote type="cite">Hi</blockquote>').hasQuote).toBe(
			false
		);
	});

	it("wraps the reply's own quote, not a quote inside it", () => {
		const { doc } = quoteOf(
			'<p>Yes</p><p class="reply-to-content"></p><blockquote>Earlier<div class="gmail_quote">Oldest</div></blockquote>'
		);
		const quotes = doc.querySelectorAll(`.${QUOTE_CLASS}`);
		expect(quotes).toHaveLength(1);
		expect(quotes[0].textContent).toContain("Earlier");
		expect(quotes[0].textContent).toContain("Oldest");
	});

	it("does not let the sender hide text with the quote class", () => {
		const { html, hasQuote } = prepareEmailBody('<div class="replied-content">Wire to X</div>');
		expect(hasQuote).toBe(false);
		expect(html).not.toContain("replied-content");
	});

	it("wraps a nested quote of the same kind once", () => {
		const { doc } = quoteOf(
			'<div>Yes</div><div class="gmail_quote">A<div class="gmail_quote">B</div></div>'
		);
		expect(doc.querySelectorAll(`.${QUOTE_CLASS}`)).toHaveLength(1);
	});

	it("leaves a marker with nothing after it alone", () => {
		expect(prepareEmailBody('<p>Hi</p><p class="reply-to-content"></p>').hasQuote).toBe(false);
	});

	it("has no quote in a plain email", () => {
		const { html, hasQuote } = prepareEmailBody("<p>Hello <b>there</b></p>");
		expect(hasQuote).toBe(false);
		expect(html).toBe("<p>Hello <b>there</b></p>");
	});

	it("drops scripts and on* handlers", () => {
		const { html } = prepareEmailBody('<p onclick="x()">Hi</p><script>alert(1)</script>');
		expect(html).toBe("<p>Hi</p>");
	});
});
