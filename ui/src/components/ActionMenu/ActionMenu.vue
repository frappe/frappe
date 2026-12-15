<!-- frappe-ui's Dropdown on a computer; on a phone the same items in a BottomSheet. The default slot is the trigger. -->
<template>
	<template v-if="isPhone">
		<span class="contents" @click.stop="open = !disabled">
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
					<!-- A native button around the row: an app that registers frappe-ui's Button
					     globally would turn ItemListRow's `as="button"` into that component. -->
					<button
						v-for="item in group.items"
						:key="item.label"
						type="button"
						class="block w-full rounded-4 text-start outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
						:aria-disabled="item.disabled || undefined"
						@click="pick(item)"
					>
						<ItemListRow
							size="lg"
							:disabled="item.disabled"
							class="gap-3"
							:class="{ 'hover:bg-surface-gray-2': !item.disabled }"
						>
							<template v-if="item.icon" #prefix>
								<span
									:class="[
										item.icon,
										'size-4',
										{ 'text-ink-red-7': item.theme === 'red' },
									]"
									aria-hidden="true"
								/>
							</template>
							<span
								class="block truncate"
								:class="{ 'text-ink-red-7': item.theme === 'red' }"
								>{{ item.label }}</span
							>
							<template v-if="item.checked" #suffix>
								<span
									class="lucide-check size-4 text-ink-gray-7"
									aria-label="Selected"
								/>
							</template>
							<template v-else-if="item.suffix" #suffix>
								<span class="text-ink-gray-5">{{ item.suffix }}</span>
							</template>
						</ItemListRow>
					</button>
				</section>
			</div>
		</BottomSheet>
	</template>
	<Dropdown v-else v-model:open="open" :options="options" :align="align" :disabled="disabled">
		<slot />
	</Dropdown>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { BottomSheet, Dropdown, ItemListRow } from "frappe-ui";
import { usePhone } from "../../composables/usePhone";
import { menuOptions } from "./menuOptions";
import type { ActionMenuGroup, ActionMenuItem } from "./types";

const props = defineProps<{
	groups: ActionMenuGroup[];
	/** The sheet's title on a phone. */
	title?: string;
	align?: "start" | "center" | "end";
	/** The trigger cannot open the menu. */
	disabled?: boolean;
}>();

const isPhone = usePhone();
const open = defineModel<boolean>("open", { default: false });

const options = computed(() => menuOptions(props.groups));

// ItemListRow only looks disabled; the click still arrives.
function pick(item: ActionMenuItem) {
	if (item.disabled) return;
	if (!item.keepOpen) open.value = false;
	item.onClick?.();
}
</script>
