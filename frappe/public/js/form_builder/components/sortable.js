import { h } from "vue";
import draggable from "vuedraggable";
import { is_touch_screen_device } from "../utils.js";

export function sortable(store, parent, group, className, item) {
	const kind = group.slice(0, -1);
	return h(
		draggable,
		{
			class: className,
			group,
			modelValue: parent[group],
			"onUpdate:modelValue": (items) => (parent[group] = items),
			delay: is_touch_screen_device() ? 200 : 0,
			animation: 200,
			easing: store.get_animation,
			itemKey: (item) => item.df.name,
			disabled: store.read_only,
			...(group === "tabs"
				? {}
				: { onStart: () => store.start_drag(kind), onEnd: store.end_drag }),
		},
		{ item }
	);
}
