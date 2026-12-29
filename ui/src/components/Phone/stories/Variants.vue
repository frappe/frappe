<script setup lang="ts">
import { Phone } from "../index";
</script>

<template>
	<div class="flex w-full max-w-sm flex-col gap-3">
		<Phone variant="subtle" placeholder="Subtle" />
		<Phone variant="outline" placeholder="Outline" />
		<Phone variant="ghost" placeholder="Ghost" />
	</div>
</template>
