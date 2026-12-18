import { h } from "vue";
import { field_controls, description } from "./shared.js";
export default {
	props: ["df"],
	setup(props, { slots }) {
		const attachments = ["example-image.png", "document.pdf"];

		return () =>
			h("div", { class: "control editable frappe-control" }, [
				field_controls(slots),
				h("div", { class: "attachment-gallery" }, [
					...attachments.map((attachment) =>
						h("div", { class: "attachment-gallery-item-wrapper", key: attachment }, [
							h(
								"div",
								{ class: "attachment-gallery-item attachment-gallery-file" },
								[
									h("div", { class: "attachment-gallery-placeholder" }, [
										h("div", { innerHTML: frappe.utils.icon("file", "lg") }),
										h(
											"span",
											{ class: "attachment-gallery-filename" },
											attachment
										),
									]),
								]
							),
						])
					),
					h("div", {
						class: "attachment-gallery-item attachment-gallery-upload",
						innerHTML: frappe.utils.icon("upload", "lg"),
					}),
				]),
				description(props.df, true),
			]);
	},
};
