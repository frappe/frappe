<template>
	<!-- a row of settings' lists: its name (which opens its form) over its id, and its switch -->
	<!-- the list's row look: dividers keep the page's edges, the hover reaches past them -->
	<li
		class="relative flex items-center gap-3 rounded-4 px-2 after:absolute after:inset-x-2 after:bottom-0 after:border-b after:border-outline-gray-1 last:after:hidden hover:bg-surface-gray-1 has-[>button:first-child:focus-visible]:ring-2 has-[>button:first-child:focus-visible]:ring-outline-gray-3"
	>
		<button
			type="button"
			class="min-w-0 flex-1 py-2.5 text-left focus-visible:outline-none"
			:title="__('{0} details', [model.title])"
			@click="emit('open')"
		>
			<span class="flex items-center gap-2">
				<span class="min-w-0 truncate text-base-medium text-ink-gray-8">{{
					model.title
				}}</span>
				<!-- for Knowledge's search, so not in the chat's model list -->
				<Badge
					v-if="model.embedding"
					:label="__('Embedding')"
					theme="gray"
					size="sm"
					class="flex-none"
				/>
				<Badge
					v-else-if="model.name === page.state.boot.default_model"
					:label="__('Default')"
					theme="gray"
					size="sm"
					class="flex-none"
				/>
			</span>
			<span class="mt-1 block truncate text-sm text-ink-gray-5">{{ model.model_id }}</span>
		</button>
		<Switch
			:model-value="Boolean(model.enabled) && !paused"
			:disabled="!canWrite || paused"
			:aria-label="__('{0} on', [model.title])"
			@update:model-value="(on) => emit('toggle', on)"
		/>
		<Dropdown v-if="menu.length" :options="menu" align="end">
			<Button
				variant="ghost"
				icon="lucide-ellipsis"
				:aria-label="__('{0} settings', [model.title])"
			/>
		</Dropdown>
		<!-- keeps every row's switch in line with the rows that have a menu -->
		<span v-else class="size-7 flex-none" aria-hidden="true" />
	</li>
</template>

<script setup lang="ts">
import { Badge, Button, Dropdown, Switch } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import { useFlowSettingsHost } from "./host";
import type { Model } from "./services";

// A model on the Models tab: its name, and its switch.
withDefaults(
	defineProps<{
		model: Model;
		canWrite?: boolean;
		paused?: boolean; // its provider is off
		menu?: { label: string; icon: string; onClick: () => void }[];
	}>(),
	{ canWrite: false, paused: false, menu: () => [] }
);
const page = useFlowSettingsHost();
const emit = defineEmits<{ toggle: [on: boolean]; open: [] }>();
</script>
