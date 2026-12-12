<template>
	<component
		:is="siteSettings ? DocForm : SettingsPage"
		v-bind="siteSettings ? { spec: specs.flow_settings, rows: true } : {}"
		:title="title || __('General')"
		:description="
			onFlowPage
				? siteSettings
					? __('Your account and site settings.')
					: __('Your account and how Flow looks.')
				: siteSettings
				? __('Your preferences and site settings.')
				: __('Your preferences.')
		"
	>
		<div>
			<!-- elsewhere the page around a panel already shows who is signed in -->
			<SettingsRow
				v-if="onFlowPage"
				:title="__('Signed in as')"
				:description="user.email || user.name"
			>
				<span class="flex items-center gap-2 text-base text-ink-gray-8">
					<Avatar :image="user.user_image" :label="user.full_name" size="sm" />
					{{ user.full_name }}
				</span>
			</SettingsRow>
			<!-- the page around a panel owns the theme, which the chat follows; so does an app -->
			<SettingsRow
				v-if="onFlowPage"
				:title="__('Theme')"
				:description="__('Follow the system, or pick one.')"
			>
				<Select
					:model-value="colorScheme"
					:options="THEMES"
					class="w-48"
					@update:model-value="(value) => setColorScheme!(value as ColorScheme)"
				/>
			</SettingsRow>
			<SettingsRow
				:title="__('Show each step separately')"
				:description="__('When off, steps are grouped into one line.')"
			>
				<Switch
					:model-value="separateSteps"
					:aria-label="__('Show each step separately')"
					@update:model-value="setSeparateSteps"
				/>
			</SettingsRow>
		</div>
	</component>
</template>

<script setup lang="ts">
import { computed, inject } from "vue";
import {
	Avatar,
	Select,
	SettingsRow,
	Switch,
	toast,
	useColorScheme,
	type ColorScheme,
} from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import DocForm from "./DocForm.vue";
import { FLOW_SETTINGS_HOST, call, useFlowSettingsHost } from "./host";
import SettingsPage from "./SettingsPage.vue";
import { getSpecs } from "./specs";

defineProps<{ title?: string }>();
// recomputed when the host's messages change, so a late or new language shows
const specs = computed(getSpecs);

const THEMES = [
	{ label: __("System"), value: "system" },
	{ label: __("Light"), value: "light" },
	{ label: __("Dark"), value: "dark" },
];
const page = useFlowSettingsHost();
const user = computed(() => page.state.boot.user ?? { name: "", full_name: "" });
const siteSettings = computed(() => page.can("Flow Settings", "read"));
const onFlowPage = Boolean(inject(FLOW_SETTINGS_HOST, null)) && Boolean(page.ownsWindow);
const { colorScheme, setColorScheme } = onFlowPage ? useColorScheme() : {};

const separateSteps = computed(() =>
	Boolean((page.prefs ?? page.state.boot.prefs)?.separateToolCalls)
);
async function setSeparateSteps(on: boolean) {
	if (page.setPref) return page.setPref("separateToolCalls", on);
	try {
		page.state.boot.prefs = await call<Record<string, unknown>>(
			"frappe.flow.api.api.set_prefs",
			{ prefs: { separateToolCalls: on } }
		);
	} catch (error) {
		toast.error((error as Error).message);
	}
}
</script>
