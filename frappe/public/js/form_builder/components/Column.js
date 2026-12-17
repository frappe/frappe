import { sortable } from "./sortable.js";
import Field from "./Field.js";
import AddFieldButton from "./AddFieldButton.js";
import { h, withModifiers, computed, ref } from "vue";
import { useStore } from "../store.js";

import { useMagicKeys, whenever } from "@vueuse/core";

export default {
	props: ["section", "column"],
	emits: ["remove"],
	setup(props, { emit }) {
		const store = useStore();

		// delete/backspace to delete the field
		const { Backspace } = useMagicKeys();
		whenever(Backspace, (value) => {
			if (value && selected.value && store.not_using_input && store.can_edit_layout) {
				emit("remove");
			}
		});

		const hovered = ref(false);
		const selected = computed(() => store.selected(props.column.df.name));

		return () => {
			const { column } = props,
				{ df, fields } = column;
			return h(
				"div",
				{
					class: [
						"column",
						selected.value ? "selected" : hovered.value ? "hovered" : "",
					],
					title: df.fieldname,
					onClick: withModifiers(() => (store.form.selected_field = df), ["stop"]),
					onMouseover: withModifiers(() => (hovered.value = true), ["stop"]),
					onMouseout: withModifiers(() => (hovered.value = false), ["stop"]),
				},
				[
					df.label &&
						h("div", { class: "column-header" }, [
							h("div", { class: "column-label" }, [h("span", __(df.label))]),
						]),
					df.description &&
						h("div", { class: "column-description" }, __(df.description)),
					sortable(store, column, "fields", "column-container", ({ element }) =>
						h(Field, {
							column,
							field: element,
							"data-is-user-generated": store.is_user_generated_field(element),
						})
					),
					h("div", { class: "empty-column", hidden: !store.can_edit_layout }, [
						h(AddFieldButton, { column }),
					]),
					fields.length && store.can_edit_layout
						? h("div", { class: "add-new-field-btn" }, [
								h(AddFieldButton, { field: fields[fields.length - 1], column }),
						  ])
						: null,
				]
			);
		};
	},
};
