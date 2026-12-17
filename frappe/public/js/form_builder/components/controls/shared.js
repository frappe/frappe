import { h } from "vue";

export function description(df, translate = false) {
	if (!df.description) return;
	return h("div", {
		class: "mt-2 description",
		innerHTML: translate ? __(df.description) : df.description,
	});
}

export function field_controls(slots) {
	return h("div", { class: "field-controls" }, [slots.label?.(), slots.actions?.()]);
}

export function preview(df, slots, field, attrs = {}) {
	return h("div", { ...attrs, class: ["control editable builder-preview", attrs.class] }, [
		field_controls(slots),
		field,
		description(df),
	]);
}
