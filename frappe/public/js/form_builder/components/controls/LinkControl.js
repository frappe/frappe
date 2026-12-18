import { h, onBeforeUnmount, onMounted, ref, computed, watch } from "vue";
import { preview } from "./shared.js";

export default {
	props: ["args", "df", "read_only", "modelValue"],
	emits: ["update:modelValue"],
	setup(props, { emit, slots }) {
		let link = ref(null);
		let update_control = ref(true);

		let control;
		onBeforeUnmount(() => control?.awesomplete?.destroy());
		let link_control = computed(() => {
			if (!link.value) return;
			control?.awesomplete?.destroy();
			link.value.innerHTML = "";

			control = frappe.ui.form.make_control({
				parent: link.value,
				df: {
					...props.df,
					hidden: 0,
					read_only: Boolean(slots.label) || props.read_only,
					change: () => {
						if (update_control.value) {
							content.value = link_control.value.get_value();
						}
						update_control.value = true;
					},
				},
				value: content.value,
				render_input: true,
				only_input: Boolean(slots.label),
			});
			return control;
		});

		let content = computed({
			get: () => props.modelValue,
			set: (value) => emit("update:modelValue", value),
		});

		function set_table_filter() {
			if (props.args?.is_table_field) {
				props.df.filters = { ...props.df.filters, istable: 1 };
			} else if (props.df.filters && "istable" in props.df.filters) {
				delete props.df.filters.istable;
			}
		}

		onMounted(() => {
			if (link.value) {
				set_table_filter();
				link_control.value;
			}
		});

		watch(
			() => props.args?.is_table_field,
			() => {
				set_table_filter();
				if (link_control.value) link_control.value.df.filters = props.df.filters;
			}
		);

		watch(
			() => content.value,
			(value) => {
				update_control.value = false;
				link_control.value?.set_value(value);
			}
		);
		return () =>
			slots.label
				? preview(
						props.df,
						slots,
						h("input", { class: "form-control", type: "text", readonly: true }),
						{ class: "frappe-control", "data-fieldtype": props.df.fieldtype }
				  )
				: h("div", { ref: link });
	},
};
