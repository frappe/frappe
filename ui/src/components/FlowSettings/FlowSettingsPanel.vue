<template>
	<!-- only a host that loads boot itself sets these; /flow's page has boot already -->
	<div v-if="host.state.error" class="px-4 pt-3 sm:px-8 md:px-[4.4rem] md:pt-10">
		<Alert
			theme="red"
			:title="__('Could not load the settings')"
			:description="host.state.error"
			:primary-action="{ label: __('Retry'), onClick: host.reload }"
		/>
	</div>
	<!-- the panel's own heading and loader, so the list's load that follows keeps the same one -->
	<SettingsPage
		v-else-if="host.state.loading"
		:title="title || HEADINGS[panel] || specs[panel]?.label"
		:description="DESCRIPTIONS[panel]"
	>
		<template #center>
			<LoadingText class="flow-late-reveal" :text="__('Loading…')" />
		</template>
	</SettingsPage>
	<!-- what an app leaves out of its own settings, as tabs of one page -->
	<Tabs
		v-else-if="panel === 'advanced'"
		:model-value="tab"
		class="relative flex min-h-0 flex-1 flex-col"
		@update:model-value="pickTab"
	>
		<SettingsHeader v-show="!record" class="max-md:px-4">
			<div class="flex items-start justify-between gap-4">
				<div class="flex min-w-0 flex-col gap-1">
					<div class="flex min-w-0 items-center gap-2">
						<h2 class="text-lg font-semibold text-ink-gray-8">
							{{ title || __("Advanced") }}
						</h2>
						<!-- a tab's page has no heading of its own under the tabs -->
						<Badge
							v-if="dirty && !record"
							variant="subtle"
							theme="amber"
							size="sm"
							:label="__('Unsaved')"
						/>
					</div>
					<p v-if="description" class="text-base text-ink-gray-6">{{ description }}</p>
				</div>
				<!-- the open tab's page teleports its actions here -->
				<div ref="actions" class="flex shrink-0 items-center gap-3" />
			</div>
			<TabList class="mt-6">
				<TabTrigger v-for="item in advancedTabs" :key="item.value" v-bind="item" />
			</TabList>
		</SettingsHeader>
		<TabPanel
			v-for="item in advancedTabs"
			:key="item.value"
			:value="item.value"
			class="flex min-h-0 flex-1 flex-col data-[state=inactive]:hidden"
		>
			<GeneralPanel v-if="item.value === 'general'" />
			<DocPanel
				v-else
				:spec="specs[item.value]"
				:description="DESCRIPTIONS[item.value]"
				:icon="ICONS[item.value]"
				:app="app"
			/>
		</TabPanel>
	</Tabs>
	<!-- the first run, as the chat shows it, in the middle of a page that scrolls -->
	<SettingsBody
		v-else-if="panel === 'setup'"
		class="max-md:[&>[data-slot=scroll-area-viewport]]:px-4 [&>[data-slot=scroll-area-viewport]>div]:flex [&>[data-slot=scroll-area-viewport]>div]:min-h-full [&>[data-slot=scroll-area-viewport]>div]:flex-col"
	>
		<SetupPanel
			class="[--flow-setup-top:theme(spacing.20)]"
			@ready="emit('ready')"
			@open="(tab: string) => emit('open', tab)"
		/>
	</SettingsBody>
	<GeneralPanel v-else-if="panel === 'general'" :title="title" />
	<ModelsPanel v-else-if="panel === 'models'" :title="title" />
	<KnowledgePanel v-else-if="panel === 'knowledge'" :title="title" :dirty="dirty" />
	<!-- DocPanel reads its spec once, in setup -->
	<DocPanel
		v-else-if="DESCRIPTIONS[panel]"
		:key="panel"
		:spec="specs[panel]"
		:title="title"
		:description="DESCRIPTIONS[panel]"
		:icon="ICONS[panel]"
		:app="app"
	/>
</template>

<script setup lang="ts">
import {
	Alert,
	Badge,
	LoadingText,
	SettingsBody,
	SettingsHeader,
	TabList,
	TabPanel,
	TabTrigger,
	Tabs,
	type TabValue,
} from "frappe-ui";
import {
	computed,
	defineAsyncComponent,
	onBeforeUnmount,
	provide,
	ref,
	shallowReactive,
	watchEffect,
	useTemplateRef,
	type Ref,
} from "vue";
import { translate as __ } from "../../utils/translate";
import { confirmDiscard } from "../Settings/confirmDiscard";
import DocPanel from "./DocPanel.vue";
import GeneralPanel from "./GeneralPanel.vue";
import { FLOW_SETTINGS_DIRTY, FLOW_SETTINGS_TABS, useFlowSettingsHost } from "./host";
import KnowledgePanel from "./KnowledgePanel.vue";
import ModelsPanel from "./ModelsPanel.vue";
import SettingsPage from "./SettingsPage.vue";
import { getSpecs } from "./specs";

// the first run's provider setup loads only when a host shows it
const SetupPanel = defineAsyncComponent(() => import("./SetupPanel.vue"));

export type FlowSettingsPanelName =
	| "general"
	| "models"
	| "agents"
	| "skills"
	| "tools"
	| "triggers"
	| "knowledge"
	| "memories"
	| "advanced"
	| "setup";

const props = defineProps<{
	panel: FlowSettingsPanelName;
	/** Replaces the panel's heading. */
	title?: string;
	/** Agents, Skills and Triggers list only these apps' records and those with no app. A new one
	 * belongs to the first. */
	app?: string | string[];
}>();
/** True while a record's form in the panel has unsaved edits. */
const dirty = defineModel<boolean>("dirty", { default: false });
/** `setup` only: `ready` once a model answers and Flow is on; `open` asks the host for a tab. */
const emit = defineEmits<{ ready: []; open: [tab: string] }>();
// recomputed when the host's messages change, so a late or new language shows
const specs = computed(getSpecs);

const DESCRIPTIONS: Partial<Record<FlowSettingsPanelName, string>> = {
	agents: __("The agents you can chat with."),
	skills: __("Instructions agents can use for specific tasks."),
	tools: __("Actions agents can take."),
	triggers: __("Run an agent when a document changes or on a schedule."),
	memories: __("What agents have remembered."),
};

// the headings of the panels that are not one DocPanel; the others take their spec's label
const HEADINGS: Partial<Record<FlowSettingsPanelName, string>> = {
	general: __("General"),
	models: __("Models"),
	knowledge: __("Knowledge"),
	advanced: __("Advanced"),
	setup: __("Set up"),
};

// the hosts' settings nav icons, shown in an empty list
const ICONS: Partial<Record<FlowSettingsPanelName, string>> = {
	agents: "lucide-bot",
	skills: "lucide-book-open",
	tools: "lucide-wrench",
	triggers: "lucide-workflow",
	memories: "lucide-bookmark",
};

// a tab the user can't read is left out; none until the permissions load, so the first tab
// shown is the first one the user can read
const host = useFlowSettingsHost();
const ADVANCED = ["skills", "tools", "triggers", "memories"] as const;
const advancedTabs = computed(() =>
	host.state.boot.permissions
		? [
				...ADVANCED.filter((key) => host.can(specs.value[key].doctype, "read")).map(
					(key) => ({
						value: key,
						label: specs.value[key].label,
					})
				),
				{ value: "general" as const, label: __("Chat preferences") },
		  ]
		: []
);
const tab = ref<TabValue>();
const record = ref(false);
const actions = useTemplateRef<HTMLElement>("actions");
const description = ref("");
provide(FLOW_SETTINGS_TABS, {
	on: computed(() => props.panel === "advanced"),
	record,
	actions,
	description,
});

function pickTab(value: TabValue) {
	if (!dirty.value) return (tab.value = value);
	confirmDiscard(
		__("Are you sure you want to leave this tab? Unsaved changes will be lost."),
		() => (tab.value = value),
		() => {}
	);
}

const forms = shallowReactive(new Set<Ref<boolean>>());
provide(FLOW_SETTINGS_DIRTY, (form) => {
	forms.add(form);
	onBeforeUnmount(() => forms.delete(form));
});
watchEffect(() => (dirty.value = [...forms].some((form) => form.value)));
onBeforeUnmount(() => (dirty.value = false));
</script>
