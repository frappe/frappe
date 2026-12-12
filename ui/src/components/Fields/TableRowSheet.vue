<!-- A Table row's form on a phone: a BottomSheet with the row's actions in a ⋯ menu, then Delete and
     Done at its foot. -->
<template>
	<BottomSheet v-model:open="open" :title="title">
		<div class="flex flex-col" data-row-sheet>
			<div class="px-4 pb-4">
				<slot />
			</div>
			<div
				class="sticky bottom-0 flex gap-2 border-t border-outline-gray-1 bg-surface-base px-4 pb-6 pt-3"
			>
				<ActionMenu v-if="actions.length" :groups="[{ items: actions }]" :title="title">
					<Button size="lg" icon="lucide-ellipsis" :aria-label="__('Row Actions')" />
				</ActionMenu>
				<Button
					v-if="deletable"
					size="lg"
					theme="red"
					variant="subtle"
					icon="lucide-trash-2"
					:aria-label="__('Delete')"
					data-row-delete
					@click="emit('delete')"
				/>
				<Button
					class="flex-1"
					size="lg"
					variant="solid"
					:label="__('Done')"
					@click="open = false"
				/>
			</div>
		</div>
	</BottomSheet>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { BottomSheet, Button } from "frappe-ui";
import ActionMenu from "../ActionMenu/ActionMenu.vue";
import { translate as __ } from "../../utils/translate";
import type { ActionMenuItem } from "../ActionMenu/types";

const props = defineProps<{
	title?: string;
	/** The open row's place among `count` rows. */
	index: number;
	count: number;
	/** Insert Below and Duplicate. */
	canAdd?: boolean;
	/** Move Up and Move Down. */
	movable?: boolean;
	deletable?: boolean;
}>();

const emit = defineEmits<{
	insertBelow: [];
	duplicate: [];
	move: [to: number];
	delete: [];
}>();

const open = defineModel<boolean>("open", { default: false });

const actions = computed<ActionMenuItem[]>(() => [
	...(props.canAdd
		? [
				{
					label: __("Insert Below"),
					icon: "lucide-arrow-down",
					onClick: () => emit("insertBelow"),
				},
				{ label: __("Duplicate"), icon: "lucide-copy", onClick: () => emit("duplicate") },
		  ]
		: []),
	...(props.movable
		? [
				{
					label: __("Move Up"),
					icon: "lucide-move-up",
					disabled: props.index <= 0,
					onClick: () => emit("move", props.index - 1),
				},
				{
					label: __("Move Down"),
					icon: "lucide-move-down",
					disabled: props.index >= props.count - 1,
					onClick: () => emit("move", props.index + 1),
				},
		  ]
		: []),
]);
</script>
