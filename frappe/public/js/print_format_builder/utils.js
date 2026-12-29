import { layout_nodes } from "./layout";
import { is_printable_docfield } from "./fieldtypes";

export function set_prop(target, key, value, fallback) {
	if (!target) return;
	if (value === null || value === undefined || value === "" || value === fallback)
		delete target[key];
	else target[key] = value;
}

export function clone_plain(obj) {
	return JSON.parse(JSON.stringify(obj));
}

// stable per-object id used to map a field's DOM node back to its object
// (fields have no persistent id of their own) — e.g. for marquee selection
const _field_uids = new WeakMap();
let _field_uid_seq = 0;
export function field_uid(df) {
	if (!_field_uids.has(df)) _field_uids.set(df, "pfb-f-" + ++_field_uid_seq);
	return _field_uids.get(df);
}

// the canvas is scaled via CSS `zoom`; convert a screen-pixel delta to doc px
export function canvas_zoom(el) {
	const c = el?.closest(".print-format-container");
	return parseFloat(c && getComputedStyle(c).getPropertyValue("--pfb-zoom")) || 1;
}

export function read_json(key, fallback = null) {
	try {
		const raw = localStorage.getItem(key);
		return raw === null ? fallback : JSON.parse(raw);
	} catch {
		return fallback;
	}
}

export function write_json(key, value) {
	try {
		localStorage.setItem(key, JSON.stringify(value));
		return true;
	} catch {
		return false;
	}
}

// Mirrors typst_emitter.py: TRANSLATABLE_STYLE_PROPS + typst_blockers — a UX
// hint only; the server list is the authority and refuses at save/render
const TYPST_STYLE_PROPS = new Set([
	"font-weight",
	"border-top",
	"border-bottom",
	"margin-top",
	"padding-top",
	"padding-bottom",
	"flex-direction",
	"align-items",
	"gap",
]);

// Value grammars for the props above — a recognized prop with a value the
// server cannot translate blocks too, it never silently drops
const TYPST_BORDER_VALUE =
	/^\d+(\.\d+)?px\s+\w+\s+(#([0-9a-fA-F]{3}){1,2}|black|gray|silver|white|navy|blue|aqua|teal|purple|fuchsia|maroon|red|orange|yellow|olive|green|lime)$/;

const TYPST_STYLE_VALUES = {
	"font-weight": /^(bold|600|700|800|900)$/,
	"border-top": TYPST_BORDER_VALUE,
	"border-bottom": TYPST_BORDER_VALUE,
	"margin-top": /^\d+(\.\d+)?(px)?$/,
	"padding-top": /^\d+(\.\d+)?(px)?$/,
	"padding-bottom": /^\d+(\.\d+)?(px)?$/,
	gap: /^\d+(\.\d+)?(px)?$/,
};

// mirrors safe_color / COLOR_PATTERN: Typst emits rgb("#..."), a non-hex value blocks
const TYPST_HEX = /^#([0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/;
function non_hex_color(value) {
	return value && !TYPST_HEX.test(String(value).trim());
}

function list_names(names) {
	const shown = names.slice(0, 4).join(", ");
	return names.length > 4 ? __("{0} and {1} more", [shown, names.length - 4]) : shown;
}

export function typst_blockers_client(print_format, layout, letterhead) {
	const blockers = [];
	const add = (reason) => !blockers.includes(reason) && blockers.push(reason);
	if (print_format?.custom_format) return [__("Custom HTML format")];
	if (!print_format?.print_format_builder_beta)
		return [__("Not made in the Print Format Editor")];
	if ((print_format?.css || "").trim()) add(__("Custom CSS in the Style box"));
	const colors = new Set();
	for (const key of ["label_color", "value_color"]) {
		if (non_hex_color(print_format?.[key])) colors.add(print_format[key]);
	}
	const styled_fields = [];
	if (letterhead) {
		if ((letterhead.custom_css || "").trim()) add(__("Letterhead with custom CSS"));
		const header_is_image = letterhead.source === "Image" && letterhead.image;
		if ((letterhead.content || "").trim() && !header_is_image)
			add(__("Letterhead with HTML content"));
		const footer_is_image = letterhead.footer_source === "Image" && letterhead.footer_image;
		if ((letterhead.footer || "").trim() && !footer_is_image)
			add(__("Letterhead footer with HTML content"));
	}
	if (/^(https?:)?\/\//.test(layout?.background?.image || "")) {
		add(__("Background image loaded from a web address"));
	}
	for (const node of layout_nodes(layout)) {
		if ((node.custom_style || "").trim()) {
			let unknown = false;
			for (const declaration of node.custom_style.split(";")) {
				if (!declaration.includes(":")) continue;
				const [raw_prop, raw_value] = declaration.split(/:(.+)/);
				const prop = raw_prop.trim().toLowerCase();
				const value = (raw_value || "").trim();
				if (!prop) continue;
				if (
					!TYPST_STYLE_PROPS.has(prop) ||
					(TYPST_STYLE_VALUES[prop] && !TYPST_STYLE_VALUES[prop].test(value))
				) {
					unknown = true;
				}
			}
			if (unknown) styled_fields.push(node.label || node.fieldname);
		}
		if (node.fieldtype === "HTML") add(__("HTML block"));
		if (node.fieldtype === "Field Template") add(__("Field Template block"));
		if (node.fieldtype === "Image" && /^https?:\/\//.test(node.image_url || ""))
			add(__("Image loaded from a web address"));
		for (const key of ["label_color", "value_color"]) {
			if (non_hex_color(node[key])) colors.add(node[key]);
		}
	}
	if (colors.size) add(__("Colours that are not hex codes: {0}", [[...colors].join(", ")]));
	if (styled_fields.length) add(__("Custom CSS on fields: {0}", [list_names(styled_fields)]));
	return blockers;
}

export function clamp_column_width(value) {
	return Math.max(5, Math.min(100, parseInt(value) || 10));
}

export function total_column_width(columns) {
	return (columns || []).reduce((total, col) => total + (col.width || 0), 0);
}

// Mirrors PrintFormatGenerator.JUSTIFY_MODES; the class names are spelled out so
// both surfaces can be grepped for them
export const JUSTIFY_CLASSES = {
	"space-between": "row-col-space-between",
	"space-evenly": "row-col-space-evenly",
	center: "row-col-center",
	"right-end": "row-col-right-end",
};

// Mirrors print_format_generator.is_qr_barcode_options: a Barcode docfield whose
// options ask for a qr code — "qrcode"/"qr" or JSON like {"format": "qrcode"}
export function is_qr_barcode_options(options) {
	options = (options || "").trim();
	if (["qr", "qrcode"].includes(options.toLowerCase())) return true;
	try {
		return ["qr", "qrcode"].includes((JSON.parse(options).format || "").toLowerCase());
	} catch {
		return false;
	}
}

export function freshen_field(f) {
	delete f.remove;
	if (f.custom && f.fieldname) f.fieldname += "_" + frappe.utils.get_random(8);
	return f;
}

export function create_default_layout(meta, print_format) {
	let layout = {
		header: get_default_header(),
		sections: [],
	};

	let section = null,
		column = null,
		skip = false;

	function set_column(df) {
		if (!section) {
			set_section();
		}
		column = get_new_column(df);
		section.columns.push(column);
	}

	function set_section(df) {
		section = get_new_section(df);
		column = null;
		layout.sections.push(section);
	}

	function get_new_section(df) {
		if (!df) {
			df = { label: "" };
		}
		return {
			label: df.label || "",
			columns: [],
		};
	}

	function get_new_column(df) {
		if (!df) {
			df = { label: "" };
		}
		return {
			label: df.label || "",
			fields: [],
		};
	}

	for (let df of meta.fields) {
		if (df.fieldname) {
			df = clone_plain(df);
		} else {
			continue;
		}

		if (df.fieldtype === "Section Break" || df.fieldtype === "Tab Break") {
			skip = !!df.print_hide;
			if (skip) {
				section = column = null;
			} else {
				set_section(df.fieldtype === "Section Break" ? df : undefined);
			}
		} else if (skip) {
			continue;
		} else if (df.fieldtype === "Column Break") {
			set_column(df);
		} else if (df.label && is_printable_docfield(df)) {
			if (!column) set_column();

			if (!df.print_hide) {
				let field = {
					label: df.label,
					fieldname: df.fieldname,
					fieldtype: df.fieldtype,
					options: df.options,
				};

				let field_template = get_field_template(print_format, df.fieldname);
				if (field_template) {
					field.label = `${__(df.label, null, df.parent)} (${__("Field Template")})`;
					field.fieldtype = "Field Template";
					field.field_template = field_template.name;
					field.source_fieldname = df.fieldname;
					field.fieldname = df.fieldname = `${df.fieldname}_template`;
				}

				if (df.fieldtype === "Table") {
					field.table_columns = get_table_columns(df);
				}

				column.fields.push(field);
				section.has_fields = true;
			}
		}
	}

	layout.sections = layout.sections.filter((section) => section.has_fields);

	return layout;
}

export function get_table_columns(df) {
	let table_columns = [];
	let table_fields = frappe
		.get_meta(df.options)
		.fields.filter(
			(tf) => !["Section Break", "Column Break"].includes(tf.fieldtype) && !tf.print_hide
		);
	if (table_fields.some((tf) => tf.in_list_view)) {
		table_fields = table_fields.filter((tf) => tf.in_list_view);
	}
	let total_width = 0;
	for (let tf of table_fields) {
		if (total_width < 100) {
			let width =
				typeof tf.width == "number" && tf.width < 100 ? tf.width : tf.width ? 20 : 10;
			table_columns.push({
				label: tf.label,
				fieldname: tf.fieldname,
				fieldtype: tf.fieldtype,
				options: tf.options,
				width,
			});
			total_width += width;
		}
	}
	return table_columns;
}

function get_field_template(print_format, fieldname) {
	let templates = print_format?.__onload?.print_templates || [];
	for (let template of templates) {
		if (template.field === fieldname) {
			return template;
		}
	}
	return null;
}

function get_default_header() {
	return { columns: [{ label: "", fields: [] }] };
}

export function pluck(object, keys) {
	let out = {};
	for (let key of keys) {
		if (key in object) {
			out[key] = object[key];
		}
	}
	return out;
}

export const DRAG_OPTIONS = {
	forceFallback: true,
	fallbackOnBody: true,
	fallbackTolerance: 4,
	fallbackClass: "pfb-drag-fallback",
	ghostClass: "pfb-drag-ghost",
};

export function setDragging(active) {
	document.body.classList.toggle("pfb-dragging", active);
	if (active) window.getSelection()?.removeAllRanges();
}

const TABLE_COLUMN_PLUCK_KEYS = [
	"label",
	"fieldname",
	"fieldtype",
	"options",
	"width",
	"field_template",
	"merged_fields",
	"merge_direction",
	"image_size",
	"column_condition",
	"date_format",
];

export const FIELD_PLUCK_KEYS = [
	"label",
	"fieldname",
	"fieldtype",
	"options",
	"table_columns",
	"table_style",
	"table_bordered",
	"table_header",
	"table_cell_padding",
	"table_radius",
	"table_header_bg",
	"table_border_color",
	"html",
	"typst",
	"field_template",
	"source",
	"repeater_columns",
	"row_condition",
	"show_label",
	"align",
	"allow_page_break",
	"label_justify",
	"label_gap",
	"visible_if",
	"custom_style",
	"value_color",
	"label_color",
	"custom",
	"image_url",
	"width",
	"height",
	"barcode_field",
	"barcode_value",
	"barcode_format",
	"show_text",
	"text",
	"bold",
	"font_size",
	"link_path",
	"show_empty",
	"hide_colon",
	"table_min_height",
	"date_format",
];

export const ZONE_KEYS = ["columns", "gap", "justify", "field_orientation", "show_on"];

export function serialize_layout(layout) {
	layout.sections = layout.sections
		.filter((section) => !section.remove)
		.map((section) => {
			section.columns = section.columns.map((column) => {
				column.fields = column.fields
					.filter((df) => !df.remove)
					.map((df) => {
						if (df.table_columns) {
							df.table_columns = df.table_columns.map((tf) => {
								if (Array.isArray(tf.merged_fields) && !tf.merged_fields.length) {
									delete tf.merged_fields;
								}
								return pluck(tf, TABLE_COLUMN_PLUCK_KEYS);
							});
						}
						return pluck(df, FIELD_PLUCK_KEYS);
					});
				return column;
			});
			return section;
		});

	function clean_zone(zone) {
		if (!zone || !zone.columns) return zone;
		zone = pluck(zone, ZONE_KEYS);
		zone.columns = zone.columns.map((column) => {
			column.fields = column.fields
				.filter((df) => !df.remove)
				.map((df) => pluck(df, FIELD_PLUCK_KEYS));
			return column;
		});
		return zone;
	}
	layout.header = clean_zone(layout.header);
	layout.footer = clean_zone(layout.footer);

	return layout;
}

// Parse "border: 1px solid; padding: 4px" into a Vue style-binding object.
// Splits on the first ":" per declaration so values like url(http://…) survive.
export function parse_inline_style(css) {
	const style = {};
	if (!css || typeof css !== "string") return style;
	const el = document.createElement("div");
	el.setAttribute("style", css);
	for (const decl of split_declarations(el.style.cssText)) {
		const idx = decl.indexOf(":");
		if (idx === -1) continue;
		const prop = decl.slice(0, idx).trim();
		const value = decl.slice(idx + 1).trim();
		if (prop && value) style[prop] = value;
	}
	return style;
}

function split_declarations(text) {
	const decls = [];
	let quote = null;
	let depth = 0;
	let start = 0;
	for (let i = 0; i < text.length; i++) {
		const c = text[i];
		if (c === "\\") {
			i++;
		} else if (quote) {
			if (c === quote) quote = null;
		} else if (c === '"' || c === "'") {
			quote = c;
		} else if (c === "(") {
			depth++;
		} else if (c === ")") {
			depth--;
		} else if (c === ";" && !depth) {
			decls.push(text.slice(start, i));
			start = i + 1;
		}
	}
	decls.push(text.slice(start));
	return decls;
}

// Deterministic pastel colour for a merged-cell initials thumbnail, keyed off
// the first character so the canvas and the PDF (Table.html, same formula)
// always agree — no palette table to keep in sync across the two.
export function thumb_hue(text) {
	const idx = "abcdefghijklmnopqrstuvwxyz0123456789".indexOf(
		String(text || "")
			.trim()
			.charAt(0)
			.toLowerCase()
	);
	return ((idx < 0 ? 0 : idx) * 37) % 360;
}

export async function render_jinja_html(html, doctype, docname, global_variables) {
	if (!html) return html;
	if (!html.includes("{{") && !html.includes("{%")) return html;
	if (!doctype || !docname) return html;
	try {
		const r = await frappe.call({
			method: "frappe.utils.print_format_generator.render_jinja_template",
			args: { template: html, doctype, docname, global_variables },
			silent: 1,
		});
		return r.message ?? html;
	} catch {
		return null;
	}
}

const SAFE_HTML_TAGS = new Set([
	"a",
	"abbr",
	"b",
	"blockquote",
	"br",
	"caption",
	"cite",
	"code",
	"col",
	"colgroup",
	"dd",
	"del",
	"div",
	"dl",
	"dt",
	"em",
	"figcaption",
	"figure",
	"h1",
	"h2",
	"h3",
	"h4",
	"h5",
	"h6",
	"hr",
	"i",
	"img",
	"ins",
	"kbd",
	"li",
	"mark",
	"ol",
	"p",
	"pre",
	"q",
	"s",
	"samp",
	"small",
	"span",
	"strong",
	"sub",
	"summary",
	"sup",
	"table",
	"tbody",
	"td",
	"tfoot",
	"th",
	"thead",
	"tr",
	"u",
	"ul",
	"var",
	"wbr",
]);

const SAFE_HTML_ATTRS = new Set([
	"alt",
	"cite",
	"class",
	"colspan",
	"data-list",
	"datetime",
	"dir",
	"height",
	"href",
	"lang",
	"rowspan",
	"scope",
	"span",
	"src",
	"style",
	"title",
	"width",
	"align",
	"valign",
	"border",
	"cellpadding",
	"cellspacing",
]);

const SAFE_STYLE_PROPERTIES = new Set([
	"background-color",
	"color",
	"direction",
	"font-family",
	"font-size",
	"text-align",
]);

const SAFE_STYLE_VALUES = new Map([
	["display", "block"],
	["margin-left", "auto"],
	["margin-right", "auto"],
]);

const UNSAFE_HTML_TAGS = "iframe, frame, frameset, object, embed, applet, form, base, meta, link";
const URL_ATTRS = ["href", "src", "action", "formaction", "xlink:href", "data"];

function is_unsafe_attr(attr) {
	const name = attr.name.toLowerCase();
	const scheme = attr.value.replace(/[\u0000-\u0020\u007f-\u009f]/g, "").toLowerCase();
	const unsafe_url = URL_ATTRS.includes(name) && /^(javascript|vbscript|data:text)/.test(scheme);
	return name.startsWith("on") || name === "srcdoc" || unsafe_url;
}

export function strip_unsafe_html(html) {
	const root = document.createElement("div");
	root.innerHTML = frappe.dom.remove_script_and_style(html || "");
	root.querySelectorAll(UNSAFE_HTML_TAGS).forEach((el) => el.remove());
	for (const el of root.querySelectorAll("*")) {
		for (const attr of [...el.attributes]) {
			if (is_unsafe_attr(attr)) el.removeAttribute(attr.name);
		}
	}
	return root.innerHTML;
}

export function removed_html_parts(html) {
	const parse = (source) => new DOMParser().parseFromString(source || "", "text/html");
	const kept = parse(strip_unsafe_html(html));
	const tags = new Set();
	const attrs = new Set();
	for (const el of parse(html).querySelectorAll("*")) {
		if (tags.size && el.closest([...tags].map(CSS.escape).join())) continue;
		if (!kept.getElementsByTagName(el.localName).length) {
			tags.add(el.localName);
			continue;
		}
		[...el.attributes].filter(is_unsafe_attr).forEach((attr) => attrs.add(attr.name));
	}
	return { tags: [...tags], attrs: [...attrs] };
}

export function sanitize_html(html) {
	const root = document.createElement("div");
	root.innerHTML = frappe.dom.remove_script_and_style(html || "");
	(function clean(node) {
		// Linked-list traversal so promoted children are visited immediately
		let child = node.firstChild;
		while (child) {
			const next = child.nextSibling;
			if (child.nodeType === Node.TEXT_NODE) {
				child = next;
				continue;
			}
			if (child.nodeType !== Node.ELEMENT_NODE) {
				child.remove();
				child = next;
				continue;
			}
			if (!SAFE_HTML_TAGS.has(child.tagName.toLowerCase())) {
				const first_promoted = child.firstChild;
				child.replaceWith(...child.childNodes);
				// Continue from first promoted child so they are sanitized too
				child = first_promoted || next;
				continue;
			}
			for (const attr of [...child.attributes]) {
				const name = attr.name.toLowerCase();
				if (!SAFE_HTML_ATTRS.has(name) || name.startsWith("on")) {
					child.removeAttribute(attr.name);
				} else if (name === "src") {
					const val = attr.value.trim();
					const is_data_image = /^data:image\//i.test(val);
					const is_relative =
						!val.startsWith("//") && !/^[a-z][a-z0-9+\-.]*:/i.test(val);
					const is_same_origin =
						typeof window !== "undefined" &&
						val.startsWith(window.location.origin + "/");
					if (!is_data_image && !is_relative && !is_same_origin)
						child.removeAttribute(attr.name);
				} else if (name === "href") {
					if (!/^https?:/i.test(attr.value.trim())) child.removeAttribute(attr.name);
				} else if (name === "style") {
					for (const property of [...child.style]) {
						if (
							!SAFE_STYLE_PROPERTIES.has(property) &&
							SAFE_STYLE_VALUES.get(property) !==
								child.style.getPropertyValue(property)
						)
							child.style.removeProperty(property);
					}
					if (!child.style.length) child.removeAttribute(attr.name);
				}
			}
			clean(child);
			child = next;
		}
	})(root);
	return root.innerHTML;
}

export function get_image_dimensions(src) {
	return new Promise((resolve, reject) => {
		let img = new Image();
		img.onload = function () {
			resolve({ width: this.width, height: this.height });
		};
		// a broken src must reject, not leave the caller hanging forever
		img.onerror = () => reject(new Error(`could not load image: ${src}`));
		img.src = src;
	});
}

// Option lists shared by the inspectors
export function text_field_paths(text, meta) {
	return [...(text || "").matchAll(/\{([\w.]+)\}/g)]
		.map((m) => m[1])
		.filter((path) => {
			const [fieldname, target] = path.split(".");
			const df = meta?.fields?.find((f) => f.fieldname === fieldname);
			if (!target) return (!!df && df.fieldtype !== "Table") || fieldname === "name";
			return (
				df?.fieldtype === "Link" &&
				!!frappe
					.get_meta(df.options)
					?.fields?.some((f) => f.fieldname === target && f.fieldtype !== "Table")
			);
		});
}

export function opens_field_menu(text) {
	return /(?<![\p{L}\p{M}\p{N}]|https?:\/?)\/$/iu.test(text);
}

export function value_field_opts(fields) {
	return (fields || [])
		.filter((f) => !frappe.model.no_value_type.includes(f.fieldtype))
		.map((f) => ({ label: f.label || f.fieldname, value: f.fieldname }));
}

export function table_field_opts(fields) {
	return (fields || [])
		.filter((f) => f.fieldtype === "Table")
		.map((f) => ({ label: f.label || f.fieldname, value: f.fieldname }));
}

export const DATE_FORMATS = [
	"dd-mm-yyyy",
	"mm-dd-yyyy",
	"yyyy-mm-dd",
	"dd/mm/yyyy",
	"dd.mm.yyyy",
	"d MMM yyyy",
	"d MMMM yyyy",
	"MMM d, yyyy",
	"MMMM d, yyyy",
	"EEE, d MMM yyyy",
];

const NAME_TOKENS = {
	MMMM: ["month", "long"],
	MMM: ["month", "short"],
	EEEE: ["weekday", "long"],
	EEE: ["weekday", "short"],
};

export function format_date_tokens(date, fmt, lang) {
	const pad = (n) => String(n).padStart(2, "0");
	const name = (token) => {
		const [part, style] = NAME_TOKENS[token];
		const options = { day: "numeric", month: "long", weekday: "short", [part]: style };
		let formatter;
		try {
			formatter = new Intl.DateTimeFormat(lang, options);
		} catch {
			formatter = new Intl.DateTimeFormat("en", options);
		}
		return formatter.formatToParts(date).find((p) => p.type === part).value;
	};
	return fmt.replace(/yyyy|MMMM|MMM|EEEE|EEE|mm|dd|d/g, (t) =>
		NAME_TOKENS[t]
			? name(t)
			: {
					yyyy: date.getFullYear(),
					mm: pad(date.getMonth() + 1),
					dd: pad(date.getDate()),
					d: date.getDate(),
			  }[t]
	);
}

export const is_date_field = (df) => df?.fieldtype === "Date" || df?.fieldtype === "Datetime";

export function format_date_value(raw, df) {
	if (!df?.date_format || !is_date_field(df) || !raw) return null;
	const m = moment(frappe.datetime.str_to_obj(raw));
	if (!m.isValid()) return null;
	let out = format_date_tokens(m.toDate(), df.date_format, frappe.boot?.lang || "en");
	if (df.fieldtype === "Datetime") out += " " + m.format(frappe.datetime.get_user_time_fmt());
	return out;
}

export function date_format_opts(sample) {
	const value = sample || frappe.datetime.now_date();
	return [
		{ value: "", label: __("System default") },
		...DATE_FORMATS.map((f) => ({
			value: f,
			label: format_date_value(value, { fieldtype: "Date", date_format: f }),
		})),
	];
}

let code_question = null;

export const has_unanswered_code = () => !!code_question;
export const after_code_question = () => Promise.resolve(code_question);

function ask_to_save(dialog) {
	code_question = new Promise((resolve) => {
		const question = new frappe.ui.Dialog({
			title: __("Save your changes?"),
			static: true,
			primary_action_label: __("Save"),
			primary_action: () => {
				dialog.get_primary_btn().trigger("click");
				question.hide();
			},
			secondary_action_label: __("Discard"),
			secondary_action: () => question.hide(),
			on_hide: () => {
				code_question = null;
				resolve();
			},
		});
		question.keep_open = true;
		const hide = question.modal.hide.bind(question.modal);
		question.modal.hide = (reason) => reason !== "route" && hide(reason);
		question.$body.append(
			`<p>${__("You left the page while the code you changed was not saved.")}</p>`
		);
		question.show();
	});
}

export function ask_before_discard(dialog, get_control, saved_code) {
	const same_line_endings = (code) => (code || "").replace(/\r\n?/g, "\n");
	const has_changed = () => {
		const control = get_control();
		return (
			control?.editor &&
			same_line_endings(control.get_value()) !== same_line_endings(saved_code)
		);
	};
	const { modal } = dialog;
	const hide = modal.hide.bind(modal);
	modal.hide = (reason) => {
		if (reason === "route" && has_changed()) {
			hide(reason);
			return ask_to_save(dialog);
		}
		const dismissed = ["escape", "outside", "close-button"].includes(reason);
		if (!dismissed || !has_changed()) return hide(reason);
		const question = frappe.warn(
			__("Discard your changes?"),
			__("The code you changed is not saved."),
			() => {
				question.hide();
				hide(reason);
			},
			__("Discard"),
			false,
			__("Keep editing")
		);
	};
}
