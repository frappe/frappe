import FieldProperties from "./FieldProperties.js";
import { useStore } from "../store.js";
import { h, ref } from "vue";

export default {
	setup() {
		let store = useStore();

		let sidebar_width = ref(272);
		let sidebar_resizing = ref(false);

		function start_resize() {
			$(document).on("mousemove", resize);
			$(document).one("mouseup", () => {
				$(".form-builder-container").removeClass("resizing");
				sidebar_resizing.value = false;
				$(document).off("mousemove", resize);
			});
		}

		function resize(e) {
			sidebar_resizing.value = true;
			$(".form-builder-container").addClass("resizing");
			let screen_width = e.view.innerWidth;
			sidebar_width.value = screen_width - e.clientX - 90;

			if (sidebar_width.value < 16 * 16) {
				sidebar_width.value = 16 * 16;
			}
			if (sidebar_width.value > 24 * 16) {
				sidebar_width.value = 24 * 16;
			}
		}

		return () => [
			h("div", {
				class: ["sidebar-resizer", { resizing: sidebar_resizing.value }],
				onMousedown: start_resize,
			}),
			h(
				"div",
				{ class: "sidebar-container", style: { width: sidebar_width.value + "px" } },
				[
					store.form.selected_field
						? h(FieldProperties)
						: h("div", { class: "default-state" }, [
								!store.is_web_form &&
									store.form.layout.tabs.length === 1 &&
									store.can_edit_layout &&
									h("div", { class: "actions" }, [
										h(
											"button",
											{
												class: "new-tab-btn btn btn-default btn-xs",
												title: store.tab_text.add_title,
												onClick: () => store.add_new_tab(),
											},
											store.tab_text.add
										),
									]),
								h("div", { class: "empty-state" }, [
									h("div", __("Select a field to edit its properties.")),
								]),
						  ]),
				]
			),
		];
	},
};
