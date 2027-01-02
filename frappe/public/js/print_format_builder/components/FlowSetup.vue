<template>
	<div class="pfb-flow-setup">
		<div v-html="frappe.utils.icon('flow', 'lg')"></div>
		<div class="pfb-flow-setup-title">{{ title }}</div>
		<div class="pfb-flow-setup-text">{{ text }}</div>
		<button
			v-if="can_set_up"
			type="button"
			class="es-button"
			data-variant="subtle"
			data-size="sm"
			@click="set_up"
		>
			{{ __("Set up Flow") }}
		</button>
	</div>
</template>

<script setup>
import { inject } from "vue";

const store = inject("$store");

const enabled = frappe.flow.is_enabled();
const can_set_up = !enabled && frappe.flow.can_offer() && Boolean(window.flow);
const title = enabled ? __("You don't have access to Flow") : __("Flow is not set up yet");
const text = can_set_up
	? __("Connect an AI service to design and edit print formats by chatting.")
	: __("Ask your administrator to turn it on for you.");

function set_up() {
	store.flow.close();
	window.flow.open();
}
</script>

<style scoped>
.pfb-flow-setup {
	display: flex;
	flex: 1;
	flex-direction: column;
	align-items: center;
	justify-content: center;
	gap: var(--margin-sm);
	padding: var(--padding-xl);
	text-align: center;
	color: var(--text-muted);
}

.pfb-flow-setup-title {
	font-weight: var(--weight-medium);
	color: var(--text-color);
}

.pfb-flow-setup-text {
	font-size: var(--text-sm);
}
</style>
