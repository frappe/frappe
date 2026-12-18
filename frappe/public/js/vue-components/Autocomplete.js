import { h, ref, computed, watch } from "vue";

export default {
	name: "Autocomplete",
	props: {
		options: { type: Array, default: () => [] },
		placeholder: { type: String, default: "" },
		modelValue: { type: String, default: null },
	},
	emits: ["select"],
	setup(props, { emit, expose }) {
		const input_el = ref(null);
		const query = ref("");
		const focused = ref(false);
		const highlight = ref(0);

		const display_value = computed(() => {
			if (props.modelValue == null) return "";
			const opt = props.options.find((o) => o.value === props.modelValue);
			return opt ? opt.label : props.modelValue;
		});

		const filtered = computed(() => {
			const q = query.value.toLowerCase();
			if (!q) return props.options;
			return props.options.filter(
				(o) =>
					(o.label || "").toLowerCase().includes(q) ||
					(o.value || "").toLowerCase().includes(q) ||
					(o.badge || "").toLowerCase().includes(q)
			);
		});

		watch(filtered, () => {
			highlight.value = 0;
		});

		function on_blur() {
			setTimeout(() => {
				focused.value = false;
				if (props.modelValue != null) query.value = "";
			}, 100);
		}

		function on_escape() {
			input_el.value?.blur();
		}

		function select(opt) {
			emit("select", opt);
			query.value = "";
			highlight.value = 0;
			if (props.modelValue != null) {
				focused.value = false;
				input_el.value?.blur();
			}
		}

		function confirm_highlight() {
			if (!filtered.value.length) return;
			select(filtered.value[highlight.value] ?? filtered.value[0]);
		}

		expose({ focus: () => input_el.value?.focus() });
		function on_keydown(e) {
			if (e.key === "Escape") return on_escape();
			if (!["Enter", "ArrowDown", "ArrowUp"].includes(e.key)) return;
			e.preventDefault();
			if (e.key === "Enter") return confirm_highlight();
			if (e.key === "ArrowDown")
				highlight.value = Math.min(highlight.value + 1, filtered.value.length - 1);
			else highlight.value = Math.max(highlight.value - 1, 0);
		}
		function option(opt, i) {
			return h(
				"button",
				{
					key: opt.value,
					class: [
						"frappe-autocomplete-option pfb-autocomplete-option",
						{ highlighted: highlight.value === i },
					],
					onMousedown: (e) => {
						e.preventDefault();
						select(opt);
					},
				},
				[
					h(
						"span",
						{
							class: "frappe-autocomplete-option-label pfb-autocomplete-option-label",
						},
						opt.label
					),
					opt.badge
						? h(
								"span",
								{
									class: "frappe-autocomplete-option-badge pfb-autocomplete-option-badge",
								},
								opt.badge
						  )
						: null,
				]
			);
		}
		return () =>
			h("div", { class: "frappe-autocomplete pfb-autocomplete" }, [
				h(
					"div",
					{
						class: [
							"frappe-autocomplete-input-wrap pfb-autocomplete-input-wrap",
							{ focused: focused.value },
						],
					},
					[
						h("span", {
							class: "frappe-autocomplete-icon pfb-autocomplete-icon",
							innerHTML: frappe.utils.icon("search", "sm"),
						}),
						h("input", {
							ref: input_el,
							class: "frappe-autocomplete-input pfb-autocomplete-input",
							type: "text",
							placeholder:
								(focused.value && display_value.value) ||
								props.placeholder ||
								__("Search..."),
							value: focused.value
								? query.value
								: display_value.value || query.value,
							onInput: (e) => (query.value = e.target.value),
							onFocus: () => (focused.value = true),
							onBlur: on_blur,
							onKeydown: on_keydown,
						}),
					]
				),
				focused.value
					? h(
							"div",
							{ class: "frappe-autocomplete-dropdown pfb-autocomplete-dropdown" },
							filtered.value.length
								? filtered.value.map(option)
								: [
										h(
											"div",
											{
												class: "frappe-autocomplete-empty pfb-autocomplete-empty",
											},
											__("No results")
										),
								  ]
					  )
					: null,
			]);
	},
};
