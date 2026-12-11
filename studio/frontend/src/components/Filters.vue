<template>
	<div class="flex flex-col gap-1.5">
		<FormInputLabel v-if="label">{{ label }}</FormInputLabel>
		<div class="rounded-6 border border-outline-elevation-2 bg-surface-base">
			<div class="min-w-[400px] p-2">
				<div
					v-if="filters.length"
					v-for="(filter, i) in filters"
					:key="i"
					id="filter-list"
					class="mb-3 flex items-center justify-between gap-2"
				>
					<div class="flex min-w-0 flex-1 items-center gap-2">
						<div class="w-13 flex-shrink-0 pl-2 text-end text-base text-ink-gray-5">
							{{ i == 0 ? "Where" : "And" }}
						</div>
						<div id="fieldname" class="w-36 flex-shrink-0">
							<Combobox
								class="w-full"
								:options="fields"
								:modelValue="filter.fieldname"
								@update:modelValue="(fieldname: string) => setField(i, fieldname)"
								placeholder="Filter by..."
							/>
						</div>
						<div id="operator" class="flex-shrink-0">
							<FormControl
								type="select"
								:modelValue="filter.operator"
								@update:modelValue="setOperator(filter, $event)"
								:options="getFieldOperators(filter.field)"
								placeholder="Operator"
							/>
						</div>
						<div id="value" class="min-w-0 flex-1">
							<Code
								v-if="filter.expression"
								language="javascript"
								valueMode="text"
								:modelValue="filter.value as string"
								@update:modelValue="(value: string) => (filter.value = value)"
								placeholder="{{ expression }}"
								:showLineNumbers="false"
								:completions="getCompletions"
								:emitOnChange="true"
								variant="subtle"
								class="[&_.cm-content]:!py-px [&_.cm-scroller]:hide-scrollbar"
							/>
							<component
								v-else
								:is="VALUE_CONTROLS[getValueControl(filter).control]"
								v-bind="getValueControl(filter).props"
								class="w-full"
								:modelValue="filter.value"
								@update:modelValue="(value: FilterValue) => (filter.value = value)"
							/>
						</div>
					</div>
					<div class="flex flex-shrink-0">
						<Button
							v-if="filter.operator !== 'is'"
							:variant="filter.expression ? 'subtle' : 'ghost'"
							:class="{ '!text-ink-gray-5': !filter.expression }"
							icon="lucide-braces"
							:tooltip="getExpressionToggleLabel(filter)"
							:aria-label="getExpressionToggleLabel(filter)"
							@click="toggleExpression(filter)"
						/>
						<Button variant="ghost" icon="lucide-x" @click="removeFilter(i)" />
					</div>
				</div>
				<div v-else class="mb-3 flex h-7 items-center px-3 text-sm text-ink-gray-5">
					Empty - Choose a field to filter by
				</div>
				<div class="flex items-center justify-between gap-2">
					<Combobox
						:modelValue="''"
						:options="fields"
						@update:modelValue="(value: string) => addFilter(value)"
						placeholder="Filter by..."
					>
						<template #trigger>
							<Button class="!text-ink-gray-5" variant="ghost" label="Add filter">
								<template #prefix>
									<span class="lucide-plus h-4" />
								</template>
							</Button>
						</template>
					</Combobox>
					<Button
						v-if="filters.length"
						class="!text-ink-gray-5"
						variant="ghost"
						label="Clear all filter"
						@click="filters = []"
					/>
				</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import { Combobox, FormControl, Button } from "frappe-ui"
import { computed, ref, watch } from "vue"
import {
	carryOver,
	conditionFor,
	defaultValueFor,
	getOperators,
	isOptionField,
} from "@framework/ui/components/Filter/operators"
import { valueControl } from "@framework/ui/components/Filter/valueControl"
import { VALUE_CONTROLS } from "@framework/ui/components/Filter/valueControlComponents"
import type {
	Filter as FilterCondition,
	FilterField,
	FilterOperator,
	FilterValue,
} from "@framework/ui/components/Filter/types"

import Code from "@/components/Code.vue"
import FormInputLabel from "@/components/FormInputLabel.vue"
import { useStudioCompletions } from "@/utils/completions/useStudioCompletions"
import type { DocTypeField } from "@/types"
import type { Operators } from "@/runtime/types"
import type { Filters } from "@/runtime/types/Studio/StudioResource"
import { isDynamicValue } from "@/runtime/utils/code"
import { isObjectEmpty } from "@/utils/helpers"

type FilterRow = FilterCondition & { field: FilterField; expression: boolean; fromSaved?: boolean }

// The Filter control's operators, as Frappe's query takes them. Only two differ.
const SAVED_OPERATORS: Partial<Record<FilterOperator, Operators>> = { equals: "=", "not equals": "!=" }
const ROW_OPERATORS: Partial<Record<Operators, FilterOperator>> = { "=": "equals", "!=": "not equals" }

const emits = defineEmits(["update:modelValue"])
const getCompletions = useStudioCompletions()

const props = withDefaults(
	defineProps<{
		label?: string
		modelValue?: Filters
		docfields: DocTypeField[]
	}>(),
	{
		label: "",
		modelValue: () => ({}),
		docfields: () => [],
	},
)

// The Filter rules do not list Code and JSON fields. Filter them as text.
const TEXT_FIELDTYPES = ["Code", "JSON"]
// Studio saves a like value as typed, without % around it. Only a text column matches that, so only
// fields stored as text offer like. A number or Duration column stores 500 as 500.000000000.
const LIKE_FIELDTYPES = ["Data", "Long Text", "Small Text", "Text Editor", "Text", "Link", "Dynamic Link"]

const fields = computed(() =>
	props.docfields
		.map((field) => ({
			label: field.label || field.fieldname,
			value: field.fieldname,
			fieldname: field.fieldname,
			fieldtype: TEXT_FIELDTYPES.includes(field.fieldtype) ? "Data" : field.fieldtype,
			options: field.options,
			description: field.fieldtype,
			is_virtual: field.is_virtual,
		}))
		.filter((field) => !field.is_virtual && getOperators(field.fieldtype, field.fieldname).length),
)

const filters = ref<FilterRow[]>(makeFilterRows(props.modelValue))
watch(filters, (rows) => emits("update:modelValue", makeFiltersDict(rows)), { deep: true })
watch(
	[() => props.modelValue, fields],
	([value]) => {
		const current = JSON.stringify(makeFiltersDict(filters.value))
		// The parent sends back what was emitted. Keep the rows, with the rows that have no value yet.
		if (current === JSON.stringify(value)) return
		const rows = makeFilterRows(value)
		// While the fields load, the rows stay empty. Replacing them would emit {} and clear the saved filters.
		if (JSON.stringify(makeFiltersDict(rows)) !== current) {
			filters.value = rows
		}
	},
	{ deep: true },
)

function makeFilterRows(filtersDict: Filters): FilterRow[] {
	if (!fields.value.length || isObjectEmpty(filtersDict)) return []

	return Object.entries(filtersDict).map(([fieldname, rawFilter]) => {
		const field = getField(fieldname)
		if (!field) {
			throw new Error(`Field not found: ${fieldname}`)
		}
		// A stored list filter is [operator, value]. A flat [op, v1, v2, ...] is a
		// malformed multi-value filter — recover every value instead of silently
		// dropping the tail.
		let operator: Operators = "="
		let value = rawFilter
		if (Array.isArray(rawFilter)) {
			operator = rawFilter[0]
			value = rawFilter.length > 2 ? rawFilter.slice(1) : rawFilter[1]
		}
		const rowOperator = ROW_OPERATORS[operator] ?? (operator as FilterOperator)
		const expression = isDynamicValue(value as string)
		return {
			fieldname,
			field,
			operator: rowOperator,
			value: expression ? value : toRowValue(field, rowOperator, value),
			expression,
			fromSaved: true,
		}
	})
}

function getField(fieldname: string) {
	return fields.value.find((f) => f.fieldname === fieldname)
}

function toRowValue(field: FilterField, operator: FilterOperator, value: any): FilterValue {
	if (field.fieldtype === "Check") return [1, "1", true, "Yes"].includes(value) ? "Yes" : "No"
	if (isMultiValueOperator(operator)) {
		if (!isOptionField(field.fieldtype)) return Array.isArray(value) ? value.join(", ") : String(value ?? "")
		if (!Array.isArray(value)) return splitCommaValues(String(value ?? ""))
	}
	return value
}

function makeFiltersDict(rows: FilterRow[]): Filters {
	return rows
		.filter((row) => row.fromSaved || hasValue(row))
		.reduce((acc: Filters, row) => {
			acc[row.fieldname] = [SAVED_OPERATORS[row.operator] ?? (row.operator as Operators), toSavedValue(row)]
			return acc
		}, {})
}

function hasValue(row: FilterRow) {
	if (Array.isArray(row.value)) return row.value.length > 0
	return row.value !== "" && row.value != null
}

function toSavedValue(row: FilterRow) {
	if (row.expression) return row.value
	if (row.field.fieldtype === "Check") return row.value === "Yes" ? 1 : 0
	if (isMultiValueOperator(row.operator) && !Array.isArray(row.value)) {
		return splitCommaValues(String(row.value))
	}
	return row.value
}

function splitCommaValues(text: string): string[] {
	return text
		.split(",")
		.map((v) => v.trim())
		.filter(Boolean)
}

function isMultiValueOperator(operator: FilterOperator) {
	return operator === "in" || operator === "not in"
}

function getValueControl(row: FilterRow) {
	const control = valueControl(row)
	// Studio saves a like value as typed, without wrapping it in %
	if (row.operator === "like" || row.operator === "not like") {
		control.props.placeholder = "%John%"
	}
	return control
}

function getFieldOperators(field: FilterField) {
	const operators = getOperators(field.fieldtype, field.fieldname)
	if (LIKE_FIELDTYPES.includes(field.fieldtype)) return operators
	return operators.filter((operator) => operator.value !== "like" && operator.value !== "not like")
}

function isOffered(field: FilterField, operator: FilterOperator) {
	return getFieldOperators(field).some((option) => option.value === operator)
}

function getStartCondition(field: FilterField) {
	const condition = conditionFor(field)
	if (isOffered(field, condition.operator)) return condition
	const operator = getFieldOperators(field)[0].value
	return { ...condition, operator, value: defaultValueFor(field, operator) }
}

function addFilter(fieldname: string) {
	const field = getField(fieldname)
	if (!field) return
	filters.value = [...filters.value, { ...getStartCondition(field), field, expression: false }]
}

function setField(index: number, fieldname: string) {
	const field = getField(fieldname)
	if (!field) return
	const row = filters.value[index]
	const carried = carryOver(row, field, getFieldOperators(field))
	const next = isOffered(field, carried.operator) ? carried : getStartCondition(field)
	filters.value[index] = { ...next, field, expression: row.expression && next.value === row.value }
}

function setOperator(row: FilterRow, operator: FilterOperator) {
	row.operator = operator
	row.fromSaved = false
	if (operator === "is") row.expression = false
	if (!row.expression) row.value = defaultValueFor(row.field, operator)
}

function getExpressionToggleLabel(row: FilterRow) {
	return row.expression ? "Pick a value" : "Use a {{ }} expression"
}

function toggleExpression(row: FilterRow) {
	row.expression = !row.expression
	row.value = row.expression ? "" : defaultValueFor(row.field, row.operator)
}

function removeFilter(index: number) {
	filters.value = filters.value.filter((_, i) => i !== index)
}
</script>
