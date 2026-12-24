<!-- A country's flag, or a globe of the same size when there is none. Decorative: the name stands beside it or in a label. A long list passes `loading="lazy"`. -->
<template>
	<img
		v-if="country"
		:src="getFlagUrl(country)"
		alt=""
		class="h-3 w-4 shrink-0 rounded-1 object-cover"
		decoding="async"
	/>
	<span v-else class="lucide-globe size-4 shrink-0 text-ink-gray-6" aria-hidden="true" />
</template>

<script setup lang="ts">
import type { Country } from "./types";
import { getFlagUrl } from "./utils";

defineProps<{ country: Country | null }>();
</script>
