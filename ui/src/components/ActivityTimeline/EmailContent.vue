<template>
	<!-- an iframe is costly to build, so it waits until its row nears the visible feed;
	     the placeholder is the iframe's own size before it loads -->
	<div ref="rootRef" class="w-full">
		<iframe
			v-if="isNear"
			ref="iframeRef"
			:srcdoc="htmlContent"
			title="Email content"
			sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"
			referrerpolicy="no-referrer"
			class="prose-f email-fade block h-10 w-full"
			:style="{ maxHeight: `${MAX_CONTENT_HEIGHT}px`, colorScheme }"
		/>
		<div v-else class="h-10" aria-hidden="true" />
	</div>
</template>
<!-- sandboxed + CSP: scripts and external resources can't load -->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useNearScrollArea } from "./nearScrollArea";
import { applyCssToIframe } from "./emailCss";
import { useKeepReadingPosition } from "./readingPosition";
import { bottomFade, fitFixedWidths, stripEmailColors, useDataTheme } from "./utils";

const props = defineProps<{
	content: string;
}>();

const MAX_CONTENT_HEIGHT = 500; // in px; taller emails scroll inside the iframe, with the bottom edge faded while more remains.

const iframeRef = ref<HTMLIFrameElement | null>(null);
const rootRef = ref<HTMLElement | null>(null);
const isNear = useNearScrollArea(rootRef);
useKeepReadingPosition(rootRef);
const dataTheme = useDataTheme(); // needed for the iframe to inherit the host's theme (dark/light) so the email content matches the rest of the app.
// Read once: a reactive theme in the srcdoc below would reload the iframe on every toggle.
// Later changes go through the watch at the bottom, which sets the attribute in place.
const initialTheme = dataTheme.value;
// The iframe's document is color-scheme: dark in dark mode. A browser paints an iframe
// opaque, with its own canvas colour, when that scheme differs from the iframe element's,
// so the element carries the same scheme and the card shows through.
const colorScheme = computed(() => (dataTheme.value === "dark" ? "dark" : "light"));

// reactive to content: strip inline colors + fold reply quotes into a CSS-only collapse
const processedContent = computed(() => collapseReplyQuotes(stripEmailColors(props.content)));

// gmail → outlook → generic; only the first kind present is collapsed.
const REPLY_QUOTE_SELECTORS = [
	{ selector: "div.gmail_quote", forGmail: true },
	{ selector: "div#appendonsend", forGmail: false },
	{ selector: "p.reply-to-content", forGmail: false },
];

function collapseReplyQuotes(html: string): string {
	const doc = new DOMParser().parseFromString(html, "text/html");
	stripActiveContent(doc);
	fitFixedWidths(doc);
	for (const { selector, forGmail } of REPLY_QUOTE_SELECTORS) {
		if (!doc.querySelector(selector)) continue;
		doc.querySelectorAll(selector).forEach((el) => collapseQuote(doc, el, forGmail));
		break;
	}
	return doc.body.innerHTML;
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

// wrap the quote in .replied-content: a label + checkbox reveal it via pure CSS, no JS
function collapseQuote(doc: Document, quote: Element, forGmail: boolean) {
	const parent = quote.parentElement;
	if (!parent) return;

	const randomId = Math.random().toString(36).substring(2, 7);

	const wrapper = doc.createElement("div");
	wrapper.classList.add("replied-content");

	const collapseLabel = doc.createElement("label");
	collapseLabel.classList.add("collapse");
	collapseLabel.setAttribute("for", randomId);
	collapseLabel.innerHTML = "...";
	wrapper.appendChild(collapseLabel);

	const collapseInput = doc.createElement("input");
	collapseInput.setAttribute("id", randomId);
	collapseInput.setAttribute("class", "replyCollapser");
	collapseInput.setAttribute("type", "checkbox");
	wrapper.appendChild(collapseInput);

	if (forGmail) {
		// drop Gmail's leading <br>; keep the quote minus gmail_quote so it isn't re-detected
		const prevSibling = quote.previousElementSibling;
		if (prevSibling && prevSibling.tagName === "BR") prevSibling.remove();
		const cloned = quote.cloneNode(true) as Element;
		cloned.classList.remove("gmail_quote");
		wrapper.appendChild(cloned);
	} else {
		// move everything after the marker into the hidden block; nothing after ⇒ leave as-is
		const siblings = Array.from(parent.children);
		const following = siblings.slice(siblings.indexOf(quote) + 1);
		if (following.length === 0) return;

		const hidden = doc.createElement("div");
		hidden.append(...following.map((node) => node.cloneNode(true)));
		wrapper.append(hidden);
		following.forEach((node) => node.remove());
	}

	parent.replaceChild(wrapper, quote);
}

// CSP meta: block scripts + external resource loads
const htmlContent = computed(
	() => `
  <!DOCTYPE html>
  <html data-theme="${initialTheme}">
  <head>
    <meta http-equiv="Content-Security-Policy" content="script-src 'none'; object-src 'none';" />
    <base target="_blank" />
    <style>
      /* color-scheme paints the default canvas and text, so the very first frame is
         already the right theme instead of the browser's white until the host CSS lands */
      :root {
        color-scheme: light;
        --bg-surface-gray-3: #ededed;
        --bg-surface-gray-4: #e2e2e2;
      }
      [data-theme='dark'] {
        color-scheme: dark;
        --bg-surface-gray-3: #343434;
        --bg-surface-gray-4: #424242;
      }
      /* the card behind is bg-surface-base; showing it through beats repainting it here */
      html,
      body {
        background: transparent;
      }
      .replied-content .collapse {
        margin: 10px 0 10px 0;
        visibility: visible;
        cursor: pointer;
        display: flex;
        font-size: larger;
        font-weight: 700;
        height: 12px;
        line-height: 0.1;
        background: #e8eaed;
        width: 23px;
        justify-content: center;
        border-radius: 5px;
      }
      .replied-content .collapse:hover {
        background: #dadce0;
      }
      .replied-content .collapse + input {
        display: none;
      }
      .replied-content .collapse + input + div {
        display: none;
      }
      .replied-content .collapse + input:checked + div {
        display: block;
      }
      body {
        margin: 0;
      }
      .email-content {
        /* normalize with the 14px comment body; iframe otherwise falls back to browser defaults */
        font-family: "Inter Variable", InterVar, ui-sans-serif, system-ui, -apple-system,
          "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
        font-size: 14px;
        line-height: 1.6;
        word-break: break-word;
        /* flow-root contains child margins; padding-top adds breathing room that scrolls away */
        display: flow-root;
        padding-top: 12px;
      }
      /* drop leading/trailing margins so the body sits flush to the padding */
      .email-content > :first-child {
        margin-top: 0;
      }
      .email-content > :last-child {
        margin-bottom: 0;
      }

      /* prose rules lines between table rows; most emails use tables for layout, not data */
      .email-content table:is([role="presentation"], [cellpadding], :has(table), table table) > * > tr {
        border-width: 0;
      }
      .email-content :is(:where(img):not(:where([class~='not-prose'], [class~='not-prose'] *))) {
        border-width: 0;
      }
      .email-content :where(img):not(:where([class~='not-prose'], [class~='not-prose'] *)) {
        margin: 0;
      }
      .email-content :where(blockquote p:first-of-type):not(:where([class~='not-prose'], [class~='not-prose'] *))::before {
        content: none;
      }
      .email-content :where(blockquote p:last-of-type):not(:where([class~='not-prose'], [class~='not-prose'] *))::after {
        content: none;
      }
    </style>
  </head>
  <body>
    <div class="email-content prose-f">${processedContent.value}</div>
  </body>
  </html>
  `
);

watch(iframeRef, (iframe) => {
	if (iframe) {
		iframe.onload = () => {
			const emailContent = iframe.contentWindow?.document.querySelector(".email-content");
			if (!emailContent) return;

			const parent = emailContent.closest("html");
			if (!parent) return;
			parent.setAttribute("data-theme", dataTheme.value);

			// fade the bottom edge only while there's more email below it
			const syncMask = () => iframe.style.setProperty("--fade", bottomFade(parent));

			// measure content → set iframe height; max-height caps it, so the rest scrolls
			const syncHeight = () => {
				iframe.style.height = `${parent.offsetHeight + 1}px`;
				syncMask();
			};

			iframe.contentWindow?.addEventListener("scroll", syncMask, { passive: true });

			// the host CSS an email can use; fonts and other-origin sheets load async, so re-measure after
			applyCssToIframe(iframe, syncHeight);

			// note: helpdesk's per-content font class (Arabic → system-ui) dropped; re-add if needed

			syncHeight();
			// read after the first layout, which starts the font loads
			iframe.contentDocument?.fonts?.ready.then(syncHeight);

			// re-dispatch pointerdown so outside-click popovers fire (iframe clicks don't bubble)
			iframe.contentDocument?.addEventListener("pointerdown", () => {
				document.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
			});

			// Re-dispatch keystrokes so app keyboard shortcuts work while the iframe has focus
			iframe.contentDocument?.addEventListener("keydown", (e) => {
				document.dispatchEvent(
					new KeyboardEvent("keydown", {
						key: e.key,
						code: e.code,
						ctrlKey: e.ctrlKey,
						metaKey: e.metaKey,
						shiftKey: e.shiftKey,
						altKey: e.altKey,
						bubbles: true,
					})
				);
			});

			const replyCollapsers = emailContent.querySelectorAll(".replyCollapser");
			if (replyCollapsers.length) {
				replyCollapsers.forEach((replyCollapser) => {
					replyCollapser.addEventListener("change", syncHeight);
				});
			}
		};
	}
});

watch(dataTheme, (theme) => {
	const html = iframeRef.value?.contentDocument?.documentElement;
	if (html) html.setAttribute("data-theme", theme);
});
</script>

<style scoped>
/* at 0px the stop sits on the edge, so the mask is simply opaque */
.email-fade {
	mask-image: linear-gradient(to bottom, #000 calc(100% - var(--fade, 0px)), transparent);
}
</style>
