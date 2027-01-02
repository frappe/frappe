<!-- Right-click inside the default slot opens the groups' items at the cursor, on a computer. A phone, an empty menu, Shift, an editable field, text selected before the click or a link (unless `ownsLinks`) keep the browser's own menu. Nested menus: the innermost one decides, and no ancestor opens. The slot gets `close`, for an item that keeps the menu open. Groups that follow the target under the pointer take it with `useMenuAim`. -->
<template>
	<!-- the trigger grows like the row it wraps, so a card keeps the full width;
	     min-h-0 keeps a tab body's own scroller in a column -->
	<slot v-if="isPhone" :close="() => {}" />
	<ContextMenu v-else v-slot="{ close }" v-model:open="open" :options="options">
		<!-- the right-click ends here, so no ancestor menu or listener acts on it -->
		<div class="flex min-h-0 min-w-0 grow" @contextmenu.stop>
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

const props = defineProps<{
	groups: ActionMenuGroup[];
	/** A link in the slot is the thing itself, such as a list row: it gets this menu, not the browser's. */
	ownsLinks?: boolean;
}>();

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
	if (!options.value.length || wantsNativeMenu(event, hadSelection, props.ownsLinks))
		event.stopPropagation();
	hadSelection = false;
}
</script>
