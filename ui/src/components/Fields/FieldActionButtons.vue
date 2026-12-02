<!-- The actions a host placed on a field's value: one is an icon button, two or more a menu. An action that cannot run shows disabled, its reason as the tooltip. -->
<template>
	<Tooltip v-if="actions.length === 1" :text="single.unavailable ?? single.label">
		<span class="inline-flex" @click.stop.prevent @pointerdown.stop>
			<Button
				variant="ghost"
				size="sm"
				:icon="single.icon ?? 'lucide-zap'"
				:label="single.label"
				:disabled="Boolean(single.unavailable)"
				data-slot="field-action"
				:class="buttonClass"
				@click="single.run()"
			/>
		</span>
	</Tooltip>
	<!-- Prevented on the way down and stopped on the way up, so the menu's own trigger still sees the click. -->
	<span
		v-else-if="actions.length"
		class="inline-flex"
		@click.capture.prevent
		@click.stop
		@pointerdown.stop
	>
		<ActionMenu :groups="menu" :title="field.label">
			<Button
				variant="ghost"
				size="sm"
				icon="lucide-ellipsis"
				:label="__('Actions')"
				data-slot="field-actions"
				:class="buttonClass"
			/>
		</ActionMenu>
	</span>
</template>

<script setup lang="ts">
import { computed, inject } from "vue";
import { Button, Tooltip } from "frappe-ui";
import ActionMenu from "../ActionMenu/ActionMenu.vue";
import { translate as __ } from "../../utils/translate";
import { FieldActionsKey } from "./types";
import type { FieldMeta, FieldRecord } from "./types";

const props = defineProps<{ field: FieldMeta; value: unknown; record?: FieldRecord }>();

const buttonClass =
	"!size-5 shrink-0 !p-0 text-ink-gray-5 hover:text-ink-gray-7 disabled:!text-ink-gray-3 [&>span]:!size-3.5";

const host = inject(FieldActionsKey, null);

const actions = computed(() =>
	hasValue(props.value) ? host?.for(props.field, props.value, props.record) ?? [] : []
);
const single = computed(() => actions.value[0]);
const menu = computed(() => [
	{
		items: actions.value.map((action) => ({
			label: action.label,
			icon: action.icon,
			suffix: action.unavailable,
			disabled: Boolean(action.unavailable),
			onClick: action.run,
		})),
	},
]);

function hasValue(value: unknown) {
	return value !== null && value !== undefined && String(value).trim() !== "";
}
</script>
