<!-- Right-click inside the default slot opens the groups' items at the cursor, on a computer. A phone, an empty menu, a link, an editable field or text selected before the click keep the browser's own menu. The slot gets `close`, for an item that keeps the menu open. -->
<template>
	<!-- the trigger grows like the row it wraps, so a card keeps the full width -->
	<slot v-if="isPhone" :close="() => {}" />
	<ContextMenu v-else v-slot="{ close }" v-model:open="open" :options="options">
		<div class="flex min-w-0 grow">
			<!-- stops the right-click before the menu's trigger when the browser's menu fits better -->
			<div
				ref="area"
				class="contents"
				@pointerdown.capture="rememberSelection"
				@contextmenu="keepNativeMenu"
			>
				<slot :close="close" />
			</div>
		</div>
	</ContextMenu>
</template>

<script setup lang="ts">
import { ContextMenu } from "frappe-ui";
import { computed, ref } from "vue";
import { usePhone } from "../../composables/usePhone";
import { hasSelectionIn, menuOptions, wantsNativeMenu } from "./menuOptions";
import type { ActionMenuGroup } from "./types";

const props = defineProps<{ groups: ActionMenuGroup[] }>();

const open = defineModel<boolean>("open", { default: false });

const isPhone = usePhone();
const options = computed(() => menuOptions(props.groups));
const area = ref<HTMLElement>();
let hadSelection = false;

// before the right button's own default (a Mac selects the word under it)
function rememberSelection(event: PointerEvent) {
	if (event.button === 2) hadSelection = !!area.value && hasSelectionIn(area.value);
}

function keepNativeMenu(event: MouseEvent) {
	if (!options.value.length || wantsNativeMenu(event, hadSelection)) event.stopPropagation();
	hadSelection = false;
}
</script>
