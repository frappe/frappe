import { h } from "vue";

export default {
	emits: ["start-default", "start-blank"],
	setup(_props, { emit }) {
		const options = [
			{
				event: "start-default",
				icon: "list",
				label: __("Start from default"),
				desc: __("Pre-filled with all document fields. Customize from there."),
			},
			{
				event: "start-blank",
				icon: "plus",
				label: __("Start blank"),
				desc: __("Empty canvas. Drag and drop fields to build from scratch."),
			},
		];
		return () =>
			h("div", { class: "pfb-setup" }, [
				h("div", { class: "pfb-setup-card" }, [
					h("h3", { class: "pfb-setup-title" }, __("How do you want to start?")),
					h(
						"p",
						{ class: "pfb-setup-subtitle" },
						__("Choose a starting point for your print format.")
					),
					h(
						"div",
						{ class: "pfb-setup-options" },
						options.map((opt) =>
							h(
								"button",
								{
									key: opt.event,
									class: "pfb-setup-option",
									onClick: () => emit(opt.event),
								},
								[
									h("div", {
										class: "pfb-setup-option-icon",
										innerHTML: frappe.utils.icon(opt.icon, "md"),
									}),
									h("div", { class: "pfb-setup-option-body" }, [
										h("div", { class: "pfb-setup-option-label" }, opt.label),
										h("div", { class: "pfb-setup-option-desc" }, opt.desc),
									]),
									h("div", {
										class: "pfb-setup-option-arrow",
										innerHTML: frappe.utils.icon("chevron-right", "xs"),
									}),
								]
							)
						)
					),
				]),
			]);
	},
};
