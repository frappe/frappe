import { h, computed, inject } from "vue";
import InspectorRow from "./InspectorRow.js";

export default {
	name: "VisibilitySection",
	props: ["modelValue"],
	emits: ["update:modelValue"],
	setup(props, { emit }) {
		const store = inject("$store");
		const previewDoc = computed(() => store.preview_doc.value);
		const check = computed(() => store.condition_state(props.modelValue));
		function status() {
			if (!previewDoc.value)
				return h(
					"span",
					{ class: "pfb-vis-hint-no-doc" },
					__("Load a document to see live status")
				);
			const { error, visible } = check.value;
			if (error)
				return h(
					"span",
					{ class: "es-badge", "data-theme": "orange", title: error },
					__("Can't check this condition")
				);
			if (visible == null) return null;
			return h("span", { class: "es-badge", "data-theme": visible ? "green" : "gray" }, [
				h("span", {
					class: ["pfb-vis-dot", visible ? "pfb-vis-dot--show" : "pfb-vis-dot--hide"],
				}),
				visible ? __("Currently visible") : __("Currently hidden"),
			]);
		}
		return () =>
			h("div", { class: "pfb-visibility-body" }, [
				h(InspectorRow, { label: __("Condition"), stacked: true }, () => [
					h("input", {
						class: "form-control form-control-sm pfb-insp-input",
						type: "text",
						placeholder: __("e.g. doc.status == 'Paid'"),
						value: props.modelValue,
						onInput: (e) => emit("update:modelValue", e.target.value),
					}),
					props.modelValue?.trim()
						? h("div", { class: "pfb-vis-status-row" }, [status()])
						: null,
				]),
			]);
	},
};
