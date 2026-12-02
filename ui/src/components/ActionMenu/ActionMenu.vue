<!-- frappe-ui's Dropdown on a computer; on a phone the same items in a BottomSheet. The default slot is the trigger. -->
<template>
	<template v-if="isPhone">
		<span class="contents" @click.stop="open = true">
			<slot />
		</span>
		<BottomSheet v-model:open="open" :title="title">
			<div class="flex flex-col px-2 pb-8" data-action-menu-sheet>
				<section
					v-for="(group, index) in groups"
					:key="index"
					class="flex flex-col"
					:class="{ 'mt-1 border-t border-outline-gray-1 pt-1': index > 0 }"
				>
					<h3 v-if="group.label" class="px-3 pb-1 pt-2 text-sm text-ink-gray-5">
						{{ group.label }}
					</h3>
					<button
						v-for="item in group.items"
						:key="item.label"
						type="button"
						class="flex items-center gap-3 rounded-4 px-3 py-2.5 text-start text-p-base text-ink-gray-8 hover:bg-surface-gray-2 disabled:opacity-50"
						:disabled="item.disabled"
						@click="pick(item)"
					>
						<span
							v-if="item.icon"
							:class="[item.icon, 'size-4 shrink-0']"
							aria-hidden="true"
						/>
						<span class="min-w-0 flex-1 truncate">{{ item.label }}</span>
						<span v-if="item.suffix" class="shrink-0 text-ink-gray-5">{{
							item.suffix
						}}</span>
					</button>
				</section>
			</div>
		</BottomSheet>
	</template>
	<Dropdown v-else :options="options" :align="align">
		<slot />
	</Dropdown>
</template>

<script setup lang="ts">
import { computed, h, ref } from "vue";
import { BottomSheet, Dropdown } from "frappe-ui";
import { usePhone } from "../../composables/usePhone";
import type { ActionMenuGroup, ActionMenuItem } from "./types";

const props = defineProps<{
	groups: ActionMenuGroup[];
	/** The sheet's title on a phone. */
	title?: string;
	align?: "start" | "center" | "end";
}>();

const isPhone = usePhone();
const open = ref(false);

const options = computed(() =>
	props.groups.map((group) => ({
		group: group.label ?? "",
		hideLabel: !group.label,
		options: group.items.map((item) => ({
			label: item.label,
			icon: item.icon,
			disabled: item.disabled,
			onClick: item.onClick,
			slots: item.suffix
				? { suffix: () => h("span", { class: "text-ink-gray-5" }, item.suffix) }
				: undefined,
		})),
	}))
);

function pick(item: ActionMenuItem) {
	open.value = false;
	item.onClick();
}
</script>
