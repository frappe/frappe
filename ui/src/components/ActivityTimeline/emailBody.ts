/** Class of the block that holds an email's quoted text; EmailContent hides it until the reader asks. */
export const QUOTE_CLASS = "replied-content";

type QuoteKind = {
	selector: string;
	/** `element`: the match is the quote; `marker`: everything after the match is. */
	holds: "element" | "marker";
};

const QUOTE_KINDS: QuoteKind[] = [
	{ selector: "div.gmail_quote", holds: "element" },
	{ selector: "div#appendonsend", holds: "marker" },
	{ selector: "p.reply-to-content", holds: "marker" },
	{ selector: "div.yahoo_quoted", holds: "element" },
];

/** The email's HTML with scripts and `on*` handlers dropped and its quoted text wrapped in a `QUOTE_CLASS` block. */
export function prepareEmailBody(html: string): { html: string; hasQuote: boolean } {
	const doc = new DOMParser().parseFromString(html, "text/html");
	stripActiveContent(doc);
	// the sender's own copy of the class would hide text with no ⋯ to show it
	doc.querySelectorAll(`.${QUOTE_CLASS}`).forEach((el) => el.classList.remove(QUOTE_CLASS));
	const kind = firstQuoteKind(doc);
	let hasQuote = false;
	if (kind) {
		doc.querySelectorAll(kind.selector).forEach((el) => {
			// a quote inside a hidden quote opens with it
			if (el.closest(`.${QUOTE_CLASS}`)) return;
			if (wrapQuote(doc, el, kind)) hasQuote = true;
		});
	}
	return { html: doc.body.innerHTML, hasQuote };
}

// drop scripts + on* handlers at parse time; the sandbox/CSP stay as the runtime backstop
function stripActiveContent(doc: Document) {
	doc.querySelectorAll("script").forEach((el) => el.remove());
	doc.querySelectorAll("*").forEach((el) => {
		for (const attr of [...el.attributes]) {
			if (attr.name.toLowerCase().startsWith("on")) el.removeAttribute(attr.name);
		}
	});
}

// The kind whose first match starts earliest: the reply's own quote, not one quoted inside it.
function firstQuoteKind(doc: Document): QuoteKind | undefined {
	let first: { kind: QuoteKind; el: Element } | undefined;
	for (const kind of QUOTE_KINDS) {
		const el = doc.querySelector(kind.selector);
		if (!el) continue;
		if (!first || el.compareDocumentPosition(first.el) & Node.DOCUMENT_POSITION_FOLLOWING) {
			first = { kind, el };
		}
	}
	return first?.kind;
}

function wrapQuote(doc: Document, quote: Element, kind: QuoteKind): boolean {
	const parent = quote.parentElement;
	if (!parent) return false;

	const wrapper = doc.createElement("div");
	wrapper.classList.add(QUOTE_CLASS);

	if (kind.holds === "element") {
		// drop Gmail's leading <br>, which would leave a blank line above the hidden quote
		const previous = quote.previousElementSibling;
		if (previous?.tagName === "BR") previous.remove();
		parent.replaceChild(wrapper, quote);
		wrapper.append(quote);
		return true;
	}

	// move everything after the marker into the block; nothing after ⇒ leave as-is
	const siblings = Array.from(parent.children);
	const following = siblings.slice(siblings.indexOf(quote) + 1);
	if (following.length === 0) return false;
	wrapper.append(...following);
	parent.replaceChild(wrapper, quote);
	return true;
}
