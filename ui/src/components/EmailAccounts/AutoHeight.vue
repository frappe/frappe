<template>
	<div
		class="overflow-hidden transition-[height] duration-200 ease-out motion-reduce:transition-none"
		:style="{ height: `${height}px` }"
	>
		<div ref="content" class="flex flex-col">
			<Transition
				enter-active-class="transition-opacity duration-200 ease-out motion-reduce:transition-none"
				enter-from-class="opacity-0"
				leave-active-class="hidden"
			>
				<slot />
			</Transition>
		</div>
	</div>
</template>

<script setup lang="ts">
import { useElementSize } from "@vueuse/core";
import { ref } from "vue";

/** Grows and shrinks to fit its one child, which fades in when it changes. */
const content = ref<HTMLElement>();
const { height } = useElementSize(content, undefined, { box: "border-box" });
</script>
