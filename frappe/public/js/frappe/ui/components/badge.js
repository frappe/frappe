import { validated, safe_attrs } from "#desk/frappe/ui/components/utils.js";

frappe.provide("frappe.ui");

/**
 * @typedef {Object} BadgeOpts
 * @property {string} [label] Badge text (pre-translated). HTML-escaped.
 * @property {"gray"|"blue"|"green"|"amber"|"red"|"violet"|"orange"} [theme="gray"] "orange" means amber (same as frappe-ui). Old indicator colors (yellow, cyan, purple, pink, grey, darkgrey, light-blue) still work through badge-legacy-colors.css.
 * @property {string} [icon] Lucide icon name, shown before the label.
 * @property {string} [icon_left] Same as `icon`.
 * @property {string} [icon_right] Lucide icon name, shown after the label inside an `.es-badge__affix` wrapper (the frappe-ui suffix-slot markup). Unlike direct icons, the affix accepts pointer events — bind to `.es-badge__affix` for a clickable suffix. For a removable tag use `frappe.ui.tag` with `dismissible`.
 * @property {string} [title] Tooltip; doubles as aria-label when the badge has no visible label.
 * @property {"sm"|"md"|"lg"} [size="md"]
 * @property {"solid"|"subtle"|"outline"|"ghost"} [variant="subtle"]
 * @property {string} [css_class] Extra CSS classes.
 * @property {Object<string, string|true>} [attrs] Extra attributes, e.g. { "data-testid": "status" }.
 */

const THEMES = ["gray", "blue", "green", "amber", "red", "violet"];
// old indicator colors that badge-legacy-colors.css still renders — accepted
// without a warning so existing data keeps working.
// TODO: remove when badge-legacy-colors.css is retired.
const LEGACY_THEMES = ["grey", "darkgrey", "yellow", "cyan", "purple", "pink", "light-blue"];
const SIZES = ["sm", "md", "lg"];
const VARIANTS = ["solid", "subtle", "outline", "ghost"];

/**
 * Espresso badge (`.es-badge`) as a markup string, for template literals.
 * @param {BadgeOpts} [opts]
 * @returns {string}
 * @example `<td>${frappe.ui.badge.html({ label: __("Open"), theme: "blue" })}</td>`
 */
function badge_html(opts = {}) {
	const escape = frappe.utils.escape_html;
	// orange and amber are the same thing; frappe-ui accepts both too
	const theme_name = opts.theme === "orange" ? "amber" : opts.theme;
	const theme = LEGACY_THEMES.includes(theme_name)
		? theme_name
		: validated(theme_name, THEMES, "theme", "badge");
	const size = validated(opts.size, SIZES, "size", "badge");
	const variant = validated(opts.variant, VARIANTS, "variant", "badge");

	const icon_name = opts.icon_left || opts.icon;
	const icon_right_name = opts.icon_right;

	const attrs = [];
	// leave out attributes that match the CSS defaults (gray / md / subtle)
	if (theme && theme !== "gray") attrs.push(`data-theme="${theme}"`);
	if (size && size !== "md") attrs.push(`data-size="${size}"`);
	if (variant && variant !== "subtle") attrs.push(`data-variant="${variant}"`);
	if (opts.title) {
		attrs.push(`title="${escape(opts.title)}"`);
		// an icon-only badge has no text for screen readers — reuse the title
		if ((icon_name || icon_right_name) && !opts.label) {
			attrs.push(`aria-label="${escape(opts.title)}"`);
		}
	}
	attrs.push(...safe_attrs(opts.attrs, "badge"));

	const classes = escape(["es-badge", opts.css_class].filter(Boolean).join(" "));
	const attr_str = attrs.length ? " " + attrs.join(" ") : "";
	const icon = icon_name ? frappe.utils.icon(icon_name, "sm", "", "", "", true) : "";
	// suffix rides in the affix wrapper: direct svg children are
	// pointer-events:none, the affix is the interactive-suffix channel
	const icon_right = icon_right_name
		? `<span class="es-badge__affix">${frappe.utils.icon(
				icon_right_name,
				"sm",
				"",
				"",
				"",
				true
		  )}</span>`
		: "";
	// in its own span so it can truncate; bare text in the flex badge clips at both ends
	const label = opts.label ? `<span class="es-badge__label">${escape(opts.label)}</span>` : "";
	return `<span class="${classes}"${attr_str}>${icon}${label}${icon_right}</span>`;
}

/**
 * Espresso badge (`.es-badge`) as a jQuery element.
 * Use `frappe.ui.badge.html(opts)` for the markup-string form.
 * @param {BadgeOpts} [opts]
 * @returns {JQuery} badge element
 * @example frappe.ui.badge({ label: __("Draft"), theme: "red" }).appendTo($row);
 */
frappe.ui.badge = function (opts = {}) {
	return $(badge_html(opts));
};

frappe.ui.badge.html = badge_html;

/**
 * @typedef {Object} SkeletonOpts
 * @property {string} [width] CSS length, e.g. "120px" or "100%".
 * @property {string} [height] CSS length, e.g. "16px".
 * @property {string} [css_class] Extra CSS classes, e.g. "rounded-full".
 * @property {Object<string, string|true>} [attrs] Extra attributes.
 */

/**
 * Espresso skeleton (`.es-skeleton`) as a markup string — a pulsing
 * placeholder shown while content loads. Size it with width/height or
 * with classes. The skeleton itself is hidden from screen readers — set
 * aria-busy="true" on the region being loaded so they know to wait.
 * @param {SkeletonOpts} [opts]
 * @returns {string}
 * @example `<div>${frappe.ui.skeleton.html({ width: "120px", height: "16px" })}</div>`
 */
function skeleton_html(opts = {}) {
	const escape = frappe.utils.escape_html;
	const attrs = ['aria-hidden="true"'];
	// only accept a plain CSS length — anything else could smuggle extra
	// style declarations into the attribute
	const length = (value, option) => {
		if (value == null) return "";
		if (!/^[\d.]+(px|rem|em|%|vh|vw|ch)?$/.test(value)) {
			console.warn(`frappe.ui.skeleton: ${option} must be a CSS length, got "${value}"`);
			return "";
		}
		return value;
	};
	const width = length(opts.width, "width");
	const height = length(opts.height, "height");
	const style = [width ? `width: ${width}` : "", height ? `height: ${height}` : ""]
		.filter(Boolean)
		.join("; ");
	if (style) attrs.push(`style="${style}"`);
	attrs.push(...safe_attrs(opts.attrs, "skeleton"));

	const classes = escape(["es-skeleton", opts.css_class].filter(Boolean).join(" "));
	return `<div class="${classes}" ${attrs.join(" ")}></div>`;
}

/**
 * Espresso skeleton as a jQuery element.
 * @param {SkeletonOpts} [opts]
 * @returns {JQuery}
 */
frappe.ui.skeleton = function (opts = {}) {
	return $(skeleton_html(opts));
};

frappe.ui.skeleton.html = skeleton_html;

/**
 * @typedef {Object} DividerOpts
 * @property {"horizontal"|"vertical"} [orientation="horizontal"]
 * @property {boolean} [flex_item] For a vertical divider in a flex row: stretch to the row's height.
 * @property {Object} [action] A small button sitting on the line (horizontal only): { label, onclick, loading }.
 * @property {"start"|"center"|"end"} [position="center"] Where the action button sits on the line.
 * @property {string} [css_class] Extra CSS classes.
 * @property {Object<string, string|true>} [attrs] Extra attributes.
 */

const ORIENTATIONS = ["horizontal", "vertical"];
const POSITIONS = ["start", "center", "end"];

/**
 * Espresso divider (`.es-divider`) as a markup string. With `action`, a
 * button renders on the line (use the element form to get its click handler).
 * @param {DividerOpts} [opts]
 * @returns {string}
 * @example `${frappe.ui.divider.html()}`
 */
function divider_html(opts = {}) {
	const escape = frappe.utils.escape_html;
	const orientation = validated(opts.orientation, ORIENTATIONS, "orientation", "divider");
	const position = validated(opts.position, POSITIONS, "position", "divider");

	if (opts.action) {
		if (orientation === "vertical") {
			console.warn("frappe.ui.divider: the vertical action form isn't supported yet");
		}
		const attrs = [];
		if (position && position !== "center") attrs.push(`data-position="${position}"`);
		attrs.push(...safe_attrs(opts.attrs, "divider"));
		const classes = escape(["es-divider-action", opts.css_class].filter(Boolean).join(" "));
		const button = frappe.ui.button.html({
			label: opts.action.label,
			size: "sm",
			variant: "outline",
			loading: opts.action.loading,
		});
		const attr_str = attrs.length ? " " + attrs.join(" ") : "";
		// the line keeps its separator meaning for screen readers (same as
		// frappe-ui); a plain <hr> gets that role automatically
		return `<div class="${classes}"${attr_str}>
			<div class="es-divider-line" role="separator" aria-orientation="horizontal"></div>${button}
		</div>`;
	}

	const attrs = [];
	if (orientation && orientation !== "horizontal") {
		attrs.push(`data-orientation="${orientation}"`);
		attrs.push('aria-orientation="vertical"');
	}
	if (opts.flex_item) attrs.push("data-flex-item");
	attrs.push(...safe_attrs(opts.attrs, "divider"));

	const classes = escape(["es-divider", opts.css_class].filter(Boolean).join(" "));
	const attr_str = attrs.length ? " " + attrs.join(" ") : "";
	return `<hr class="${classes}"${attr_str}>`;
}

/**
 * Espresso divider as a jQuery element. When `action.onclick` is set, the
 * button is created through frappe.ui.button, so returning a promise from
 * the handler shows the busy state automatically.
 * @param {DividerOpts} [opts]
 * @returns {JQuery}
 * @example frappe.ui.divider({ action: { label: __("Load More"), onclick: () => load() } });
 */
frappe.ui.divider = function (opts = {}) {
	if (opts.action && opts.action.onclick) {
		const $el = $(divider_html({ ...opts, action: { ...opts.action } }));
		// swap the static button for a wired one so onclick (and the busy
		// state, when it returns a promise) work like any frappe.ui.button
		$el.find(".es-button").replaceWith(
			frappe.ui.button({
				label: opts.action.label,
				size: "sm",
				variant: "outline",
				loading: opts.action.loading,
				onclick: opts.action.onclick,
			})
		);
		return $el;
	}
	return $(divider_html(opts));
};

frappe.ui.divider.html = divider_html;

export default frappe.ui.badge;
