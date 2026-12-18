import { h } from "vue";

export default {
	emits: ["update:modelValue"],
	setup(_, { emit }) {
		return () =>
			h("div", { class: "search-box" }, [
				h("input", {
					class: "search-input form-control",
					type: "text",
					placeholder: __("Search properties..."),
					onInput: (e) => emit("update:modelValue", e.target.value),
				}),
				h("span", { class: "search-icon" }, [
					h("div", { innerHTML: frappe.utils.icon("search", "sm") }),
				]),
			]);
	},
};
