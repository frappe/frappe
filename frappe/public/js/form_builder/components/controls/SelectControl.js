import { h, onMounted, ref, computed, watch } from "vue";
import { preview } from "./shared.js";

export default {
	props: ["df", "read_only", "modelValue", "no_label"],
	emits: ["update:modelValue"],
	setup(props, { emit, slots }) {
		let select = ref(null);
		let update_control = ref(true);

		function get_options() {
			let options = props.df.options;

			if (typeof options == "string") {
				options = options.split("\n") || "";
				options = options.map((opt) => {
					return { label: opt, value: opt };
				});
			}

			if (options?.length && typeof options[0] == "string") {
				options = options.map((opt) => {
					return { label: opt, value: opt };
				});
			}

			if (props.df.fieldname == "fieldtype") {
				if (!in_list(frappe.model.layout_fields, props.modelValue)) {
					options =
						options &&
						options.filter((opt) => !in_list(frappe.model.layout_fields, opt.value));
				} else {
					options = [{ label: props.modelValue, value: props.modelValue }];
				}
			}

			return options;
		}

		let select_control = computed(() => {
			if (!select.value) return;
			select.value.innerHTML = "";

			return frappe.ui.form.make_control({
				parent: select.value,
				df: {
					...props.df,
					fieldtype: "Select",
					hidden: 0,
					options: get_options(),
					read_only: Boolean(slots.label) || props.read_only,
					change: () => {
						if (update_control.value) {
							content.value = select_control.value.get_value();
						}
						update_control.value = true;
					},
				},
				value: content.value,
				render_input: true,
				only_input: Boolean(slots.label) || props.no_label,
			});
		});

		let content = computed({
			get: () => props.modelValue ?? props.df.default,
			set: (value) => emit("update:modelValue", value),
		});

		// Get the display label for the current selected value
		let display_value = computed(() => {
			const current_value = content.value;
			if (!current_value) return "";

			const options = get_options();
			const selected_option = options?.find((opt) => opt.value === current_value);
			return __(selected_option?.label ?? current_value);
		});

		onMounted(() => {
			if (select.value) select_control.value;
		});

		watch(
			() => content.value,
			(value) => {
				update_control.value = false;
				select_control.value?.set_value(value);
			}
		);

		watch(
			() => props.df.options,
			() => {
				select_control.value;
			}
		);
		return () =>
			slots.label
				? preview(
						props.df,
						slots,
						h("div", { class: "select-input" }, [
							h("input", {
								class: "form-control",
								readonly: true,
								value: display_value.value,
							}),
							h("div", {
								class: "select-icon",
								innerHTML: frappe.utils.icon("chevrons-up-down", "sm"),
							}),
						]),
						{ class: "frappe-control" }
				  )
				: h("div", { class: "control", ref: select });
	},
};
