<template>
	<!-- the control sits beside the title and description; in a narrow frame beside the title only,
	     so the description has the row's width -->
	<div class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 py-4 md:gap-x-8">
		<span class="min-w-0 text-base-medium text-ink-gray-9">{{ title }}</span>
		<div :class="description && 'md:row-span-2'">
			<slot />
		</div>
		<p
			v-if="description"
			class="col-span-2 mt-1.5 text-sm leading-5 text-ink-gray-6 md:col-span-1"
		>
			{{ description }}
		</p>
	</div>
</template>

<script setup lang="ts">
// One setting: a title and description on the left, its control on the right.
defineProps({
	title: { type: String, required: true },
	description: { type: String, default: "" },
});
</script>
