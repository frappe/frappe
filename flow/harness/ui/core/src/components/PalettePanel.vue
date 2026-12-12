<!-- The shared dropdown shell for everything that floats above the composer:
     slash commands, model picker, thinking, providers. Overlay + panel +
     header; the composer's own text is the search. A `dropdown` hangs from
     a toolbar button instead, the model and approval mode buttons' own
     lists, moved along to stay on the page; `below`, under a header's. -->
<template>
	<div ref="backdrop" class="fixed inset-0 z-10" @click="emit('close')" />
	<section
		ref="panel"
		:aria-label="title"
		class="flow-palette-panel absolute z-20 flex flex-col overflow-hidden rounded-6 border border-outline-gray-1 flow-composer-surface shadow-[0_6px_20px_rgba(0,0,0,0.05)]"
		:class="
			dropdown
				? [
						'flow-dropdown w-[var(--dropdown-width)]',
						below ? 'top-[calc(100%+4px)]' : 'bottom-[calc(100%+8px)]',
						beside ? '' : align === 'right' ? 'right-0' : 'left-0',
					]
				: 'bottom-[calc(100%+4px)] left-0 w-full'
		"
		:style="{
			maxHeight: `${cap}px`,
			height: full ? `${cap}px` : undefined,
			'--dropdown-width': dropdown ? `min(${width}px, ${frameWidth ? `${frameWidth - 16}px` : '100vw - 16px'})` : undefined,
			translate: shift ? `${shift}px` : undefined,
			[align === 'right' ? 'right' : 'left']: beside ? `${beside}px` : undefined,
		}"
		@mousedown="keepFocus"
		@pointermove="onPointerMove"
	>
		<!-- a slim bar only for a page's way back and controls, in the list's heading style;
		     a root list labels itself -->
		<header v-if="back || $slots.actions" class="mt-1 flex h-8 flex-none items-center gap-1 px-2.5">
			<button
				v-if="back"
				class="grid h-6 w-6 place-items-center rounded-full text-ink-gray-5 hover:bg-surface-gray-2 hover:text-ink-gray-8"
				:title="__('Back')"
				data-palette-back
				@click="emit('back')"
			>
				<span class="lucide-arrow-left size-3.5" aria-hidden="true" />
			</button>
			<span class="min-w-0 truncate text-base-medium text-ink-gray-5" :class="back ? '' : 'pl-1'">
				{{ title }}
			</span>
			<span class="flex-1" />
			<slot name="actions" />
		</header>
		<slot />
	</section>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue"

import { isInert, isPageEvent } from "../inert.js"
import { layout } from "../layout.js"
import { nextNavigationIndex } from "../paletteNav.js"
import { __ } from "../translate.js"

const props = defineProps({
	title: { type: String, required: true },
	back: { type: Boolean, default: false },
	// the search the rows answer: a new one hands the highlight to its top row
	query: { type: String, default: "" },
	// the rows don't answer the search yet: an Enter waits for the ones that do
	busy: { type: Boolean, default: false },
	// the rows are still loading: the panel holds its full height, so it doesn't open short and jump
	full: { type: Boolean, default: false },
	// hung from a toolbar button, not spread over the composer: lined up with its `align` edge,
	// `width` wide, or the page's width less 8px a side
	dropdown: { type: Boolean, default: false },
	align: { type: String, default: "right" },
	width: { type: Number, default: 304 },
	below: { type: Boolean, default: false },
	// a dropdown opened beside another one, this far from the button's `align` edge
	beside: { type: Number, default: 0 },
	// another list opened from this one takes the keys
	passive: { type: Boolean, default: false },
})
const emit = defineEmits(["close", "back"])
const panel = ref(null)
const backdrop = ref(null)
// 352px tall at most, and no taller than the room above it (under it, `below`), 8px short of the
// page's edge: a phone's keyboard can leave less
const cap = ref(352)
// a dropdown whose button sits near its frame's side moves along, to stay 8px inside it
const shift = ref(0)
// a dropdown is no wider than its frame, less 8px a side
const frameWidth = ref(null)
let activeItem = null
let observer = null
let sizer = null
let enterWaits = false
let topWaits = false

// the frame it opens in, which it keeps 8px inside: the island's host (the Desk panel), the
// chat's box on an app's page, or the window where there is neither
function frameBox() {
	const host = panel.value?.getRootNode().host ?? panel.value?.closest("[data-flow-embedded]")
	return host ? host.getBoundingClientRect() : { left: 0, right: document.documentElement.clientWidth }
}

function fit() {
	const rect = panel.value.getBoundingClientRect()
	const tall = props.below ? document.documentElement.clientHeight - Math.ceil(rect.top) : Math.floor(rect.bottom)
	// the rects are screen pixels, the cap and the shift CSS ones
	const z = layout.zoom
	cap.value = Math.min(352, tall / z - 8)
	if (!props.dropdown) return
	const frame = frameBox()
	const left = rect.left - shift.value * z
	const right = rect.right - shift.value * z
	shift.value = Math.round(Math.max(frame.left + 8 * z - left, Math.min(0, frame.right - 8 * z - right)) / z)
}

function items() {
	return [...(panel.value?.querySelectorAll("[data-palette-item]:not(:disabled)") ?? [])]
}

function setActive(item) {
	activeItem?.removeAttribute("data-palette-active")
	activeItem = item
	activeItem?.setAttribute("data-palette-active", "true")
}

function syncItems() {
	const rows = items()
	if (!rows.includes(activeItem)) {
		setActive(rows.find((row) => row.getAttribute("aria-current") === "true") ?? rows[0] ?? null)
	}
}

// a search's top row takes the highlight, or the current row (aria-current) with none typed
function highlightTop() {
	topWaits = false
	const rows = items()
	setActive((props.query ? null : rows.find((row) => row.getAttribute("aria-current") === "true")) ?? rows[0] ?? null)
	activeItem?.scrollIntoView?.({ block: "nearest" })
}

// a click on the panel leaves the focus in the composer, whose text is the search; a form
// field (a provider's key) still takes it
function keepFocus(event) {
	if (!event.target.closest("input, textarea, select")) event.preventDefault()
}

// Only a moving pointer takes the highlight: rows the keyboard scrolls under a resting
// pointer get a pointerover, or in some browsers a move to the same spot. A finger scrolls.
let pointerAt = ""
function onPointerMove(event) {
	if (event.pointerType === "touch") return
	const at = `${event.clientX},${event.clientY}`
	if (at === pointerAt) return
	pointerAt = at
	const item = event.target.closest?.("[data-palette-item]:not(:disabled)")
	if (item && panel.value?.contains(item)) setActive(item)
}

// Capture at window level so palettes work whether focus lives in their panel or in
// the composer textarea, whose text is their search.
function onKey(event) {
	// put away with a view the host hides (inert), it answers no keys
	if (props.passive || isInert(panel.value)) return
	// in a page's panel, keys typed into the page are the page's
	if (isPageEvent(event, panel.value)) return
	// an IME's Enter picks its candidate, not a row
	if (event.isComposing || event.keyCode === 229) return
	if (event.key === "Escape") {
		event.preventDefault()
		event.stopPropagation()
		emit("close")
		return
	}
	const rows = items()
	const current = rows.indexOf(activeItem)
	const nextIndex = nextNavigationIndex(current, rows.length, event.key)
	if (nextIndex !== null) {
		event.preventDefault()
		event.stopPropagation()
		setActive(rows[nextIndex])
		activeItem.scrollIntoView({ block: "nearest" })
	} else if (event.key === "Enter" && (activeItem || props.busy)) {
		event.preventDefault()
		event.stopPropagation()
		if (props.busy) enterWaits = true
		else activeItem.click()
	}
}

// a search's rows may trail it (busy): the top row and a waiting Enter wait for them
watch(
	() => props.query,
	() => {
		if (props.busy) topWaits = true
		else nextTick(highlightTop)
	},
)
watch(
	() => props.busy,
	(busy) => {
		if (busy || !(enterWaits || topWaits)) return
		const enter = enterWaits
		enterWaits = false
		nextTick(() => {
			if (topWaits) highlightTop()
			else syncItems()
			if (enter) activeItem?.click()
		})
	},
)

// a press outside, where the backdrop doesn't reach (the sidebar stands above the chat), closes it
// too; one in another of these lists (a menu's list beside it) doesn't
function onPress(event) {
	if (props.passive || isInert(panel.value)) return
	const path = event.composedPath()
	if (path.includes(backdrop.value) || path.some((node) => node.classList?.contains("flow-palette-panel"))) return
	emit("close")
}

onMounted(async () => {
	window.addEventListener("keydown", onKey, true)
	window.addEventListener("pointerdown", onPress, true)
	observer = new MutationObserver(syncItems)
	observer.observe(panel.value, { childList: true, subtree: true })
	if (props.dropdown) {
		const frame = frameBox()
		frameWidth.value = Math.round((frame.right - frame.left) / layout.zoom)
		await nextTick()
	}
	// refitted as the page (the keyboard) or what it hangs from (a growing composer) resizes
	if (typeof ResizeObserver !== "undefined") {
		fit()
		sizer = new ResizeObserver(fit)
		sizer.observe(document.documentElement)
		if (panel.value.offsetParent) sizer.observe(panel.value.offsetParent)
	}
	await nextTick()
	syncItems()
	// a list opens on its current row, however far down it sits, clear of the bottom fade
	activeItem?.scrollIntoView?.({ block: "center" })
})
onBeforeUnmount(() => {
	window.removeEventListener("keydown", onKey, true)
	window.removeEventListener("pointerdown", onPress, true)
	observer?.disconnect()
	sizer?.disconnect()
})
</script>

<style scoped>
.flow-palette-panel :deep([data-palette-item][data-palette-active="true"]) {
	background: var(--surface-gray-2);
	color: var(--ink-gray-9);
}
.flow-palette-panel :deep([data-palette-active="true"] .flow-palette-hint) {
	color: var(--ink-gray-5);
}
/* a dark dropdown over the composer is half a step lighter than the box (flow.css): its highlight
   steps up with it */
[data-theme="dark"] .flow-palette-panel.flow-dropdown :deep([data-palette-item][data-palette-active="true"]) {
	background: color-mix(in srgb, var(--surface-gray-2) 50%, var(--surface-gray-3));
}
</style>
