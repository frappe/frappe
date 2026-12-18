import { h, ref, onMounted, onUnmounted } from "vue";
import Sortable from "sortablejs";
import { field_row } from "./FieldRow.js";
import { field_properties } from "./FieldProperties.js";
import { useLayoutBuilderStore } from "../store.js";

export default {
	setup() {
		const store = useLayoutBuilderStore();
		const container = ref(null);
		const list = ref(null);
		let sortable;

		function deselect(event) {
			if (!event.composedPath().includes(container.value)) store.deselect();
		}

		onMounted(() => {
			document.addEventListener("click", deselect, true);
			sortable = Sortable.create(list.value, {
				handle: ".lb-drag-handle",
				animation: 150,
				ghostClass: "lb-ghost",
				chosenClass: "lb-chosen",
				delay: "ontouchstart" in window || navigator.maxTouchPoints > 0 ? 200 : 0,
				onEnd({ item, oldIndex, newIndex }) {
					if (oldIndex === newIndex) return;
					const order = Array.from(list.value.children, (row) => row.dataset.fieldname);
					// Vue expects the previous DOM order when patching keyed rows.
					item.remove();
					list.value.insertBefore(item, list.value.children[oldIndex] || null);
					store.reorder(order);
				},
			});
		});
		onUnmounted(() => {
			document.removeEventListener("click", deselect, true);
			sortable?.destroy();
		});

		return () =>
			h("div", { class: "lb-container", ref: container }, [
				h("div", { class: "lb-main" }, [
					store.fields.length
						? null
						: h("div", { class: "lb-empty" }, [
								h(
									"p",
									{ class: "text-muted" },
									__("No fields yet. Set a Document Type and click Sync Fields.")
								),
						  ]),
					h(
						"div",
						{ ref: list },
						store.fields.map((field) => field_row(store, field))
					),
				]),
				h(
					"div",
					{ class: ["lb-sidebar", { "lb-sidebar-visible": !!store.selected_field }] },
					[
						store.selected_field
							? field_properties(store)
							: h("div", { class: "lb-sidebar-placeholder" }, [
									h("span", { innerHTML: frappe.utils.icon("settings", "lg") }),
									h(
										"p",
										{ class: "text-muted mt-2" },
										__("Click a field to edit its layout overrides")
									),
							  ]),
					]
				),
			]);
	},
};
