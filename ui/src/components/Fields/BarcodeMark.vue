<!-- A Barcode's icon at the end of a panel row: hovering it shows the bars, or why there are none. The open
     input and the row at rest draw it in the same place. JsBarcode loads when the card first opens. -->
<template>
	<HoverCard
		v-if="code"
		v-model:open="open"
		side="top"
		align="end"
		:hoverDelay="400"
		:leaveDelay="100"
	>
		<!-- The icon sits inside the trigger: a host may clear a trigger's fill, which a mask icon draws with. -->
		<template #trigger>
			<span class="flex" data-slot="barcode-mark">
				<span class="lucide-barcode size-3.5 shrink-0 text-ink-gray-5" />
			</span>
		</template>
		<svg
			v-if="drawable"
			ref="bars"
			data-slot="bars"
			aria-hidden="true"
			class="block h-auto max-w-80 p-1"
		/>
		<p v-else-if="message" class="px-2 py-1.5 text-p-sm text-ink-red-5">{{ message }}</p>
	</HoverCard>
	<span
		v-else
		class="lucide-barcode pointer-events-none size-3.5 shrink-0 text-ink-gray-4"
		aria-hidden="true"
	/>
</template>

<script setup lang="ts">
import { computed, ref, shallowRef, watch } from "vue";
import { HoverCard } from "frappe-ui";
import { barcodeSettings, barcodeValue, loadJsBarcode, loadedJsBarcode } from "./barcode";
import type { JsBarcode } from "./barcode";

const props = defineProps<{
	code: string;
	/** The field's Options JSON. */
	options?: string;
	/** Leaves out why a code cannot be drawn, such as for a code still being typed. */
	hideError?: boolean;
}>();

const open = ref(false);
const bars = ref<SVGSVGElement | null>(null);
const jsBarcode = shallowRef<JsBarcode | null>(loadedJsBarcode());
const loadFailed = ref(false);

const settings = computed(() => barcodeSettings(props.options, props.code));
const result = computed(() => barcodeValue(jsBarcode.value, props.code, settings.value.options));
const drawable = computed(() => !!jsBarcode.value && !result.value.error);
const message = computed(() => {
	if (props.hideError || !jsBarcode.value) return undefined;
	return result.value.error;
});

watch(open, (isOpen) => {
	if (!isOpen || jsBarcode.value || loadFailed.value) return;
	loadJsBarcode().then(
		(loaded) => (jsBarcode.value = loaded),
		(reason) => {
			console.error(reason);
			loadFailed.value = true;
		}
	);
});

watch(
	[bars, drawable, () => props.code, settings],
	() => {
		if (bars.value && drawable.value)
			jsBarcode.value!(bars.value, props.code, settings.value.options);
	},
	{ flush: "post" }
);
</script>
