<template>
	<!-- ps-[13px] aligns row text with the card text, as LogItem does -->
	<div
		class="flex flex-1 flex-wrap items-start gap-x-1.5 ps-[13px] text-sm font-medium leading-6"
	>
		<span class="min-w-0 break-words text-ink-gray-5">
			<span class="text-ink-gray-8">{{ activity.author?.fullname }}</span>
			{{ verb }}
			<Tag
				v-for="t in tags"
				:key="t.tag"
				:label="t.tag"
				:color="t.color"
				class="me-1 align-middle"
				data-slot="tag"
			/>
		</span>
		<!-- Wraps under the chips on a narrow screen instead of squeezing them -->
		<TimeAgo :timestamp="activity.timestamp" class="ms-auto shrink-0 text-sm" />
	</div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Tag } from "../Tag";
import TimeAgo from "./TimeAgo.vue";
import type { TagLogItemProps } from "./types";

const props = defineProps<TagLogItemProps>();

const tags = computed(() => props.activity.data.tags ?? [props.activity.data]);

const verb = computed(() => {
	const plural = tags.value.length > 1 ? "tags" : "tag";
	return props.activity.data.action === "removed" ? `removed ${plural}` : `added ${plural}`;
});
</script>
