export const is_touch_device = () => "ontouchstart" in document.documentElement;

export function get_selector(element) {
	let selector = element.getAttribute("data-target");
	if (!selector || selector === "#") {
		const href = element.getAttribute("href");
		selector = href && href !== "#" ? href.trim() : "";
	}

	try {
		return document.querySelector(selector) ? selector : null;
	} catch {
		return null;
	}
}

export function trigger(element, name, props) {
	const event = $.Event(name, props);
	$(element).trigger(event);
	return event;
}

export function call_method(plugin, method, ...args) {
	if (typeof plugin[method] !== "function" || method.startsWith("_")) {
		throw new TypeError(`No method named "${method}"`);
	}
	return plugin[method](...args);
}
