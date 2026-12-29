<template>
	<div class="pfb-select">
		<select class="form-control form-control-sm pfb-insp-select" v-bind="$attrs">
			<slot />
		</select>
		<span class="pfb-select-icon" v-html="frappe.utils.icon('chevrons-up-down', 'sm')"></span>
	</div>
</template>

<script setup>
defineOptions({ inheritAttrs: false });
</script>

<style scoped>
.pfb-select {
	position: relative;
}

.pfb-insp-select {
	padding-inline-end: calc(var(--spacing) * 6);
	text-overflow: ellipsis;
}

.pfb-select-icon {
	position: absolute;
	inset-block: 0;
	inset-inline-end: calc(var(--spacing) * 2);
	display: flex;
	align-items: center;
	pointer-events: none;
}
</style>
