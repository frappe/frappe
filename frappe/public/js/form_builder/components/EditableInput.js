import { h, ref, nextTick } from "vue";
import { useStore } from "../store.js";

export default {
	props: {
		text: {
			type: String,
		},
		placeholder: {
			default: __("No Label"),
		},
		empty_label: {
			default: __("No Label"),
		},
	},
	emits: ["update:modelValue"],
	setup(props, { emit, expose }) {
		let store = useStore();

		let editing = ref(false);
		let input_text = ref(null);

		function focus_on_label() {
			if (!store.read_only) {
				editing.value = true;
				nextTick(() => input_text.value.focus());
			}
		}

		expose({ focus_on_label });

		return () =>
			h("div", { onDblclick: focus_on_label, title: __("Double click to edit label") }, [
				editing.value
					? h("input", {
							class: "input-text bg-transparent",
							ref: input_text,
							disabled: store.read_only,
							type: "text",
							placeholder: __(props.placeholder),
							value: props.text,
							onInput: (e) => emit("update:modelValue", e.target.value),
							onKeydown: (e) => {
								if (e.key === "Enter") editing.value = false;
							},
							onBlur: () => (editing.value = false),
							onClick: (e) => e.stopPropagation(),
					  })
					: props.text
					? h("span", { innerHTML: props.text })
					: h("i", { class: "text-muted" }, __(props.empty_label)),
			]);
	},
};
