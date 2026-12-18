import Sidebar from "./components/Sidebar.js";
import Tabs from "./components/Tabs.js";
import { h, computed, onMounted, watch, ref, provide } from "vue";
import { useStore } from "./store.js";
import { onClickOutside } from "@vueuse/core";

export default {
	setup() {
		let store = useStore();

		let should_render = computed(() => {
			return Object.keys(store.form.layout).length !== 0;
		});

		let container = ref(null);

		// an element, not an id: Desk keeps a hidden form's DOM, so a second builder would
		// repeat the id and querySelector would teleport into the hidden one
		let autocomplete_area = ref(null);
		provide("autocomplete_area", autocomplete_area);

		onClickOutside(container, () => (store.form.selected_field = null), {
			ignore: [".combo-box-options"],
		});

		watch(
			() => store.form.layout,
			() => (store.dirty = true),
			{ deep: true }
		);

		onMounted(() => store.fetch());

		return () => [
			should_render.value &&
				h(
					"div",
					{
						ref: container,
						class: "form-builder-container",
						onClick: () => (store.form.selected_field = null),
					},
					[
						h("div", { class: "form-container" }, [
							h("div", { class: ["form-main", { preview: store.preview }] }, [
								h(Tabs),
							]),
						]),
						h(
							"div",
							{
								class: "form-controls",
								onClick: (event) => event.stopPropagation(),
							},
							[h("div", { class: "form-sidebar" }, [h(Sidebar)])]
						),
					]
				),
			h("div", { ref: autocomplete_area, class: "autocomplete-area form-builder-options" }),
		];
	},
};
