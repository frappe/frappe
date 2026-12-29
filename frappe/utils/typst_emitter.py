# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
"""Emit Typst markup from a resolved print format layout.

The emitter consumes the SAME layout `PrintFormatGenerator` renders HTML from —
after normalise_layout, permlevel stripping, visibility conditions and table
column pruning — so the two renderers can never disagree on what a user is
allowed to see. Typst receives only resolved data and geometry, never logic.

Formats that use features Typst cannot express (raw HTML blocks, Jinja field
templates, …) are refused by :func:`typst_blockers`;
they keep rendering through Chromium.
"""

import json
import re

import filetype

import frappe
from frappe import _
from frappe.printing.fieldtypes import MERGE_IMAGE_FIELDTYPES, is_image_column
from frappe.printing.layout import iter_nodes, zone_repeats, zone_show_on
from frappe.translate import get_parent_language
from frappe.utils.html_utils import unescape_html
from frappe.utils.jinja_globals import is_left_to_right, is_rtl

#: px (builder/CSS space) → pt (Typst space)
PX_TO_PT = 0.75

#: the hairline stroke and muted ink every surface shares
HAIRLINE = '0.6pt + rgb("#e5e7eb")'
MUTED = "#6b7280"
DEFAULT_FONT = "Inter"
SHRINK_JUSTIFY = ("center", "right-end", "space-between", "space-evenly")
FULL_WIDTH_FIELDTYPES = ("Divider",)
RATING_STAR_PATH = (
	"M11.5516 2.90849C11.735 2.53687 12.265 2.53687 12.4484 2.90849L14.8226 7.71919C14.8954 7.86677 "
	"15.0362 7.96905 15.1991 7.99271L20.508 8.76415C20.9181 8.82374 21.0818 9.32772 20.7851 "
	"9.61699L16.9435 13.3616C16.8257 13.4765 16.7719 13.642 16.7997 13.8042L17.7066 19.0916C17.7766 "
	"19.5001 17.3479 19.8116 16.9811 19.6187L12.2327 17.1223C12.087 17.0457 11.913 17.0457 11.7673 "
	"17.1223L7.01888 19.6187C6.65207 19.8116 6.22335 19.5001 6.29341 19.0916L7.20028 13.8042C7.2281 "
	"13.642 7.17433 13.4765 7.05648 13.3616L3.21491 9.61699C2.91815 9.32772 3.08191 8.82374 3.49202 "
	"8.76415L8.80094 7.99271C8.9638 7.96905 9.10458 7.86677 9.17741 7.71919L11.5516 2.90849Z"
)


def pt(px, default=0.0) -> float:
	"""A px value from the builder as Typst points; `default` fills empty/zero."""
	return round((frappe.utils.flt(px) or default) * PX_TO_PT, 2)


#: field types that disqualify a format — each with the reason shown to the user
# translated at use, not import — a module-level _() would pin the first site's language
# mirrored client-side in print_format_builder/utils.js typst_blockers_client
BLOCKER_FIELDTYPES = {
	"HTML": "HTML block",
	"Field Template": "Field Template block",
}

ZONE_PAGE_CONDITIONS = {
	"first_page": "counter(page).get().first() == 1",
	"last_page": "counter(page).get().first() == counter(page).final().first()",
	"after_first_page": "counter(page).get().first() > 1",
}

PAGE_NUMBER_POSITIONS = {
	"Top Left": ("header", "left"),
	"Top Center": ("header", "center"),
	"Top Right": ("header", "right"),
	"Bottom Left": ("footer", "left"),
	"Bottom Center": ("footer", "center"),
	"Bottom Right": ("footer", "right"),
}

PAGE_NUMBER_TOKEN = re.compile(r"\{(page|page_count)\}")
# the semicolon ends the expression, so text right after a token such as "(" stays text
PAGE_NUMBER_COUNTERS = {
	"page": '#context counter(page).display("1");',
	"page_count": "#context counter(page).final().first();",
}

RIGHT_ALIGNED_FIELDTYPES = frozenset({"Currency", "Float", "Int", "Percent"})

#: color keywords valid in both CSS and Typst — any other name is a blocker,
#: because Typst treats it as an undefined variable and the whole compile fails
TYPST_NAMED_COLORS = frozenset(
	"black gray silver white navy blue aqua teal purple fuchsia maroon red orange yellow olive green lime".split()
)

#: the css properties the builder writes into custom_style that we can express in
#: Typst; anything outside this list keeps the format on Chromium
TRANSLATABLE_STYLE_PROPS = frozenset(
	{
		"font-weight",
		"border-top",
		"border-bottom",
		"margin-top",
		"padding-top",
		"padding-bottom",
		"flex-direction",
		"align-items",
		"gap",
	}
)


def translate_custom_style(style: str) -> tuple[dict, list[str]]:
	"""Map a declaration list onto Typst effects; unknown properties are returned,
	never dropped — a property we cannot express keeps the format on Chromium."""
	effects, unknown = {}, []
	for declaration in (style or "").split(";"):
		if ":" not in declaration:
			continue
		prop, value = (part.strip() for part in declaration.split(":", 1))
		prop = prop.lower()
		if prop not in TRANSLATABLE_STYLE_PROPS:
			unknown.append(prop)
			continue
		if prop == "font-weight":
			if value in ("bold", "600", "700", "800", "900"):
				effects["bold"] = True
			else:
				unknown.append(f"{prop}: {value}")
		elif prop in ("border-top", "border-bottom"):
			match = re.match(r"(\d+(?:\.\d+)?)px\s+\w+\s+(#(?:[0-9a-fA-F]{3}){1,2}|[a-z]+)$", value)
			color = match and match.group(2)
			if match and (color.startswith("#") or color in TYPST_NAMED_COLORS):
				width = pt(match.group(1))
				paint = f'rgb("{color}")' if color.startswith("#") else color
				effects["stroke_top" if prop == "border-top" else "stroke_bottom"] = f"{width}pt + {paint}"
			else:
				unknown.append(f"{prop}: {value}")
		elif prop in ("margin-top", "padding-top", "padding-bottom", "gap"):
			match = re.match(r"(\d+(?:\.\d+)?)(px)?$", value)
			if match:
				key = {
					"margin-top": "space_before",
					"padding-top": "inset_top",
					"padding-bottom": "inset_bottom",
					"gap": "gap",
				}[prop]
				effects[key] = pt(match.group(1))
			else:
				unknown.append(f"{prop}: {value}")
		# flex-direction / align-items describe what the structured layout
		# already does — accepted so they never block, nothing to emit
	return effects, unknown


def typst_blockers(print_format, layout) -> list[str]:
	"""Why this format cannot render through Typst — empty means it can.

	The single authority: the builder UI mirrors this to grey out the option,
	and render_pdf refuses when it is non-empty."""
	blockers = []
	if print_format.get("custom_format"):
		blockers.append(_("Custom HTML format"))
		return blockers
	if not print_format.get("print_format_builder_beta"):
		blockers.append(_("Not made in the Print Format Editor"))
		return blockers
	if (print_format.get("css") or "").strip():
		blockers.append(_("Custom CSS in the Style box"))

	if not isinstance(layout, dict):
		return blockers

	letter_head = layout.get("letter_head")
	if letter_head:
		lh = frappe.db.get_value(
			"Letter Head",
			letter_head,
			["source", "image", "content", "custom_css", "footer_source", "footer", "footer_image"],
			as_dict=True,
		)
		blockers.extend(letterhead_blockers(lh))

	background = layout.get("background")
	if isinstance(background, dict) and str(background.get("image") or "").startswith(
		("http://", "https://", "//")
	):
		blockers.append(_("Background image loaded from a web address"))

	colors = _unsafe_colors(print_format)
	styled_fields = []
	seen = set()
	for _where, node in iter_nodes(layout):
		style = node.get("custom_style")
		if isinstance(style, str) and style.strip():
			_effects, unknown = translate_custom_style(style)
			if unknown:
				styled_fields.append(node.get("label") or node.get("fieldname") or "?")
		colors.extend(c for c in _unsafe_colors(node) if c not in colors)
		fieldtype_reason = BLOCKER_FIELDTYPES.get(node.get("fieldtype"))
		reason = (_(fieldtype_reason) if fieldtype_reason else None) or _image_blocker(node)
		if reason and reason not in seen:
			seen.add(reason)
			blockers.append(reason)
	if colors:
		blockers.append(_("Colours that are not hex codes: {0}").format(", ".join(colors)))
	if styled_fields:
		blockers.append(_("Custom CSS on fields: {0}").format(_list_names(styled_fields)))
	return blockers


def _list_names(names):
	shown = ", ".join(names[:4])
	return _("{0} and {1} more").format(shown, len(names) - 4) if len(names) > 4 else shown


def letterhead_blockers(lh) -> list[str]:
	"""Image letter heads render natively; only HTML sides block."""
	if not lh:
		return []
	blockers = []
	if (lh.get("custom_css") or "").strip():
		blockers.append(_("Letterhead with custom CSS"))
	header_is_image = lh.get("source") == "Image" and lh.get("image")
	if (lh.get("content") or "").strip() and not header_is_image:
		blockers.append(_("Letterhead with HTML content"))
	footer_is_image = lh.get("footer_source") == "Image" and lh.get("footer_image")
	if (lh.get("footer") or "").strip() and not footer_is_image:
		blockers.append(_("Letterhead footer with HTML content"))
	for image in (header_is_image and lh.get("image"), footer_is_image and lh.get("footer_image")):
		if image and str(image).startswith(("http://", "https://")):
			blockers.append(_("Letterhead image loaded from a web address"))
			break
	return blockers


def _image_blocker(df):
	if df.get("fieldtype") != "Image":
		return None
	src = df.get("image_url") or ""
	if src.startswith(("http://", "https://")):
		return _("Image loaded from a web address")
	return None


#: color fields Typst emits through rgb("#..."); a non-hex value (named color,
#: rgb()/hsl()) would abort the compile, so it's gated instead of silently dropped
_COLOR_KEYS = ("label_color", "value_color")


def _unsafe_colors(df):
	return [df.get(key) for key in _COLOR_KEYS if df.get(key) and not safe_color(df.get(key))]


def has_typst_blocks(layout) -> bool:
	"""True when the layout carries raw Typst markup — such a format can only
	render through Typst, the mirror image of what blocks Typst itself.
	An empty block emits nothing, so it doesn't pin the renderer."""
	if not isinstance(layout, dict):
		return False
	return any(
		df.get("fieldtype") == "Typst" and (df.get("typst") or "").strip()
		for _where, df in iter_nodes(layout)
	)


def typst_font_paths() -> list[str]:
	"""Directories Typst loads fonts from — the site's cache plus system fonts."""
	import os

	path = frappe.get_site_path("private", "files", "typst_fonts")
	return [os.path.abspath(path)] if os.path.isdir(path) else []


_typst_fonts = {}


def typst_fonts():
	"""The fonts Typst prints with. Scanning every system font costs more than the
	compile itself, so one set is kept per process and rebuilt when the site or its
	cached families change."""
	import os

	import typst

	paths = typst_font_paths()
	# family dirs never hold a dot; dotted entries are fetch sentinels and scratch dirs
	families = sorted(name for name in os.listdir(paths[0]) if "." not in name) if paths else []
	key = (*paths, *families)
	fonts = _typst_fonts.get(key)
	if fonts is None:
		fonts = typst.Fonts(font_paths=paths)
		_typst_fonts.clear()
		_typst_fonts[key] = fonts
	return fonts


def compile_typst_source(source: str) -> bytes:
	"""Compile standalone Typst markup in a confined tempdir, against the same
	font set prints use."""
	import os
	import tempfile

	import typst

	with tempfile.TemporaryDirectory() as tmp:
		path = os.path.join(tmp, "main.typ")
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
		with open(path, "w") as f:
			f.write(source)
		return typst.compile(path, root=tmp, font_paths=typst_fonts())


def font_family(font: str | None) -> str:
	"""The family the print renders in — `print_format_font.css` falls back to Inter."""
	return font if font and font != "Default" else DEFAULT_FONT


def ensure_typst_fonts(family: str | None):
	"""Fetch the format's Google Font as TTFs into the site's font cache.

	Best-effort: offline or unknown families log once and Typst falls back to
	its bundled font instead of failing the print. Only a font the format asks
	for is fetched here; the default is queued, so no print waits on it."""
	if family and family != "Default":
		return fetch_typst_font(family)
	if _font_cache_path(DEFAULT_FONT):
		return
	try:
		frappe.enqueue(
			"frappe.utils.typst_emitter.fetch_typst_font",
			family=DEFAULT_FONT,
			job_id=f"typst-font-{DEFAULT_FONT}",
			deduplicate=True,
		)
	except Exception:
		frappe.log_error(title=f"Typst font fetch could not be queued: {DEFAULT_FONT}")


def _font_cache_path(family: str) -> str | None:
	"""The cache directory for a family once it holds something."""
	import os

	safe_family = re.sub(r"[^A-Za-z0-9 _-]", "", family).replace(" ", "_")
	if not safe_family:
		return None
	path = os.path.join(frappe.get_site_path("private", "files", "typst_fonts"), safe_family)
	return path if os.path.isdir(path) and os.listdir(path) else None


def fetch_typst_font(family: str):
	import os

	safe_family = re.sub(r"[^A-Za-z0-9 _-]", "", family).replace(" ", "_")
	if not safe_family:
		return
	import time

	root = frappe.get_site_path("private", "files", "typst_fonts")
	target = os.path.join(root, safe_family)
	if os.path.isdir(target) and os.listdir(target):
		return
	# a failed family is not retried for a day — the fetch sits on the render
	# path and an offline site must not pay the timeouts on every print
	sentinel = os.path.join(root, f".{safe_family}.unavailable")
	if os.path.exists(sentinel) and time.time() - os.path.getmtime(sentinel) < 86400:
		return

	def mark_unavailable():
		os.makedirs(root, exist_ok=True)
		# safe_family is allowlist-sanitized above; the path cannot leave the cache dir
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
		with open(sentinel, "w"):
			pass

	try:
		import requests

		urls = []
		for weight in (400, 500, 600, 700):
			css = requests.get(
				"https://fonts.googleapis.com/css2",
				params={"family": f"{family}:wght@{weight}"},
				headers={"User-Agent": "Mozilla/4.0"},
				timeout=5,
			).text
			found = re.findall(r"https://[^)]+\.ttf", css)
			if found:
				urls.append((weight, found[0]))
		if not urls:
			mark_unavailable()
			return
		# fetch into a scratch dir and rename once complete — a download that
		# dies halfway must not leave a half-populated cache that looks done
		scratch = f"{target}.partial-{os.getpid()}"
		os.makedirs(scratch, exist_ok=True)
		try:
			for weight, url in urls:
				ttf = requests.get(url, timeout=10).content
				# safe_family is allowlist-sanitized above; the path cannot leave the cache dir
				# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
				with open(os.path.join(scratch, f"{safe_family}-{weight}.ttf"), "wb") as f:
					f.write(ttf)
			if not os.path.isdir(target):
				os.rename(scratch, target)
		finally:
			if os.path.isdir(scratch):
				import shutil

				shutil.rmtree(scratch, ignore_errors=True)
	except Exception:
		mark_unavailable()
		frappe.log_error(title=f"Typst font fetch failed: {family}")


_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def q(value) -> str:
	"""A Typst string literal — every doc value crosses as a quoted string, so
	document content can never be interpreted as Typst markup. ensure_ascii stays
	off because Typst reads \\uXXXX as literal text, not an escape; C0 controls go
	because JSON escapes like \\f are not valid Typst escapes."""
	text = _CONTROL_CHARS.sub("", str(value if value is not None else ""))
	return json.dumps(text, ensure_ascii=False)


#: every character Typst assigns meaning to in markup mode — Typst accepts a
#: backslash escape for any punctuation, so escaping renders each literally
_TYPST_SPECIALS = re.compile(r"([\\#$*_\[\]`~'\"@<>/=+-])")
#: Typst reads a dot as formatting only in "1. " (a numbered list) and "..." (an ellipsis);
#: escaping every dot would also break numbers like 12.5 written inside Typst code
_TYPST_DOT_MARKUP = re.compile(r"(?m)^([ \t]*\d+)\.(?=\s|$)|(\.\.)\.")

_TYPST_NON_WORD = re.compile(r"[^\w ]|_")


class TypstRaw(str):
	"""A Jinja value that must reach Typst unescaped: {{ x | typst_raw }}."""


def typst_escape(value):
	if isinstance(value, TypstRaw):
		return str(value)
	text = _CONTROL_CHARS.sub("", str(value if value is not None else ""))
	return _TYPST_DOT_MARKUP.sub(r"\1\2\\.", _TYPST_SPECIALS.sub(r"\\\1", text))


def typst_str(value):
	"""A Jinja value as a quoted Typst string, for code: #text({{ doc.name | typst_str }}).

	Unlike `q`, punctuation crosses as \\u{..} escapes, so a value placed in markup by
	mistake still cannot run as Typst code."""
	text = _CONTROL_CHARS.sub("", str(value if value is not None else ""))
	return TypstRaw('"' + _TYPST_NON_WORD.sub(lambda char: f"\\u{{{ord(char[0]):x}}}", text) + '"')


def render_typst_template(markup: str, context: dict) -> str:
	"""Jinja for Typst blocks — every interpolated value is escaped so document
	content crosses as text, never as Typst code; the markup around it stays raw."""
	from frappe.utils.jinja import get_jenv, safe_render_flags

	env = get_jenv().overlay(finalize=typst_escape, autoescape=False)
	env.filters = env.filters.copy()
	env.filters["typst_raw"] = TypstRaw
	env.filters["typst_str"] = typst_str
	with safe_render_flags():
		return env.from_string(markup).render(context)


def has_jinja(markup: str) -> bool:
	return "{{" in markup or "{%" in markup


# exactly the lengths Typst's rgb() accepts — a 5/7-digit string would abort the compile
COLOR_PATTERN = re.compile(r"^#([0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def safe_color(value, default=None):
	if isinstance(value, str) and COLOR_PATTERN.fullmatch(value.strip()):
		return value.strip()
	return default


def hairline(color=None) -> str:
	color = safe_color(color)
	return f'0.6pt + rgb("{color}")' if color else HAIRLINE


def muted_text(text, color=MUTED) -> str:
	return f'#text(size: 0.85em, fill: rgb("{color}"), {q(text)})'


def _aligned(body: str, align) -> str:
	if body and align in ("center", "right"):
		return f"#align({align})[{body}]"
	return body


def _fr_widths(columns) -> list[str]:
	widths = []
	for col in columns:
		width = frappe.utils.flt(col.get("width"))
		widths.append(f"{round(width, 2)}fr" if width else "1fr")
	return widths


def _list_markers(value: str) -> str:
	"""Numbers `<ol>` items and bullets `<ul>` ones, the way the browser draws them;
	Quill's `data-list` and `ql-indent-N` pick the marker, its counter and indent.

	Innermost lists are marked first so a nested list does not take its items
	from the list around it."""

	def number(n, level):
		if level % 3 == 1:
			letters = ""
			while n:
				n, rest = divmod(n - 1, 26)
				letters = chr(97 + rest) + letters
			return letters
		if level % 3 == 2:
			numerals = ""
			for size, numeral in zip(
				(1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1),
				("m", "cm", "d", "cd", "c", "xc", "l", "xl", "x", "ix", "v", "iv", "i"),
				strict=True,
			):
				count, n = divmod(n, size)
				numerals += numeral * count
			return numerals
		return str(n)

	def mark(match):
		default = "ordered" if match.group(1).lower() == "ol" else "bullet"
		counters = [0] * 9
		items = []
		for tag, item in re.findall(r"(<li\b[^>]*>)((?:(?!<li\b).)*)", match.group(2), flags=re.I | re.S):
			kind = re.search(r'data-list="([^"]*)"', tag)
			kind = kind.group(1) if kind else default
			level = re.search(r"ql-indent-([1-8])", tag)
			level = int(level.group(1)) if level else 0
			counters[level + 1 :] = [0] * (8 - level)
			if kind == "ordered":
				counters[level] += 1
				marker = number(counters[level], level) + "."
			else:
				marker = {"checked": "\u2611", "unchecked": "\u2610"}.get(kind, "\u2022")
			items.append("<x-li>" + "\u2003\u2002" * level + f"{marker} {item}")
		return "\n" + "".join(items)

	pattern = re.compile(r"<(ol|ul)[^>]*>((?:(?!<[ou]l[^>]*>).)*?)</\1>", re.I | re.S)
	while True:
		value, count = pattern.subn(mark, value)
		if not count:
			break
	return value


def _text_value(html_ish: str) -> str:
	"""Formatted values may carry markup (Text Editor, address_display); keep the
	line structure, drop the tags."""
	value = str(html_ish or "")
	if "<" not in value:
		return value
	value = _list_markers(value)
	value = re.sub(r"<br\s*/?>[ \t]*\n?", "\n", value, flags=re.I)
	value = re.sub(r"</(p|div|tr|li|h[1-6])>[ \t]*\n?", "\n", value, flags=re.I)
	value = re.sub(r"</t[dh]>(?=<t[dh])", " ", value, flags=re.I)
	value = frappe.utils.strip_html(value)
	return re.sub(r"^[^\S\u2002\u2003]+", "", unescape_html(value).rstrip())


def _isolate_direction(value: str, df=None) -> str:
	"""Typst twin of jinja_globals.isolate_direction, for plain text."""
	if value and df and df.get("options") == "Email":
		return f"\u2066{value}\u2069"
	if not value or not is_rtl():
		return value
	return "\n".join(
		f"\u2066{line}\u2069" if line.strip() and is_left_to_right(PAGE_NUMBER_TOKEN.sub("", line)) else line
		for line in value.split("\n")
	)


class TypstEmitter:
	def __init__(self, generator):
		self.generator = generator
		self.doc = generator.doc
		self.print_format = generator.print_format
		self.layout = generator.layout
		self.assets: dict[str, bytes] = {}
		self._embedded: dict[str, str | None] = {}

	# ── document ────────────────────────────────────────────────

	def prepare(self):
		"""Render zones and body once; assets register as a side effect."""
		if hasattr(self, "header_src"):
			return
		lh = getattr(self.generator, "letterhead", None)
		header_zone = self.layout.get("header")
		self.header_src = self._section(header_zone, zone=True) if isinstance(header_zone, dict) else ""
		lh_header = self._letterhead_image(lh, "header")
		if lh_header:
			self.header_src = "\n".join(p for p in (lh_header, self.header_src) if p)
		parts = [self._document_status()]
		for s in self.layout.get("sections") or []:
			body = self._section(s)
			parts += [body, self._page_break(s, body)]
		self.body_src = "\n".join(part for part in parts if part)
		footer_zone = self.layout.get("footer")
		self.footer_src = self._section(footer_zone, zone=True) if isinstance(footer_zone, dict) else ""
		lh_footer = self._letterhead_image(lh, "footer")
		if lh_footer:
			self.footer_src = "\n".join(p for p in (self.footer_src, lh_footer) if p)

	def _document_status(self) -> str:
		print_settings = getattr(self.generator, "print_settings", None) or frappe.get_cached_doc(
			"Print Settings"
		)
		if self.doc.meta.is_submittable and self.doc.docstatus == 0 and print_settings.add_draft_heading:
			status = _("DRAFT")
		elif self.doc.meta.is_submittable and self.doc.docstatus == 2:
			status = _("CANCELLED")
		else:
			return ""
		return f"#block(width: 100%, below: 5mm, align(center, text(size: 1.1em, weight: 500, {q(status)})))"

	def _letterhead_image(self, lh, side) -> str:
		if not lh:
			return ""
		prefix = "" if side == "header" else "footer_"
		if lh.get(f"{prefix}source") != "Image":
			return ""
		src = lh.get(f"{prefix}image")
		if not src:
			return ""
		name = self._embed_image(src)
		if name is None:
			# an unreadable letterhead image degrades like a dead <img> in the
			# HTML render — a permission gap must not break every print
			return ""
		args = [f'"{name}"']
		width = frappe.utils.flt(lh.get(f"{prefix}image_width"))
		height = frappe.utils.flt(lh.get(f"{prefix}image_height"))
		if width:
			args.append(f"width: {pt(width)}pt")
		elif height:
			args.append(f"height: {pt(height)}pt")
		body = f"#image({', '.join(args)})"
		return _aligned(body, (lh.get(f"{prefix}align") or "Left").lower())

	def _page_size_mm(self) -> tuple[float, float]:
		from frappe.utils.print_format_generator import page_size_mm

		return page_size_mm(
			getattr(self.generator, "print_settings", None) or frappe.get_cached_doc("Print Settings")
		)

	def _margin_mm(self, side: str) -> float:
		margin = self.print_format.get(f"margin_{side}")
		return 15 if margin is None else frappe.utils.flt(margin)

	def measure_source(self) -> str:
		"""A document whose only output is the measured height of each zone, read
		back with typst.query — how the top/bottom margins learn to make room."""
		self.prepare()
		page_width, page_height = self._page_size_mm()
		inner = round(page_width - self._margin_mm("left") - self._margin_mm("right"), 2)
		lines = [
			f"#set page(width: {page_width}mm, height: {page_height}mm)",
			self._text_setup(),
			"",
		]
		for label, src in (("pfhdr", self.header_src), ("pfftr", self.footer_src)):
			if src:
				lines.append(
					f"#context [#metadata(measure(box(width: {inner}mm)[{src}]).height.pt()) <{label}>]"
				)
		return "\n".join(lines)

	def emit(self, repeat_header_footer=False, header_height_pt=0, footer_height_pt=0):
		"""The document source. With repeat on, the zones move into Typst's page
		header/footer slots (repeated on every page, like Chromium's repeating
		frame) and the margins grow by their measured heights."""
		self.prepare()
		in_page_header = bool(zone_repeats(self.layout, "header", repeat_header_footer) and self.header_src)
		in_page_footer = bool(zone_repeats(self.layout, "footer", repeat_header_footer) and self.footer_src)
		lines = [
			f"#set document(title: {q(f'{self.doc.doctype}: {self.doc.name}')})",
			self._page_setup(
				header_zone=self._on_its_pages("header", self.header_src) if in_page_header else None,
				footer_zone=self._on_its_pages("footer", self.footer_src) if in_page_footer else None,
				header_height_pt=header_height_pt,
				footer_height_pt=footer_height_pt,
			),
			self._text_setup(),
			"",
		]
		if self.header_src and not in_page_header:
			lines.append(self.header_src)
		lines.append(self.body_src)
		if self.footer_src and not in_page_footer:
			lines.append(self.footer_src)
		return "\n".join(line for line in lines if line), self.assets

	def _on_its_pages(self, kind: str, source: str) -> str:
		condition = ZONE_PAGE_CONDITIONS.get(zone_show_on(self.layout, kind))
		return f"#context if {condition} [{source}]" if condition else source

	def _page_setup(self, header_zone=None, footer_zone=None, header_height_pt=0, footer_height_pt=0) -> str:
		pf = self.print_format
		top = self._margin_mm("top")
		bottom = self._margin_mm("bottom")
		top_expr = f"{top}mm + {round(header_height_pt + 12, 2)}pt" if header_zone else f"{top}mm"
		bottom_expr = f"{bottom}mm + {round(footer_height_pt + 12, 2)}pt" if footer_zone else f"{bottom}mm"
		margins = (
			f"(top: {top_expr}, bottom: {bottom_expr}, "
			f"left: {self._margin_mm('left')}mm, "
			f"right: {self._margin_mm('right')}mm)"
		)
		page_width, page_height = self._page_size_mm()
		height = "auto" if self.generator.page_options().get("fit-height") else f"{page_height}mm"
		args = [f"width: {page_width}mm", f"height: {height}", f"margin: {margins}"]
		background = self._page_background()
		if background:
			args.append(f"background: {background}")

		slots = {"header": [], "footer": []}
		position = PAGE_NUMBER_POSITIONS.get(pf.get("page_number") or "")
		if position:
			slot, align = position
			# the translated word must stay literal content — inside a display()
			# pattern, letters like "i" or "v" ("di", "van") count pages
			slots[slot].append(
				f'[#context [#set text(size: 7pt, fill: rgb("{MUTED}"))\n'
				f"  #set align({align})\n"
				f'  #counter(page).display("1")#text({q(" " + _("of") + " ")})#counter(page).final().first()]]'
			)
		if header_zone:
			slots["header"].append(f"[{header_zone}]")
		if footer_zone:
			slots["footer"].insert(0, f"[{footer_zone}]")

		for slot, parts in slots.items():
			if not parts:
				continue
			content = parts[0] if len(parts) == 1 else "stack(spacing: 6pt, " + ", ".join(parts) + ")"
			args.append(f"{slot}: {content}")
			if slot == "header":
				args.append("header-ascent: 8pt" if header_zone else "header-ascent: 30%")
			elif footer_zone:
				args.append("footer-descent: 8pt")
		return "#set page(" + ", ".join(args) + ")"

	def _page_background(self) -> str | None:
		background = self.layout.get("background")
		if not background:
			return None
		name = self._embed_image(background["image"])
		if not name:
			frappe.throw(
				_("The Typst renderer cannot embed this background image: {0}").format(
					frappe.bold(background["image"][:100])
				),
				title=_("Typst renderer unavailable"),
			)
		veil = round(255 * (100 - background["opacity"]) / 100)
		return (
			f'[#image("{name}", width: 100%, height: 100%, fit: "stretch")'
			f"#place(top + left, rect(width: 100%, height: 100%, fill: rgb(255, 255, 255, {veil})))]"
		)

	def _text_setup(self) -> str:
		pf = self.print_format
		size_pt = pt(pf.font_size, 14)
		args = [f"size: {size_pt}pt"]
		args.append(f'font: ({q(font_family(pf.get("font")))}, "Libertinus Serif")')
		lang = frappe.local.lang or "en"
		lang = get_parent_language(lang) or lang
		# Typst only accepts two or three letter language codes, and a site can add its own longer ones
		if re.fullmatch(r"[a-zA-Z]{2,3}", lang):
			args.append(f"lang: {q(lang)}")
		args.append(f"dir: {'rtl' if is_rtl() else 'ltr'}")
		value_color = safe_color(pf.get("value_color"))
		if value_color:
			args.append(f'fill: rgb("{value_color}")')
		return "#set text(" + ", ".join(args) + ")"

	# ── sections ────────────────────────────────────────────────

	def _section(self, section, zone=False) -> str:
		if section.get("_hidden"):
			return ""
		columns = [c for c in section.get("columns") or [] if isinstance(c, dict)]
		if not columns:
			return ""
		shrink = section.get("justify") in SHRINK_JUSTIFY
		rendered_columns = [
			self._column(section, c, shrink=shrink, first_column=i == 0, last_column=i == len(columns) - 1)
			for i, c in enumerate(columns)
		]
		if not any(rendered_columns):
			return ""

		grid = self._columns_grid(section, columns, rendered_columns)
		body = grid
		if section.get("label") and section.get("show_label") != "hide" and not zone:
			label = f"#text(size: 1.1em, weight: 700, {q(_isolate_direction(_(section['label'])))})"
			if section.get("field_borders"):
				pad = f"{pt(section.get('cell_padding'), 8)}pt"
				color = safe_color(section.get("border_color")) or "#e2e2e2"
				ruled = (
					f'stroke: (bottom: 0.75pt + rgb("{color}")), inset: (bottom: {pad}), outset: (x: {pad})'
				)
				spacing = pad
			else:
				ruled = 'stroke: (bottom: 1.125pt + rgb("#e2e2e2")), inset: (bottom: 0.35em)'
				spacing = "0.75em"
			heading = f"#block(width: 100%, sticky: true, below: {spacing}, {ruled})[{label}]"
			body = f"{heading}\n{body}"

		block_args = self._section_block_args(section)
		if section.get("keep_together"):
			args = ", ".join(block_args)
			out = (
				"#layout(size => {\n"
				f"let body = [{body}]\n"
				f"let h = measure(block({args}, breakable: false, body), width: size.width).height\n"
				f"block({args}, breakable: h > size.height, body)\n"
				"})"
			)
		else:
			out = f"#block({', '.join(block_args)})[\n{body}\n]"
		out = self._apply_style_effects(out, section.get("custom_style"))
		margin = section.get("margin") or {}
		top = pt(margin.get("top"))
		bottom = pt(margin.get("bottom"))
		# on the html surface custom_style comes after the structured margin in the
		# same style attribute, so a custom margin-top replaces it instead of adding
		if translate_custom_style(section.get("custom_style") or "")[0].get("space_before") is not None:
			top = 0
		if top:
			out = f"#v({top}pt)\n{out}"
		return out + f"\n#v({bottom + 6}pt)"

	def _page_break(self, section, body) -> str:
		if section.get("page_break") and not section.get("_hidden") and (body or not section.get("label")):
			return "#pagebreak(weak: true)"
		return ""

	def _section_block_args(self, section) -> list[str]:
		args = ["width: 100%"]
		if section.get("field_borders"):
			args.append(f"stroke: {hairline(section.get('border_color'))}")
			args.append("radius: 4pt")
			pad = frappe.utils.flt(section.get("cell_padding"), 0) or 8
			args.append(f"inset: {pt(pad)}pt")
			args.append("clip: true")
		background = safe_color(section.get("background"))
		if background:
			args.append(f'fill: rgb("{background}")')
		padding = section.get("padding") or {}
		if padding and not section.get("field_borders"):
			args.append(
				"inset: (top: {top}pt, bottom: {bottom}pt, left: {left}pt, right: {right}pt)".format(
					**{k: pt(padding.get(k)) for k in ("top", "bottom", "left", "right")}
				)
			)
		if section.get("radius") is not None and not section.get("field_borders"):
			args.append(f"radius: {pt(section['radius'])}pt")
		return args

	def _columns_grid(self, section, columns, rendered_columns) -> str:
		gap = section.get("gap")
		style_gap = translate_custom_style(section.get("custom_style") or "")[0].get("gap")
		if style_gap is not None:
			gap_pt = style_gap
		else:
			gap_pt = pt(gap if gap is not None else 20)
		widths = _fr_widths(columns)

		justify = section.get("justify")
		cells = [f"[{body or ''}]" for body in rendered_columns]
		if justify in ("space-between", "space-evenly", "center", "right-end"):
			widths = ["auto"] * len(columns)
			if justify == "space-between" and len(columns) > 1:
				spaced = []
				for i, cell in enumerate(cells):
					if i:
						spaced.append("[]")
					spaced.append(cell)
				widths = ["auto", "1fr"] * (len(columns) - 1) + ["auto"]
				cells = spaced
			elif justify == "right-end":
				widths = ["1fr", *(["auto"] * len(columns))]
				cells = ["[]", *cells]
			elif justify == "center":
				widths = ["1fr", *(["auto"] * len(columns)), "1fr"]
				cells = ["[]", *cells, "[]"]
			elif justify == "space-evenly":
				spaced, w = [], []
				for cell in cells:
					spaced += ["[]", cell]
					w += ["1fr", "auto"]
				spaced.append("[]")
				w.append("1fr")
				cells, widths = spaced, w

		if len(cells) == 1:
			return cells[0][1:-1]
		if section.get("field_borders"):
			pad = pt(section.get("cell_padding"), 8)
			# both HTML surfaces force gap to 0 in bordered mode — spacing comes
			# from the cell padding on either side of the divider
			rule = "none" if section.get("grid_borders") == "rows" else hairline(section.get("border_color"))
			divided = [cells[0]]
			for cell in cells[1:]:
				divided.append(f"grid.cell(stroke: (left: {rule}))" + cell)
			return (
				f"#pad(x: -{pad}pt, y: -{pad}pt, grid(columns: ({', '.join(widths)}), inset: {pad}pt, align: top,\n"
				+ ",\n".join(divided)
				+ "))"
			)
		# HTML columns carry 15px of padding on either side of the gap
		return (
			f"#grid(columns: ({', '.join(widths)}), column-gutter: {gap_pt + pt(30)}pt, align: top,\n"
			+ ",\n".join(cells)
			+ ")"
		)

	def _column(self, section, column, shrink=False, first_column=False, last_column=False) -> str:
		rendered = [(df, self._field(section, df)) for df in column.get("fields") or []]
		rendered = [(df, body) for df, body in rendered if body]
		padding = section.get("padding") if section.get("field_borders") else None
		if padding:
			left = pt(padding.get("left")) if first_column else 0
			right = pt(padding.get("right")) if last_column else 0
			rendered = [(df, f"#pad(left: {left}pt, right: {right}pt)[{body}]") for df, body in rendered]
		parts = [body for _, body in rendered]
		if not parts:
			return ""
		if section.get("field_borders") and section.get("grid_borders") != "columns" and len(parts) > 1:
			pad = pt(section.get("cell_padding"), 8)
			ruled = [
				f"#block(width: 100%, stroke: (bottom: {hairline(section.get('border_color'))}), inset: (bottom: {pad}pt), outset: (x: {pad}pt))[{p}]"
				for p in parts[:-1]
			] + [parts[-1]]
			body = f"#stack(spacing: {pad}pt,\n" + ",\n".join(f"[{p}]" for p in ruled) + ")"
		elif len(parts) == 1:
			body = parts[0]
		else:
			body = "#stack(spacing: 8pt,\n" + ",\n".join(f"[{p}]" for p in parts) + ")"
		if padding:
			body = f"#pad(top: {pt(padding.get('top'))}pt, bottom: {pt(padding.get('bottom'))}pt)[{body}]"
		return self._shrink_to_content(rendered, body) if shrink else body

	@staticmethod
	def _shrink_to_content(rendered, body: str) -> str:
		"""A column that a justify pushes around must not be widened by the blocks
		that ask for the full width — measure the rest and hold the column to it."""
		natural = [b for df, b in rendered if df.get("fieldtype") not in FULL_WIDTH_FIELDTYPES]
		if not natural or len(natural) == len(rendered):
			return body
		ruler = (
			natural[0]
			if len(natural) == 1
			else "#stack(spacing: 8pt,\n" + ",\n".join(f"[{p}]" for p in natural) + ")"
		)
		return (
			"#layout(size => {\n"
			f"let w = measure([{ruler}], width: size.width).width\n"
			f"block(width: w)[{body}]\n"
			"})"
		)

	# ── fields ──────────────────────────────────────────────────

	def _field(self, section, df) -> str:
		if df.get("_hidden"):
			return ""
		body = self._field_body(section, df)
		if not body:
			return ""
		return self._apply_style_effects(body, df.get("custom_style"))

	def _apply_style_effects(self, body: str, style) -> str:
		if not isinstance(style, str) or not style.strip():
			return body
		effects, _unknown = translate_custom_style(style)
		if not effects:
			return body
		if effects.get("bold"):
			body = f"#text(weight: 700)[{body}]"
		strokes = []
		if effects.get("stroke_top"):
			strokes.append(f"top: {effects['stroke_top']}")
		if effects.get("stroke_bottom"):
			strokes.append(f"bottom: {effects['stroke_bottom']}")
		insets = []
		if effects.get("inset_top"):
			insets.append(f"top: {effects['inset_top']}pt")
		if effects.get("inset_bottom"):
			insets.append(f"bottom: {effects['inset_bottom']}pt")
		if strokes or insets:
			args = ["width: 100%"]
			if strokes:
				args.append(f"stroke: ({', '.join(strokes)})")
			if insets:
				args.append(f"inset: ({', '.join(insets)})")
			body = f"#block({', '.join(args)})[{body}]"
		if effects.get("space_before"):
			body = f"#v({effects['space_before']}pt)\n{body}"
		return body

	def _field_body(self, section, df) -> str:
		fieldtype = df.get("fieldtype") or "Data"
		in_zone = section is self.layout.get("header") or section is self.layout.get("footer")
		if fieldtype == "Typst":
			return self._typst_block(df)
		if fieldtype == "Divider":
			return '#line(length: 100%, stroke: 0.6pt + rgb("#d1d5db"))'
		if fieldtype == "Spacer":
			height = frappe.utils.flt(df.get("height")) or 13
			return f"#v({pt(height)}pt)"
		if fieldtype == "Table":
			return self._table(df, keep_together=section.get("keep_together") or in_zone)
		if fieldtype == "Barcode":
			return self._barcode(df)
		if fieldtype == "Image":
			return self._image(df)
		if fieldtype == "Attach Image" or df.get("renderer") == "AttachImage":
			return self._data_field(section, df, value_markup=self._image(df))
		if fieldtype == "Signature" or df.get("renderer") == "Signature":
			name = self._embed_image(df.get("_value") or self.doc.get(df.get("fieldname")))
			# Chrome prints the signature at its pixel size; without this, Typst prints it a third larger
			image = f'#scale({PX_TO_PT:.0%}, reflow: true, image("{name}"))' if name else ""
			return self._data_field(section, df, value_markup=image)
		if fieldtype == "Rating":
			return self._data_field(section, df, value_markup=self._rating(df))
		if fieldtype == "Repeater":
			return self._repeater(df)
		if fieldtype == "Static Text":
			return self._static_text(df, in_zone)
		return self._data_field(section, df)

	def _static_text(self, df: dict, in_zone: bool = False) -> str:
		text = (df.get("_text") if "_text" in df else _(df.get("text") or "")).strip()
		if not text:
			return ""
		text = _isolate_direction(text)
		parts = PAGE_NUMBER_TOKEN.split(text) if in_zone else [text]
		markup = "".join(
			PAGE_NUMBER_COUNTERS[part] if i % 2 else typst_escape(part) for i, part in enumerate(parts)
		)
		out = self._text_props(df, markup.replace("\n", " \\\n"))
		if df.get("align") in ("center", "right"):
			out = f"#align({df['align']})[{out}]"
		return out

	def _typst_block(self, df) -> str:
		markup = (df.get("typst") or "").strip()
		if not markup or not has_jinja(markup):
			return markup
		try:
			context = {"doc": self.doc, "copy_label": self.doc.flags.copy_label or ""}
			return render_typst_template(markup, context).strip()
		except Exception as e:
			frappe.throw(
				_("The Typst block could not render its template: {0}").format(str(e)[:300]),
				title=_("Invalid Typst block"),
			)

	def _formatted_value(self, df):
		if df.get("fieldtype") == "Linked Field" or df.get("_value") is not None:
			return _isolate_direction(_text_value(df.get("_value") or ""), df)
		fieldname = df.get("fieldname")
		if not fieldname:
			return ""
		value = self.doc.get(fieldname)
		# {% if value %} in Data.html gates on the raw value, hiding 0 / 0.0 / False
		if not value and not df.get("show_empty"):
			return ""
		if df.get("fieldtype") == "Check":
			return _("Yes") if frappe.utils.cint(value) else _("No")
		if df.get("fieldtype") == "Attach":
			return _isolate_direction(frappe.utils.cstr(value).rsplit("/", 1)[-1])
		return _isolate_direction(_text_value(self.doc.get_formatted(fieldname)), df)

	def _label_color(self, df=None) -> str:
		return (
			(safe_color(df.get("label_color")) if df else None)
			or safe_color(self.print_format.get("label_color"))
			or MUTED
		)

	def _data_field(self, section, df, value_markup=None) -> str:
		value = self._formatted_value(df)
		if not value and not df.get("show_empty"):
			return ""
		show_label = df.get("show_label") or "show"
		inline = show_label == "inline" or section.get("field_orientation") == "left-right"

		label_color = self._label_color(df)
		value_color = safe_color(df.get("value_color"))
		label = ""
		if show_label != "hide" and df.get("label"):
			colon = (
				(show_label == "inline" and section.get("field_orientation") != "left-right")
				or self.print_format.get("show_label_colon")
			) and not df.get("hide_colon")
			label = muted_text(_isolate_direction(_(df["label"])) + (":" if colon else ""), label_color)
		value_args = [q(value)]
		if value_color:
			value_args.insert(0, f'fill: rgb("{value_color}")')
		value_text = f"#text({', '.join(value_args)})" if value_markup is None else value_markup

		align = df.get("align")
		gap_effect = translate_custom_style(df.get("custom_style") or "")[0].get("gap")
		if inline and label:
			# same precedence as Data.html: custom_style gap overrides label_gap
			gap_pt = gap_effect
			if gap_pt is None:
				gap = df.get("label_gap")
				gap_pt = pt(gap) if gap else 4
			if align in ("center", "right") and section.get("field_orientation") != "left-right":
				body = f"#grid(columns: (auto, 1fr), column-gutter: {gap_pt}pt, [{label}], [#align({align})[{value_text}]])"
				return self._text_props(df, body)
			if section.get("field_orientation") == "left-right" and align not in ("center", "right"):
				if df.get("label_justify") == "space-between":
					body = f"#grid(columns: (auto, 1fr), column-gutter: {gap_pt}pt, [{label}], [#align(right)[{value_text}]])"
					return self._text_props(df, body)
				if df.get("label_justify") == "space-evenly":
					body = f"#grid(columns: (1fr, auto, 1fr, auto, 1fr), column-gutter: {gap_pt}pt, [], [{label}], [], [{value_text}], [])"
					return self._text_props(df, body)
			body = f"#grid(columns: (auto, auto), column-gutter: {gap_pt}pt, [{label}], [{value_text}])"
			return _aligned(self._text_props(df, body), align)
		if (
			show_label == "hide"
			and section.get("field_orientation") == "left-right"
			and align not in ("center", "right")
			and df.get("label_justify") == "space-evenly"
		):
			return _aligned(self._text_props(df, value_text), "center")
		spacing = gap_effect if gap_effect is not None else 4
		parts = [f"[{label}]"] if label else []
		parts.append(f"[{value_text}]")
		body = f"#stack(spacing: {spacing}pt,\n" + ",\n".join(parts) + ")" if len(parts) > 1 else value_text
		return _aligned(self._text_props(df, body), align)

	def _text_props(self, df, body: str) -> str:
		props = []
		if df.get("bold"):
			props.append('weight: "bold"')
		if df.get("font_size"):
			props.append(f"size: {pt(frappe.utils.flt(df.get('font_size')))}pt")
		return f"#text({', '.join(props)})[{body}]" if props else body

	def _asset(self, suffix: str, data: bytes) -> str:
		name = f"asset_{len(self.assets)}.{suffix}"
		self.assets[name] = data
		return name

	def _read_site_file(self, src: str) -> bytes | None:
		import base64
		import os
		from urllib.parse import parse_qs, unquote, urlsplit

		from frappe.core.doctype.file.utils import find_file_by_url

		if src.startswith("data:"):
			try:
				return base64.b64decode(src.split(",", 1)[1])
			except Exception:
				return None
		if src.startswith(("http://", "https://")):
			return None
		url = urlsplit(src)
		src, fid = unquote(url.path), parse_qs(url.query).get("fid", [None])[0]
		if "\0" in src:
			return None
		if src.startswith("/private/files/"):
			# private files are permission-gated through the File doctype — the
			# browser path enforces this over HTTP, so the direct read must too
			if frappe.session.user == "Guest" or not find_file_by_url(src):
				return None
			root, rel = frappe.get_site_path("private", "files"), src[len("/private/files/") :]
		elif src.startswith("/files/"):
			root, rel = frappe.get_site_path("public", "files"), src[len("/files/") :]
		elif src.startswith("/assets/"):
			# each app's assets are a symlink into the app, so contain within the app
			app, _, rel = src[len("/assets/") :].partition("/")
			if (
				not rel
				or app in ("", ".", "..")
				or app not in os.listdir(frappe.get_site_path("..", "assets"))
			):
				return None
			root = frappe.get_site_path("..", "assets", app)
		else:
			return None
		# the src is document data — never let it walk out of its root
		root = os.path.realpath(root)
		path = os.path.realpath(os.path.join(root, rel))
		if not path.startswith(root + os.sep):
			return None
		try:
			# audited: realpath containment above, File permission for private paths
			# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
			with open(path, "rb") as f:
				return f.read()
		except OSError:
			if src.startswith("/assets/"):
				return None
			from frappe.utils.chromium.page import read_blob_for_url, read_file_for_url

			stored = read_blob_for_url(src[1:], fid) or read_file_for_url(src[1:], fid)
			return base64.b64decode(stored[0]) if stored else None

	@staticmethod
	def _dimension(width) -> str | None:
		if width in (None, ""):
			return None
		value = str(width).strip()
		if re.fullmatch(r"\d+(\.\d+)?(mm|cm|in|pt|%)", value):
			return value
		if value.endswith("px"):
			value = value[:-2]
		try:
			return f"{pt(value)}pt"
		except ValueError:
			return None

	def _embed_image(self, src) -> str | None:
		import io
		from contextlib import suppress
		from xml.etree import ElementTree

		from PIL import Image, ImageFile

		if not src:
			return None
		src = str(src)
		if src in self._embedded:
			return self._embedded[src]
		data = self._read_site_file(src)
		name = None
		if data is not None:
			kind = filetype.image_match(data)
			with suppress(OSError, SyntaxError, Image.DecompressionBombError):
				if kind and kind.extension in ("png", "apng", "jpg", "gif", "webp"):
					# Typst rejects a cut GIF; verify() skips GIFs, and load() passes one once
					# frappe.utils.image sets LOAD_TRUNCATED_IMAGES, which Parser does not read
					if kind.extension == "gif":
						parser = ImageFile.Parser()
						parser.feed(data)
						parser.close()
					else:
						with Image.open(io.BytesIO(data)) as image:
							image.verify()
					name = self._asset("png" if kind.extension == "apng" else kind.extension, data)
				elif not kind and src.split("?", 1)[0].lower().endswith(".svg"):
					# Typst reads every SVG as UTF-8, whatever encoding its XML declaration names
					root = ElementTree.fromstring(data, ElementTree.XMLParser(encoding="utf-8"))
					if root.tag.rpartition("}")[2] == "svg":
						name = self._asset("svg", data)
		self._embedded[src] = name
		return name

	def _image(self, df) -> str:
		src = (
			df.get("image_url")
			or df.get("_value")
			or (self.doc.get(df.get("fieldname")) if df.get("fieldname") else "")
		)
		if not src:
			return ""
		name = self._embed_image(src)
		if name is None:
			if df.get("image_url"):
				frappe.throw(
					_("The Typst renderer cannot embed this image: {0}").format(frappe.bold(str(src)[:100])),
					title=_("Typst renderer unavailable"),
				)
			# a document's own broken or remote image degrades to nothing,
			# like a dead <img> in the HTML render — it must not fail bulk email
			return ""
		width = self._dimension(df.get("width")) or "100%"
		return _aligned(f'#image("{name}", width: {width})', df.get("align"))

	def _barcode(self, df) -> str:
		data_uri = df.get("_barcode_data_uri")
		data = self._read_site_file(data_uri) if data_uri else None
		if not data:
			return ""
		name = self._asset("svg", data)
		width = self._dimension(df.get("width")) or ("35mm" if df.get("barcode_format") == "QR" else None)
		image = f'#image("{name}", width: {width})' if width else f'#image("{name}")'
		return _aligned(image, df.get("align"))

	def _rating(self, df) -> str:
		total = frappe.utils.cint(df.get("options")) or 5
		filled = min(int(frappe.utils.flt(self.doc.get(df.get("fieldname"))) * total + 0.5), total)
		stars = "".join(
			f'<path transform="translate({24 * i})" fill="{color}" stroke="{color}" d="{RATING_STAR_PATH}"/>'
			for i, color in enumerate(["#f6c35e"] * filled + ["#dce0e3"] * (total - filled))
		)
		svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {24 * total} 24">{stars}</svg>'
		return f'#box(image("{self._asset("svg", svg.encode())}", height: 1.5em))'

	def _repeater(self, df) -> str:
		source = df.get("source")
		rows = df.get("_rows") if df.get("_rows") is not None else (self.doc.get(source) if source else None)
		rows = rows or []
		columns = df.get("repeater_columns") or []
		if not rows or not columns:
			return ""

		widths = _fr_widths(columns)
		aligns = [
			col.get("align") if col.get("align") in ("left", "center", "right") else "left" for col in columns
		]
		fills = [
			f'fill: rgb("{color}"), ' if (color := safe_color(col.get("color"))) else "" for col in columns
		]

		cells = []
		for row in rows:
			for col, fill in zip(columns, fills, strict=True):
				parts = []
				for tok in col.get("template") or []:
					if not isinstance(tok, dict):
						continue
					if tok.get("t") == "f":
						value = _text_value(row.get_formatted(tok.get("v")))
						parts.append(_isolate_direction(value, row.meta.get_field(tok.get("v"))))
					else:
						parts.append(str(tok.get("v") or ""))
				text = _isolate_direction("".join(parts))
				cells.append(f"[#text({fill}{q(text)})]" if text else "[]")

		return (
			self._block_label(df)
			+ f"#table(columns: ({', '.join(widths)}), align: ({', '.join(aligns)},), stroke: none, inset: 4pt,\n"
			+ ",\n".join(cells)
			+ ")"
		)

	# ── tables ──────────────────────────────────────────────────

	def _table(self, df, keep_together=False) -> str:
		columns = df.get("table_columns") or []
		if not columns:
			return ""
		rows = df.get("_rows") if df.get("_rows") is not None else self.doc.get(df.get("fieldname"))
		rows = rows or []
		if not rows:
			return ""

		widths = _fr_widths(columns)
		aligns = [
			"right" if (col.get("fieldtype") in RIGHT_ALIGNED_FIELDTYPES) else "left" for col in columns
		]

		header_cells = [
			f"#text(weight: 600, size: 0.85em, {q(_isolate_direction(_(col.get('label') or '')))})"
			for col in columns
		]
		pages = [[]]
		for i, row in enumerate(rows):
			# Typst can't break a kept together section or the page header and footer, so a split there would only repeat the header
			if i and row.get("page_break") and not keep_together:
				pages.append([])
			pages[-1] += [self._table_cell(row, col) for col in columns]

		# table_header is a mode string, not a flag: "none" drops the header, "plain"
		# keeps it without a fill (mirrors Table.html)
		header_mode = df.get("table_header")
		show_header = header_mode != "none"
		header_bg = None if header_mode == "plain" else safe_color(df.get("table_header_bg")) or "#f3f4f6"
		# full grid when explicitly bordered or table_style is bordered; otherwise
		# lined — horizontal rules between rows, matching the child-table classes
		rule = hairline(df.get("table_border_color"))
		if df.get("table_bordered") is not False or df.get("table_style") == "bordered":
			stroke = rule
		else:
			stroke = f"(_, y) => if y > 0 {{ (top: {rule}) }}"

		parts = [
			f"columns: ({', '.join(widths)})",
			f"align: ({', '.join(aligns)},)",
			f"stroke: {stroke}",
			f"inset: {pt(df.get('table_cell_padding'), 8)}pt",
		]
		if show_header:
			if header_bg:
				parts.append(f'fill: (_, row) => if row == 0 {{ rgb("{header_bg}") }}')
			cells = ["table.header(" + ", ".join(f"[{cell}]" for cell in header_cells) + ")"]
		else:
			cells = []
		tables = [
			"table(" + ", ".join(parts) + ",\n" + ",\n".join(cells + [f"[{cell}]" for cell in page])
			for page in pages
		]
		# Typst won't start a new page inside a section; a column break does, as the page has one column
		earlier_pages = "".join(f"#{table})\n#colbreak()\n" for table in tables[:-1])
		return (
			self._block_label(df)
			+ earlier_pages
			+ self._min_height(df, tables[-1], len(columns), stroke == rule)
		)

	@staticmethod
	def _min_height(df, table: str, ncols: int, bordered: bool) -> str:
		"""A minimum height leaves space below the last row inside the frame, as the
		HTML foot cap does: the slack becomes one empty cell spanning every column."""
		min_height = pt(df.get("table_min_height"))
		if not min_height:
			return "#" + table + ")"
		cap = f"table.cell(colspan: {ncols}, inset: 0pt{'' if bordered else ', stroke: none'})[#v({min_height}pt - h)]"
		return (
			"#layout(size => {\n"
			f"let tbl = {table})\n"
			"let h = measure(tbl, width: size.width).height\n"
			f"if h < {min_height}pt {{ {table},\n{cap}) }} else {{ tbl }}\n"
			"})"
		)

	def _block_label(self, df) -> str:
		if not df.get("label") or (df.get("show_label") or "show") == "hide":
			return ""
		return muted_text(_isolate_direction(_(df["label"])), self._label_color()) + "\n#v(3pt)\n"

	def _table_cell(self, row, col) -> str:
		from frappe.utils.print_format_generator import format_field_value

		merged = col.get("merged_fields")
		if merged:
			# the column's own field is the implicit primary line (Table.html:39)
			merged = [
				{
					"fieldname": col.get("fieldname"),
					"fieldtype": col.get("fieldtype"),
					"date_format": col.get("date_format"),
				},
				*merged,
			]
			img_fn = next(
				(
					mf.get("fieldname")
					for mf in merged
					if mf.get("fieldname") and mf.get("fieldtype") in MERGE_IMAGE_FIELDTYPES
				),
				None,
			)
			lines = []
			first_text = True
			for mf in merged:
				fieldname = mf.get("fieldname")
				if not fieldname or mf.get("fieldtype") in MERGE_IMAGE_FIELDTYPES:
					continue
				raw = format_field_value(row, mf)
				value = _text_value("" if raw is None else str(raw))
				if not value.strip():
					continue
				value = _isolate_direction(value, row.meta.get_field(fieldname))
				label = ""
				if mf.get("show_label"):
					doctype = row.get("doctype")
					label = (
						_(frappe.get_meta(doctype).get_label(fieldname) or fieldname, context=doctype) + ":"
					)
				if first_text:
					line = f"#text(weight: 500, {q(value)})"
					if label:
						line = f"#text(weight: 600, {q(label)}) {line}"
					first_text = False
				else:
					line = muted_text(value)
					if label:
						line = f'#text(size: 0.85em, weight: 600, fill: rgb("{MUTED}"), {q(label)}) {line}'
				if label and is_rtl() and is_left_to_right(label + value):
					line = f"\u2066{line}\u2069"
				lines.append(line)
			if not lines:
				body = ""
			elif len(lines) == 1:
				body = lines[0]
			elif col.get("merge_direction") == "horizontal":
				body = " #h(3pt) ".join(lines)
			else:
				body = "#stack(spacing: 3pt, " + ", ".join(f"[{line}]" for line in lines) + ")"
			if img_fn:
				thumb = self._table_thumb(row, col, img_fn, merged)
				if not body:
					return thumb
				return f"#grid(columns: (auto, 1fr), column-gutter: 6pt, align: top, [{thumb}], [{body}])"
			return body
		fieldname = col.get("fieldname")
		if not fieldname or col.get("fieldtype") == "Blank":
			return ""
		if fieldname == "idx":
			return f"#text({q(row.get('idx'))})"
		fieldtype = col.get("fieldtype")
		src = row.get(col.get("options") or "") if fieldtype == "Image" else row.get(fieldname)
		if is_image_column(fieldtype, src):
			name = self._embed_image(src)
			if not name:
				return ""
			return f'#box(width: 100%, height: 75pt)[#image("{name}", width: 100%, height: 100%, fit: "contain")]'
		email_df = col if col.get("options") else getattr(row, "meta", None) and row.meta.get_field(fieldname)
		value = _isolate_direction(_text_value(format_field_value(row, col)), email_df)
		return f"#text({q(value)})"

	def _table_thumb(self, row, col, img_fn, merged) -> str:
		size = pt(frappe.utils.cint(col.get("image_size")), 40)
		src = str(row.get(img_fn) or "")
		img_type = next((mf.get("fieldtype") for mf in merged if mf.get("fieldname") == img_fn), None)
		# a plain Attach can hold any file — embedding a PDF would abort the compile
		name = None
		if is_image_column(img_type, src):
			name = self._embed_image(src)
		if name:
			return (
				f"#box(width: {size}pt, height: {size}pt, radius: 4.5pt, clip: true)"
				f'[#image("{name}", width: {size}pt, height: {size}pt, fit: "cover")]'
			)
		# no readable image: the coloured-initials fallback, same hue formula as
		# Table.html so all three surfaces show the same placeholder
		first_txt = next(
			(
				str(row.get(mf["fieldname"]) or "")
				for mf in merged
				if mf.get("fieldname") and mf["fieldname"] != img_fn
			),
			"",
		)
		abbr = frappe.utils.get_abbr(first_txt) or "?"
		idx = "abcdefghijklmnopqrstuvwxyz0123456789".find((abbr[:1] or "a").lower())
		hue = (max(idx, 0) * 37) % 360
		return (
			f"#box(width: {size}pt, height: {size}pt, radius: 4.5pt, fill: color.hsl({hue}deg, 65%, 92%))"
			f"[#align(center + horizon)[#text(size: {round(size * 0.4, 2)}pt, weight: 600, "
			f"fill: color.hsl({hue}deg, 55%, 35%), {q(abbr.upper())})]]"
		)
