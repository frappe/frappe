// Whether a host hides `el` (inert), through the shadow roots it sits in: a chat mounted as an
// island in a page's panel is inside a shadow root, so closest() stops short of the host's mark
export function isInert(el) {
	for (let node = el; node; node = node.parentElement ?? node.getRootNode?.().host) {
		if (node.inert) return true
	}
	return false
}

// Whether an event belongs to the page around the chat, which shares the page's window and hears
// keys and touches meant for it. For an island in a page's panel (its host marked data-panel),
// anything from outside the island's shadow root is the page's; for a chat on an app's page (its
// root marked data-flow-embedded), anything from outside that root
export function isPageEvent(event, el) {
	const path = event.composedPath()
	const embedded = el?.closest?.("[data-flow-embedded]")
	if (embedded) return !path.includes(embedded)
	const host = el?.getRootNode?.().host
	return Boolean(host?.hasAttribute?.("data-panel")) && !path.includes(host)
}
