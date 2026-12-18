import { h } from "vue";

export default {
	emits: ["insert"],
	setup(_props, { emit }) {
		return () =>
			h("div", { class: "section-insert" }, [
				h("div", { class: "section-insert-line" }),
				h("button", { class: "section-insert-btn", onClick: () => emit("insert") }, [
					h("span", { innerHTML: frappe.utils.icon("plus", "xs") }),
					__("Add Section"),
				]),
				h("div", { class: "section-insert-line" }),
			]);
	},
};
