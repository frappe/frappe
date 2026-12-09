<template>
	<!-- ps-[13px] aligns row text with the card text, as LogItem does -->
	<div
		class="flex flex-1 flex-wrap items-start gap-x-1.5 ps-[13px] text-base font-medium leading-6"
	>
		<span class="min-w-0 break-words text-ink-gray-5">
			<span class="text-ink-gray-8">{{ activity.author?.fullname }}</span>
			<template v-for="(phrase, i) in phrases" :key="phrase.action">
				<!-- the compiler drops the space after the names, so it lives in the string -->
				{{ i ? " & " : " " }}{{ phrase.verb }}
				<template v-for="(name, j) in phrase.names" :key="name"
					>{{ j ? ", " : ""
					}}<span class="text-ink-gray-8" data-slot="tag">{{ name }}</span></template
				>
			</template>
		</span>
		<TimeAgo :timestamp="activity.timestamp" class="ms-auto shrink-0 text-sm" />
	</div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { tagPhrases } from "./grouping";
import TimeAgo from "./TimeAgo.vue";
import type { TagLogItemProps } from "./types";

const props = defineProps<TagLogItemProps>();

const phrases = computed(() => tagPhrases(props.activity.data));
</script>
