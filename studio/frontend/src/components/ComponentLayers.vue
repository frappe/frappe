<template>
	<div ref="rootContainer" class="relative">
		<Draggable
			class="component-tree"
			:list="blocks"
			item-key="componentId"
			:group="{ name: 'component-tree', pull: 'clone', put: true }"
			@add="updateParent"
			:disabled="blocks.length && blocks[0].isRoot()"
			:force-fallback="true"
			:fallback-class="'!hidden'"
			:fallback-on-body="false"
			:delay="100"
			:delay-on-touch-only="false"
			:sort="false"
			:move="checkMove"
			@start="onDragStart"
			@end="onDragEnd"
		>
			<template #item="{ element }">
				<div
					:data-component-layer-id="element.componentId"
					:data-indent="indent"
					:title="element.componentId"
					class="component-layer-item relative min-w-24 cursor-pointer select-none rounded-4 border border-transparent bg-surface-base bg-opacity-50 text-base text-ink-gray-6"
					:class="{
						'border-outline-blue-5 !bg-surface-blue-2':
							canvasStore.layerDraggingOverBlock === element.componentId,
					}"
					@click.stop="openBlockEditor(element, $event)"
					@mouseover.stop="
						!canvasStore.isDragging && canvasStore.activeCanvas?.setHoveredBlock(element.componentId)
					"
					@mouseleave.stop="!canvasStore.isDragging && canvasStore.activeCanvas?.setHoveredBlock(null)"
				>
					<span
						class="group my-[7px] flex items-center gap-1.5 pr-[2px] font-medium"
						:style="{ paddingLeft: `${indent}px` }"
						:class="{
							'!opacity-50': !element.isVisible() || isParentHidden,
						}"
					>
						<span
							v-if="isExpandable(element)"
							:class="isExpanded(element) ? 'lucide-chevron-down' : 'lucide-chevron-right'"
							class="h-3 w-3"
							@click.stop="toggleExpanded(element)"
						/>
						<component
							:is="element.getIcon()"
							class="h-3 w-3"
							:class="{
								'text-ink-purple-5 opacity-80': element.isStudioComponent,
								'text-ink-green-6 opacity-80': element.isCustomVueComponent,
							}"
						/>
						<span
							class="layer-label min-h-[1em] min-w-[2em] max-w-64 scroll-my-16 truncate"
							:class="{
								'text-ink-purple-5 opacity-80': element.isStudioComponent,
								'text-ink-green-6 opacity-80': element.isCustomVueComponent,
							}"
							:contenteditable="element.editable"
							:title="element.blockId"
							@dblclick="startRename($event, element)"
							@keydown.enter.stop.prevent="element.editable = false"
							@blur="setBlockName($event, element)"
						>
							{{ element.getBlockDescription() }}
						</span>

						<LucideRepeat
							v-if="element.isRepeated()"
							title="Repeated for each data item"
							class="h-3 w-3 shrink-0 text-ink-gray-4"
						/>

						<!-- toggle visibility -->
						<div class="ml-auto flex items-center gap-2">
							<div
								v-if="element.isStudioComponent"
								title="Edit component"
								class="invisible cursor-pointer group-hover:visible"
								@click.stop="editComponent(element)"
							>
								<LucidePenLine class="h-3 w-3" />
							</div>
							<div
								v-if="element.hasVisibilityCondition()"
								title="Toggle visibility condition"
								class="invisible cursor-pointer group-hover:visible"
								@click.stop="element.toggleVisibilityCondition()"
							>
								<span
									:class="element.visibilityCondition ? 'lucide-zap' : 'lucide-zap-off'"
									class="h-3 w-3"
								/>
							</div>
							<span
								v-if="!element.isRoot() && !isParentHidden"
								:class="element.isVisible() ? 'lucide-eye' : 'lucide-eye-off'"
								class="invisible mr-2 h-3 w-3 cursor-pointer group-hover:visible"
								@click.stop="element.toggleVisibility()"
							/>
						</div>
						<span v-if="element.isRoot()" class="ml-auto mr-2 text-sm capitalize text-ink-gray-4">
							{{ canvasStore.activeCanvas?.activeBreakpoint }}
						</span>
					</span>
					<div v-show="canShowChildLayer(element)">
						<ComponentLayers
							:blocks="element.children"
							:is-parent-hidden="isParentHidden || !element.isVisible()"
							:ref="(el: unknown) => trackLayer(childLayers, element.componentId, el)"
							:indent="childIndent"
						/>
					</div>

					<div v-show="canShowSlotLayer(element)">
						<div
							v-for="(slot, slotName) in element.componentSlots"
							:key="slot.slotId"
							:data-slot-layer-id="slot.slotId"
							:data-slot-name="slotName"
							:data-slot-parent-id="slot.parentBlockId"
							:title="slot.slotName"
							class="relative min-w-24 cursor-pointer select-none rounded-4 border border-transparent bg-surface-base bg-opacity-50 text-base text-ink-gray-6"
							:class="{
								'border-outline-blue-5 !bg-surface-blue-2': canvasStore.layerDraggingOverSlot === slot.slotId,
							}"
							@click.stop="canvasStore.activeCanvas?.selectSlot(slot)"
						>
							<div
								class="group my-[7px] flex items-center gap-1.5 pr-[2px] font-medium"
								:style="{ paddingLeft: `${childIndent}px` }"
							>
								<span
									v-if="isSlotExpandable(slot)"
									:class="isSlotExpanded(slot) ? 'lucide-chevron-down' : 'lucide-chevron-right'"
									class="h-3 w-3"
									@click.stop="toggleSlotExpanded(slot)"
								/>
								<SlotIcon class="h-3 w-3" />
								<span class="min-h-[1em] min-w-[2em] truncate" :title="slot.slotName">#{{ slotName }}</span>
							</div>

							<div v-if="isSlotExpanded(slot)">
								<ComponentLayers
									:blocks="slot.slotContent"
									:ref="(el: unknown) => trackLayer(slotLayers, slot.slotId, el)"
									:indent="slotIndent"
								/>
							</div>
						</div>
					</div>
				</div>
			</template>
		</Draggable>
		<!-- Drop indicator line -->
		<div
			v-if="showDropIndicator"
			class="pointer-events-none absolute h-0.5 bg-surface-blue-6 transition-none"
			:style="{
				top: dropIndicatorTop + 'px',
				left: dropIndicatorLeft + 'px',
				width: 'calc(100% - ' + dropIndicatorLeft + 'px)',
			}"
		></div>
	</div>
</template>

<script setup lang="ts">
import { ref, watch, computed, nextTick } from "vue"
import Draggable from "vuedraggable"

import ComponentLayers from "@/components/ComponentLayers.vue"

import useCanvasStore from "@/stores/canvasStore"
import Block from "@/runtime/utils/block"
import useComponentEditorStore from "@/stores/componentEditorStore"
import SlotIcon from "@/components/Icons/SlotIcon.vue"
import LucideRepeat from "~icons/lucide/repeat"
import LucidePenLine from "~icons/lucide/pen-line"
import type { Slot } from "@/types"

type LayerInstance = InstanceType<typeof ComponentLayers>

const props = withDefaults(
	defineProps<{
		blocks: Block[]
		indent?: number
		isParentHidden?: boolean
	}>(),
	{
		blocks: () => [],
		indent: 10,
		isParentHidden: false,
	},
)

const canvasStore = useCanvasStore()
const rootContainer = ref<HTMLElement | null>(null)
const childLayers = new Map<string, LayerInstance>()
const slotLayers = new Map<string, LayerInstance>()
const trackLayer = (layers: Map<string, LayerInstance>, id: string, el: unknown) => {
	if (el) {
		layers.set(id, el as LayerInstance)
	} else {
		layers.delete(id)
	}
}

interface LayerBlock extends Block {
	editable: boolean
}

const startRename = async (ev: MouseEvent, block: LayerBlock) => {
	const label = ev.currentTarget as HTMLElement
	block.editable = true
	await nextTick()
	label.focus()
	window.getSelection()?.selectAllChildren(label)
}

const setBlockName = (ev: Event, block: LayerBlock) => {
	const target = ev.target as HTMLElement
	block.blockName = target.innerText.trim()
	block.editable = false
}

// expand layers
const expandedLayers = ref(new Set(["root"]))
const childIndent = props.indent + 16

const isExpanded = (block: Block) => {
	return expandedLayers.value.has(block.componentId)
}

const toggleExpanded = (block: Block) => {
	if (block.isRoot()) {
		return
	}
	if (!blockExists(block)) {
		const child = [...childLayers.values()].find((layer) => layer.blockExistsInTree(block))
		if (child) {
			child.toggleExpanded(block)
		}
	}
	if (isExpanded(block)) {
		expandedLayers.value.delete(block.componentId)
	} else {
		expandedLayers.value.add(block.componentId)
	}
}

const blockExists = (block: Block) => {
	return props.blocks.find((b) => b.componentId === block.componentId)
}

const blockExistsInTree = (block: Block): boolean => {
	if (blockExists(block)) {
		return true
	}
	for (const layer of childLayers.values()) {
		if (layer.blockExistsInTree(block)) {
			return true
		}
	}
	return false
}

const canShowChildLayer = (block: Block) => {
	return isExpanded(block) && block.hasChildren()
}

const isExpandable = (block: Block) => {
	return (block.hasChildren() || block.hasComponentSlots()) && !block.isRoot()
}

// slots
const expandedSlots = ref<Set<string>>(new Set())

const isSlotExpanded = (slot: Slot) => {
	return expandedSlots.value.has(slot.slotId)
}

const isSlotExpandable = (slot: Slot) => {
	return slot.slotContent.length > 0
}

const toggleSlotExpanded = (slot: Slot) => {
	if (expandedSlots.value.has(slot.slotId)) {
		expandedSlots.value.delete(slot.slotId)
	} else {
		expandedSlots.value.add(slot.slotId)
	}
}

const canShowSlotLayer = (block: Block) => {
	return isExpanded(block) && block.hasComponentSlots()
}

const editComponent = (block: Block) => {
	useComponentEditorStore().editComponent(block.componentName)
}

const openBlockEditor = (block: Block, e: MouseEvent) => {
	const isRenderedOnCanvas = block.componentId === canvasStore.primaryOverlayId
	if (!isRenderedOnCanvas && block.editInFragmentMode()) {
		const parentBlock = block.getParentBlock()
		canvasStore.editOnCanvas(
			block,
			(newBlock: Block) => parentBlock?.replaceChild(block, newBlock),
			`Save ${block.componentName}`,
		)
	} else {
		canvasStore.activeCanvas?.selectBlock(block, e, false)
	}
}

// --- Drag & drop reordering ---
interface DragState {
	draggedElement: HTMLElement | null
	hoverTarget: HTMLElement | null
	hoverPosition: "before" | "after" | "inside" | null
	hoverSlot: { parentId: string; slotName: string } | null
}

const showDropIndicator = ref(false)
const dropIndicatorTop = ref(0)
const dropIndicatorLeft = ref(0)
const dragState: DragState = { draggedElement: null, hoverTarget: null, hoverPosition: null, hoverSlot: null }

const clearDragState = () => {
	Object.assign(dragState, { draggedElement: null, hoverTarget: null, hoverPosition: null, hoverSlot: null })
}

const resetDropIndicators = () => {
	showDropIndicator.value = false
	canvasStore.layerDraggingOverBlock = null
	canvasStore.layerDraggingOverSlot = null
}

const checkMove = () => false // Prevent automatic reordering

const onDragStart = (event: any) => {
	canvasStore.isDragging = true
	resetDropIndicators()
	dragState.draggedElement = event.item
	document.addEventListener("mousemove", onMouseMove)
}

const updateDropIndicator = (layerItem: HTMLElement, relativeY: number, elementHeight: number) => {
	if (!rootContainer.value) return

	const rect = layerItem.getBoundingClientRect()
	const containerRect = rootContainer.value.getBoundingClientRect()
	const indent = parseInt(layerItem.dataset.indent || "0", 10)
	const showAbove = relativeY < elementHeight / 2

	dropIndicatorTop.value = showAbove ? rect.top - containerRect.top : rect.bottom - containerRect.top
	dropIndicatorLeft.value = indent
	dragState.hoverPosition = showAbove ? "before" : "after"

	showDropIndicator.value = indent === 0 && showAbove ? false : true
}

const onMouseMove = (event: MouseEvent) => {
	const draggedElement = dragState.draggedElement
	if (!draggedElement) return

	const target = document.elementFromPoint(event.clientX, event.clientY)
	const slotRow = target?.closest("[data-slot-layer-id]") as HTMLElement | null
	const layerItem = target?.closest(".component-layer-item") as HTMLElement | null

	// Hovering a slot header row (deeper than the nearest block row) targets the slot itself
	if (slotRow && (!layerItem || layerItem.contains(slotRow)) && !draggedElement.contains(slotRow)) {
		hoverSlot(slotRow)
		return
	}

	if (!layerItem || layerItem === draggedElement || draggedElement.contains(layerItem)) {
		resetDropIndicators()
		dragState.hoverSlot = null
		return
	}

	const componentId = layerItem.dataset.componentLayerId
	const block = canvasStore.activeCanvas?.findBlock(componentId!)

	if (!block) {
		resetDropIndicators()
		return
	}

	const rect = layerItem.getBoundingClientRect()
	const relativeY = event.clientY - rect.top
	const elementHeight = rect.height
	const isInCenterZone = relativeY > elementHeight * 0.25 && relativeY < elementHeight * 0.75

	dragState.hoverTarget = layerItem
	dragState.hoverSlot = null

	if (block.canHaveChildren() && isInCenterZone) {
		// Highlight parent block for nested drop
		canvasStore.layerDraggingOverBlock = componentId!
		showDropIndicator.value = false
		dragState.hoverPosition = "inside"
	} else {
		// Show line indicator for sibling drop
		canvasStore.layerDraggingOverBlock = null
		updateDropIndicator(layerItem, relativeY, elementHeight)
	}
}

const hoverSlot = (slotRow: HTMLElement) => {
	resetDropIndicators()
	canvasStore.layerDraggingOverSlot = slotRow.dataset.slotLayerId!
	dragState.hoverTarget = null
	dragState.hoverPosition = null
	dragState.hoverSlot = {
		parentId: slotRow.dataset.slotParentId!,
		slotName: slotRow.dataset.slotName!,
	}
}

const removeFromParent = (block: Block) => {
	const parent = block.getParentBlock()
	if (parent) {
		parent.removeChild(block)
	}
}

const moveBlockIntoSlot = (draggedBlock: Block, parentBlock: Block, slotName: string) => {
	const slot = parentBlock.getSlot(slotName)
	if (!slot) return
	removeFromParent(draggedBlock)
	draggedBlock.parentBlock = parentBlock
	draggedBlock.parentSlotName = slotName
	if (!Array.isArray(slot.slotContent)) slot.slotContent = []
	slot.slotContent.push(draggedBlock)
}

const moveBlockInside = (draggedBlock: Block, targetBlock: Block) => {
	removeFromParent(draggedBlock)
	if (!targetBlock.children) targetBlock.children = []
	targetBlock.children.push(draggedBlock)
	draggedBlock.parentBlock = targetBlock
	delete draggedBlock.parentSlotName
}

const moveBlockAdjacent = (draggedBlock: Block, targetBlock: Block, position: "before" | "after") => {
	const targetParent = targetBlock.getParentBlock()
	if (!targetParent) return

	removeFromParent(draggedBlock)
	const targetIndex = targetParent.getChildIndex(targetBlock)
	const insertIndex = position === "before" ? targetIndex : targetIndex + 1

	draggedBlock.parentBlock = targetParent
	if (targetBlock.isSlotBlock()) {
		draggedBlock.parentSlotName = targetBlock.parentSlotName
		targetParent.getSlotContent(targetBlock.parentSlotName!)?.splice(insertIndex, 0, draggedBlock)
	} else {
		delete draggedBlock.parentSlotName
		targetParent.children.splice(insertIndex, 0, draggedBlock)
	}
}

const onDragEnd = (e: DragEvent) => {
	canvasStore.isDragging = false
	resetDropIndicators()
	document.removeEventListener("mousemove", onMouseMove)

	const { draggedElement, hoverTarget, hoverPosition, hoverSlot } = dragState
	clearDragState()

	const draggedBlock =
		draggedElement && canvasStore.activeCanvas?.findBlock(draggedElement.dataset.componentLayerId!)
	if (!draggedBlock) return

	if (hoverSlot) {
		const parentBlock = canvasStore.activeCanvas?.findBlock(hoverSlot.parentId)
		if (parentBlock && parentBlock !== draggedBlock) {
			moveBlockIntoSlot(draggedBlock, parentBlock, hoverSlot.slotName)
			canvasStore.activeCanvas?.selectBlock(draggedBlock, e)
		}
		return
	}

	if (!hoverTarget || !hoverPosition || draggedElement!.contains(hoverTarget)) return

	const targetBlock = canvasStore.activeCanvas?.findBlock(hoverTarget.dataset.componentLayerId!)
	if (targetBlock && draggedBlock !== targetBlock) {
		if (hoverPosition === "inside") {
			moveBlockInside(draggedBlock, targetBlock)
		} else {
			moveBlockAdjacent(draggedBlock, targetBlock, hoverPosition)
		}
		// Select the moved block
		canvasStore.activeCanvas?.selectBlock(draggedBlock, e)
	}
}

// @ts-ignore
const updateParent = (event) => {
	const element = event.item.__draggable_context.element as Block
	const newParentLayerId = event.to.closest("[data-component-layer-id]")?.dataset.componentLayerId
	element.parentBlock = canvasStore.activeCanvas?.findBlock(newParentLayerId) ?? null

	// Check if moving into a slot
	const slotLayerId = event.to.closest("[data-slot-layer-id]")?.dataset.slotLayerId
	if (slotLayerId) {
		element.parentSlotName = slotLayerId.split(":")[1]
	} else {
		delete element.parentSlotName
	}
}

watch(
	() => canvasStore.activeCanvas?.selectedBlockIds,
	() => {
		if (canvasStore.activeCanvas?.selectedBlocks.length) {
			canvasStore.activeCanvas?.selectedBlocks.forEach((block: Block) => {
				if (block) {
					let currentBlock = block
					// open all parent blocks and slots
					while (currentBlock && !currentBlock.isRoot()) {
						const parentBlock = currentBlock.getParentBlock()
						if (!parentBlock) break
						expandedLayers.value.add(parentBlock.componentId)

						const slotName = currentBlock.parentSlotName
						if (slotName) {
							const slotId = parentBlock.getSlot(slotName)?.slotId
							if (slotId) {
								expandedSlots.value.add(slotId)
							}
						}

						currentBlock = parentBlock
					}
				}
			})
		}
	},
	{ immediate: true, deep: true },
)

const slotIndent = computed(() => childIndent + 16)

const expandAll = async () => {
	for (const block of props.blocks) {
		if (isExpandable(block)) expandedLayers.value.add(block.componentId)
		for (const slot of Object.values(block.componentSlots || {})) {
			if (isSlotExpandable(slot)) expandedSlots.value.add(slot.slotId)
		}
	}
	// slot layers render only once their slot is expanded
	await nextTick()
	await Promise.all([...childLayers.values(), ...slotLayers.values()].map((layer) => layer.expandAll()))
}

const collapseAll = () => {
	;[...childLayers.values(), ...slotLayers.values()].forEach((layer) => layer.collapseAll())
	expandedLayers.value = new Set(["root"])
	expandedSlots.value = new Set()
}

defineExpose({
	toggleExpanded,
	blockExistsInTree,
	expandAll,
	collapseAll,
})
</script>
