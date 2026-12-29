<template>
	<div
		class="print-format-main"
		data-theme="light"
		:style="rootStyles"
		:class="{
			'print-format-doc': !!store.preview_doc.value,
			'show-label-colon': !!print_format.show_label_colon,
			'pfb-has-background': !!background,
		}"
		@mousemove="on_mousemove"
		@mouseleave="insert_at = null"
		@wheel.passive="insert_at = null"
	>
		<component :is="'style'" v-if="color_css">{{ color_css }}</component>
		<component :is="'style'" v-if="user_css">{{ user_css }}</component>
		<div v-if="background" class="pfb-page-background" :style="background_style"></div>
		<div v-if="!page_number_hidden" class="pfb-page-num" :style="page_number_style">
			{{ __("1 of N") }}
		</div>

		<!-- One header area: the letterhead and the header fields zone read as a single
		     region. The fields wrapper carries the body font (letterhead stays unstyled),
		     and the empty header drop-zone only surfaces while a drag is in progress. -->
		<div class="pfb-header-area" :class="{ 'pfb-header-area--selected': header_selected }">
			<LetterHeadZoneEditor zone="header" />
			<div
				class="pfb-header-fields"
				:class="{ 'pfb-header-fields--empty': header_is_empty }"
				:style="bodyStyles"
			>
				<PrintFormatSection :section="layout.header" :is_header="true" zone="header" />
			</div>
		</div>

		<!-- Body wrapper: font size/family applied here so letterhead zones are unaffected -->
		<div class="pfb-body" :style="bodyStyles">
			<draggable
				class="sections-container"
				v-model="layout.sections"
				group="sections"
				:animation="200"
				item-key="id"
				handle=".section-drag-handle"
				filter=".section-columns, .column, .field"
				v-bind="DRAG_OPTIONS"
				@start="setDragging(true)"
				@end="setDragging(false)"
				@add="on_section_add"
			>
				<template #item="{ element, index }">
					<div class="section-with-insert">
						<SectionInsert
							v-bind="insert_props(index)"
							@insert="add_section_at(index)"
						/>
						<PrintFormatSection :section="element" />
					</div>
				</template>
				<template #footer>
					<SectionInsert
						v-if="layout.sections && layout.sections.length"
						v-bind="insert_props(layout.sections.length)"
						@insert="add_section_at(layout.sections.length)"
					/>
				</template>
			</draggable>

			<button
				v-if="!layout.sections || !layout.sections.length"
				class="body-empty"
				@click="add_section_at(0)"
			>
				<span class="body-empty-icon" v-html="frappe.utils.icon('plus', 'md')"></span>
				<span class="body-empty-title">{{ __("Add a section") }}</span>
				<span class="body-empty-hint">
					{{ __("Sections hold the columns and fields of your document.") }}
				</span>
			</button>

			<PrintFormatSection :section="layout.footer" :is_header="true" zone="footer" />
		</div>

		<LetterHeadZoneEditor v-if="letterhead" zone="footer" />
	</div>
</template>

<script setup>
import draggable from "vuedraggable";
import LetterHeadZoneEditor from "../letterhead/LetterHeadZoneEditor.vue";
import PrintFormatSection from "./PrintFormatSection.vue";
import SectionInsert from "./SectionInsert.vue";
import { useSectionInsert } from "../../composables/useSectionInsert";
import { new_section } from "../../layout";
import { DRAG_OPTIONS, setDragging, field_uid } from "../../utils";
import { computed, inject, watch, nextTick, onMounted, onUnmounted, ref } from "vue";

let store = inject("$store");
let { layout, letterhead, print_format } = store;

// one definition of "the header holds no fields" — the tree and the canvas
// both key off it, so a deleted field (kept in the DOM as a tombstone) can't
// make them disagree
let header_is_empty = computed(
	() =>
		!(layout.value.header?.columns || []).some((c) => (c.fields || []).some((f) => !f.remove))
);
let header_selected = computed(() => store.selected_sections.value.includes(layout.value.header));

let page_mm = ref([210, 297]);

let background = computed(() => layout.value.background?.image && layout.value.background);
let background_style = computed(() => {
	const [page_w, page_h] = page_mm.value;
	return {
		backgroundImage: `url("${background.value.image.replaceAll('"', "%22")}")`,
		backgroundSize: `${page_w}mm ${page_h}mm`,
		opacity: (background.value.opacity ?? 100) / 100,
	};
});

let page_size_seq = 0;
function load_page_size() {
	const seq = ++page_size_seq;
	frappe
		.call("frappe.utils.print_format_generator.get_page_size_mm", {
			page: layout.value.page || null,
		})
		.then((r) => seq === page_size_seq && r.message && (page_mm.value = r.message));
}
onMounted(load_page_size);
watch(inject("print_settings_rev", ref(0)), load_page_size);
watch(() => JSON.stringify(layout.value.page || null), load_page_size);

const CUSTOM_CSS_ID = "pfb-letterhead-custom-css";
watch(
	letterhead,
	(lh) => {
		let el = document.getElementById(CUSTOM_CSS_ID);
		const css = lh?.custom_css;
		if (!css) {
			el?.remove();
			return;
		}
		if (!el) {
			el = document.createElement("style");
			el.id = CUSTOM_CSS_ID;
			document.head.appendChild(el);
		}
		el.textContent = scope_css(css, ".print-format-main");
	},
	{ immediate: true, deep: true }
);
onUnmounted(() => document.getElementById(CUSTOM_CSS_ID)?.remove());

watch(
	() => store.scroll_target.value,
	(target) => {
		if (!target) return;
		nextTick(() => {
			// a field carries a fieldtype; a section carries columns — a field
			// scrolls to its own node so the exact row lands on screen, not just
			// the section it lives in
			if (target.columns) {
				const el = document.querySelector(`[data-section-uid="${field_uid(target)}"]`);
				el?.scrollIntoView({ behavior: "smooth", block: "start" });
			} else {
				const el = document.querySelector(`[data-field-uid="${field_uid(target)}"]`);
				el?.scrollIntoView({ behavior: "smooth", block: "nearest" });
			}
			store.scroll_target.value = null;
		});
	}
);

const { insert_at, insert_props, on_mousemove } = useSectionInsert(store);

function add_section_at(index) {
	insert_at.value = null;
	layout.value.sections.splice(index, 0, new_section(index));
}

function on_section_add(evt) {
	const { newIndex, from } = evt;
	const section = layout.value.sections[newIndex];
	if (!newIndex && from.matches(".pfb-section-blocks")) delete section.margin;
	// If a page-break placeholder was dropped, convert it: remove the placeholder
	// and toggle page_break on the section that now precedes it.
	if (section && !section.page_break) store.select_section(section);
	if (section && section.page_break && section.columns.every((c) => !c.fields.length)) {
		layout.value.sections.splice(newIndex, 1);
		const prev = layout.value.sections[newIndex - 1];
		if (prev) {
			prev.page_break = !prev.page_break;
		} else {
			frappe.show_alert(
				{ message: __("Page break must follow a section"), indicator: "orange" },
				3
			);
		}
	}
}

let rootStyles = computed(() => {
	let {
		margin_top = 0,
		margin_bottom = 0,
		margin_left = 0,
		margin_right = 0,
	} = print_format.value;
	const [page_w, page_h] = page_mm.value;
	return {
		padding: `${margin_top}mm ${margin_right}mm ${margin_bottom}mm ${margin_left}mm`,
		width: `${page_w}mm`,
		minHeight: `${page_h}mm`,
		"--pfb-cell-bg": background.value ? "transparent" : undefined,
	};
});

let bodyStyles = computed(() => {
	const { font_size, font } = print_format.value;
	const styles = {};
	styles.fontSize = `${parseFloat(font_size) || 14}px`;
	if (font) styles.fontFamily = `'${font}', sans-serif`;
	return styles;
});

// The format's custom CSS applies to the whole document in the printed PDF;
// on the canvas that document is this component, so every selector is scoped
// to it before the style hits the desk DOM
let user_css = computed(() => scope_css(print_format.value.css, ".print-format-main"));

function scope_css(css, scope) {
	if (!(css || "").trim()) return "";
	const style = document.createElement("style");
	style.media = "not all";
	style.textContent = css;
	document.head.appendChild(style);
	const prefix_rule = (rule) => {
		if (rule.type === CSSRule.MEDIA_RULE || rule.type === CSSRule.SUPPORTS_RULE) {
			const inner = [...rule.cssRules].map(prefix_rule).join("\n");
			const head = rule.cssText.slice(0, rule.cssText.indexOf("{"));
			return `${head}{\n${inner}\n}`;
		}
		if (rule.selectorText) {
			const scoped = rule.selectorText
				.split(",")
				.map((sel) => {
					sel = sel.trim();
					const rootless = sel.replace(/^(html|body)(?![\w-])\s*/i, "");
					return rootless ? `${scope} ${rootless}` : scope;
				})
				.join(", ");
			return rule.cssText.replace(rule.selectorText, scoped);
		}
		return rule.cssText;
	};
	try {
		return [...(style.sheet?.cssRules || [])].map(prefix_rule).join("\n");
	} finally {
		style.remove();
	}
}

// Same scoped colour rules the server appends after the shared stylesheet;
// rendered as a style element inside the component so it dies with the DOM
let color_css = computed(() => {
	const { label_color, value_color } = print_format.value;
	let css = "";
	if (label_color) {
		css += `.print-format-doc .field .label,
.print-format-doc .field.left-right .label,
.print-format-doc .field.field-inline .label { color: ${label_color}; }\n`;
	}
	if (value_color) {
		css += `.print-format-doc .field .value,
.print-format-doc .field.left-right .value,
.print-format-doc .field.field-inline .value { color: ${value_color}; }
.print-format-doc .field .value a,
.print-format-doc .field .value pre,
.print-format-doc .field .value code { color: inherit; }\n`;
	}
	return css;
});

let page_number = computed(() => print_format.value.page_number || "Hide");
let page_number_hidden = computed(() => page_number.value.includes("Hide"));

let page_number_style = computed(() => {
	const pn = page_number.value;
	const { margin_top, margin_bottom, margin_left, margin_right } = print_format.value;
	const style = { position: "absolute" };
	if (pn.includes("Top")) {
		style.top = margin_top / 2 + "mm";
		style.transform = "translateY(-50%)";
	}
	if (pn.includes("Bottom")) {
		style.bottom = margin_bottom / 2 + "mm";
		style.transform = "translateY(50%)";
	}
	if (pn.includes("Left")) style.left = margin_left + "mm";
	if (pn.includes("Right")) style.right = margin_right + "mm";
	if (pn.includes("Center")) {
		style.left = "50%";
		style.transform = (style.transform || "") + " translateX(-50%)";
	}
	return style;
});
</script>

<style scoped>
.pfb-page-num {
	font-size: var(--text-xs);
	color: var(--text-muted);
	background: var(--fg-color);
	border: 1px solid var(--border-color);
	border-radius: var(--radius);
	padding: var(--padding-xs) var(--padding-sm);
	line-height: 1.4;
	white-space: nowrap;
}

.pfb-has-background :deep(.print-format-section) {
	background-color: transparent;
}

.pfb-page-background {
	position: absolute;
	inset: 0;
	z-index: -1;
	pointer-events: none;
	background-position: center top;
	background-repeat: no-repeat;
}

.print-format-main {
	--fg-color: var(--surface-base);
	--subtle-accent: var(--surface-gray-1);
	--bg-light-gray: var(--surface-gray-2);
	--text-color: var(--ink-gray-8);
	--text-muted: var(--ink-gray-6);
	--border-color: var(--outline-gray-1);
	--heading-color: var(--ink-gray-9);
	color: var(--text-muted);
	position: relative;
	isolation: isolate;
	margin-right: auto;
	margin-left: auto;
	background-color: white;
	box-shadow: var(--shadow-lg);
}

:where([dir="rtl"] .print-format-main)
	:deep(:where(.label-text, .section-label, .column-header, .value, .column-value, .cell-line, .pfb-repeater-cell)),
:where([dir="rtl"] .print-format-main)
	:deep(:where(.value, .column-value, .cell-line) :where(p, div, li, h1, h2, h3, h4, h5, h6)) {
	unicode-bidi: plaintext;
	text-align: match-parent;
}

.sections-container {
	margin-bottom: 1rem;
}

/* ── Empty-body call to action ────────────────────────────── */
.body-empty {
	display: flex;
	flex-direction: column;
	align-items: center;
	gap: 4px;
	width: 100%;
	padding: 2rem 1rem;
	border: 1px dashed var(--gray-300);
	border-radius: var(--radius);
	background: var(--surface-gray-1);
	color: var(--text-muted);
	cursor: pointer;
	transition: border-color 0.15s ease, background 0.15s ease, color 0.15s ease;
}

.body-empty:hover {
	border-color: var(--gray-500);
	background: var(--surface-gray-2);
	color: var(--text-color);
}

.body-empty-icon {
	display: flex;
	align-items: center;
	justify-content: center;
	width: 28px;
	height: 28px;
	margin-bottom: 2px;
	border-radius: 50%;
	background: var(--surface-gray-3);
	color: var(--gray-700);
}

.body-empty-title {
	font-size: var(--text-md);
	font-weight: var(--weight-medium);
}

.body-empty-hint {
	font-size: var(--text-sm);
}

.section-with-insert {
	display: flex;
	flex-direction: column;
}
</style>
