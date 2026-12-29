<template>
	<div
		class="flex flex-col"
		:class="{ 'border border-outline-gray-1 border-outline-elevation-2 rounded-6': hasTabs }"
	>
		<FormLayoutTabs
			:model-value="active?.identity"
			@update:model-value="select"
			:tabs="visibleTabs"
			:class="[
				hasTabs ? TAB_STRIP : `[&_[role='tablist']]:hidden`,
				`[&_[role='tabpanel']]:overflow-visible !overflow-visible`,
			]"
		>
			<template v-if="$slots['tab-label']" #tab-label="{ tab }">
				<slot name="tab-label" :label="tab.label" :unlabelled="tab.unlabelled" />
			</template>
			<template #tab-suffix="{ tab }">
				<span
					v-if="markedTabs.has(tab.value)"
					class="size-1.5 shrink-0 rounded-full bg-surface-red-6"
					aria-hidden="true"
				/>
			</template>
			<template #tab-panel="{ tab }">
				<div :ref="untabPanel" class="sections" :class="{ 'my-4 sm:my-5': hasTabs }">
					<template
						v-for="(section, index) in tab.sections"
						:key="sectionKey(tab, section, index)"
					>
						<FormLayoutSection
							:section="section"
							:open="sectionOpen(tab, section, index)"
							@update:open="openSection(sectionKey(tab, section, index), $event)"
						/>
					</template>
				</div>
			</template>
		</FormLayoutTabs>
	</div>
</template>

<script setup lang="ts">
import { computed, inject, provide, toRef, watch } from "vue";
import type { ComponentPublicInstance } from "vue";
import FormLayoutSection from "./FormLayoutSection.vue";
import FormLayoutTabs from "./FormLayoutTabs.vue";
import { useFieldTypes } from "./useFieldTypes";
import { applyTabOverride, resolveLayout } from "./resolveLayout";
import { identifyTabs, tabStripLabel } from "./tabIdentity";
import { NO_VALUE, layoutFields } from "./newRowValues";
import { translate } from "../../utils/translate";
import { FieldErrorsKey, FieldLabelKey, markedFieldnames } from "../Fields/types";
import {
	AutofocusKey,
	CommitKey,
	DocKey,
	HasTabsKey,
	LabelContextKey,
	ParentDocKey,
	ResolveFieldKey,
	UpdateKey,
} from "./types";
import { warnMissingCommit } from "./warnMissingCommit";
import type { FormLayoutProps, Section } from "./types";

const props = defineProps<FormLayoutProps>();

// The document channel is `v-model:doc` alone: a consumer that wants "react to
// any change" uses `watch(doc, …)`, and per-field actions/side-effects are baked
// into the layout via `field.ui.on`. The strip has two channels of its own —
// `v-model:tab` below, and `update:activeTab` at the foot of this block.
const doc = defineModel<Record<string, any>>("doc", { required: true });

// The identity of the tab actually **shown**, announced whenever it changes and
// once on mount. `tab` above is the reader's *intent* and only the reader writes
// it; this is the resolution, which a `depends_on` moves without touching the
// intent — so a host that has to know where the reader ended up cannot get it
// from the model, and re-deriving it host-side would put one rule in two repos.
const emit = defineEmits<{ "update:activeTab": [identity: string] }>();

// The tab the reader last *chose*, by identity — an intent, not a position, and
// the only piece of strip state there is. It falls back to an internal ref, so a
// host that doesn't care (the dialogs, the stories) binds nothing; a host that
// wants the reader's place to outlive this component being rebuilt — as the
// Record page does on every save — holds the ref itself.
const desired = defineModel<string>("tab", { default: "" });

// The sections the reader opened or shut, keyed by tab identity and section name or index;
// held by a host on the terms of `tab`, so the reader's sections outlive a rebuild.
const sections = defineModel<Record<string, boolean>>("sections", { default: () => ({}) });

// Enclosing doc when this form is a child-row dialog, so `eval:parent.x` resolves
// against the parent. Absent at top level → `parent` falls back to `doc`.
const parentDoc = inject(ParentDocKey, null);

// Re-resolves conditional visibility/mandatory/read-only as the user edits.
const resolvedLayout = computed(() =>
	resolveLayout(props.layout, doc.value, parentDoc?.value ?? doc.value)
);

const visibleTabs = computed(() => {
	// Identity is resolved over the *whole* layout, before the override and before
	// the label fallback, all three deliberately. Resolving it over the visible
	// subset would make the positional fallback shift when a `depends_on`
	// neighbour hides — the very bug identity exists to kill — resolving it after
	// the fallback would collapse every unlabelled tab onto "details", and
	// resolving it after a relabel would move the address a script wrote.
	// The override lands after `resolveLayout` baked the `depends_on`, which is
	// what lets it lift one.
	const tabs = identifyTabs(resolvedLayout.value)
		.map((tab) => ({ ...tab, ...applyTabOverride(tab) }))
		.filter((tab) => !tab.hidden);
	const multipleTabs = tabs.length > 1;
	return tabs.map((tab) => ({
		...tab,
		value: tab.identity,
		unlabelled: !tab.label,
		label: tabStripLabel(tab.label && translate(tab.label, [], props.doctype), multipleTabs),
		sections: tab.sections.filter((section) => !section.hidden),
	}));
});

const errors = inject(FieldErrorsKey, null);

// A hidden field draws no error, so it marks no tab.
const markedTabs = computed(() => {
	const marked = markedFieldnames(errors?.value ?? {});
	if (!marked.size) return new Set<string>();
	return new Set(
		visibleTabs.value
			.filter((tab) =>
				tab.sections.some((section) =>
					section.columns.some((column) =>
						column.fields.some((field) => !field.hidden && marked.has(field.fieldname))
					)
				)
			)
			.map((tab) => tab.identity)
	);
});

// Which tab is *shown* is derived, never stored: it is `desired` looked up in the
// tabs visible right now, falling back to the first. So a `depends_on` tab that
// disappears cannot strand the reader on a blank form — no clamp is needed —
// and one that comes back brings the reader with it, because a miss leaves
// `desired` alone. Nothing writes state in response to visibility changing.
const active = computed(
	() => visibleTabs.value.find((tab) => tab.identity === desired.value) ?? visibleTabs.value[0]
);

// Announced, never stored: the resolution leaves the component but does not come
// back, so `desired` stays the reader's alone and a tab that returns still brings
// them with it.
watch(
	() => active.value?.identity ?? "",
	(identity) => emit("update:activeTab", identity),
	{ immediate: true }
);

// The strip addresses a tab by its `value`, which here is the identity.
function select(value: string | number) {
	// A value naming no tab leaves the intent alone: `desired` is the reader's, and
	// blanking it would snap them to the first tab and forget a returning tab.
	const chosen = visibleTabs.value.find((tab) => tab.identity === String(value));
	if (chosen) desired.value = chosen.identity;
}

// JSON, so a section named "2" and the unnamed section at index 2 keep two keys.
function sectionKey(tab: { identity: string }, section: Section, index: number) {
	return JSON.stringify([tab.identity, section.name || index]);
}

function openSection(key: string, open: boolean) {
	sections.value = { ...sections.value, [key]: open };
}

function sectionOpen(tab: { identity: string }, section: Section, index: number) {
	const key = sectionKey(tab, section, index);
	return sections.value[key] ?? startsOpen(key, section) ?? section.opened ?? true;
}

// "Starts open if" is read once per record, as desk reads it on refresh: read live, or on a
// layout rebuild (a script's field property), it would shut a section the reader types in.
const firstOpened = new Map<string, boolean | undefined>();
watch(
	() => doc.value?.name,
	() => firstOpened.clear()
);

function startsOpen(key: string, section: Section) {
	if (!section.collapsibleDependsOn) return undefined;
	if (!firstOpened.has(key)) firstOpened.set(key, section.opened);
	return firstOpened.get(key);
}

const autofocusField = computed(() =>
	props.autofocus && active.value ? firstEditableField(active.value) : ""
);

function firstEditableField(tab: { identity: string; sections: Section[] }) {
	const fields = tab.sections
		.filter((section, index) => sectionOpen(tab, section, index))
		.flatMap((section) => section.columns.flatMap((column) => column.fields));
	const field = fields.find(
		(field) => !field.hidden && !field.readOnly && !NO_VALUE.has(field.fieldtype)
	);
	return field?.fieldname ?? "";
}

const hasTabs = computed(
	() =>
		visibleTabs.value.length > 1 ||
		(visibleTabs.value.length === 1 && Boolean(visibleTabs.value[0].label))
);

// reka-ui hard-codes `tabindex="0"` on the tabpanel, making the whole panel a tab
// stop before any field. Drop it to `-1` so Tab flows straight to the first field.
function untabPanel(el: Element | ComponentPublicInstance | null) {
	(el as Element | null)?.closest('[role="tabpanel"]')?.setAttribute("tabindex", "-1");
}

// Live sync on every keystroke/selection.
function update(fieldname: string, value: any) {
	doc.value[fieldname] = value;
}

const TAB_STRIP =
	"[&_[role='tablist']]:min-h-10 [&_[role='tablist']]:px-3 sm:[&_[role='tablist']]:px-5";

const { resolve } = useFieldTypes();

// Asserted, not consumed: commits travel from each field straight to whoever
// owns them, on their own channel rather than through this component.
warnMissingCommit("FormLayout", inject(CommitKey, null));

// A row's dialog leaves the parent's fields to the provider above.
const outerLabel = inject(FieldLabelKey, null);
function labelOf(fieldname: string) {
	const field = layoutFields(props.layout).find((f) => f.fieldname === fieldname);
	return field?.label ?? outerLabel?.(fieldname);
}

provide(FieldLabelKey, labelOf);
provide(DocKey, doc);
provide(UpdateKey, update);
provide(ResolveFieldKey, resolve);
provide(HasTabsKey, hasTabs);
provide(AutofocusKey, autofocusField);
provide(LabelContextKey, toRef(props, "doctype"));
</script>

<style scoped>
/* Hide sections that render no fields and no parts. */
.section:not(:has(.field, .part)) {
	display: none;
}

/* The first section with content sits flush under the tab strip. */
.section:has(.field, .part):nth-child(1 of .section:has(.field, .part)) {
	border-top: none;
	margin-top: 0;
	padding-top: 0;
}
</style>
