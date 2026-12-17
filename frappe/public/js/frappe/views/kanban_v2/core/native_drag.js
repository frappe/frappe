// Source-mode card drags use the browser's drag events. KanbanCore owns the
// preview, scrolling, selection, drop indicator and persistence in both modes.
import { clamp, closestEdge } from "./drag_geometry.js";

export { clamp, closestEdge };

const targets = new WeakMap();
const boards = new Map();
let active;

export function startDragMonitor(onDrop, onDropTargetChange, boardId) {
	boards.set(boardId, { onDrop, onDropTargetChange });
	return () => {
		if (active?.boardId === boardId) active.cancel();
		boards.delete(boardId);
	};
}

export function bindCardDropTarget(element, getData, { canDrop, onEdge }) {
	targets.set(element, { getData, canDrop, onEdge });
	return () => targets.delete(element);
}

export function bindColumnDropTarget(element, data, canDrop) {
	return bindCardDropTarget(element, () => data, { canDrop });
}

export function bindCardDrag(element, data, hooks) {
	const start = (event) => {
		// Leave link, image and selection drags alone.
		if (event.target !== element || event.defaultPrevented || !event.dataTransfer) return;
		active?.cancel();
		event.dataTransfer.effectAllowed = "move";
		// Android requires a non-empty text item. Never put card data on the clipboard.
		event.dataTransfer.setData("application/x-frappe-kanban", "card");
		if (/Android/i.test(navigator.userAgent))
			event.dataTransfer.setData("text/plain", "\u200b");
		event.dataTransfer.setDragImage(document.createElement("canvas"), 0, 0);
		trackDrag(event, { element, data }, hooks);
	};
	element.draggable = true;
	element.addEventListener("dragstart", start);
	return () => {
		element.removeEventListener("dragstart", start);
		element.draggable = false;
	};
}

function trackDrag(start, source, hooks) {
	const boardId = source.data.boardId;
	const board = boards.get(boardId);
	const controller = new AbortController();
	const options = { capture: true, signal: controller.signal };
	let previous;

	function location(event) {
		const dropTargets = [];
		// The innermost card comes first, followed by its column. A different
		// swimlane belongs to a different board and rejects both targets.
		for (const element of event?.composedPath() || []) {
			const target = targets.get(element);
			if (target && (!target.canDrop || target.canDrop({ source }))) {
				dropTargets.push({ element, data: target.getData() });
			}
		}
		return { source, location: { current: { input: event, dropTargets } } };
	}

	function over(event) {
		const args = location(event);
		const first = args.location.current.dropTargets[0]?.element;
		if (first) {
			event.preventDefault();
			event.dataTransfer.dropEffect = "move";
			targets.get(first).onEdge?.(closestEdge(first.getBoundingClientRect(), event.clientY));
		}
		if (first !== previous) {
			previous = first;
			board.onDropTargetChange(args);
		}
	}

	function finish(event) {
		const args = location(event);
		event?.preventDefault();
		controller.abort();
		active = null;
		hooks.onEnd();
		board.onDrop(args);
	}

	const cancel = () => finish(null);
	active = { boardId, cancel };
	window.addEventListener("dragover", over, options);
	window.addEventListener("drop", finish, options);
	window.addEventListener(
		"dragleave",
		(event) => {
			if (!event.relatedTarget && previous) {
				previous = null;
				board.onDropTargetChange(location(null));
			}
		},
		options
	);
	window.addEventListener("dragend", cancel, options);
	// A virtualized card may leave the DOM before dragend bubbles to window.
	source.element.addEventListener("dragend", cancel, options);
	window.addEventListener("pointerdown", cancel, options);
	window.addEventListener("pagehide", cancel, options);

	// Changing the dragged card while the browser captures its image can
	// cancel dragstart. Wait until the event has finished dispatching.
	requestAnimationFrame(() => {
		if (controller.signal.aborted) return;
		if (start.defaultPrevented) cancel();
		else hooks.onStart(start);
	});
}
