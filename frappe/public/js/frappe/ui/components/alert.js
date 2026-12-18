import { validated, safe_attrs } from "#desk/frappe/ui/components/utils.js";

frappe.provide("frappe.ui");

/**
 * @typedef {Object} AlertOpts
 * @property {string} [title] Main message. HTML-escaped.
 * @property {string} [description] Supporting text below the title. HTML-escaped. Stacks the alert: the actions move under the message.
 * @property {"yellow"|"blue"|"red"|"green"|"amber"} [theme] Colors the icon and the inline action's label, and picks the icon ("amber" means yellow). No theme = gray, no icon.
 * @property {"subtle"|"outline"} [variant="subtle"]
 * @property {string} [icon] Lucide icon name — overrides the theme's icon (or adds one to a plain alert).
 * @property {Object} [primary_action] frappe.ui.button options (label, onclick, ...) for the alert's button. It sits inline after the title, or under the message when the alert has a description or a second action (element form only).
 * @property {Object} [secondary_action] frappe.ui.button options for a second button. Stacks the alert (element form only).
 * @property {Element|JQuery|function} [footer] Your own content beside the action buttons — an element, or a function returning one (element form only).
 * @property {boolean} [dismissible] Shows a close button. It only works in the element form, which removes the alert and calls on_dismiss.
 * @property {function} [on_dismiss] Called after the alert is dismissed (element form only).
 * @property {string} [css_class] Extra CSS classes.
 * @property {Object<string, string|true>} [attrs] Extra attributes.
 */

const THEMES = ["yellow", "blue", "red", "green"];
const VARIANTS = ["subtle", "outline"];

// the solid status glyphs frappe-ui's Alert uses
const THEME_ICONS = {
	yellow: "triangle-alert-solid",
	blue: "info-solid",
	red: "circle-x-solid",
	green: "circle-check-solid",
};

const is_banner = (opts) => Boolean(opts.description || opts.secondary_action);

/**
 * Espresso alert (`.es-alert`) as a markup string — a static message banner.
 * @param {AlertOpts} [opts]
 * @returns {string}
 * @example `${frappe.ui.alert.html({ title: __("This document is locked"), theme: "yellow" })}`
 */
function alert_html(opts = {}) {
	const escape = frappe.utils.escape_html;
	// amber and yellow are the same thing here; the enum name comes from frappe-ui
	const theme_name = opts.theme === "amber" ? "yellow" : opts.theme;
	const theme = validated(theme_name, THEMES, "theme", "alert");
	const variant = validated(opts.variant, VARIANTS, "variant", "alert");
	const banner = is_banner(opts);

	const attrs = ['role="alert"'];
	if (banner) attrs.push('data-layout="banner"');
	if (theme) attrs.push(`data-theme="${theme}"`);
	if (variant && variant !== "subtle") attrs.push(`data-variant="${variant}"`);
	attrs.push(...safe_attrs(opts.attrs, "alert"));

	const icon_name = opts.icon || (theme && THEME_ICONS[theme]);
	const icon = icon_name ? frappe.utils.icon(icon_name, "sm", "", "", "", true) : "";
	if ((opts.primary_action || opts.secondary_action || opts.footer) && !opts._element_form) {
		console.warn(
			"frappe.ui.alert: actions and footer need the element form — frappe.ui.alert(opts)"
		);
	}
	const title = `<span class="es-alert__title">${escape(opts.title || "")}</span>`;
	const description = opts.description
		? `<p class="es-alert__description">${escape(opts.description)}</p>`
		: "";
	const dismiss = opts.dismissible
		? frappe.ui.button.html({
				icon: "x",
				variant: "ghost",
				size: banner ? "xs" : "sm",
				css_class: "es-alert__dismiss",
				attrs: { "aria-label": __("Dismiss") },
		  })
		: "";
	const content = banner
		? `<div class="es-alert__head">${icon}${title}</div><div class="es-alert__body">${description}</div>`
		: `${icon}${title}`;

	const classes = escape(["es-alert", opts.css_class].filter(Boolean).join(" "));
	return `<div class="${classes}" ${attrs.join(" ")}>${content}${dismiss}</div>`;
}

// The alert's own look (themed label inline, raised button when stacked) is
// keyed off .es-alert__action, which a button the caller restyled does not get.
function action_button(action, defaults) {
	const restyled = action.variant || action.theme;
	return frappe.ui.button({
		...defaults,
		...action,
		css_class: [!restyled && "es-alert__action", action.css_class].filter(Boolean).join(" "),
	});
}

/**
 * Espresso alert as a jQuery element. The dismiss button removes the alert
 * and calls `on_dismiss`.
 * @param {AlertOpts} [opts]
 * @returns {JQuery}
 * @example frappe.ui.alert({ title: __("Saved"), theme: "green", dismissible: true }).prependTo($section);
 * @example frappe.ui.alert({ title: __("Permissions have been customized."), theme: "yellow", primary_action: { label: __("Reset"), onclick: reset } });
 */
frappe.ui.alert = function (opts = {}) {
	const $el = $(alert_html({ ...opts, _element_form: true }));
	const banner = is_banner(opts);
	if (opts.dismissible) {
		$el.find(".es-alert__dismiss").on("click", () => {
			$el.remove();
			opts.on_dismiss && opts.on_dismiss();
		});
	}

	const actions = [];
	if (opts.primary_action) {
		actions.push(
			action_button(
				opts.primary_action,
				banner ? { variant: "outline", size: "md" } : { variant: "ghost" }
			)
		);
	}
	if (opts.secondary_action) {
		actions.push(action_button(opts.secondary_action, { variant: "ghost", size: "md" }));
	}
	if (opts.footer) {
		actions.push(
			...[].concat(typeof opts.footer === "function" ? opts.footer() : opts.footer)
		);
	}
	if (actions.length) {
		const $actions = $('<div class="es-alert__actions"></div>').append(actions);
		if (banner) $actions.appendTo($el.find(".es-alert__body"));
		else $actions.insertAfter($el.find(".es-alert__title"));
	}
	return $el;
};

frappe.ui.alert.html = alert_html;

/**
 * @typedef {Object} ToastOpts
 * @property {string} [message] Toast text. HTML-escaped.
 * @property {string} [description] Optional second line. HTML-escaped.
 * @property {"message"|"info"|"success"|"warning"|"error"} [type="message"] "message" is plain — no icon unless you pass one.
 * @property {number} [duration=5000] Auto-dismiss after this many milliseconds; 0 keeps the toast until closed.
 * @property {string} [icon] Lucide icon name — overrides the type's icon.
 * @property {string} [icon_class] Extra classes for the icon, e.g. "text-ink-violet-5" to recolor it.
 * @property {boolean} [closable=true] Shows a close button.
 * @property {Object} [action] Button on the right: { label, onclick }.
 * @property {string} [id] Showing another toast with the same id updates it in place instead of adding a new one.
 */

const TYPES = ["message", "info", "success", "warning", "error"];

// info/success/warning/error use lucide icons; "message" has none
const TYPE_ICONS = {
	info: "info",
	success: "circle-check",
	warning: "triangle-alert",
	error: "circle-x",
};

// live toasts by id, so a repeat id updates instead of stacking
const active = new Map();

function get_container() {
	let container = document.querySelector(".es-toast-container");
	if (!container) {
		container = $('<div class="es-toast-container"></div>').appendTo("body")[0];
	}
	return $(container);
}

function render_content($el, opts) {
	const escape = frappe.utils.escape_html;
	const type = validated(opts.type, TYPES, "type", "toast") || "message";

	$el.attr("data-type", type);
	// errors interrupt politely; everything else waits its turn
	$el.attr("role", type === "error" ? "alert" : "status");

	const icon_name = opts.icon || TYPE_ICONS[type];
	const icon = opts.loading
		? '<span class="es-spinner" aria-hidden="true"></span>'
		: icon_name
		? frappe.utils.icon(icon_name, "sm", "", "", escape(opts.icon_class || ""), true)
		: "";
	const description = opts.description
		? `<div class="es-toast__description">${escape(opts.description)}</div>`
		: "";
	const action = opts.action
		? `<button class="es-toast__action" type="button">${escape(opts.action.label)}</button>`
		: "";
	const close =
		opts.closable === false
			? ""
			: `<button class="es-toast__close close" type="button" aria-label="${escape(
					__("Close")
			  )}">${frappe.utils.icon("x", "sm", "", "", "", true)}</button>`;

	$el.html(
		`${icon}<div class="es-toast__content"><div class="es-toast__message">${escape(
			opts.message || ""
		)}</div>${description}</div>${action}${close}`
	);

	if (opts.action && opts.action.onclick) {
		$el.find(".es-toast__action").on("click", opts.action.onclick);
	}
}

/**
 * Show a floating toast, bottom-right.
 * Reusing an `id` updates the existing toast in place (and restarts its
 * timer) — handy for progress flows. See also frappe.ui.toast.promise.
 * @param {ToastOpts} [opts]
 * @returns {{ id: string, $el: JQuery, dismiss: function, update: function }}
 * @example frappe.ui.toast({ message: __("Saved"), type: "success" });
 */
frappe.ui.toast = function (opts = {}) {
	const id = opts.id || frappe.utils.get_random(10);

	// same id: update the existing toast instead of stacking a copy
	const existing = active.get(id);
	if (existing) {
		existing.set(opts);
		return existing.handle;
	}

	const $el = $('<div class="es-toast"></div>');
	let timer = null;

	const dismiss = () => {
		clearTimeout(timer);
		active.delete(id);
		$el.addClass("es-toast--out");
		setTimeout(() => $el.remove(), 250);
	};

	const start_timer = (duration) => {
		clearTimeout(timer);
		if (duration > 0) timer = setTimeout(dismiss, duration);
	};

	const set = (new_opts) => {
		render_content($el, new_opts);
		$el.find(".es-toast__close").on("click", dismiss);
		start_timer(new_opts.duration == null ? 5000 : new_opts.duration);
	};

	// hovering or keyboard-focusing pauses the countdown (so the action
	// button is reachable by tab); leaving restarts it in full
	let current_opts = opts;
	const current_duration = () => (current_opts.duration == null ? 5000 : current_opts.duration);
	$el.on("mouseenter focusin", () => clearTimeout(timer));
	$el.on("mouseleave focusout", () => start_timer(current_duration()));

	const handle = {
		id,
		$el,
		dismiss,
		// partial updates keep everything not mentioned — update({ type })
		// changes the color without losing the message or action
		update: (new_opts) => {
			current_opts = { ...current_opts, ...new_opts };
			set(current_opts);
		},
	};

	active.set(id, { handle, set: handle.update });
	set(current_opts);
	$el.appendTo(get_container());
	return handle;
};

/**
 * Toast that follows a promise: shows a spinner while pending, then flips
 * to success or error. Returns the original promise, so chain as usual.
 * @param {Promise} promise
 * @param {{ loading?: string, success?: string|function, error?: string|function }} [messages]
 * @returns {Promise}
 * @example frappe.ui.toast.promise(frm.save(), { loading: __("Saving..."), success: __("Saved") });
 */
frappe.ui.toast.promise = function (promise, messages = {}) {
	const handle = frappe.ui.toast({
		message: messages.loading || __("Working..."),
		loading: true,
		closable: false,
		duration: 0,
	});
	const text = (value, result) => (typeof value === "function" ? value(result) : value);
	// update() keeps anything not mentioned, so the loading state has to be
	// switched off explicitly — otherwise the spinner and the no-timer
	// setting from the pending toast would stick around
	const settle = (message, type) =>
		handle.update({
			message,
			type,
			loading: false,
			closable: true,
			duration: messages.duration == null ? 5000 : messages.duration,
		});
	promise.then(
		(result) => settle(text(messages.success, result) || __("Done"), "success"),
		(err) => settle(text(messages.error, err) || __("Something went wrong"), "error")
	);
	return promise;
};

export default frappe.ui.alert;
