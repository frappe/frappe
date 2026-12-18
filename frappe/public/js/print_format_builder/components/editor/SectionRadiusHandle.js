import { h, computed, ref } from "vue";
import { canvas_zoom } from "../../utils.js";

export default {
	props: {
		target: { type: Object, required: true },
		prop: { type: String, default: "radius" },
	},
	setup(props) {
		const active = ref(false);

		const radius = computed(() => props.target[props.prop] || 0);
		const inset = computed(() => Math.max(10, radius.value - 6) + "px");
		function start(e) {
			active.value = true;
			const zoom = canvas_zoom(e.currentTarget);
			const ox = e.clientX;
			const oy = e.clientY;
			const start_val = radius.value;

			function move(ev) {
				// dragging toward the section centre (down-right) grows the radius
				const delta = (ev.clientX - ox + (ev.clientY - oy)) / 2 / zoom;
				props.target[props.prop] = Math.max(0, Math.round(start_val + delta));
			}
			function up() {
				active.value = false;
				window.removeEventListener("pointermove", move);
				window.removeEventListener("pointerup", up);
			}
			window.addEventListener("pointermove", move);
			window.addEventListener("pointerup", up);
		}
		return () =>
			h(
				"div",
				{
					class: ["pfb-radius-handle", { active: active.value }],
					style: { "--pfb-radius-inset": inset.value },
					title: __("Drag to change corner radius"),
					onPointerdown(e) {
						e.stopPropagation();
						e.preventDefault();
						start(e);
					},
				},
				[active.value && h("span", { class: "pfb-radius-tip" }, radius.value)]
			);
	},
};
