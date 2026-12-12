<template>
	<!-- under the Advanced tabs the tabs' page is the one the centre covers -->
	<div :class="['flex min-h-0 flex-1 flex-col', !underTabs && 'relative']">
		<!-- frappe-ui's parts keep 4.4rem at the sides; a phone or Flow's narrow panel gets 16px -->
		<SettingsHeader v-if="!underTabs" class="max-md:px-4">
			<div class="flex items-start justify-between gap-4">
				<div class="flex min-w-0 flex-1 flex-col gap-1">
					<div class="flex min-w-0 items-center gap-2">
						<slot name="title" :header-back="headerBack">
							<h2 class="text-lg font-semibold text-ink-gray-8">{{ title }}</h2>
							<Badge
								v-if="dirty"
								variant="subtle"
								theme="amber"
								size="sm"
								:label="__('Unsaved')"
							/>
						</slot>
					</div>
					<p v-if="description" class="text-base text-ink-gray-6">{{ description }}</p>
				</div>
				<div
					v-if="$slots.actions && !narrowWindow"
					class="flex shrink-0 items-center gap-2"
				>
					<slot name="actions" />
				</div>
			</div>
		</SettingsHeader>
		<!-- the content fills the body's height, so an empty state can sit in its middle -->
		<SettingsBody
			class="max-md:[&>[data-slot=scroll-area-viewport]]:px-4 [&>[data-slot=scroll-area-viewport]>div]:flex [&>[data-slot=scroll-area-viewport]>div]:min-h-full [&>[data-slot=scroll-area-viewport]>div]:flex-col"
		>
			<!-- frappe-ui's body starts flush under the heading -->
			<div :class="[underTabs ? 'pt-4' : 'pt-6', 'flex-1']">
				<!-- under the Advanced tabs the actions join the Advanced heading, above the tabs -->
				<Teleport
					v-if="underTabs && !narrowWindow && $slots.actions"
					:to="tabs?.actions.value"
					:disabled="!tabs?.actions.value"
				>
					<div class="flex shrink-0 items-center gap-2">
						<slot name="actions" />
					</div>
				</Teleport>
				<!-- a narrow frame has no room beside the heading: the actions open the body -->
				<div v-if="narrowWindow && $slots.actions" class="flex items-center gap-2 pb-4">
					<slot name="actions" />
				</div>
				<slot />
			</div>
		</SettingsBody>
		<!-- a loader or an empty state sits in the middle of the whole page, as Helpdesk's EmptyState -->
		<div
			v-if="$slots.center"
			class="pointer-events-none absolute inset-x-0 bottom-0 top-5.5 flex flex-col items-center justify-center px-4"
		>
			<slot name="center" />
		</div>
	</div>
</template>

<script setup lang="ts">
import { useMediaQuery } from "@vueuse/core";
import { Badge, SettingsBody, SettingsHeader } from "frappe-ui";
import {
	computed,
	inject,
	onBeforeUnmount,
	watch,
	watchEffect,
	type Ref,
	type ShallowRef,
} from "vue";
import { translate as __ } from "../../utils/translate";
import { FLOW_SETTINGS_TABS } from "./host";

// A settings panel on frappe-ui's header and body. `back` registers a way back with the phone
// shell and hides the Advanced tabs; the `title` slot (given `headerBack`) replaces the heading.
const props = defineProps({
	title: { type: String, required: true },
	description: { type: String, default: "" },
	back: { type: String, default: "" },
	dirty: { type: Boolean, default: false }, // an Unsaved badge after the heading, as in SLA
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

// under the Advanced tabs, the page's description goes under the Advanced heading; a page with a
// way back hides the tabs
const tabs = inject(FLOW_SETTINGS_TABS, null);
const underTabs = computed(() => !!tabs?.on.value && !props.back);
if (tabs) {
	watch(
		() => tabs.on.value && !!props.back,
		(on) => (tabs.record.value = on),
		{ immediate: true }
	);
	watchEffect(() => underTabs.value && (tabs.description.value = props.description));
	onBeforeUnmount(() => (tabs.record.value = false));
}
</script>
