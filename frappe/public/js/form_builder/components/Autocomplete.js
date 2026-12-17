import { Combobox, ComboboxInput, ComboboxOptions, ComboboxOption } from "@headlessui/vue";
import { h, computed, ref, onMounted, onUnmounted } from "vue";

export default {
	props: {
		options: {
			type: Array,
			default: () => [],
		},
		placeholder: String,
		setupPopper: Function,
	},
	emits: ["change"],
	setup(props, { emit }) {
		const query = ref("");
		const search = ref(null);
		let popper;
		onMounted(() => {
			popper = props.setupPopper();
			search.value.el.focus();
		});
		onUnmounted(() => popper.destroy());

		const filteredOptions = computed(() => {
			if (!query.value) return [...props.options];
			return props.options.filter((option) => {
				return option.label.toLocaleLowerCase().includes(query.value.toLocaleLowerCase());
			});
		});

		const sortedOptions = computed(() => {
			return filteredOptions.value.sort((a, b) => {
				return a.label.localeCompare(b.label);
			});
		});

		function clear_search() {
			query.value = "";
			search.value.el.focus();
		}
		return () =>
			h(
				Combobox,
				{
					modelValue: null,
					"onUpdate:modelValue": (v) => emit("change", v),
					nullable: true,
				},
				() =>
					h(ComboboxOptions, { class: "combo-box-options", static: true }, () => [
						h("div", { class: "search-box" }, [
							h(ComboboxInput, {
								ref: search,
								class: "search-input form-control",
								type: "text",
								onChange: (e) => (query.value = e.target.value),
								value: query.value,
								placeholder: __(props.placeholder),
								autocomplete: "off",
								onClick: (e) => e.stopPropagation(),
							}),
							h(
								"button",
								{ class: "clear-button btn btn-sm", onClick: clear_search },
								[h("div", { innerHTML: frappe.utils.icon("x", "sm") })]
							),
						]),
						h(
							"div",
							{ class: "combo-box-items" },
							sortedOptions.value.map((field, i) =>
								h(
									ComboboxOption,
									{ as: "template", key: i, value: field },
									({ active }) =>
										h(
											"li",
											{ class: ["combo-box-option", { active }] },
											field.label
										)
								)
							)
						),
					])
			);
	},
};
