import { h, ref } from "vue";
import { field_controls, description } from "./shared.js";

export default {
	props: ["df", "value", "read_only"],
	emits: ["update:modelValue"],
	setup(props, { emit, slots }) {
		let time_zone = ref("");
		let placeholder = ref("");

		if (props.df.fieldtype === "Datetime") {
			let time_zone_text = frappe.boot.time_zone
				? frappe.boot.time_zone.user
				: frappe.sys_defaults.time_zone;
			time_zone.value = time_zone_text;
		}

		if (props.df.fieldtype === "Color") {
			placeholder.value = __("Choose a color");
		}
		if (props.df.fieldtype === "Icon") {
			placeholder.value = __("Choose an icon");
		}
		return () => {
			const { df, read_only, value } = props;
			return h("div", { class: ["control frappe-control", { editable: slots.label }] }, [
				slots.label
					? field_controls(slots)
					: h(
							"div",
							{ class: ["control-label label", { reqd: df.reqd }] },
							__(df.label)
					  ),
				h("div", { class: "control-input" }, [
					h("input", {
						class: "form-control",
						type: "text",
						...(slots.label
							? {
									style: {
										height: df.fieldtype === "Table MultiSelect" ? "42px" : "",
									},
									placeholder: __(placeholder.value),
									readonly: true,
							  }
							: {
									value,
									disabled: read_only || df.read_only,
									onInput: (e) => emit("update:modelValue", e.target.value),
							  }),
					}),
					h("div", { class: "selected-color no-value" }),
					df.fieldtype === "Icon" &&
						h("div", {
							class: "selected-icon no-value",
							innerHTML: frappe.utils.icon("folder", "sm"),
						}),
					df.fieldtype === "Phone" &&
						h("div", {
							class: "selected-phone no-value",
							innerHTML: frappe.utils.icon("chevron-down", "sm"),
						}),
				]),
				slots.label &&
					df.fieldtype === "Barcode" &&
					h("input", {
						class: "mt-2 form-control",
						type: "text",
						style: { height: "110px" },
						readonly: true,
					}),
				description(df, true),
				time_zone.value &&
					h(
						"div",
						{ class: ["time-zone", { "mt-2": !df.description }] },
						time_zone.value
					),
			]);
		};
	},
};
