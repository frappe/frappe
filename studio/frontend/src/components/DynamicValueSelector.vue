<template>
	<Combobox
		size="sm"
		:options="comboboxOptions"
		class="!w-auto"
		side="left"
		align="start"
		:modelValue="null"
		@update:modelValue="(value) => value != null && emit('update:modelValue', String(value), bindVariable)"
	>
		<template #trigger>
			<IconButton
				:icon="isVariableBound ? Link2 : LucideCirclePlus"
				:label="isVariableBound ? 'Synced with variable. Click to change.' : 'Click to set dynamic value'"
				tooltipPlacement="left"
				class="mr-1"
				:class="attrs.class"
				size="sm"
				:tabIndex="-1"
			/>
		</template>

		<template #item-typed-path="{ query }">Use "{{ query.trim() }}"</template>

		<template #footer>
			<div
				class="flex items-center gap-1 border-t border-outline-gray-1 px-2 py-1 text-base"
				@mousedown.prevent
			>
				<Tooltip text="Changing the selected variable value will change the prop value and vice versa">
					<span class="lucide-info size-3 text-ink-gray-5" />
				</Tooltip>
				<Switch v-model="bindVariable" label="Sync with variable" class="w-full hover:bg-transparent" />
			</div>
		</template>
	</Combobox>
</template>

<script setup lang="ts">
import { computed, ref, unref, useAttrs, watch } from "vue"
import { Combobox, Switch, Tooltip } from "frappe-ui"
import IconButton from "@/components/IconButton.vue"
import useStudioStore from "@/stores/studioStore"
import useCanvasStore from "@/stores/canvasStore"
import useComponentEditorStore from "@/stores/componentEditorStore"
import Block from "@/runtime/utils/block"
import type { VariableOption } from "@/runtime/types/Studio/StudioPageVariable"
import type { StudioComponentInput } from "@/runtime/types/Studio/StudioComponent"
import type { SlotScope } from "@/types"
import { isObjectEmpty } from "@/utils/helpers"
import { getBindingType, getPathParts } from "@/runtime/utils/parseCode"
import { usePageScope } from "@/runtime/stores/codeStore"
import Link2 from "~icons/lucide/link-2"
import LucideCirclePlus from "~icons/lucide/circle-plus"

// Combobox drops `class` for a custom #trigger, so it goes on the trigger button itself
defineOptions({ inheritAttrs: false })
const attrs = useAttrs()

const props = defineProps<{ block?: Block; isVariableBound?: string | null; syncByDefault?: boolean }>()
const emit = defineEmits<{
	(event: "update:modelValue", value: string, bindVariable: boolean): void
}>()
const bindVariable = ref(!!props.isVariableBound || props.syncByDefault)

// the default also changes while the selector stays open, e.g. when the prop is cleared
watch(
	() => [props.isVariableBound, props.syncByDefault],
	() => {
		bindVariable.value = !!props.isVariableBound || props.syncByDefault
	},
)

const store = useStudioStore()
const canvasStore = useCanvasStore()
const pageScope = usePageScope()
const VALID_IDENTIFIER = /^[\p{ID_Start}_$][\p{ID_Continue}$]*$/u

const dynamicValueOptions = computed(() => {
	const groups = []

	if (canvasStore.editingMode === "component") {
		// Component context
		const declaredProps = useComponentEditorStore().declaredProps
		if (!isObjectEmpty(declaredProps)) {
			const componentContext: VariableOption[] = []
			declaredProps.map?.((prop: StudioComponentInput) => {
				componentContext.push({
					value: `props.${prop.input_name}`,
					label: `props.${prop.input_name}`,
					type: prop.type,
				})
			})
			groups.push({
				group: "Component Props",
				options: componentContext,
			})
		}
		const scriptBindings = Object.entries(props.block?.componentContext || {})
			.filter(([name]) => name !== "props" && name !== "inputs")
			.map(([name, value]) => {
				const isFunction = typeof value === "function"
				return { value: isFunction ? `${name}()` : name, label: name, type: isFunction ? "function" : "ref" }
			})
		if (scriptBindings.length > 0) {
			groups.push({ group: "Component Script", options: scriptBindings })
		}
	} else {
		// Variables group
		if (store.variableOptions.length > 0) {
			groups.push({
				group: "Variables",
				options: store.variableOptions,
			})
		}

		// Scoped slot props exposed by the enclosing component (Repeater's dataItem, List's item, ...)
		const slotScopeOptions = getSlotScopeOptions(props.block?.slotScope)
		if (slotScopeOptions.length) {
			groups.push({
				group: props.block?.isRepeated() ? "Repeater Scope" : "Slot Scope",
				options: slotScopeOptions,
			})
		}

		// Data Sources group
		const dataSourceOptions = Object.entries(pageScope.resources).flatMap(([resourceName, resource]) => {
			const isDocument = resource?.resource_type === "Document"
			const path = isDocument ? `${resourceName}.doc` : `${resourceName}.data`
			return getDataOptions(path, isDocument ? resource.doc : resource?.data, resourceName)
		})
		if (dataSourceOptions.length > 0) {
			groups.push({
				group: "Data Sources",
				options: dataSourceOptions,
			})
		}

		// Page script bindings group (refs/reactive/computed/functions
		const pageScriptOptions = Object.entries(pageScope.pageScriptBindings).flatMap(([name, binding]) => {
			const bindingType = getBindingType(binding)
			const value = bindingType === "function" ? `${name}()` : name
			const bindingValue = unref(binding)
			const fieldOptions = isResource(bindingValue)
				? getResourceOptions(name, bindingValue)
				: getFieldOptions(name, bindingValue)
			return [{ value, label: name, type: bindingType }, ...fieldOptions]
		})
		if (pageScriptOptions.length > 0) {
			groups.push({
				group: "Page Script",
				options: pageScriptOptions,
			})
		}
	}

	return groups
})

// Combobox normalizes every option's `type` to "option", so the binding type goes in `description`
const comboboxOptions = computed(() => {
	const optionValues = dynamicValueOptions.value.flatMap((group) =>
		group.options.map((option) => option.value),
	)
	return [
		...dynamicValueOptions.value.map((group) => ({
			...group,
			options: group.options.map(({ type, ...option }) => ({ ...option, description: type?.toLowerCase() })),
		})),
		{
			type: "custom" as const,
			key: "typed-path",
			label: "Use typed path",
			slot: "typed-path",
			condition: ({ query }: { query: string }) =>
				Boolean(query.trim()) &&
				!optionValues.includes(query.trim()) &&
				(!bindVariable.value || getPathParts(query.trim()) !== null),
			onClick: ({ query }: { query: string }) => emit("update:modelValue", query.trim(), bindVariable.value),
		},
	]
})

function getSlotScopeOptions(slotScope?: SlotScope | null): VariableOption[] {
	return Object.entries(slotScope || {}).flatMap(([name, value]) =>
		isFieldObject(value) ? getFieldOptions(name, value) : [{ value: name, label: name, type: typeof value }],
	)
}

// list rows get their fields from the Repeater or List row scope, so an array lists no fields
function getFieldOptions(path: string, value: unknown): VariableOption[] {
	if (!isFieldObject(value)) return []
	return Object.entries(value)
		.filter(([, fieldValue]) => typeof fieldValue !== "function")
		.map(([key, fieldValue]) => {
			const fieldPath = VALID_IDENTIFIER.test(key) ? `${path}.${key}` : `${path}[${JSON.stringify(key)}]`
			return { value: fieldPath, label: fieldPath, type: getValueType(fieldValue) }
		})
}

// frappe-ui resources carry no marker, so a resource is an object with `reload` and `data` or `doc`
function isResource(value: unknown): value is Record<string, unknown> {
	return isFieldObject(value) && typeof value.reload === "function" && ("doc" in value || "data" in value)
}

function getResourceOptions(name: string, resource: Record<string, unknown>): VariableOption[] {
	const dataPath = "doc" in resource ? `${name}.doc` : `${name}.data`
	const data = "doc" in resource ? resource.doc : resource.data
	return [...getDataOptions(dataPath, data, dataPath), ...getStateOptions(name, resource)]
}

function getDataOptions(path: string, data: unknown, label: string): VariableOption[] {
	return [{ value: path, label, type: getValueType(data) }, ...getFieldOptions(path, data)]
}

// a list or document resource keeps its loading and error state on the resource that fetches it
function getStateOptions(name: string, resource: Record<string, unknown>): VariableOption[] {
	const owners: [string, unknown][] = [
		[name, resource],
		[`${name}.list`, resource.list],
		[`${name}.get`, resource.get],
	]
	for (const [path, owner] of owners) {
		if (!isFieldObject(owner) || !("loading" in owner)) continue
		return ["loading", "error"].map((key) => ({
			value: `${path}.${key}`,
			label: `${path}.${key}`,
			type: getValueType(owner[key]),
		}))
	}
	return []
}

function isFieldObject(value: unknown): value is Record<string, unknown> {
	return Boolean(value) && typeof value === "object" && !Array.isArray(value)
}

function getValueType(value: unknown) {
	return Array.isArray(value) ? "array" : value == null ? "" : typeof value
}
</script>
