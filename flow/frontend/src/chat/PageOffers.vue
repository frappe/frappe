<template>
	<div v-if="offers.length || ideas.length" class="flex flex-wrap gap-1.5 pb-2">
		<Button
			v-for="block in offers"
			:key="block.label"
			size="sm"
			variant="outline"
			icon-left="lucide-plus"
			class="min-w-0 max-w-full bg-surface-base"
			:label="block.name"
			:title="__('Attach {0}', [block.label])"
			@click="$emit('attach', block)"
		/>
		<Button
			v-for="idea in ideas"
			:key="idea"
			size="sm"
			variant="subtle"
			class="min-w-0 max-w-full"
			:label="idea"
			:title="idea"
			@click="$emit('pick', idea)"
		/>
	</div>
</template>

<script setup>
import { Button } from "frappe-ui";
import { __ } from "@flow/ui-core/translate.js";

defineProps({
	offers: { type: Array, default: () => [] },
	ideas: { type: Array, default: () => [] },
});
defineEmits(["attach", "pick"]);
</script>
