import { ref, toRaw, watch } from "vue";
import { layout_nodes } from "../layout";

const node_ids = new WeakMap();
let last_id = 0;

function id_of(node) {
	const raw = toRaw(node);
	if (!node_ids.has(raw)) node_ids.set(raw, ++last_id);
	return node_ids.get(raw);
}

const snapshot_of = (layout) => ({
	json: JSON.stringify(layout),
	ids: [...layout_nodes(layout)].map(id_of),
});

export function useLayoutHistory(
	layoutRef,
	{ selected_fields, selected_sections, set_selection }
) {
	let history = [];
	let redo_stack = [];
	let restoring = false;
	let paused = false;
	let last_snap = null;
	const can_undo = ref(false);
	const can_redo = ref(false);

	function sync() {
		can_undo.value = history.length > 0;
		can_redo.value = redo_stack.length > 0;
	}

	function take_snapshot() {
		const snap = snapshot_of(layoutRef.value);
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
		layoutRef.value = JSON.parse(snap.json);
		const nodes = new Map();
		[...layout_nodes(layoutRef.value)].forEach((node, i) => {
			node_ids.set(toRaw(node), snap.ids[i]);
			nodes.set(snap.ids[i], node);
		});
		if (selected_fields.value.length || selected_sections.value.length) {
			const restored = (selected) =>
				selected.map((n) => nodes.get(id_of(n))).filter(Boolean);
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

	function pause(value) {
		paused = value;
		if (!value) last_snap = snapshot_of(layoutRef.value);
	}

	function reset() {
		history = [];
		redo_stack = [];
		last_snap = snapshot_of(layoutRef.value);
		sync();
	}

	watch(
		layoutRef,
		() => {
			if (restoring || paused) {
				restoring = false;
				return;
			}
			record_history();
		},
		{ deep: true }
	);

	return { undo, redo, reset, pause, can_undo, can_redo };
}
