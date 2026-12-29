import { ref, toRaw, watch } from "vue";
import { layout_nodes } from "../layout";
import { VERSION_FIELDS } from "./useVersions";

const node_ids = new WeakMap();
let last_id = 0;

export function id_of(node) {
	const raw = toRaw(node);
	if (!node_ids.has(raw)) node_ids.set(raw, ++last_id);
	return node_ids.get(raw);
}

function keep_ids(nodes, ids) {
	nodes.forEach((node, i) => node_ids.set(toRaw(node), ids[i]));
}

export function useLayoutHistory(
	layoutRef,
	print_format,
	{ selected_fields, selected_sections, set_selection }
) {
	let history = [];
	let redo_stack = [];
	let restoring = false;
	let paused = false;
	let last_snap = null;
	let paused_ids = [];
	const can_undo = ref(false);
	const can_redo = ref(false);

	function sync() {
		can_undo.value = history.length > 0;
		can_redo.value = redo_stack.length > 0;
	}

	function snapshot() {
		const settings = VERSION_FIELDS.map((f) => [f, print_format.value?.[f] ?? null]);
		return {
			json: JSON.stringify({
				layout: layoutRef.value,
				settings: Object.fromEntries(settings),
			}),
			ids: [...layout_nodes(layoutRef.value)].map(id_of),
		};
	}

	function take_snapshot() {
		const snap = snapshot();
		if (snap.json === last_snap?.json) return;
		if (last_snap !== null) history.push(last_snap);
		if (history.length > 50) history.shift();
		last_snap = snap;
		redo_stack = [];
		sync();
	}

	const record_history = frappe.utils.debounce(take_snapshot, 400);

	function restore(snap) {
		restoring = true;
		last_snap = snap;
		const { layout, settings } = JSON.parse(snap.json);
		layoutRef.value = layout;
		Object.assign(print_format.value, settings);
		const nodes = [...layout_nodes(layoutRef.value)];
		keep_ids(nodes, snap.ids);
		if (selected_fields.value.length || selected_sections.value.length) {
			const restored = (selected) =>
				selected.map((n) => nodes[snap.ids.indexOf(id_of(n))]).filter(Boolean);
			set_selection({
				fields: restored(selected_fields.value),
				sections: restored(selected_sections.value),
			});
		}
		sync();
	}

	function undo() {
		record_history.cancel();
		take_snapshot();
		if (!history.length) return;
		redo_stack.push(last_snap);
		restore(history.pop());
	}

	function redo() {
		record_history.cancel();
		take_snapshot();
		if (!redo_stack.length) return;
		history.push(last_snap);
		restore(redo_stack.pop());
	}

	function pause() {
		record_history.cancel();
		take_snapshot();
		paused = true;
		paused_ids = last_snap.ids;
	}

	function resume({ same_layout = false } = {}) {
		paused = false;
		const nodes = [...layout_nodes(layoutRef.value)];
		if (same_layout && nodes.length === paused_ids.length) keep_ids(nodes, paused_ids);
		last_snap = snapshot();
	}

	function reset() {
		history = [];
		redo_stack = [];
		last_snap = snapshot();
		sync();
	}

	watch(
		[layoutRef, print_format],
		() => {
			if (restoring || paused) {
				restoring = false;
				return;
			}
			record_history();
		},
		{ deep: true }
	);

	return { undo, redo, reset, pause, resume, can_undo, can_redo };
}
