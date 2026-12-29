<!-- The box every panel row draws in, at rest and open: the hover and focus looks live here.
     An open popover holds the focus in its portal, so `data-state=open` keeps the focus look. -->
<template>
	<div
		ref="box"
		class="field-box min-h-7 w-full min-w-0 rounded-4 focus-within:bg-surface-gray-2 focus-within:ring-1 focus-within:ring-inset has-[[data-state=open]]:bg-surface-gray-2 has-[[data-state=open]]:ring-1 has-[[data-state=open]]:ring-inset"
		:class="[
			interactive ? 'hover:bg-surface-gray-2' : '',
			error
				? 'focus-within:ring-outline-red-3 has-[[data-state=open]]:ring-outline-red-3'
				: 'focus-within:ring-outline-gray-3 has-[[data-state=open]]:ring-outline-gray-3',
		]"
		:data-error="error || undefined"
	>
		<slot />
	</div>
</template>

<script setup lang="ts">
import { provide, ref } from "vue";
import { fieldBoxKey } from "./fieldBox";

defineProps<{
	error?: boolean;
	/** Whether the box takes the hover fill: an editable or summary row. */
	interactive?: boolean;
}>();

const box = ref<HTMLElement | null>(null);
provide(fieldBoxKey, box);
</script>

<style scoped>
/* Ghost controls keep frappe-ui's own transition and placeholder colour; the box owns both. */
.field-box :deep([data-slot="control"]) {
	transition: none;
}
.field-box :deep([data-slot="control"])::placeholder {
	color: var(--ink-gray-4);
}
/* Chrome draws a password input's dots 1px above the same dots in text: pad the top to match. */
.field-box :deep(input[data-slot="control"][type="password"]) {
	padding-top: 8px;
}
/* The box ring is the only focus mark: hide a control's own outline (kept transparent for forced colors) and the forms plugin's ring, not a row button's. */
.field-box :deep(:focus-visible:not(button, a, [role="button"])),
.field-box :deep(:is(input, textarea, select):focus) {
	outline: 2px solid transparent;
	box-shadow: none;
}
/* frappe-ui's textarea size classes (`py-1.5`, `min-h-9`, `text-p-sm`) are one class deep: a scoped
   attribute selector outweighs them without `!important`. */
.field-box :deep(textarea[data-slot="control"]) {
	@apply max-h-32 min-h-7 resize-none overflow-y-auto px-2 py-1 text-base leading-5;
}
/* Ghost pickers (Select, Combobox) paint a gray fill and focus ring on their trigger; the box owns both. */
.field-box :deep([data-slot="trigger"]) {
	background-color: transparent;
	border-width: 0;
	box-shadow: none;
	outline: none;
	transition: none;
	/* An inline trigger on a text baseline adds a fraction of a pixel under a mark. */
	vertical-align: top;
}
/* A placeholder or value too long for the box ends in an ellipsis, not mid-word. */
.field-box :deep(input) {
	text-overflow: ellipsis;
}
/* Link's input drops 1px on focus unless its line is the row's 28. */
.field-box :deep(input[data-slot="input"]) {
	line-height: 1.75rem;
}
.field-box :deep(input[data-slot="input"])::placeholder {
	color: var(--ink-gray-4);
}
/* A chevron shows while the row has focus or its popover is open; it keeps its space, so the text never moves. */
.field-box :deep([data-slot="chevron"]),
.field-box :deep([data-slot="chevron"] span) {
	color: var(--ink-gray-4);
}
/* Whether the list is open or not, a chevron never turns: Combobox rotates its own by 180deg. */
.field-box :deep([data-slot="chevron"]) {
	transform: none;
	rotate: none;
	transition: none;
}
.field-box:not(:focus-within):not(:has(:is([data-slot="trigger"], [data-slot="country"])[data-state="open"]))
	:deep([data-slot="chevron"]) {
	visibility: hidden;
}
.field-box[data-error] :deep([data-slot="control"]),
.field-box[data-error] :deep([data-slot="isd"]) {
	color: var(--ink-red-6);
}
</style>
