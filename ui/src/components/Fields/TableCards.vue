<!-- A Table field on a phone: one card per row (the first column as its title, the next columns as
     label and value pairs). A tap opens the row; Add Row adds one. -->
<template>
	<div class="flex flex-col gap-2" data-table-cards>
		<div v-if="label" class="flex items-center gap-1.5 text-p-sm text-ink-gray-5">
			<FormLabel :label="label" :required="required" />
			<span v-if="cards.length" class="tabular-nums">{{ cards.length }}</span>
		</div>
		<button
			v-for="(card, index) in cards"
			:key="card.key"
			type="button"
			class="flex w-full flex-col gap-2 rounded-4 border bg-surface-base px-3 py-2.5 text-start outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
			:class="card.invalid ? 'border-outline-red-3' : 'border-outline-gray-2'"
			:aria-label="`${card.title || __('New Row')}, ${__('Row {0}', [index + 1])}`"
			aria-haspopup="dialog"
			:aria-invalid="card.invalid || undefined"
			data-table-card
			@click="emit('open', card.row)"
		>
			<span class="flex w-full items-center gap-2">
				<span
					class="min-w-0 flex-1 truncate text-base-medium"
					:class="card.title ? 'text-ink-gray-8' : 'text-ink-gray-5'"
				>
					{{ card.title || __("New Row") }}
				</span>
				<span class="text-sm tabular-nums text-ink-gray-5">#{{ index + 1 }}</span>
				<span class="lucide-chevron-right size-4 text-ink-gray-5" aria-hidden="true" />
			</span>
			<span v-if="card.pairs.length" class="grid w-full grid-cols-3 gap-x-3">
				<span
					v-for="pair in card.pairs"
					:key="pair.fieldname"
					class="flex min-w-0 flex-col"
				>
					<span class="truncate text-sm text-ink-gray-5">{{ pair.label }}</span>
					<span class="truncate text-base text-ink-gray-8">{{ pair.text || "—" }}</span>
				</span>
			</span>
		</button>
		<p
			v-if="!cards.length"
			class="rounded-4 border border-outline-gray-2 p-4 text-center text-sm text-ink-gray-4"
		>
			{{ __("No rows") }}
		</p>
		<div v-if="canAdd">
			<Button :label="__('Add Row')" icon-left="lucide-plus" @click="emit('add')" />
		</div>
		<slot name="description" />
		<ErrorMessage :message="error" />
	</div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Button, ErrorMessage, FormLabel } from "frappe-ui";
import { rowKey } from "./rowIdentity";
import { translate as __ } from "../../utils/translate";
import type { FieldError } from "./types";
import type { FieldNode } from "../FormLayout/types";

type Row = Record<string, any>;

const props = defineProps<{
	rows: Row[];
	columns: FieldNode[];
	/** A column's field resolved against its row, as the grid's cell resolves it. */
	cellField: (fieldname: string, row: Row) => FieldNode;
	/** A cell's value as text. */
	cellText: (field: FieldNode, row: Row) => string;
	/** A field of the row has an error. */
	rowInvalid: (row: Row) => boolean;
	label?: string;
	required?: boolean;
	error?: FieldError;
	canAdd?: boolean;
}>();

const emit = defineEmits<{ open: [row: Row]; add: [] }>();

// The columns a card shows after its title.
const CARD_PAIRS = 3;

const cards = computed(() => props.rows.map((row, index) => cardOf(row, index)));

// A column hidden for this row leaves its card; the title is always the first column. Columns
// resolve only until the card is full: a resolve can run an `eval:` condition, and a typed
// value rebuilds every card.
function cardOf(row: Row, index: number) {
	const [first, ...rest] = props.columns;
	const titleField = first && props.cellField(first.fieldname, row);
	const pairs: { fieldname: string; label: string; text: string }[] = [];
	for (const column of rest) {
		if (pairs.length === CARD_PAIRS) break;
		const field = props.cellField(column.fieldname, row);
		if (field.hidden) continue;
		const label = column.label ?? column.fieldname;
		pairs.push({ fieldname: column.fieldname, label, text: props.cellText(field, row) });
	}
	return {
		key: rowKey(row) ?? String(index),
		row,
		title: titleField && !titleField.hidden ? props.cellText(titleField, row) : "",
		pairs,
		invalid: props.rowInvalid(row),
	};
}
</script>
