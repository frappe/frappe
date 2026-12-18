import { h, computed, ref } from "vue";
import { canvas_zoom } from "../../utils.js";

export default {
	props: {
		section: { type: Object, required: true },
		type: { type: String, default: "padding" }, // "padding" (inside) | "margin" (outside)
	},
	setup(props) {
		const sides = ["top", "right", "bottom", "left"];
		const active = ref(null);

		// margin sits outside the border, so its bands/handles are offset the other way
		const outward = computed(() => (props.type === "margin" ? -1 : 1));
		const box = computed(
			() => props.section[props.type] || { top: 0, right: 0, bottom: 0, left: 0 }
		);
		const edge = (side) => (outward.value < 0 ? -(box.value[side] || 0) : 0);

		// grips never sit closer than this to the border, so the inside (padding) and
		// outside (margin) handles stay visibly separated even at zero — matching the
		// website builder, where both affordances are always on screen
		const GRIP_GAP = 5;
		const grip_off = (side) => {
			const off = Math.max(box.value[side] || 0, GRIP_GAP);
			return outward.value < 0 ? -off : off;
		};

		const band_style = computed(() => ({
			top: {
				top: edge("top") + "px",
				left: 0,
				right: 0,
				height: (box.value.top || 0) + "px",
			},
			bottom: {
				bottom: edge("bottom") + "px",
				left: 0,
				right: 0,
				height: (box.value.bottom || 0) + "px",
			},
			left: {
				left: edge("left") + "px",
				top: 0,
				bottom: 0,
				width: (box.value.left || 0) + "px",
			},
			right: {
				right: edge("right") + "px",
				top: 0,
				bottom: 0,
				width: (box.value.right || 0) + "px",
			},
		}));

		const grip_style = computed(() => ({
			top: { top: grip_off("top") + "px", left: "50%" },
			bottom: { bottom: grip_off("bottom") + "px", left: "50%" },
			left: { left: grip_off("left") + "px", top: "50%" },
			right: { right: grip_off("right") + "px", top: "50%" },
		}));

		function start(side, e) {
			active.value = side;
			const zoom = canvas_zoom(e.currentTarget);
			const axis = side === "top" || side === "bottom" ? "clientY" : "clientX";
			// dragging away from the content grows the spacing; margin is the mirror of padding
			const base = side === "top" || side === "left" ? 1 : -1;
			const sign = base * outward.value;
			const origin = e[axis];
			const start_box = {
				top: 0,
				right: 0,
				bottom: 0,
				left: 0,
				...props.section[props.type],
			};
			const start_val = start_box[side];

			function move(ev) {
				const delta = ((ev[axis] - origin) / zoom) * sign;
				props.section[props.type] = {
					...start_box,
					[side]: Math.max(0, Math.round(start_val + delta)),
				};
			}
			function up() {
				active.value = null;
				window.removeEventListener("pointermove", move);
				window.removeEventListener("pointerup", up);
			}
			window.addEventListener("pointermove", move);
			window.addEventListener("pointerup", up);
		}
		return () =>
			h(
				"div",
				{ class: ["pfb-spacing-handles", "pfb-spacing-" + props.type] },
				sides.flatMap((side) => [
					h("div", { class: "pfb-space-band", style: band_style.value[side] }),
					h(
						"div",
						{
							class: [
								"pfb-space-grip",
								"pfb-space-grip-" + side,
								{ active: active.value === side },
							],
							style: grip_style.value[side],
							title: __("Drag to change {0} {1}", [side, props.type]),
							onPointerdown(e) {
								e.stopPropagation();
								e.preventDefault();
								start(side, e);
							},
						},
						[
							active.value === side &&
								h("span", { class: "pfb-space-tip" }, box.value[side] || 0),
						]
					),
				])
			);
	},
};
