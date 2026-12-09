<!-- frappe-ui's Tabs in its shorthand shape (`tabs` and the tab-label / tab-suffix / tab-panel
     slots), with a strip that scrolls: a chevron pinned at its end moves to the tabs out of
     view, and the open tab scrolls into view. -->
<template>
	<Tabs
		:model-value="modelValue"
		as="div"
		class="flex flex-col"
		@update:model-value="emit('update:modelValue', $event)"
	>
		<TabList
			ref="list"
			class="overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:h-0 [&_[data-slot=tab-indicator]]:translate-y-0"
			:class="{
				'[mask-image:linear-gradient(to_right,transparent,black_2rem)]': hidden.start,
			}"
			@scroll.passive="measure"
		>
			<TabTrigger
				v-for="tab in tabs"
				:key="tab.value"
				class="shrink-0"
				:value="tab.value"
				:label="tab.label"
			>
				<template v-if="$slots['tab-label']" #default="slotProps">
					<slot name="tab-label" :tab="tab" v-bind="slotProps" />
				</template>
				<template v-if="$slots['tab-suffix']" #suffix="slotProps">
					<slot name="tab-suffix" :tab="tab" v-bind="slotProps" />
				</template>
			</TabTrigger>
			<!-- Arrow keys already move between tabs and bring them into view, so the
			     chevron is for the pointer only. A sticky box stops at the strip's
			     padding, so it is pulled out over the padding (pinned or at the end) to
			     cover the tabs there, and padded back in so the chevron keeps the gutter. -->
			<span
				v-if="hidden.start || hidden.end"
				:style="{
					right: `-${endPadding}px`,
					marginInlineEnd: `-${endPadding}px`,
					paddingInlineEnd: `${endPadding}px`,
				}"
				class="sticky z-[1] ms-auto flex shrink-0 items-center self-stretch bg-[linear-gradient(to_right,transparent,var(--surface-base)_1.5rem)] ps-8"
				aria-hidden="true"
			>
				<Button
					variant="ghost"
					tabindex="-1"
					:icon="hidden.end ? 'lucide-chevron-right' : 'lucide-chevron-left'"
					@click="scrollTabs"
				/>
			</span>
		</TabList>
		<TabPanel v-for="tab in tabs" :key="tab.value" :value="tab.value">
			<slot name="tab-panel" :tab="tab" />
		</TabPanel>
	</Tabs>
</template>

<script setup lang="ts">
import { useResizeObserver } from "@vueuse/core";
import { Button, TabList, TabPanel, Tabs, TabTrigger } from "frappe-ui";
import { computed, nextTick, reactive, ref, useTemplateRef, watch } from "vue";
import { hiddenEnds, nextScrollLeft, scrollLeftToShow } from "./tabOverflow";

const props = defineProps<{
	tabs: { value: string; label: string }[];
	modelValue?: string;
}>();

const emit = defineEmits<{ "update:modelValue": [value: string | number] }>();

const list = useTemplateRef<{ $el: HTMLElement }>("list");
const strip = computed(() => list.value?.$el);
const hidden = reactive({ start: false, end: false });
const endPadding = ref(0);

function measure() {
	if (!strip.value) return;
	Object.assign(hidden, hiddenEnds(strip.value));
	endPadding.value = parseFloat(getComputedStyle(strip.value).paddingInlineEnd) || 0;
}

function scrollTabs() {
	const element = strip.value;
	element?.scrollTo({ left: nextScrollLeft(element), behavior: "smooth" });
}

useResizeObserver(strip, measure);
watch(
	() => props.tabs.map((tab) => tab.label).join(),
	() => nextTick(measure)
);
// Sideways only: scrollIntoView would also scroll the page to a form below the fold.
watch(
	() => strip.value && props.modelValue,
	() => {
		const element = strip.value;
		const tab = element?.querySelector<HTMLElement>("[data-state=active]");
		if (element && tab) element.scrollLeft = scrollLeftToShow(element, tab);
	},
	{ flush: "post", immediate: true }
);
</script>
