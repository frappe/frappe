export function closestEdge(rect, clientY) {
	return clientY < rect.top + rect.height / 2 ? "top" : "bottom";
}

export function clamp(value, min, max) {
	return Math.max(min, Math.min(max, value));
}
