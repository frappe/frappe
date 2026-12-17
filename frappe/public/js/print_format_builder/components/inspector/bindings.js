// Component v-model bindings for editable document properties.
export function model(target, key, fallback) {
	return {
		modelValue: target[key] ?? fallback,
		"onUpdate:modelValue": (value) => (target[key] = value),
	};
}
export function title_props(target, placeholder) {
	return {
		...model(target, "label"),
		label: __("Title"),
		placeholder,
		showToggle: true,
		showLabel: __("Show title"),
		show: target.show_label,
		"onUpdate:show": (v) => (target.show_label = v),
	};
}
