import { validated, safe_attrs } from "./utils.js";

frappe.provide("frappe.ui");

/**
 * @typedef {Object} TagOpts
 * @property {string} [label] Tag text (pre-translated). HTML-escaped.
 * @property {"gray"|"blue"|"green"|"amber"|"red"|"violet"} [theme="gray"]
 * @property {"sm"|"md"|"lg"} [size="md"] 20, 24 or 28px tall.
 * @property {"solid"|"subtle"|"outline"|"ghost"} [variant="subtle"]
 * @property {string} [icon] Lucide icon name, shown before the label.
 * @property {Object} [avatar] frappe.ui.avatar options ({ image, label }), shown before the label at 16px, in the "shade" theme unless one is given.
 * @property {string} [icon_right] Lucide icon name, shown after the label.
 * @property {boolean} [dismissible] Shows a × after the label. In the element form a click on it, or Delete or Backspace while the tag has focus, calls `ondismiss`; the caller removes the tag.
 * @property {function} [ondismiss] Called with the event when the tag is dismissed (element form only).
 * @property {function} [onclick] Makes the tag a button: a tab stop, and Enter or Space clicks it (element form only). A click on the × doesn't call it.
 * @property {boolean} [disabled] Dims the tag and ignores clicks, hover and dismiss.
 * @property {string} [title] Tooltip.
 * @property {string} [css_class] Extra CSS classes.
 * @property {Object<string, string|true>} [attrs] Extra attributes.
 */

const THEMES = ["gray", "blue", "green", "amber", "red", "violet"];
const SIZES = ["sm", "md", "lg"];
const VARIANTS = ["solid", "subtle", "outline", "ghost"];

const icon_svg = (name, size) => frappe.utils.icon(name, size, "", "", "", true);

/**
 * Espresso tag (`.es-tag`) as a markup string. The markup can't carry listeners: it is no tab
 * stop, and a click on its `.es-tag__dismiss` is the caller's to handle.
 * @param {TagOpts} [opts]
 * @returns {string}
 * @example `${frappe.ui.tag.html({ label: __("Open"), dismissible: true })}`
 */
function tag_html(opts = {}) {
	const escape = frappe.utils.escape_html;
	const theme = validated(opts.theme, THEMES, "theme", "tag");
	const size = validated(opts.size, SIZES, "size", "tag");
	const variant = validated(opts.variant, VARIANTS, "variant", "tag");

	const attrs = [];
	// leave out attributes that match the CSS defaults (gray / md / subtle)
	if (theme && theme !== "gray") attrs.push(`data-theme="${theme}"`);
	if (size && size !== "md") attrs.push(`data-size="${size}"`);
	if (variant && variant !== "subtle") attrs.push(`data-variant="${variant}"`);
	if (opts.disabled) attrs.push("data-disabled", `aria-disabled="true"`);
	else if (opts.dismissible || opts.onclick) attrs.push("data-interactive");
	if (opts.title) attrs.push(`title="${escape(opts.title)}"`);
	attrs.push(...safe_attrs(opts.attrs, "tag"));

	let prefix = "";
	if (opts.avatar)
		prefix = frappe.ui.avatar.html({ theme: "shade", ...opts.avatar, size: "xs" });
	else if (opts.icon) prefix = icon_svg(opts.icon, "xs");
	// the label already names it
	if (prefix) prefix = `<span class="es-tag__prefix" aria-hidden="true">${prefix}</span>`;
	const suffix = opts.icon_right
		? `<span class="es-tag__suffix">${icon_svg(opts.icon_right, "xs")}</span>`
		: "";
	const dismiss = opts.dismissible
		? `<button type="button" class="es-tag__dismiss" tabindex="-1" aria-label="${escape(
				__("Remove {0}", [opts.label || ""]).trim()
		  )}"${opts.disabled ? " disabled" : ""}>${icon_svg("x", "xs")}</button>`
		: "";
	const label = `<span class="es-tag__label">${escape(opts.label ?? "")}</span>`;
	const classes = escape(["es-tag", opts.css_class].filter(Boolean).join(" "));
	const attr_str = attrs.length ? " " + attrs.join(" ") : "";
	return `<span class="${classes}"${attr_str}>${prefix}${label}${suffix}${dismiss}</span>`;
}

/**
 * Espresso tag as a jQuery element, with its click and dismiss wired.
 * @param {TagOpts} [opts]
 * @returns {JQuery}
 * @example frappe.ui.tag({ label: "Status: Open", dismissible: true, ondismiss: () => remove_filter() })
 */
frappe.ui.tag = function (opts = {}) {
	const $tag = $(tag_html(opts));
	const tag = $tag[0];
	if (opts.disabled || !(opts.dismissible || opts.onclick)) return $tag;

	tag.tabIndex = 0;
	if (opts.onclick) {
		tag.setAttribute("role", "button");
		tag.addEventListener("click", (e) => {
			if (!e.target.closest(".es-tag__dismiss")) opts.onclick(e);
		});
	}
	if (opts.dismissible) {
		tag.setAttribute("aria-keyshortcuts", "Delete Backspace");
		tag.setAttribute("aria-description", __("Press Delete to remove"));
		tag.querySelector(".es-tag__dismiss").addEventListener("click", (e) => {
			e.stopPropagation();
			opts.ondismiss && opts.ondismiss(e);
		});
	}
	// keys on the × are the button's own, so only the tag's keys are handled here
	tag.addEventListener("keydown", (e) => {
		if (e.target !== tag) return;
		if (opts.dismissible && (e.key === "Delete" || e.key === "Backspace")) {
			e.preventDefault();
			opts.ondismiss && opts.ondismiss(e);
		} else if (opts.onclick && (e.key === "Enter" || e.key === " ")) {
			e.preventDefault();
			tag.click();
		}
	});
	return $tag;
};

frappe.ui.tag.html = tag_html;

export default frappe.ui.tag;
