<template>
	<Badge
		theme="gray"
		variant="outline"
		size="lg"
		class="min-w-0 max-w-40 gap-1.5 transition-colors duration-150 hover:bg-surface-gray-2"
	>
		<template #prefix>
			<span class="size-2 rounded-full" :class="colorToken(color)" />
		</template>
		<span :title="label" class="min-w-0 truncate text-ink-gray-7">{{ label }}</span>
		<template v-if="$slots.suffix" #suffix>
			<slot name="suffix" />
		</template>
	</Badge>
</template>

<script setup lang="ts">
import { Badge } from "frappe-ui";
import { colorToken } from "./colors";
import type { TagProps } from "./types";

defineProps<TagProps>();
</script>
