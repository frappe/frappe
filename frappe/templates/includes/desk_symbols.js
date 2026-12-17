// Delay parsing the Lucide paths until a <use> references them. Other sprites
// retain their original order, including custom icons with conflicting names.
const holder = document.getElementById("all-symbols");
const assets = document.getElementById("desk-assets");
const html = assets.icons["/assets/frappe/icons/lucide/icons.svg"];
const symbols = new Map();
const shell = html.replace(/<symbol\b[^>]*\bid="([^"]+)"[^>]*>[\s\S]*?<\/symbol>/g, (markup, id) => {
	symbols.set(id, markup);
	return "";
});
holder.insertAdjacentHTML("beforeend", shell);
const sprite = holder.querySelector("#frappe-symbols");

function resolve(use) {
	const ref = use.getAttribute("href") || use.getAttribute("xlink:href");
	if (!ref?.startsWith("#")) return;
	const id = ref.slice(1);
	const content = symbols.get(id);
	if (content) {
		symbols.delete(id);
		sprite.insertAdjacentHTML("beforeend", content);
	}
}

const observer = new MutationObserver((records) => {
	for (const record of records) {
		if (record.type === "attributes") {
			if (record.target.localName === "use") resolve(record.target);
			continue;
		}
		for (const el of record.addedNodes) {
			if (el.nodeType !== 1) continue;
			if (el.localName === "use") resolve(el);
			else if (el.childElementCount) el.querySelectorAll("use").forEach(resolve);
		}
	}
});
observer.observe(document.body, { childList: true, attributes: true, subtree: true, attributeFilter: ["href", "xlink:href"] });
document.querySelectorAll("use").forEach(resolve);

// The icon picker enumerates the whole sprite in source order. Restore it
// synchronously on demand or once Desk has painted, then stop observing.
function complete() {
	if (!assets.completeIcons) return;
	observer.disconnect();
	sprite.outerHTML = html;
	symbols.clear();
	delete assets.completeIcons;
}
assets.completeIcons = complete;
window.addEventListener("load", () => {
	if (window.requestIdleCallback) requestIdleCallback(complete, { timeout: 2000 });
	else setTimeout(complete, 0);
}, {once:true});
