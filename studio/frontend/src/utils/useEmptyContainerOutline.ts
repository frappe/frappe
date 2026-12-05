import { computed, ref, watchEffect, type Ref } from "vue"
import type Block from "@/runtime/utils/block"
import useStudioStore from "@/stores/studioStore"

export function useEmptyContainerOutline(
	getBlock: () => Block,
	target: Readonly<Ref<HTMLElement | null>>,
	getStyleSources: () => unknown,
) {
	const store = useStudioStore()
	const isEmptyContainer = computed(() => {
		const block = getBlock()
		return block.isContainer() && !block.isRoot() && !block.hasChildren()
	})
	const hasVisibleBox = ref(false)
	watchEffect(
		() => {
			if (!isEmptyContainer.value || !target.value) {
				hasVisibleBox.value = false
				return
			}
			// getComputedStyle is not reactive, so track what can restyle the element
			void [getStyleSources(), getBlock().getClasses().join(" "), store.isDark]
			hasVisibleBox.value = isVisibleBox(getComputedStyle(target.value))
		},
		{ flush: "post" },
	)
	return computed(() =>
		isEmptyContainer.value && !hasVisibleBox.value
			? "outline-dashed outline-1 -outline-offset-1 outline-[var(--outline-gray-4)]"
			: "outline-none",
	)
}

function isVisibleBox(style: CSSStyleDeclaration) {
	const shadowColors = style.boxShadow.match(/[a-z-]+\([^)]*\)/g) ?? []
	return (
		!isTransparent(style.backgroundColor) ||
		style.backgroundImage !== "none" ||
		shadowColors.some((color) => !isTransparent(color)) ||
		["top", "right", "bottom", "left"].some(
			(side) =>
				style.getPropertyValue(`border-${side}-width`) !== "0px" &&
				!isTransparent(style.getPropertyValue(`border-${side}-color`)),
		)
	)
}

function isTransparent(color: string) {
	return /(rgba\(.*,|\/)\s*0\)$/.test(color)
}
