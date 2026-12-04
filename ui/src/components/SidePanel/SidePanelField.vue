<!-- One side panel row: the label in a 130px column, the value in a box that fills the rest.
     The app draws its own control in the default slot. -->
<template>
	<div class="grid grid-cols-[130px_minmax(0,1fr)] items-start gap-2">
		<Tooltip :text="label" :disabled="!truncated">
			<div class="flex h-7 min-w-0 items-center gap-0.5 text-base text-ink-gray-5">
				<span ref="text" class="truncate">{{ label }}</span>
				<span
					v-if="required"
					class="shrink-0 text-ink-red-4"
					role="img"
					:aria-label="__('Required')"
					>*</span
				>
			</div>
		</Tooltip>
		<FieldBox class="group/field flex min-w-0 items-start" :interactive="!readOnly">
			<div class="min-w-0 flex-1"><slot /></div>
			<div v-if="href || $slots.actions" class="flex h-7 shrink-0 items-center gap-1.5 pe-2">
				<a
					v-if="href && external"
					:href="href"
					target="_blank"
					rel="noopener noreferrer"
					:aria-label="openLabel"
					:title="openLabel"
					:class="ARROW"
				/>
				<RecordAnchor
					v-else-if="href"
					:href="href"
					:aria-label="openLabel"
					:title="openLabel"
					:class="ARROW"
					@open="emit('open')"
				/>
				<slot name="actions" />
			</div>
		</FieldBox>
	</div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { useResizeObserver } from "@vueuse/core";
import { Tooltip } from "frappe-ui";
import FieldBox from "../Fields/FieldBox.vue";
import RecordAnchor from "../Link/RecordAnchor.vue";
import { translate as __ } from "../../utils/translate";

const props = defineProps<{
	label: string;
	required?: boolean;
	/** A read-only row takes no hover fill. */
	readOnly?: boolean;
	/** Where the value opens; draws the open arrow, shown on hover, focus or touch. */
	href?: string | null;
	/** Opens `href` in a new tab instead of emitting `open`. */
	external?: boolean;
	/** The arrow's accessible name; defaults to "Open <label>". */
	hrefLabel?: string;
}>();

const emit = defineEmits<{
	/** A plain click on the arrow; any modified click is left to the browser. */
	open: [];
}>();

const ARROW =
	"lucide-arrow-up-right size-3.5 shrink-0 text-ink-gray-5 opacity-0 hover:text-ink-gray-7 focus-visible:opacity-100 group-focus-within/field:opacity-100 group-hover/field:opacity-100 [@media(hover:none)]:opacity-100";

const openLabel = computed(() => props.hrefLabel || __("Open {0}", [props.label]));

const text = ref<HTMLElement | null>(null);
const truncated = ref(false);

function measure() {
	truncated.value = !!text.value && text.value.scrollWidth > text.value.clientWidth;
}

useResizeObserver(text, measure);
watch(
	() => props.label,
	() => nextTick(measure),
);
</script>
