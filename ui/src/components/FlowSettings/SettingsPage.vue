<template>
	<div class="min-h-0 flex-1 overflow-y-auto px-4 pb-6 pt-3 sm:px-8 md:pt-8">
		<div class="flex items-center gap-2">
			<Button
				v-if="back && !headerBack"
				variant="ghost"
				icon="lucide-arrow-left"
				class="-my-1 -ml-1.5"
				:title="back"
				@click="emit('back')"
			/>
			<h2 class="text-md-semibold text-ink-gray-9">{{ title }}</h2>
			<!-- -my-1.5: a button doesn't grow the heading's row, so the heading sits as on other tabs -->
			<div v-if="!narrowWindow" class="-my-1.5 ml-auto flex items-center gap-3">
				<slot name="actions" />
			</div>
		</div>
		<p v-if="description" class="mt-1 text-sm leading-5 text-ink-gray-6">{{ description }}</p>
		<div class="pt-4"><slot /></div>
		<!-- a narrow frame has no room beside the heading: the actions end the page -->
		<div v-if="narrowWindow && $slots.actions" class="flex items-center gap-3 pt-4">
			<slot name="actions" />
		</div>
	</div>
	<div
		v-if="$slots.footer"
		class="flex shrink-0 flex-wrap items-center gap-3 border-t border-outline-gray-1 px-4 py-4 sm:px-8"
	>
		<slot name="footer" />
	</div>
</template>

<script setup lang="ts">
import { useMediaQuery } from "@vueuse/core";
import { Button } from "frappe-ui";
import { computed, inject, onBeforeUnmount, watch, type Ref, type ShallowRef } from "vue";

// A settings panel: a heading and its body in one scrolling column. `back` (the button's title)
// puts a way back before the heading, for a page that replaced another, like a record's form;
// `actions` sits at the heading's right (a narrow frame's after the body) and `footer` is pinned
// under the body, for a form's buttons.
const props = defineProps({
	title: { type: String, required: true },
	description: { type: String, default: "" },
	back: { type: String, default: "" },
});
const emit = defineEmits(["back"]);

const narrowWindow = useMediaQuery("not all and (min-width: 768px)");

// A dialog shell that provides "settingsBack" (Flow's SettingsDialog) shows the way back in its
// own header on a phone; then the page leaves out its button.
interface Back {
	go: () => void;
}
const shell = inject<{ back: ShallowRef<Back | null>; narrow: Ref<boolean> } | null>(
	"settingsBack",
	null
);
const own: Back = { go: () => emit("back") };
const release = () => shell?.back.value === own && (shell.back.value = null);
if (shell)
	watch(
		() => !!props.back,
		(on) => (on ? (shell.back.value = own) : release()),
		{ immediate: true }
	);
onBeforeUnmount(release);
const headerBack = computed(() => !!shell && shell.narrow.value && shell.back.value === own);
</script>
