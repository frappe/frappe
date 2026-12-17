import { h, nextTick } from "vue";

export default {
	name: "Stepper",
	props: {
		value: { type: [Number, String], default: "" },
		min: { type: [Number, String], default: 0 },
		unit: { type: String, default: "" },
		placeholder: { type: String, default: "" },
		sm: { type: Boolean, default: false },
	},
	emits: ["decrement", "increment", "input"],
	setup(props, { emit }) {
		async function step(e, direction) {
			if (e.target.value !== String(props.value ?? "")) {
				emit("input", e.target.value);
				await nextTick();
			}
			emit(direction);
		}
		function button(action, label, icon) {
			return h("button", {
				type: "button",
				class: "es-button",
				"data-variant": "ghost",
				"data-size": "xs",
				"data-icon-button": "true",
				tabindex: -1,
				"aria-label": label,
				onClick: () => emit(action),
				innerHTML: frappe.utils.icon(icon, "xs"),
			});
		}
		function on_keydown(e) {
			if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
			e.preventDefault();
			step(e, e.key === "ArrowUp" ? "increment" : "decrement");
		}
		return () =>
			h("div", { class: ["pfb-stepper", { "pfb-stepper--sm": props.sm }] }, [
				h("input", {
					class: "form-control form-control-sm pfb-stepper-input",
					type: "number",
					min: props.min,
					value: props.value,
					placeholder: props.placeholder,
					onChange: (e) => emit("input", e.target.value),
					onKeydown: on_keydown,
				}),
				h("span", { class: "pfb-stepper-suffix" }, [
					props.unit && props.value !== "" && props.value != null
						? h("span", { class: "pfb-stepper-unit" }, props.unit)
						: null,
					button("decrement", __("Decrease"), "minus"),
					button("increment", __("Increase"), "plus"),
				]),
			]);
	},
};
