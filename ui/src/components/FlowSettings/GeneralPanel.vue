<template>
	<component
		:is="siteSettings ? DocForm : SettingsPage"
		v-bind="siteSettings ? { spec: SPECS.flow_settings, rows: true } : {}"
		:title="title || __('General')"
		:description="
			siteSettings
				? __('Your account and site settings.')
				: __('Your account and how Flow looks.')
		"
	>
		<div class="divide-y divide-outline-gray-1">
			<SettingsRow :title="__('Signed in as')" :description="user.email || user.name">
				<span class="flex items-center gap-2 text-base text-ink-gray-8">
					<Avatar :image="user.user_image" :label="user.full_name" size="sm" />
					{{ user.full_name }}
				</span>
			</SettingsRow>
			<!-- the page around a panel owns the theme, which the chat follows; so does an app -->
			<SettingsRow
				v-if="themed"
				:title="__('Theme')"
				:description="__('Follow the system, or pick one.')"
			>
				<Select
					:model-value="colorScheme"
					:options="THEMES"
					class="w-36"
					@update:model-value="setColorScheme"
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
import { Avatar, Select, Switch, toast, useColorScheme } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import DocForm from "./DocForm.vue";
import { FLOW_SETTINGS_HOST, call, useFlowSettingsHost } from "./host";
import SettingsPage from "./SettingsPage.vue";
import SettingsRow from "./SettingsRow.vue";
import { SPECS } from "./specs";

defineProps<{ title?: string }>();

const THEMES = [
	{ label: __("System"), value: "system" },
	{ label: __("Light"), value: "light" },
	{ label: __("Dark"), value: "dark" },
];
const page = useFlowSettingsHost();
const user = computed(() => page.state.boot.user ?? { name: "", full_name: "" });
const siteSettings = computed(() => page.can("Flow Settings", "read"));
const themed = Boolean(inject(FLOW_SETTINGS_HOST, null)) && Boolean(page.ownsWindow);
const { colorScheme, setColorScheme } = themed ? useColorScheme() : {};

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
