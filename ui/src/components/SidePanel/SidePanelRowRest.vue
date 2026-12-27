<!-- A side panel row's value at rest: chips, wrapped text, a thumbnail, a mail link or one line. -->
<template>
	<div
		ref="root"
		class="flex min-h-7 min-w-0 flex-wrap items-center gap-x-1.5"
		:class="[
			blocked
				? 'cursor-not-allowed select-none'
				: interactive && pickable
				? 'cursor-pointer'
				: '',
			chips && interactive && pickable ? 'ps-2 pe-[30px]' : 'px-2',
		]"
		:data-fieldname="field.fieldname"
		:role="imageUrl ? 'button' : undefined"
		:tabindex="focusable ? 0 : undefined"
		:aria-describedby="describedBy"
		:aria-description="blocked || undefined"
		@mousedown="blocked && $event.preventDefault()"
	>
		<slot :field="field" :value="value" :display="display" :placeholder="placeholder">
			<span v-if="chips" class="flex min-w-0 flex-1 flex-wrap gap-1 py-1">
				<SelectedChip
					v-for="(chip, index) in chipList"
					:key="index"
					:label="chip"
					:removable="interactive ? false : undefined"
					panel
				/>
				<span
					v-if="!chipList.length && pickable"
					class="text-base leading-5 text-ink-gray-4"
					>{{ placeholder }}</span
				>
				<span
					v-if="!pickable"
					class="leading-5 text-ink-gray-5"
					:class="chipList.length ? 'basis-full text-sm' : 'text-base'"
					>{{ __("Child table metadata unavailable") }}</span
				>
			</span>
			<span v-else-if="multiline" class="min-w-0 flex-1 py-1">
				<span
					ref="clamped"
					class="line-clamp-6 text-base leading-5 break-words whitespace-pre-wrap"
					:class="valueColor"
					>{{ display || placeholder }}</span
				>
			</span>
			<span
				v-else
				class="flex min-w-0 flex-1 items-center text-base leading-7"
				:class="valueColor"
			>
				<a
					v-if="address?.kind === 'mail' && !interactive"
					:href="address.href"
					data-slot="mail-link"
					class="truncate underline-offset-2 hover:underline"
					@click.stop
					>{{ display }}</a
				>
				<template v-else-if="imageUrl">
					<img
						:src="imageUrl"
						alt=""
						class="me-2 size-5 shrink-0 rounded-2 object-cover"
					/>
					<span class="truncate text-ink-gray-8">{{ fileName(imageUrl) }}</span>
				</template>
				<PhoneValue
					v-else-if="field.fieldtype === 'Phone' && interactive && display"
					:value="display"
				/>
				<template v-else>
					<LinkMark
						class="me-1.5"
						:source="field.linkMark"
						:value="mark"
						:text="display"
					/>
					<span
						v-if="secret > 0"
						class="truncate select-none [-webkit-text-security:disc]"
						>{{ "•".repeat(secret) }}</span
					>
					<span v-else class="truncate">{{ display || placeholder }}</span>
				</template>
			</span>
		</slot>
	</div>
</template>

<script setup lang="ts">
import { computed, inject, ref } from "vue";
import type { FieldNode } from "../FormLayout/types";
import { LinkTitlesKey } from "../Fields/types";
import { dataHref } from "../Fields/dataOptions";
import { fileName } from "../Fields/fileName";
import { useLinkMark } from "../Fields/useLinkMark";
import LinkMark from "../Fields/LinkMark.vue";
import PhoneValue from "../Phone/PhoneValue.vue";
import SelectedChip from "../TableMultiSelect/SelectedChip.vue";
import { selectedLinks } from "../FormLayout/displayValue";
import { translate as __ } from "../../utils/translate";

const props = defineProps<{
	field: FieldNode;
	value: unknown;
	display: string;
	placeholder: string;
	/** An editable or summary row: it takes the pointer. */
	interactive: boolean;
	/** A Table MultiSelect has its child table's Link field to pick from. */
	pickable: boolean;
	/** Why the row cannot open yet; it then takes no press, yet stays a tab stop. */
	blocked?: string;
	chips: boolean;
	multiline: boolean;
	imageUrl: string;
	error: boolean;
	focusable: boolean;
	describedBy?: string;
}>();

const titles = inject(LinkTitlesKey, null);
const mark = useLinkMark(
	() => props.field,
	() => props.value
);

const root = ref<HTMLElement | null>(null);
const clamped = ref<HTMLElement | null>(null);

const chipList = computed(() => selectedLinks(props.value, props.field, titles?.value ?? {}));
const valueColor = computed(() =>
	props.error ? "text-ink-red-6" : props.display ? "text-ink-gray-8" : "text-ink-gray-4"
);
const address = computed(() => dataHref(props.field, props.value));
// The row draws one dot per character, as the open input does, and never holds the value in the page.
const secret = computed(() =>
	props.field.fieldtype === "Password" ? String(props.value ?? "").length : 0
);

defineExpose({ root, clamped });
</script>
