<template>
	<SettingsDialog v-model:tab="page.state.settingsTab" :groups="groups">
		<template v-for="id in tabIds" #[id]><FlowSettingsPanel :panel="id" /></template>
	</SettingsDialog>
</template>

<script setup>
import { computed, inject, watch } from "vue";
import SettingsDialog from "@flow/ui-core/components/SettingsDialog.vue";
import { __ } from "@flow/ui-core/translate.js";

import { FlowSettingsPanel, getSpecs } from "@framework/ui/FlowSettings";

const ICONS = {
	general: "lucide-settings",
	agents: "lucide-bot",
	skills: "lucide-book-open",
	tools: "lucide-wrench",
	triggers: "lucide-workflow",
	models: "lucide-box",
	knowledge: "lucide-database",
	memories: "lucide-bookmark",
};

const page = inject("flowPage");
const specs = computed(getSpecs);
// models and the providers they come from share one tab of their own
const docKeys = ["agents", "skills", "tools", "triggers", "memories"];
const docSpecs = computed(() =>
	docKeys.map((key) => specs.value[key]).filter((spec) => page.can(spec.doctype, "read"))
);
const tabIds = computed(() => ["general", "models", "knowledge", ...docSpecs.value.map((spec) => spec.key)]);

// the dialog's tabs, grouped; a tab is offered only when the user may read its doctype
const groups = computed(() => {
	const tab = (id, label) => ({ id, label, icon: ICONS[id] });
	const allowed = new Set(docSpecs.value.map((spec) => spec.key));
	const docTab = (key) => (allowed.has(key) ? tab(key, specs.value[key].label) : null);
	return [
		{
			label: __("Chat"),
			// models are set up by those who may change them; everyone else picks one in the composer
			tabs: [tab("general", __("General")), page.can("Flow Model", "write") ? tab("models", __("Models")) : null],
		},
		{ label: __("Agents"), tabs: ["agents", "skills", "tools", "triggers"].map(docTab) },
		{
			label: __("Knowledge"),
			tabs: [
				page.can("Flow Knowledge Base", "read") ? tab("knowledge", __("Knowledge")) : null,
				docTab("memories"),
			],
		},
	]
		.map((group) => ({ ...group, tabs: group.tabs.filter(Boolean) }))
		.filter((group) => group.tabs.length);
});

// the providers had a tab of their own; whatever still asks for it gets the one they share
watch(
	() => page.state.settingsTab,
	(tab) => tab === "providers" && (page.state.settingsTab = "models"),
	{ immediate: true }
);
</script>
