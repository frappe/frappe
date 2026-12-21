<!-- A side panel row's label: one line, a `*` on a required field, and a tip with the full label and the
     field's description. The tip shows on hover and while `tip` is on; with a description, also on a
     tap on a touch screen. -->
<template>
	<Popover
		v-if="description && coarse"
		v-model:open="tapped"
		trigger="manual"
		side="bottom"
		align="start"
		:auto-focus="false"
	>
		<template #trigger>
			<div ref="row" :class="ROW" @click="tapped = !tapped">
				<span ref="text" class="truncate">{{ label }}</span>
				<span v-if="required" :class="STAR" role="img" :aria-label="__('Required')"
					>*</span
				>
			</div>
		</template>
		<div class="max-w-56 px-2 py-1 text-xs text-ink-gray-8">
			<div>{{ label }}</div>
			<FieldDescription
				v-if="description"
				:html="description"
				class="block text-ink-gray-5"
			/>
		</div>
	</Popover>
	<Tooltip v-else :disabled="!tipped">
		<div ref="row" :class="ROW">
			<span ref="text" class="truncate">{{ label }}</span>
			<span v-if="required" :class="STAR" role="img" :aria-label="__('Required')">*</span>
		</div>
		<template #content>
			<div class="max-w-56">
				<div>{{ label }}</div>
				<FieldDescription
					v-if="description"
					:html="description"
					class="block text-ink-gray-4"
				/>
			</div>
		</template>
	</Tooltip>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { useMediaQuery, useResizeObserver } from "@vueuse/core";
import { Popover, Tooltip } from "frappe-ui";
import FieldDescription from "../Fields/FieldDescription.vue";
import { translate as __ } from "../../utils/translate";

const props = defineProps<{
	label: string;
	required?: boolean;
	/** The field's description, as HTML: sanitised before it is drawn. */
	description?: string | null;
	/** Shows the tip, such as while a key holds focus in the row. */
	tip?: boolean;
}>();

const ROW = "flex h-7 min-w-0 items-center gap-0.5 text-base text-ink-gray-5";
const STAR = "shrink-0 text-ink-red-4";

const coarse = useMediaQuery("(pointer: coarse)");
const row = ref<HTMLElement | null>(null);
const text = ref<HTMLElement | null>(null);
const truncated = ref(false);
const tapped = ref(false);
const tipped = computed(() => truncated.value || !!props.description);

function measure() {
	truncated.value = !!text.value && text.value.scrollWidth > text.value.clientWidth;
}

useResizeObserver(text, measure);
watch(
	() => props.label,
	() => nextTick(measure)
);

// frappe-ui's Tooltip has no controlled `open`; its trigger opens on `focus` and closes on `blur`.
// The trigger element is swapped when the Tooltip mounts, so the blur goes to the last one seen.
let trigger: HTMLElement | null = null;
watch(
	() => props.tip,
	(on) => {
		if (coarse.value) return void (tapped.value = !!on && !!props.description);
		trigger = row.value ?? trigger;
		trigger?.dispatchEvent(new FocusEvent(on ? "focus" : "blur"));
	}
);
</script>
