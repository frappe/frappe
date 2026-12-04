<!-- A side panel row with no box: a script's own control that draws its own (`ui.ownBox`). -->
<template>
	<div class="grid grid-cols-[130px_minmax(0,1fr)] items-start gap-2">
		<div class="flex h-7 min-w-0 items-center gap-0.5 text-base text-ink-gray-5">
			<span class="truncate" :title="label">{{ label }}</span>
			<span
				v-if="required"
				class="shrink-0 text-ink-red-4"
				role="img"
				:aria-label="__('Required')"
				>*</span
			>
		</div>
		<div class="flex min-w-0 items-start">
			<div class="min-w-0 flex-1"><slot /></div>
			<slot name="actions" />
		</div>
	</div>
</template>

<script setup lang="ts">
import { translate as __ } from "../../utils/translate";

defineOptions({ inheritAttrs: false });
defineProps<{ label: string; required?: boolean }>();
</script>
