<template>
	<FormControl
		type="text"
		:modelValue="modelValue ?? ''"
		:placeholder="placeholder"
		autocomplete="off"
		@update:modelValue="emit('update:modelValue', $event)"
	>
		<template #suffix>
			<component
				:is="fieldtype === 'Datetime' ? DateTimePicker : DatePicker"
				:modelValue="isDynamicValue(modelValue ?? '') ? '' : modelValue"
				@update:modelValue="emit('update:modelValue', $event)"
			>
				<template #trigger="{ open, setOpen }">
					<button
						type="button"
						class="flex text-ink-gray-5 hover:text-ink-gray-8"
						aria-label="Pick a date"
						@click="setOpen(!open)"
					>
						<span class="lucide-calendar size-4" />
					</button>
				</template>
			</component>
		</template>
	</FormControl>
</template>

<script setup lang="ts">
import { DatePicker, DateTimePicker, FormControl } from "frappe-ui"
import { isDynamicValue } from "@/runtime/utils/code"
import type { Fieldtype } from "@/types"

withDefaults(
	defineProps<{
		modelValue?: string | null
		fieldtype: Fieldtype
		placeholder?: string
	}>(),
	{ placeholder: "Date or {{ expression }}" },
)

const emit = defineEmits<{ "update:modelValue": [value: string] }>()
</script>
