<!-- A phone number at rest in a panel row, drawn where the open ghost `Phone` draws it: the space after the flag is its chevron's. -->
<template>
	<CountryFlag class="me-[18px]" :country="details.country" />
	<span class="truncate">
		<span v-if="details.country" class="me-1">{{ details.country.isd }}</span
		>{{ details.number }}
	</span>
</template>

<script setup lang="ts">
import { computed } from "vue";
import CountryFlag from "./CountryFlag.vue";
import { splitPhoneDetails } from "./utils";

const props = defineProps<{ value: string }>();
const details = computed(() => splitPhoneDetails(props.value));
</script>
