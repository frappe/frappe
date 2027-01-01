# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE


def resolve_class(*classes):
	if classes and len(classes) == 1:
		classes = classes[0]

	if classes is None:
		return ""
	if classes is False:
		return ""

	if isinstance(classes, list | tuple):
		return " ".join(resolve_class(c) for c in classes).strip()

	if isinstance(classes, dict):
		return " ".join(classname for classname in classes if classes[classname]).strip()

	return classes


def inspect(var, render=True):
	from frappe.utils.jinja import get_jenv

	context = {"var": var}
	if render:
		html = "<pre>{{ var | pprint | e }}</pre>"
	else:
		return ""
	return get_jenv().from_string(html).render(context)


def web_block(template, values=None, **kwargs):
	options = {"template": template, "values": values}
	options.update(kwargs)
	return web_blocks([options])


def web_blocks(blocks):
	import frappe
	from frappe import _, _dict, throw
	from frappe.website.doctype.web_page.web_page import get_web_blocks_html

	web_blocks = []
	for block in blocks:
		if not block.get("template"):
			throw(_("Web Template is not specified"))

		doc = _dict(
			{
				"doctype": "Web Page Block",
				"web_template": block["template"],
				"web_template_values": block.get("values", {}),
				"add_top_padding": 1,
				"add_bottom_padding": 1,
				"add_container": 1,
				"hide_block": 0,
				"css_class": "",
			}
		)
		doc.update(block)
		web_blocks.append(doc)

	out = get_web_blocks_html(web_blocks)

	html = out.html

	if not frappe.flags.web_block_scripts:
		frappe.flags.web_block_scripts = {}
		frappe.flags.web_block_styles = {}

	for template, scripts in out.scripts.items():
		# deduplication of scripts when web_blocks methods are used in web pages
		# see render_dynamic method web_page.py
		if template not in frappe.flags.web_block_scripts:
			for script in scripts:
				html += f"<script data-web-template='{template}'>{script}</script>"
			frappe.flags.web_block_scripts[template] = True

	for template, styles in out.styles.items():
		# deduplication of styles when web_blocks methods are used in web pages
		# see render_dynamic method web_page.py
		if template not in frappe.flags.web_block_styles:
			for style in styles:
				html += f"<style data-web-template='{template}'>{style}</style>"
			frappe.flags.web_block_styles[template] = True

	return html


def get_dom_id(seed=None):
	from frappe import generate_hash

	return "id-" + generate_hash(12)


def include_script(path, preload=True):
	"""Get path of bundled script files.

	If preload is specified the path will be added to preload headers so browsers can prefetch
	assets."""
	path = bundled_asset(path)

	if preload:
		import frappe

		frappe.local.preload_assets["script"].append(path)

	return f'<script type="text/javascript" src="{path}"></script>'


def include_icons(path, preload=True):
	"""Get path of bundled svg icons files.

	If preload is specified the path will be added to preload headers so browsers can prefetch
	assets."""
	path = bundled_asset(path)

	if preload:
		import frappe

		frappe.local.preload_assets["icons"].append(path)

	return (
		'<script type="text/javascript">fetch(`'
		+ path
		+ '?v=${window._version_number}`, {credentials: "same-origin"}).then((r) => r.text()).then((svg) => {let c = document.getElementById("all-symbols"); c.insertAdjacentHTML("beforeend", svg);});</script>'
	)


def include_style(path, rtl=None, preload=True):
	"""Get path of bundled style files.

	If preload is specified the path will be added to preload headers so browsers can prefetch
	assets."""
	path = bundled_asset(path)

	if preload:
		import frappe

		frappe.local.preload_assets["style"].append(path)

	return f'<link type="text/css" rel="stylesheet" href="{path}">'


def bundled_asset(path, rtl=None):
	from frappe.utils import get_assets_json
	from frappe.website.utils import abs_url

	if ".bundle." in path and not path.startswith("/assets"):
		bundled_assets = get_assets_json()
		if path.endswith(".css") and is_rtl(rtl):
			path = f"rtl_{path}"
		path = bundled_assets.get(path) or path

	return abs_url(path)


def is_rtl(rtl=None):
	if rtl is not None:
		return rtl

	from frappe import local
	from frappe.translate import get_parent_language

	# RTL languages Frappe ships in frappe/geo/languages.csv.
	# Keep this set in sync with rtl_languages in the JavaScript twin at
	# frappe/public/js/frappe/utils/utils.js:is_rtl.
	rtl_languages = {"ar", "fa", "he", "ku", "ps", "ur"}

	lang = local.lang or ""
	parent_lang = get_parent_language(lang) or ""
	return lang in rtl_languages or parent_lang in rtl_languages


def is_left_to_right(text: str) -> bool:
	from unicodedata import bidirectional

	directions = (bidirectional(char) for char in text)
	return next((d for d in directions if d in ("L", "R", "AL", "AN")), "L") == "L"


def escape_unfinished_tags(value):
	"""Show an unfinished tag in a formatted value as text. The `<br>` of a line break does not finish it."""
	from frappe.utils.html_utils import escape_unfinished_tags, has_html_tags

	if not isinstance(value, str):
		return value
	lines = value.split("<br>")
	if has_html_tags("\n".join(lines)):
		return value
	return "<br>".join(escape_unfinished_tags(line) for line in lines)


def isolate_direction(html: str | None) -> str | None:
	"""In a right to left language, let left to right values keep their own reading order.

	The direction is set on inline spans, one per line, so the text stays aligned the way the page aligns it."""
	if not html or not is_rtl():
		return html

	from bs4 import BeautifulSoup
	from bs4.builder import HTMLTreeBuilder

	soup = BeautifulSoup(str(html), "html.parser")
	block_tags = [*HTMLTreeBuilder.DEFAULT_BLOCK_ELEMENTS, "thead", "tbody", "tr", "th", "td", "br"]

	for br in soup.find_all("br"):
		while (parent := br.parent) is not soup and parent.name not in block_tags:
			next_line = soup.new_tag(parent.name, attrs=dict(parent.attrs))
			next_line.extend(list(br.next_siblings))
			parent.insert_after(br, next_line)

	def is_block(node):
		return node.name and (node.name in block_tags or node.find(block_tags))

	def isolate(parent):
		inline_nodes = []
		for node in [*parent.children, None]:
			if node is not None and not is_block(node):
				inline_nodes.append(node)
				continue
			text = "".join(inline.get_text() for inline in inline_nodes)
			if text.strip() and is_left_to_right(text):
				span = soup.new_tag("span", dir="ltr")
				inline_nodes[0].insert_before(span)
				span.extend(inline_nodes)
			inline_nodes = []
			if node is not None:
				isolate(node)

	isolate(soup)
	return str(soup)


def get_qr_code(value: str | int | float | None) -> str:
	"""Return `value` as a QR code SVG data URI, or "" when it cannot be encoded.

	The SVG has no size of its own, so set a width on the image. A Barcode field's SVG is returned as it is."""
	return get_barcode(value, "QR")


def get_barcode(
	value: str | int | float | None, barcode_format: str = "CODE128", show_text: bool = True
) -> str:
	"""Return `value` as a barcode SVG data URI, or "" when the format cannot encode it.

	A Barcode field's SVG is returned as it is, whatever the format."""
	from jinja2 import Undefined

	from frappe.utils import cstr, print_format_generator

	if isinstance(value, bool | Undefined):
		return ""
	value = cstr(value)
	if not value or (len(value) > 2000 and not value.startswith("<svg")):
		return ""
	barcode_format = cstr(barcode_format or "CODE128")
	return print_format_generator.get_barcode(value, barcode_format, show_text or False) or ""
