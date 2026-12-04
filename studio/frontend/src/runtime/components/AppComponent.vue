<template>
	<StudioComponentRenderer
		v-if="block.isStudioComponent && !isMissingStudioComponent"
		:studioComponent="block"
		:evaluationContext="evaluationContext"
		:listeners="mergedListeners"
	/>
	<template v-else-if="block.hasChildren() || block.hasComponentSlots()">
		<component
			ref="componentRef"
			v-if="showComponent"
			:is="componentName"
			v-bind="componentProps"
			v-on="mergedListeners"
			:data-component-id="block.componentId"
			:style="styles"
			:class="classes"
		>
			<!-- Only create a default slot from children when they exist; an empty slot would override the component’s fallback content.
			Workaround: v-for avoids a Vue issue where v-if on a slot prevents native elements from updating their children. -->
			<template v-for="slotName in block.hasChildren() ? ['default'] : []" :key="slotName" v-slot:[slotName]>
				<AppComponent v-for="child in block.children" :key="child.componentId" :block="child" />
			</template>

			<!-- Dynamically render named slots -->
			<template
				v-for="(slot, slotName) in block.componentSlots"
				:key="slotName"
				v-slot:[slotName]="slotProps"
			>
				<SlotScopeProvider :scope="slotProps" v-slot="forwardedAttrs">
					<AppComponent
						v-for="slotBlock in slot.slotContent"
						:block="slotBlock"
						:key="slotBlock.componentId"
						v-bind="forwardedAttrs"
					/>
				</SlotScopeProvider>
			</template>
		</component>
	</template>

	<!-- Rendering separately to avoid empty slots being passed as default slots to components like Dropdown -->
	<template v-else>
		<component
			ref="componentRef"
			v-if="showComponent"
			:is="componentName"
			v-bind="componentProps"
			v-on="mergedListeners"
			:data-component-id="block.componentId"
			:style="styles"
			:class="classes"
		/>
	</template>
</template>

<script setup lang="ts">
import Block from "@/runtime/utils/block"
import { computed, onMounted, ref, useAttrs, inject, type ComputedRef, h, getCurrentInstance } from "vue"
import type { ComponentPublicInstance } from "vue"
import { createResource } from "frappe-ui"
import { getComponentRoot, isObjectEmpty } from "@/runtime/utils/helpers"
import { useScreenSize } from "@/runtime/utils/useScreenSize"
import { isDynamicValue } from "@/runtime/utils/code"
import { resolveEventListener } from "@/runtime/utils/eventModifiers"
import useComponentInstance from "@/runtime/utils/useComponentInstance"

import { usePageScope } from "@/runtime/stores/codeStore"
import { toast } from "frappe-ui"
import type { SlotScope } from "@/runtime/types"
import type { Field } from "@/runtime/types/ComponentEvent"
import type { DataResult } from "@/runtime/types/Studio/StudioResource"

import StudioComponentRenderer from "@/runtime/components/StudioComponentRenderer.vue"
import SlotScopeProvider from "@/runtime/components/SlotScopeProvider.vue"
import { customVueComponentsRegistry } from "@/runtime/utils/customVueComponents"
import MissingComponent from "@/runtime/components/MissingComponent.vue"
import useComponentStore from "@/runtime/stores/componentStore"

const props = defineProps<{
	block: Block
	// The listeners that the user of a Studio Component set on it, for the component's root block.
	// They run in the user's scope, not in the scope of the component.
	listeners?: Record<string, Function | Function[]>
}>()

const isMissingStudioComponent = computed(
	() =>
		Boolean(window.is_preview) &&
		props.block.isStudioComponent &&
		useComponentStore().isComponentMissing(props.block.componentName),
)

const componentName = computed(() => {
	if (props.block.isContainer()) return props.block.originalElement || "div"
	let name = props.block.componentName
	if (window.is_preview && props.block.isCustomVueComponent) {
		name = customVueComponentsRegistry.value[name]
	}
	// the published app stays as it was: end users never see the banner
	if (window.is_preview && (isMissingStudioComponent.value || !name || isUnregistered(name))) {
		return h(MissingComponent, { componentName: props.block.componentName })
	}
	return name
})

// e.g. a frappe-ui component that a later version removed: Vue would render it as an empty unknown element
const registeredComponents = getCurrentInstance()?.appContext.components ?? {}
const isUnregistered = (name: unknown) =>
	typeof name === "string" && /^[A-Z]/.test(name) && !(name in registeredComponents)

const componentRef = ref<ComponentPublicInstance | null>(null)

const { currentBreakpoint } = useScreenSize()
const styles = computed(() => {
	const _styles = props.block.getStyles(currentBreakpoint.value)
	Object.entries(_styles).forEach(([key, value]) => {
		if (value) {
			if (isDynamicValue(value.toString())) {
				_styles[key] = pageScope.getDynamicValue(value.toString(), evaluationContext.value)
			}
		}
	})
	return _styles
})
const classes = computed(() => {
	return [attrs.class, ...props.block.getClasses()]
})

const pageScope = usePageScope()
const slotScope = inject<ComputedRef<SlotScope> | null>("slotScope", null)
const componentContext = inject<ComputedRef | null>("componentContext", null)
const componentScriptContext = inject<ComputedRef | null>("componentScriptContext", null)

const evaluationContext = computed(() => {
	return {
		...slotScope?.value,
		...componentContext?.value,
	}
})

const getComponentProps = () => {
	if (isObjectEmpty(props.block) || props.block.isRoot()) return []

	const propValues = props.block.getPropsAndAttributes()
	Object.entries(propValues).forEach(([propName, propValue]) => {
		if (propValue?.$type === "variable") {
			propValues[propName] = pageScope.getValueFromVariable(propValue.name, evaluationContext.value)
		} else {
			propValues[propName] = pageScope.evaluateDynamicValues(propValue, evaluationContext.value)
		}
	})
	return propValues
}

// 2-way binding
const vModelListeners = computed(() => {
	if (isObjectEmpty(props.block) || props.block.isRoot()) return {}

	const listeners: Record<string, Function> = {}
	const propValues = props.block.getPropsAndAttributes()

	Object.entries(propValues).forEach(([propName, propValue]) => {
		if (propValue?.$type === "variable") {
			const eventName = `update:${propName}`
			listeners[eventName] = (newValue: any) => {
				pageScope.setValueInVariable(
					propValue.name,
					newValue,
					evaluationContext.value,
					componentScriptContext?.value,
				)
			}
		}
	})
	return listeners
})

const attrs = useAttrs()
const componentProps = computed(() => {
	return {
		...getComponentProps(),
		...attrs,
	}
})

// visibility
const showComponent = computed(() => {
	if (props.block.visibilityCondition) {
		return pageScope.getDynamicValue(props.block.visibilityCondition, evaluationContext.value)
	}
	return true
})

// events
type Listener = (...args: any[]) => any
type ListenerMap = Record<string, Listener | Listener[]>

const componentInstance = useComponentInstance(() => props.block)
const componentEmits = computed<string[]>(() => componentInstance.value?.emits || [])

const componentEvents = computed(() => {
	const events: ListenerMap = {}
	Object.entries(props.block.componentEvents).forEach(([eventName, event]) => {
		const handler = getEventHandler(event)
		if (!handler) return
		const { name, listener } = resolveEventListener(eventName, handler, componentEmits.value)
		addListener(events, name, listener)
	})
	return events
})

function getEventHandler(event: any): Listener | undefined {
	if (event.action === "Insert a Document") {
		return (...eventArgs: any[]) => {
			const fields: Record<string, any> = {}
			event.fields.forEach((field: Field) => {
				fields[field.field] = pageScope.getValueFromVariable(field.value, evaluationContext.value)
			})
			event.eventArgs = eventArgs
			createResource({
				url: "frappe.client.insert",
				method: "POST",
				params: { doc: { doctype: event.doctype, ...fields } },
				onSuccess: handleSuccess(event),
				onError: handleError(event),
			}).submit()
		}
	} else if (event.action === "Run Script") {
		return (...eventArgs: any[]) => {
			pageScope.executeUserScript(event.script, slotScope?.value, componentScriptContext?.value, eventArgs)
		}
	}
}

const mergedListeners = computed(() => {
	const merged: ListenerMap = {}
	for (const [name, listener] of Object.entries(vModelListeners.value)) {
		addListener(merged, name, listener as Listener)
	}
	for (const [name, listener] of Object.entries(componentEvents.value)) {
		const handlers = Array.isArray(listener) ? listener : [listener]
		handlers.forEach((handler) => addListener(merged, name, handler))
	}
	for (const [name, listener] of Object.entries(props.listeners || {})) {
		const handlers = Array.isArray(listener) ? listener : [listener]
		handlers.forEach((handler) => addListener(merged, name, handler as Listener))
	}
	return merged
})

function addListener(map: ListenerMap, name: string, listener: Listener) {
	const existing = map[name]
	if (!existing) {
		map[name] = listener
	} else if (Array.isArray(existing)) {
		existing.push(listener)
	} else {
		map[name] = [existing, listener]
	}
}

const handleSuccess = (event: any) => (data: DataResult) => {
	if (event.on_success === "script" && event.on_success_script) {
		return pageScope.handleSuccess(
			event.on_success_script,
			data,
			slotScope?.value,
			componentScriptContext?.value,
			event.eventArgs,
		)
	} else {
		if (event.action === "Insert a Document") {
			toast.success(event.success_message || `${event.doctype} created`)
		}
	}
}

const handleError = (event: any) => (error: any) => {
	if (event.on_error === "script" && event.on_error_script) {
		return pageScope.handleError(
			event.on_error_script,
			error,
			slotScope?.value,
			componentScriptContext?.value,
			event.eventArgs,
		)
	} else {
		if (event.action === "Insert a Document") {
			toast.error(event.error_message || `Error creating ${event.doctype}`)
		}
	}
}

onMounted(() => {
	// the shown option's element is the root here, and it keeps its own id
	if (props.block.componentName === "Variants") return
	const componentRoot = getComponentRoot(componentRef)
	if (componentRoot) {
		// explicitly set data-component-id for frappeui components with inheritAttrs: false
		componentRoot.setAttribute("data-component-id", props.block.componentId)
	}
})
</script>
