<template>
	<GeneralPanel v-if="panel === 'general'" :title="title" />
	<ModelsPanel v-else-if="panel === 'models'" :title="title" />
	<KnowledgePanel v-else-if="panel === 'knowledge'" :title="title" />
	<DocPanel
		v-else-if="DESCRIPTIONS[panel]"
		:spec="SPECS[panel]"
		:title="title"
		:description="DESCRIPTIONS[panel]"
	/>
</template>

<script setup lang="ts">
import { onBeforeUnmount, provide, shallowReactive, watchEffect, type Ref } from "vue";
import { translate as __ } from "../../utils/translate";
import DocPanel from "./DocPanel.vue";
import GeneralPanel from "./GeneralPanel.vue";
import { FLOW_SETTINGS_DIRTY } from "./host";
import KnowledgePanel from "./KnowledgePanel.vue";
import ModelsPanel from "./ModelsPanel.vue";
import { SPECS } from "./specs";

export type FlowSettingsPanelName =
	| "general"
	| "models"
	| "agents"
	| "skills"
	| "tools"
	| "triggers"
	| "knowledge"
	| "memories"
	| "advanced";

defineProps<{
	panel: FlowSettingsPanelName;
	/** Replaces the panel's heading. */
	title?: string;
}>();
/** True while a record's form in the panel has unsaved edits. */
const dirty = defineModel<boolean>("dirty", { default: false });

// "advanced" draws nothing yet: the Advanced tabs come with the new look
const DESCRIPTIONS: Partial<Record<FlowSettingsPanelName, string>> = {
	agents: __("The agents you can chat with."),
	skills: __("Instructions agents can use for specific tasks."),
	tools: __("Actions agents can take."),
	triggers: __("Run an agent when a document changes or on a schedule."),
	memories: __("What agents have remembered."),
};

const forms = shallowReactive(new Set<Ref<boolean>>());
provide(FLOW_SETTINGS_DIRTY, (form) => {
	forms.add(form);
	onBeforeUnmount(() => forms.delete(form));
});
watchEffect(() => (dirty.value = [...forms].some((form) => form.value)));
onBeforeUnmount(() => (dirty.value = false));
</script>
