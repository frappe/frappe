<!-- The icons a search finds, in sections: the site's Custom Icons, then Lucide. Focus stays in the search input
     that drives it (the picker's own, or the Icon field itself): the input forwards arrow keys to `move` and Enter to
     `pickHighlighted`, and points at the highlighted icon with `aria-activedescendant`. -->
<template>
	<div
		:id="listId"
		role="listbox"
		:aria-label="__('Icons')"
		class="flex flex-col gap-2"
		data-slot="icon-grid"
		@mousedown.prevent
	>
		<div
			v-for="section in matches.sections"
			:key="section.label ?? 'icons'"
			role="group"
			:aria-label="section.label ? sectionLabel(section.label) : undefined"
			class="flex flex-col gap-1"
		>
			<div
				v-if="section.label"
				class="flex h-7 items-center px-1.5 text-base text-ink-gray-5"
			>
				{{ sectionLabel(section.label) }}
			</div>
			<div class="grid grid-cols-8 gap-1">
				<Button
					v-for="icon in section.icons"
					:id="optionId(icon)"
					:key="icon"
					role="option"
					tabindex="-1"
					:aria-selected="icon === value"
					:variant="icon === value ? 'subtle' : 'ghost'"
					:label="iconLabel(icon)"
					:tooltip="iconLabel(icon)"
					:data-icon="icon"
					:data-highlighted="icon === highlighted || undefined"
					class="data-[highlighted]:bg-surface-gray-3"
					@click="emit('pick', icon)"
				>
					<template #icon><SpriteIcon :name="icon" /></template>
				</Button>
			</div>
		</div>
		<p
			v-if="!matches.sections.length"
			class="flex h-7 items-center px-1.5 text-base text-ink-gray-5"
		>
			{{ __("No icon matches “{0}”", [query.trim()]) }}
		</p>
		<p
			v-else-if="matches.hidden"
			class="flex h-7 items-center px-1.5 text-base text-ink-gray-5"
		>
			{{ __("{0} more icons: type more to narrow", [matches.hidden]) }}
		</p>
	</div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from "vue";
import { Button } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import SpriteIcon from "./SpriteIcon.vue";
import { iconSets } from "./iconSource";
import { iconLabel, iconRows, iconSections } from "./iconSections";

const props = defineProps<{
	/** What the search input holds. */
	query: string;
	/** The current icon's bare name, drawn selected. */
	value?: string | null;
}>();

const emit = defineEmits<{ pick: [name: string] }>();

const listId = `icon-grid-${useId()}`;
const highlighted = ref<string | null>(null);

const matches = computed(() => iconSections(props.query, iconSets));
const rows = computed(() => iconRows(matches.value.sections));
const shown = computed(() => rows.value.flat());

// A search highlights its first match, so Enter picks it; with no search nothing is highlighted until an arrow key.
watch(
	() => [props.query, shown.value] as const,
	([query]) => {
		if (query.trim()) highlighted.value = shown.value[0] ?? null;
		else if (!shown.value.includes(highlighted.value ?? "")) highlighted.value = null;
	},
	{ immediate: true }
);

const highlightedId = computed(() =>
	highlighted.value ? optionId(highlighted.value) : undefined
);

/** Moves the highlight for an arrow key; returns whether the key was one. Up and down keep the column. */
function move(key: string): boolean {
	const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: 0, ArrowDown: 0 }[key];
	if (step === undefined) return false;
	if (!shown.value.length) return true;
	const start =
		highlighted.value ?? (shown.value.includes(props.value ?? "") ? props.value : null);
	if (!start)
		highlighted.value =
			shown.value[key === "ArrowUp" || key === "ArrowLeft" ? shown.value.length - 1 : 0];
	else
		highlighted.value = step
			? stepBy(start, step)
			: stepRow(start, key === "ArrowUp" ? -1 : 1);
	void nextTick(scrollToHighlighted);
	return true;
}

/** Picks the highlighted icon; returns whether one was. */
function pickHighlighted(): boolean {
	if (!highlighted.value) return false;
	emit("pick", highlighted.value);
	return true;
}

defineExpose({ move, pickHighlighted, highlightedId, listId });

function stepBy(name: string, step: number): string {
	const index = shown.value.indexOf(name) + step;
	return shown.value[Math.min(Math.max(index, 0), shown.value.length - 1)];
}

function stepRow(name: string, step: number): string {
	const row = rows.value.findIndex((icons) => icons.includes(name));
	const target = rows.value[row + step];
	if (!target) return name;
	const column = rows.value[row].indexOf(name);
	return target[Math.min(column, target.length - 1)];
}

function scrollToHighlighted() {
	document.getElementById(highlightedId.value ?? "")?.scrollIntoView?.({ block: "nearest" });
}

function optionId(icon: string): string {
	return `${listId}-${icon}`;
}

// "Lucide" names the bundled set; it is not translated.
function sectionLabel(label: string): string {
	return label === "Custom" ? __("Custom") : label;
}
</script>
