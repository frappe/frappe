<template>
	<!-- ps-[13px] aligns row text with the card text, as LogItem does -->
	<div class="flex flex-1 items-start gap-1.5 ps-[13px] text-sm font-medium leading-6">
		<span class="min-w-0 break-words text-ink-gray-5">
			<span class="text-ink-gray-8">{{ activity.author?.fullname }}</span>
			{{ verb }}
			<Badge
				v-for="t in tags"
				:key="t.tag"
				theme="gray"
				variant="outline"
				class="me-1 max-w-40 gap-1.5 align-middle"
				data-slot="tag"
			>
				<span class="size-2 shrink-0 rounded-full" :class="colorClass(t.color)" />
				<span :title="t.tag" class="min-w-0 truncate text-ink-gray-7">{{ t.tag }}</span>
			</Badge>
		</span>
		<TimeAgo :timestamp="activity.timestamp" class="ml-auto text-sm" />
	</div>
</template>

<script setup lang="ts">
import { Badge } from "frappe-ui";
import { computed } from "vue";
import TimeAgo from "./TimeAgo.vue";
import type { TagLogItemProps } from "./types";

const props = defineProps<TagLogItemProps>();

const tags = computed(() => props.activity.data.tags ?? [props.activity.data]);

const verb = computed(() => {
	const plural = tags.value.length > 1 ? "tags" : "tag";
	return props.activity.data.action === "removed" ? `removed ${plural}` : `added ${plural}`;
});

// Full literal classes so Tailwind's scan emits them; same palette as the Tag colour field.
const TAG_COLORS: Record<string, string> = {
	Gray: "bg-surface-gray-5",
	Black: "bg-surface-gray-10",
	Blue: "bg-surface-blue-6",
	Green: "bg-surface-green-6",
	Red: "bg-surface-red-6",
	Pink: "bg-surface-pink-6",
	Orange: "bg-surface-orange-6",
	Amber: "bg-surface-amber-6",
	Yellow: "bg-surface-yellow-6",
	Cyan: "bg-surface-cyan-6",
	Teal: "bg-surface-teal-6",
	Violet: "bg-surface-violet-6",
	Purple: "bg-surface-purple-6",
};

function colorClass(color?: string | null): string {
	return TAG_COLORS[color ?? ""] ?? TAG_COLORS.Gray;
}
</script>
