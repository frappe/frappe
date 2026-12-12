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
		<div class="group/field flex min-w-0 items-start">
			<div class="min-w-0 flex-1"><slot /></div>
			<div v-if="href || $slots.actions" class="flex h-7 shrink-0 items-center gap-1.5 pe-2">
				<RecordAnchor
					v-if="href"
					:href="href"
					:aria-label="hrefLabel"
					:title="hrefLabel"
					class="lucide-arrow-up-right size-3.5 shrink-0 text-ink-gray-5 opacity-0 hover:text-ink-gray-7 focus-visible:opacity-100 group-hover/field:opacity-100"
					@open="emit('open')"
				/>
				<slot name="actions" />
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import RecordAnchor from "../Link/RecordAnchor.vue";
import { translate as __ } from "../../utils/translate";

defineOptions({ inheritAttrs: false });
defineProps<{ label: string; required?: boolean; href?: string | null; hrefLabel?: string }>();
const emit = defineEmits<{ open: [] }>();
</script>
