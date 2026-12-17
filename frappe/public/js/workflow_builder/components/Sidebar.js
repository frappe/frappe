import Properties from "./Properties.js";
import { h, ref } from "vue";

export default {
	setup() {
		let sidebar_width = ref(272);
		let sidebar_resizing = ref(false);

		function start_resize() {
			$(document).on("mousemove", resize);
			$(document).one("mouseup", () => {
				$(".workflow-builder.main").removeClass("resizing");
				sidebar_resizing.value = false;
				$(document).off("mousemove", resize);
			});
		}

		function resize(e) {
			sidebar_resizing.value = true;
			$(".workflow-builder.main").addClass("resizing");
			sidebar_width.value = e.clientX - 90;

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
			h("div", { style: { width: sidebar_width.value + "px" } }, [h(Properties)]),
		];
	},
};
