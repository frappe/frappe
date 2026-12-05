<template>
	<div
		v-if="error"
		class="flex flex-col gap-2 border border-outline-red-3 p-2 text-ink-red-5"
		ref="componentRef"
	>
		<p class="text-sm-semibold">An error occurred while rendering {{ block.componentName }}:</p>
		<pre class="text-xs">{{ error }}</pre>
	</div>

	<!-- nested overlay nodes (sub-dialogs) are collapsed into cards instead of rendering inline -->
	<template v-else-if="isOverlayNode"></template>

	<StudioComponentWrapper
		v-else-if="block.isStudioComponent && !isMissingStudioComponent"
		:studioComponent="block"
		:evaluationContext="evaluationContext"
		:breakpoint="breakpoint"
	/>
	<StudioComponentEditorWrapper
		v-else-if="isEditingComponent"
		:studioComponent="block"
		:breakpoint="breakpoint"
	/>

	<template v-else-if="block.hasChildren() || block.hasComponentSlots()">
		<component
			v-if="showComponent"
			:is="componentName"
			v-bind="componentProps"
			v-on="vModelListeners"
			:data-component-id="block.componentId"
			:data-breakpoint="breakpoint"
			:style="styles"
			:class="classes"
			ref="componentRef"
		>
			<!-- Only create a default slot from children when they exist; an empty slot would override the component’s fallback content.
			Workaround: v-for avoids a Vue issue where v-if on a slot prevents native elements from updating their children. -->
			<template v-for="slotName in block.hasChildren() ? ['default'] : []" :key="slotName" v-slot:[slotName]>
				<StudioComponent
					v-for="child in block.children"
					:key="child.componentId"
					:block="child"
					:breakpoint="breakpoint"
				/>
			</template>

			<!-- Dynamically render named slots -->
			<template
				v-for="(slot, slotName) in block?.componentSlots"
				:key="slotName"
				v-slot:[slotName]="slotProps"
			>
				<SlotScopeProvider v-if="slot.slotContent.length" :scope="slotProps" v-slot="forwardedAttrs">
					<StudioComponent
						v-for="slotBlock in slot.slotContent"
						:key="slotBlock.componentId"
						:block="slotBlock"
						v-bind="forwardedAttrs"
						:class="slotClasses"
						:data-slot-id="slot.slotId"
						:data-slot-name="slotName"
						:data-component-id="block.componentId"
					/>
				</SlotScopeProvider>
				<!-- drop target for an empty slot. It fills free space but has no fixed width, so it
				     does not push out content beside it. -->
				<div
					v-else
					:class="[slotClasses, 'min-h-5 min-w-5 grow self-stretch']"
					:data-slot-id="slot.slotId"
					:data-slot-name="slotName"
					:data-component-id="block.componentId"
					:data-breakpoint="breakpoint"
				/>
			</template>
		</component>
	</template>

	<!-- Rendering separately to avoid empty slots being passed as default slots to components like Dropdown -->
	<template v-else>
		<component
			v-if="showComponent"
			:is="componentName"
			v-bind="componentProps"
			v-on="vModelListeners"
			:data-component-id="block.componentId"
			:data-breakpoint="breakpoint"
			:style="styles"
			:class="classes"
			ref="componentRef"
		/>
	</template>

	<teleport :to="canvasProps.overlayElement" v-if="canvasProps?.overlayElement">
		<!-- prettier-ignore -->
		<ComponentEditor
			v-if="loadEditor"
			ref="editor"
			:block="block.extendedFromComponent || block"
			:breakpoint="breakpoint"
			:isSelected="isSelected"
			:isPrimaryInstance="isPrimaryInstance"
			:target="(target as HTMLElement)"
		/>
	</teleport>
</template>

<script setup lang="ts">
import {
	computed,
	ref,
	watch,
	watchEffect,
	useAttrs,
	inject,
	ComputedRef,
	onErrorCaptured,
	h,
	getCurrentInstance,
} from "vue"
import type { ComponentPublicInstance } from "vue"
import { useEventListener } from "@vueuse/core"
import StudioComponentWrapper from "@/components/StudioComponentWrapper.vue"
import SlotScopeProvider from "@/runtime/components/SlotScopeProvider.vue"
import ComponentEditor from "@/components/ComponentEditor.vue"
import StudioComponentEditorWrapper from "@/components/StudioComponentEditorWrapper.vue"
import { customVueComponentsRegistry } from "@/runtime/utils/customVueComponents"

import Block from "@/runtime/utils/block"
import useCanvasStore from "@/stores/canvasStore"
import useStudioStore from "@/stores/studioStore"
import { getBlockInfo, getComponentRoot, isObjectEmpty } from "@/utils/helpers"
import { isReorderable, startBlockReorder } from "@/utils/useBlockReorder"
import { getEditorVariantChoice } from "@/runtime/utils/variants"
import { isDynamicValue } from "@/runtime/utils/code"

import type { CanvasProps } from "@/types/StudioCanvas"
import type { SlotScope } from "@/types"
import type { HTML } from "@/runtime/components/core"
import MissingComponent from "@/runtime/components/MissingComponent.vue"
import { usePageScope } from "@/runtime/stores/codeStore"
import useComponentStore from "@/runtime/stores/componentStore"

const props = withDefaults(
	defineProps<{
		block: Block
		breakpoint?: string
		isEditingComponent?: boolean
	}>(),
	{
		breakpoint: "desktop",
	},
)

defineOptions({
	inheritAttrs: false,
})

const store = useStudioStore()
const canvasStore = useCanvasStore()
const componentStore = useComponentStore()
const pageScope = usePageScope()

const isComponentReady = ref(false)
const editor = ref<InstanceType<typeof ComponentEditor> | InstanceType<typeof HTML> | null>(null)

const isEmptyContainer = computed(
	() => props.block.isContainer() && !props.block.isRoot() && !props.block.hasChildren(),
)
const classes = computed(() => {
	const outline = needsEmptyOutline.value
		? "outline-dashed outline-1 -outline-offset-1 outline-[var(--outline-gray-4)]"
		: "outline-none"
	return [attrs.class, "__studio_component__", outline, "select-none", ...props.block.getClasses()]
})
const slotClasses = ["__studio_component_slot__", "outline-none", "select-none"]

const canvasProps = inject("canvasProps") as CanvasProps

const rendersProxy = computed(() => {
	if (canvasStore.editingMode === "page" || props.block.isContainer()) return false
	return Boolean(props.block.getProxyComponent())
})

const styles = computed(() => {
	// Isolate proxies from block styles entirely since they never reach a teleported overlay at runtime,
	// and falling through onto a proxy they'd clobber its placement.
	if (rendersProxy.value) return {}
	const _styles = { ...props.block.getStyles(props.breakpoint) }
	Object.entries(_styles).forEach(([key, value]) => {
		if (value) {
			if (isDynamicValue(value.toString())) {
				_styles[key] = pageScope.getDynamicValue(value.toString(), evaluationContext.value)
			}
		}
	})
	return _styles
})

const isOverlayNode = computed(() => {
	return (
		canvasStore.editingMode !== "page" &&
		props.block.isOverlayNode() &&
		props.block.componentId !== canvasStore.primaryOverlayId
	)
})

const isMissingStudioComponent = computed(
	() => props.block.isStudioComponent && componentStore.isComponentMissing(props.block.componentName),
)

const componentName = computed(() => {
	if (props.block.isContainer()) return props.block.originalElement || "div"

	let name = rendersProxy.value ? props.block.getProxyComponent() : props.block.componentName

	if (props.block.isCustomVueComponent) {
		name = customVueComponentsRegistry.value[name]
	}
	if (isMissingStudioComponent.value || !name || isUnregistered(name)) {
		return h(MissingComponent, { componentName: props.block.componentName })
	}
	return name
})

// e.g. a frappe-ui component that a later version removed: Vue would render it as an empty unknown element
const registeredComponents = getCurrentInstance()?.appContext.components ?? {}
const isUnregistered = (name: unknown) =>
	typeof name === "string" && /^[A-Z]/.test(name) && !(name in registeredComponents)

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
	// exclude class/style here so they don't clobber the block's own
	// class/style props (e.g. an icon's `h-6 w-6` sizing), which would render it invisible.
	const { class: _class, style: _style, ...restAttrs } = attrs
	return {
		...getComponentProps(),
		...restAttrs,
	}
})

const componentRef = ref<ComponentPublicInstance | null>(null)

// visibility
const showComponent = computed(() => {
	if (props.block.visibilityCondition) {
		return pageScope.getDynamicValue(props.block.visibilityCondition, evaluationContext.value)
	}
	return true
})

// block hovering and selection
const isHovered = ref(false)
const isSelected = computed(() => canvasStore.activeCanvas?.selectedBlockIds?.has(props.block.componentId))

watch(
	isSelected,
	(selected) => {
		if (selected && slotScope?.value && !props.block.slotScope) {
			props.block.setSlotScope(slotScope.value)
		} else if (!selected && props.block.slotScope) {
			props.block.setSlotScope(null)
		}
	},
	{ immediate: true },
)

// Show component editor only on the first instance; the rest render as faint outlines
const isPrimaryInstance = computed(() => {
	const placedBlock = props.block.extendedFromComponent || props.block
	if (!placedBlock.isRepeated()) return true
	const instanceIndex = slotScope?.value?.dataIndex
	return instanceIndex === undefined || instanceIndex === 0
})

const isVariantsBlock = props.block.componentName === "Variants"
// A Variants block swaps its rendered option in place. The instance stays, but its root
// element is replaced, and `target` cannot see that on its own.
const targetRevision = ref(0)
if (isVariantsBlock) {
	watch(
		() => getEditorVariantChoice(props.block.componentId, props.block.children.length),
		() => targetRevision.value++,
		{ flush: "post" },
	)
}

const target = computed<HTMLElement | null>(() => {
	void targetRevision.value
	if (!componentRef.value) return null
	const root = getComponentRoot(componentRef)
	// after a swap the instance can still hold the root it has just removed
	if ((root instanceof HTMLElement || root instanceof SVGElement) && root.isConnected) {
		return root as HTMLElement
	}
	// no usable root element: a renderless root (Popover), or a Variants block
	return document.querySelector(
		`[data-component-id="${targetBlockId()}"][data-breakpoint="${props.breakpoint}"]`,
	) as HTMLElement | null
})

const hasVisibleBox = ref(false)
watchEffect(
	() => {
		if (!isEmptyContainer.value || !target.value) {
			hasVisibleBox.value = false
			return
		}
		// getComputedStyle is not reactive, so track what can restyle the element
		void [styles.value, props.block.getClasses().join(" "), componentProps.value, store.isDark]
		const style = getComputedStyle(target.value)
		const shadowColors = style.boxShadow.match(/[a-z-]+\([^)]*\)/g) ?? []
		hasVisibleBox.value =
			!isTransparent(style.backgroundColor) ||
			style.backgroundImage !== "none" ||
			shadowColors.some((color) => !isTransparent(color)) ||
			["top", "right", "bottom", "left"].some(
				(side) =>
					style.getPropertyValue(`border-${side}-width`) !== "0px" &&
					!isTransparent(style.getPropertyValue(`border-${side}-color`)),
			)
	},
	{ flush: "post" },
)
const needsEmptyOutline = computed(() => isEmptyContainer.value && !hasVisibleBox.value)

// clamped like the runtime does, so a stale choice still points at a rendered option
function targetBlockId() {
	if (!isVariantsBlock || !props.block.children.length) return props.block.componentId
	const index = getEditorVariantChoice(props.block.componentId, props.block.children.length)
	return props.block.children[index]?.componentId ?? props.block.componentId
}

const loadEditor = computed(() => {
	return (
		!props.block.isChildOfComponent &&
		target.value &&
		isComponentReady.value &&
		props.block.getStyle("display") !== "none" &&
		((isSelected.value && props.breakpoint === canvasStore.activeCanvas?.activeBreakpoint) ||
			(isHovered.value && canvasStore.activeCanvas?.hoveredBreakpoint === props.breakpoint)) &&
		!canvasProps?.scaling &&
		!canvasProps?.panning
	)
})

const handleMouseOver = (e: MouseEvent) => {
	canvasStore.activeCanvas?.setHoveredBlock(props.block.componentId)
	canvasStore.activeCanvas?.setHoveredBreakpoint(props.breakpoint)
	e.stopPropagation()
}

const handleMouseLeave = (e: MouseEvent) => {
	if (canvasStore.activeCanvas?.hoveredBlock === props.block.componentId) {
		canvasStore.activeCanvas.setHoveredBlock(null)
		e.stopPropagation()
	}
}

const getClickedComponent = (e: MouseEvent) => {
	const targetElement = e.target as HTMLElement
	const componentId = targetElement
		?.closest?.("[data-component-id]:not(.__studio_component_child__)")
		?.getAttribute("data-component-id")
	if (componentId) {
		return canvasStore.activeCanvas?.findBlock(componentId)
	}
}

// Press-and-drag any block to reorder it in one gesture (no need to select
// first). The threshold inside startBlockReorder means a plain click still
// falls through to handleClick for selection.
const handleMouseDown = (e: MouseEvent) => {
	if (e.button !== 0 || store.mode !== "select") return
	const block = getClickedComponent(e)
	const breakpoint = getBlockInfo(e).breakpoint || props.breakpoint
	if (!block || !isReorderable(block, breakpoint)) return
	// every ancestor block listens too; only the deepest one owns the drag
	e.stopPropagation()
	startBlockReorder(e, block, breakpoint)
}

const handleClick = (e: MouseEvent) => {
	if (canvasStore.preventClick) {
		e.stopPropagation()
		e.preventDefault()
		return
	}
	const block = getClickedComponent(e) || props.block
	canvasStore.activeCanvas?.selectBlock(block, e)
	if (slotScope?.value) {
		block.setSlotScope(slotScope.value)
	}

	const slotName = (e.target as HTMLElement).dataset.slotName
	if (slotName) {
		const slot = block.getSlot(slotName)
		if (slot) {
			canvasStore.activeCanvas?.selectSlot(slot)
		}
	}

	e.stopPropagation()
	e.preventDefault()
}

// Selection/hover listen natively on the rendered root, NOT via template events — those become
// event props and can't attach when the component renders a fragment root (e.g. ListRows)
useEventListener(target, "mousedown", handleMouseDown)
useEventListener(target, "click", handleClick)
useEventListener(target, "mouseover", handleMouseOver)
useEventListener(target, "mouseleave", handleMouseLeave)

watch(
	() => canvasStore.activeCanvas?.hoveredBlock,
	(newValue, oldValue) => {
		if (newValue === props.block.componentId) {
			isHovered.value = true
		} else if (oldValue === props.block.componentId) {
			isHovered.value = false
		}
	},
)

watch(
	() => componentRef.value,
	() => {
		if (!componentRef.value) return
		// set data attrs for the components which only bind styles and class to the actual root
		// element. A Variants block's root is the shown option's element, which keeps its own id.
		if (!isVariantsBlock && target.value && target.value instanceof Element) {
			target.value?.setAttribute("data-component-id", props.block.componentId)
			target.value?.setAttribute("data-breakpoint", props.breakpoint)
		}
		isComponentReady.value = true
	},
	{ immediate: true },
)

watch(
	() => componentContext?.value,
	(newContext) => {
		if (canvasStore.editingMode === "component" && newContext) {
			props.block.setComponentContext(newContext)
		}
	},
	{ deep: true, immediate: true },
)

const error = ref<Error | null>(null)
onErrorCaptured((err, _instance, info) => {
	const isRouterError = err.message.includes("No match for")
	if (isRouterError) {
		error.value = null
		return false
	}
	console.error(
		`Error while rendering StudioComponent ${props.block.componentName} ${props.block.componentId}:\n`,
		`source: ${info}\n`,
		`error: ${err}`,
	)
	error.value = err
	return false
})

watch(componentProps, () => {
	if (error.value) {
		error.value = null
	}
})

function isTransparent(color: string) {
	return /(rgba\(.*,|\/)\s*0\)$/.test(color)
}
</script>
