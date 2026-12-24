<!-- A Dynamic Link while its type field is empty: Link's box, which takes no press, caret or
     typing, and says what to set on hover and on keyboard focus. -->
<template>
	<Tooltip :text="reason">
		<!-- One tab stop in place of the disabled input, which no key could reach. Preventing the
		     mousedown keeps a click from placing focus or a text selection in the box; the chevron
		     lets it through, since a disabled button would swallow it. -->
		<div
			class="w-full min-w-0 cursor-not-allowed select-none outline-none [&_[data-slot=chevron]]:pointer-events-none [&:focus-visible_[data-slot=trigger]]:ring-2 [&:focus-visible_[data-slot=trigger]]:ring-outline-gray-3"
			role="combobox"
			tabindex="0"
			aria-disabled="true"
			aria-expanded="false"
			:aria-label="name"
			:aria-description="reason"
			@mousedown.prevent
		>
			<Link
				v-bind="$attrs"
				:modelValue="value"
				doctype=""
				:label="field.label"
				:description="field.description"
				:placeholder="isPhone ? reason : field.placeholder"
				:required="field.reqd"
				:error="error"
				:panel="panel"
				disabled
				inert
			>
				<template v-if="!panel && field.description && !error?.length" #description>
					<FieldDescription :html="field.description" />
				</template>
			</Link>
		</div>
	</Tooltip>
</template>

<script setup lang="ts">
import { computed, inject } from "vue";
import { Tooltip } from "frappe-ui";
import { Link } from "../Link";
import FieldDescription from "./FieldDescription.vue";
import { FieldLabelKey } from "./types";
import type { FieldError, FieldMeta } from "./types";
import { usePhone } from "../../composables/usePhone";

defineOptions({ inheritAttrs: false });

const props = defineProps<{
	field: FieldMeta;
	value: string | null;
	/** What to set first; a phone, which has no hover, shows it as the placeholder. */
	reason: string;
	error?: FieldError;
	panel?: boolean;
}>();

const isPhone = usePhone();
const labelOf = inject(FieldLabelKey, null);
// A grid cell and a panel row draw the label elsewhere.
const name = computed(() => props.field.label || labelOf?.(props.field.fieldname));
</script>
