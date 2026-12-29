<template>
	<div
		class="section-insert"
		:class="{ 'section-insert--floating': floating, 'section-insert--open': at }"
		:style="floating && { marginTop: offset }"
	>
		<div class="section-insert-line" :style="at && { top: `${at.y}px` }"></div>
		<button
			class="section-insert-btn"
			:style="at && { left: `${at.x}px`, top: `${at.y}px` }"
			@click="$emit('insert')"
		>
			<span v-html="frappe.utils.icon('plus', 'xs')"></span>
			{{ __("Add Section") }}
		</button>
		<div class="section-insert-line"></div>
	</div>
</template>

<script setup>
defineProps({
	floating: Boolean,
	offset: { type: String, default: "" },
	at: { type: Object, default: null },
});
defineEmits(["insert"]);
</script>

<style scoped>
.section-insert {
	display: flex;
	align-items: center;
	gap: 8px;
	height: 1.5rem;
	opacity: 0;
	transition: opacity 0.15s ease;
}

.section-insert:hover,
.section-insert:has(:focus-visible) {
	opacity: 1;
}

.section-insert-line {
	flex: 1;
	height: 1px;
	background: var(--gray-400);
	border-radius: 1px;
}

.section-insert-btn {
	flex-shrink: 0;
	display: flex;
	align-items: center;
	gap: 3px;
	padding: 1px 8px;
	border-radius: var(--radius);
	border: 1px solid var(--gray-300);
	background: var(--fg-color);
	color: var(--text-muted);
	cursor: pointer;
	font-size: var(--text-xs);
	font-weight: var(--weight-regular);
	white-space: nowrap;
	box-shadow: none;
}

.section-insert:hover .section-insert-btn {
	border-color: var(--gray-400);
	color: var(--text-color);
}

.section-insert--floating {
	position: relative;
	z-index: 3;
	height: 0;
	pointer-events: none;
}

.section-insert--open {
	opacity: 1;
}

.section-insert--floating .section-insert-line {
	position: absolute;
	inset-inline: 0;
}

.section-insert--floating .section-insert-line:last-child {
	display: none;
}

.section-insert--floating .section-insert-btn {
	position: absolute;
	transform: translateY(-50%);
}

.section-insert--open .section-insert-btn {
	pointer-events: auto;
}
</style>
