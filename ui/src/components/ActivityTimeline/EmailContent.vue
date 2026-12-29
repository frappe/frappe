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
		<Button
			v-if="isNear && body.hasQuote"
			class="mt-2"
			variant="ghost"
			icon="lucide-ellipsis"
			:label="showQuote ? __('Hide quoted text') : __('Show quoted text')"
			:tooltip="showQuote ? __('Hide quoted text') : __('Show quoted text')"
			:aria-expanded="showQuote"
			data-email-quote-toggle
			@click="toggleQuote"
		/>
	</div>
</template>
<!-- sandboxed + CSP: scripts and external resources can't load -->
<script setup lang="ts">
import { Button } from "frappe-ui";
import { computed, ref, watch } from "vue";
import { translate as __ } from "../../utils/translate";
import { useNearScrollArea } from "./nearScrollArea";
import { applyCssToIframe } from "./emailCss";
import { prepareEmailBody, QUOTE_CLASS } from "./emailBody";
import { useKeepReadingPosition } from "./readingPosition";
import { bottomFade, stripEmailColors, useDataTheme } from "./utils";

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

// reactive to content: strip inline colors + wrap reply quotes in a block hidden until asked
const body = computed(() => prepareEmailBody(stripEmailColors(props.content)));
const showQuote = ref(false);
const quoteState = computed(() => (showQuote.value ? "shown" : "hidden"));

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
      /* the quote stays out until the ⋯ under the email shows it */
      html:not([data-quote="shown"]) .${QUOTE_CLASS} {
        display: none;
      }
      /* stands in for the blank line Gmail puts above its quote, dropped while it was hidden */
      .${QUOTE_CLASS} {
        margin-top: 1em;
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
    <div class="email-content prose-f">${body.value.html}</div>
  </body>
  </html>
  `
);

// fade the bottom edge only while there's more email below it
function syncMask() {
	const iframe = iframeRef.value;
	const html = iframe?.contentDocument?.documentElement;
	if (iframe && html) iframe.style.setProperty("--fade", bottomFade(html));
}

// measure content → set iframe height; max-height caps it, so the rest scrolls
function syncHeight() {
	const iframe = iframeRef.value;
	const html = iframe?.contentDocument?.documentElement;
	if (!iframe || !html) return;
	iframe.style.height = `${html.offsetHeight + 1}px`;
	syncMask();
}

// set in place, as the theme is: a reactive srcdoc would reload the iframe
function toggleQuote() {
	showQuote.value = !showQuote.value;
	const doc = iframeRef.value?.contentDocument;
	doc?.documentElement.setAttribute("data-quote", quoteState.value);
	syncHeight();
	if (showQuote.value) scrollToQuote(doc);
}

// a long email caps the iframe, so a quote opened below the visible part scrolls into it
function scrollToQuote(doc?: Document | null) {
	const quote = doc?.querySelector(`.${QUOTE_CLASS}`);
	const view = doc?.defaultView;
	if (!quote || !view) return;
	// from the viewport, so a quote inside a table or positioned block measures right
	const top = quote.getBoundingClientRect().top;
	if (top < view.innerHeight) return;
	view.scrollBy({ top: top - 24, behavior: "smooth" });
}

watch(iframeRef, (iframe) => {
	if (iframe) {
		iframe.onload = () => {
			const emailContent = iframe.contentWindow?.document.querySelector(".email-content");
			if (!emailContent) return;

			const parent = emailContent.closest("html");
			if (!parent) return;
			parent.setAttribute("data-theme", dataTheme.value);
			parent.setAttribute("data-quote", quoteState.value);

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
