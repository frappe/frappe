<!-- One side panel row: the label in a 130px column, the value in a box that fills the rest.
     The app draws its own control in the default slot. -->
<template>
	<div
		ref="root"
		class="grid grid-cols-[130px_minmax(0,1fr)] items-start gap-2"
		:data-label="label"
		@pointerdown.capture="press"
		@focusin="onFocusin"
		@focusout="onFocusout"
	>
		<SidePanelLabel
			:label="label"
			:required="required"
			:description="description"
			:tip="keyboardFocus"
		/>
		<FieldBox
			class="group/field flex min-w-0 items-start"
			:interactive="!readOnly"
			:error="error"
		>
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
import { computed, ref } from "vue";
import FieldBox from "../Fields/FieldBox.vue";
import RecordAnchor from "../Link/RecordAnchor.vue";
import { translate as __ } from "../../utils/translate";
import SidePanelLabel from "./SidePanelLabel.vue";

const props = defineProps<{
	label: string;
	required?: boolean;
	/** The field's description, as HTML: a tip on the label shows it. */
	description?: string | null;
	/** Turns the box's focus ring and its control red. */
	error?: boolean;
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

// The description tip shows while a key, not a press, holds focus in the row.
const root = ref<HTMLElement | null>(null);
const keyboardFocus = ref(false);
let pressed = false;

function press() {
	if (!props.description) return;
	pressed = true;
	// Whichever of up or cancel comes first ends the press and removes both listeners.
	const listening = new AbortController();
	const release = () => {
		listening.abort();
		setTimeout(() => (pressed = false));
	};
	for (const type of ["pointerup", "pointercancel"])
		document.addEventListener(type, release, { capture: true, signal: listening.signal });
}

function onFocusin() {
	if (!pressed && props.description) keyboardFocus.value = true;
}

// A row swaps its value for its editor while focus moves, so wait for the focus to land.
function onFocusout() {
	if (!keyboardFocus.value) return;
	setTimeout(() => {
		if (!root.value?.contains(document.activeElement)) keyboardFocus.value = false;
	});
}
</script>
