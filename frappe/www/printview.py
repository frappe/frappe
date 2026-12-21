# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import copy
import os
import re
from typing import TYPE_CHECKING, Optional, TypedDict

import frappe
from frappe import _, cstr, get_module_path
from frappe.core.doctype.access_log.access_log import make_access_log
from frappe.core.doctype.document_share_key.document_share_key import is_expired
from frappe.deprecation_dumpster import (
	set_title_values_for_link_and_dynamic_link_fields,
	set_title_values_for_table_and_multiselect_fields,
)
from frappe.desk.link_title import get_doc_link_titles
from frappe.printing.doctype.print_format.print_format import (
	can_print_with,
	check_print_format_roles,
	get_copy_labels,
)
from frappe.utils import cint, escape_html, flt, strip_html
from frappe.utils.jinja_globals import is_rtl
from frappe.utils.print_utils import (
	HTML_PDF_GENERATORS,
	convert_uom,
	parse_float_and_unit,
	resolve_pdf_generator,
)

if TYPE_CHECKING:
	from frappe.core.doctype.docfield.docfield import DocField
	from frappe.model.document import Document
	from frappe.model.meta import Meta
	from frappe.printing.doctype.print_format.print_format import PrintFormat
	from frappe.printing.doctype.print_settings.print_settings import PrintSettings

no_cache = 1


class PrintContext(TypedDict):
	body: str
	print_style: str
	comment: str
	title: str
	lang: str
	layout_direction: str
	doctype: str
	name: str
	key: str


def get_context(context) -> PrintContext:
	"""Build context for print"""
	if not ((frappe.form_dict.doctype and frappe.form_dict.name) or frappe.form_dict.doc):
		return PrintContext(
			print_style="",
			comment="",
			title="Error",
			lang="en",
			layout_direction="ltr",
			doctype="",
			name="",
			key="",
			body=f"""
<h1>Error</h1>
<p>Parameters doctype and name required</p>
<pre>{escape_html(frappe.as_json(frappe.form_dict, indent=2))}</pre>
""",
		)

	if frappe.form_dict.doc:
		doc = frappe.form_dict.doc
	else:
		doc = get_print_doc(frappe.form_dict.doctype, frappe.form_dict.name)

	copy_index = doc.flags.pop("copy_index", 0)

	settings = frappe.parse_json(frappe.form_dict.settings)

	letterhead = frappe.form_dict.letterhead or None

	meta = frappe.get_meta(doc.doctype)

	print_format, standalone = resolve_print_format(
		None, meta, frappe._dict(doctype=frappe.form_dict.doctype, name=frappe.form_dict.name)
	)

	print_format_name = getattr(print_format, "name", "Standard")
	pdf_generator = resolve_pdf_generator(print_format, frappe.form_dict.get("pdf_generator"))

	from frappe.printing.doctype.stored_print.stored_print import prints_from_store

	open_stored_pdf = cint(frappe.form_dict.trigger_print) and prints_from_store(doc, print_format)
	if open_stored_pdf:
		frappe.form_dict.trigger_print = None

	context = {
		"standalone": standalone,
		"open_stored_pdf": open_stored_pdf,
		"comment": frappe.session.user,
		"title": frappe.utils.strip_html(cstr(doc.get_title() or doc.name)),
		"print_filename": get_print_filename(doc),
		"lang": frappe.local.lang,
		"layout_direction": "rtl" if is_rtl() else "ltr",
		"doctype": frappe.form_dict.doctype,
		"name": frappe.form_dict.name,
		"key": frappe.form_dict.get("key"),
		"print_format": print_format_name,
		"letterhead": letterhead,
		"no_letterhead": frappe.form_dict.no_letterhead,
		"pdf_generator": pdf_generator,
		"style": frappe.form_dict.style,
		"settings": frappe.as_json(settings, indent=None) if settings else None,
	}

	from frappe.printing.layout import has_page_specific_zone

	context["print_from_pdf"] = len(get_copy_labels(print_format)) > 1 or (
		standalone and has_page_specific_zone(getattr(print_format, "format_data", None))
	)
	context["open_pdf"] = context["print_from_pdf"] and cint(frappe.form_dict.trigger_print)

	if standalone:
		validate_print_permission(doc)

		from frappe.utils.print_format_generator import get_html

		body = get_html(
			doctype=frappe.form_dict.doctype,
			name=frappe.form_dict.name,
			doc=doc,
			print_format=print_format,
			letterhead=letterhead,
			no_letterhead=frappe.form_dict.no_letterhead,
			style=frappe.form_dict.style,
			trigger_print=cint(frappe.form_dict.trigger_print) and not context["print_from_pdf"],
			action_banner=frappe.render_template("templates/print_formats/print_action_banner.html", context),
			settings=settings,
			print_filename=context["print_filename"],
			copy_index=copy_index,
		)
	else:
		body = get_rendered_template(
			doc,
			print_format=print_format,
			meta=meta,
			trigger_print=cint(frappe.form_dict.trigger_print) and not context["print_from_pdf"],
			no_letterhead=frappe.form_dict.no_letterhead,
			letterhead=letterhead,
			settings=settings,
			copy_index=copy_index,
		)

	if copy_index == 0:
		make_access_log(
			doctype=frappe.form_dict.doctype,
			document=frappe.form_dict.name,
			file_type="PDF",
			method="Print",
			page=f"Print Format: {print_format_name}",
		)

	context.update(
		{
			"body": body,
			"print_style": "" if standalone else get_print_style(frappe.form_dict.style, print_format),
		}
	)
	return context


def get_print_doc(doctype: str, name: str | int) -> "Document":
	if frappe.db.exists("DocType", doctype, True) != doctype:
		raise frappe.DoesNotExistError(doctype="DocType")
	return frappe.get_lazy_doc(doctype, name)


def cast_client_values(document: "Document"):
	"""A document posted from the form carries JSON types: dates as strings and
	whole floats as ints. The PDF loads the same document from the database, so
	the preview must see the same Python types or the two render differently."""
	from frappe.model import table_fields
	from frappe.utils.data import cast

	rows = [document]
	for df in document.meta.get_table_fields():
		rows.extend(document.get(df.fieldname) or [])
	for row in rows:
		for df in row.meta.fields:
			value = row.get(df.fieldname)
			if value in (None, "") or df.fieldtype in table_fields:
				continue
			messages = len(frappe.local.message_log)
			try:
				row.set(df.fieldname, cast(df.fieldtype, value))
			except (frappe.ValidationError, ValueError):
				del frappe.local.message_log[messages:]


def get_print_format_doc(
	print_format_name: str, meta: "Meta", doc: "Document | None" = None
) -> "PrintFormat" | None:
	"""Return print format document."""
	requested = print_format_name or frappe.form_dict.format
	print_format_name = requested or meta.default_print_format or "Standard"

	if print_format_name == "Standard":
		return None

	def fetch(name):
		try:
			print_format = frappe.get_doc("Print Format", name)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()
			return None
		if can_print_with(print_format):
			return print_format
		if name == requested and name != meta.default_print_format and not has_share_key(doc):
			check_print_format_roles(print_format)
		return None

	# a renamed or deleted format — or a caller interpolating a missing name into
	# the url — resolves to the doctype's default, like an omitted name does
	if print_format := fetch(print_format_name):
		return print_format
	if meta.default_print_format in (None, "", "Standard", print_format_name):
		return None
	return fetch(meta.default_print_format)


def resolve_print_format(
	print_format_name: "str | None", meta: "Meta", doc: "Document | None" = None
) -> tuple["PrintFormat", bool]:
	"""Resolve a print format name to its document — falling back to the doctype's
	default beta format — and whether it renders through the beta renderer."""
	from frappe.printing.doctype.print_format.classic_converter import (
		get_default_print_format,
		uses_beta_renderer,
	)

	print_format = get_print_format_doc(print_format_name, meta=meta, doc=doc) or get_default_print_format(
		meta.name
	)
	return print_format, uses_beta_renderer(print_format)


def get_print_filename(doc: "Document") -> str:
	from frappe.core.doctype.file.utils import get_safe_file_name

	return get_safe_file_name(cstr(doc.name))


def get_rendered_template(
	doc: "Document",
	print_format: "PrintFormat" | None = None,
	meta: "Meta" = None,
	no_letterhead: bool | None = None,
	letterhead: str | None = None,
	trigger_print: bool = False,
	settings: dict | None = None,
	copy_index: int = 0,
) -> str:
	validate_print_permission(doc)

	print_settings = frappe.get_cached_doc("Print Settings").as_dict()
	print_settings.update(get_allowed_print_settings_override(doc, settings))

	if isinstance(no_letterhead, str):
		no_letterhead = cint(no_letterhead)

	elif no_letterhead is None:
		no_letterhead = not cint(print_settings.with_letterhead)

	validate_print_for_docstatus(doc, print_settings)

	run_before_print(doc, print_settings)

	if not hasattr(doc, "print_heading"):
		doc.print_heading = None
	if not hasattr(doc, "sub_heading"):
		doc.sub_heading = None

	if not meta:
		meta = frappe.get_meta(doc.doctype)

	jenv = frappe.get_jenv()

	if not print_format:
		frappe.throw(
			_("Pass a print format, or use frappe.get_print() for the default print."),
			frappe.TemplateNotFoundError,
		)

	doc.flags.absolute_value = print_format.absolute_value

	copy_labels = get_copy_labels(print_format)
	doc.flags.copy_label = copy_labels[copy_index] if copy_labels else None
	copy_label = cstr(doc.flags.copy_label)

	template = None
	if hook_func := frappe.get_hooks("get_print_format_template"):
		template = frappe.call(hook_func[-1], jenv=jenv, print_format=print_format)
	if not template:
		template = jenv.from_string(get_print_format(doc.doctype, print_format))

	letter_head = frappe._dict(get_letter_head(doc, no_letterhead, letterhead) or {})

	if letter_head.content:
		letter_head.content = frappe.utils.jinja.render_template(
			letter_head.content, {"doc": doc.as_dict(), "copy_label": copy_label}
		)
		if letter_head.custom_css:
			letter_head.content += f"""
			<style>
				{letter_head.custom_css}
			</style>
			"""
		if letter_head.header_script:
			letter_head.content += f"""
				<script>
					{letter_head.header_script}
				</script>
			"""

	if letter_head.footer:
		letter_head.footer = frappe.utils.jinja.render_template(
			letter_head.footer, {"doc": doc.as_dict(), "copy_label": copy_label}
		)
		if letter_head.footer_script:
			letter_head.footer += f"""
				<script>
					{letter_head.footer_script}
				</script>
			"""

	args = {
		"doc": doc,
		"copy_label": copy_label,
		"meta": frappe.get_meta(doc.doctype),
		"layout": make_layout(doc, meta),
		"no_letterhead": no_letterhead,
		"trigger_print": cint(trigger_print),
		"letter_head": letter_head.content,
		"footer": letter_head.footer,
		"print_settings": print_settings,
	}
	hook_func = frappe.get_hooks("pdf_body_html")
	html = frappe.get_attr(hook_func[-1])(jenv=jenv, template=template, print_format=print_format, args=args)

	if cint(trigger_print):
		html += trigger_print_script

	return html


def set_link_titles(doc: "Document") -> None:
	# Adds name with title of link field doctype to __link_titles
	if not doc.get("__link_titles"):
		setattr(doc, "__link_titles", {})

	doc.__link_titles.update(get_doc_link_titles(doc))


def convert_markdown(doc: "Document") -> None:
	"""Convert text field values to markdown if necessary."""
	for field in doc.meta.fields:
		if field.fieldtype == "Text Editor":
			value = doc.get(field.fieldname)
			if value and "<!-- markdown -->" in value:
				doc.set(field.fieldname, frappe.utils.sanitize_html(frappe.utils.md_to_html(value)))


@frappe.whitelist(methods=["GET", "POST"])
def get_html_and_style(
	doc: str | dict,
	name: str | None = None,
	print_format: str | None = None,
	no_letterhead: bool | None = None,
	letterhead: str | None = None,
	trigger_print: bool = False,
	style: str | None = None,
	settings: str | dict | None = None,
) -> dict[str, str | None]:
	"""Return `html` and `style` of print format, used in PDF etc."""

	if isinstance(doc, str) and isinstance(name, str):
		document = frappe.get_lazy_doc(doc, name, check_permission=True)
	else:
		document = frappe.get_doc(frappe.parse_json(doc), check_permission=True)
		cast_client_values(document)

	print_format, is_beta = resolve_print_format(print_format, document.meta)

	if is_beta:
		from frappe.utils.print_format_generator import PrintFormatGenerator

		validate_print(document)
		generator = PrintFormatGenerator(
			print_format,
			document,
			letterhead,
			settings=frappe.parse_json(settings),
			no_letterhead=no_letterhead,
		)
		html = generator.get_html_preview()
	else:
		try:
			html = get_rendered_template(
				doc=document,
				print_format=print_format,
				meta=document.meta,
				no_letterhead=no_letterhead,
				letterhead=letterhead,
				trigger_print=trigger_print,
				settings=frappe.parse_json(settings),
			)
		except frappe.TemplateNotFoundError:
			frappe.clear_last_message()
			html = None

	print_style = get_print_style(style=style, print_format=print_format)
	return {
		"html": html,
		"style": print_style,
		"page_style": None
		if is_beta
		else get_preview_page_css(print_format, f"<style>{print_style}</style>{cstr(html)}"),
	}


def get_preview_page_css(print_format: "PrintFormat" | None = None, html: str = "") -> str:
	from bs4 import BeautifulSoup

	from frappe.utils.pdf import get_print_format_styles
	from frappe.utils.pdf_generator.browser import RECEIPT_WIDTHS
	from frappe.utils.print_format_generator import page_size_mm

	soup = BeautifulSoup(html, "html.parser")
	page_options = {
		style.name: style.value
		for style in get_print_format_styles(soup)
		if style.name in ("page-size", "orientation")
		or (style.name in ("page-width", "page-height") and re.fullmatch(PAGE_LENGTH, style.value.strip()))
		or (style.name in PAGE_MARGIN_SIDES and re.fullmatch(f"0|{PAGE_LENGTH}", style.value.strip()))
	}
	paper_size = print_format and print_format.paper_size
	if any(page_options.get(key) for key in ("page-size", "page-width", "page-height")):
		paper_size = None
	elif not paper_size:
		css = "".join(cstr(tag.string) for tag in soup.find_all("style"))
		page_options = get_page_rule_size(css) | page_options
	if receipt_width := RECEIPT_WIDTHS.get(paper_size):
		page_width, page_height = parse_float_and_unit(receipt_width)["value"], 0
	elif paper_size:
		page_width, page_height = page_size_mm(
			{
				"pdf_page_size": paper_size,
				"pdf_page_width": print_format.paper_width,
				"pdf_page_height": print_format.paper_height,
			}
		)
	elif page_options.get("page-width") and page_options.get("page-height"):
		page_width, page_height = (
			convert_uom(length["value"], length["unit"], "mm", only_number=True)
			for length in (parse_float_and_unit(page_options[key]) for key in ("page-width", "page-height"))
		)
	else:
		page_width, page_height = page_size_mm(
			{"pdf_page_size": page_options["page-size"]}
			if page_options.get("page-size")
			else frappe.get_cached_doc("Print Settings")
		)
	if cstr(page_options.get("orientation")).lower() == "landscape" and page_width < page_height:
		page_width, page_height = page_height, page_width
	return frappe.get_template("templates/print_formats/preview_page.css").render(
		{
			"page_width": page_width,
			"page_height": page_height,
			"page_margin": get_page_margin(print_format, page_options),
		}
	)


@frappe.whitelist(methods=["GET", "POST"])
def get_rendered_raw_commands(
	doc: str | dict, name: str | None = None, print_format: str | None = None
) -> dict:
	"""Return Rendered Raw Commands of print format, used to send directly to printer."""

	if isinstance(doc, str) and isinstance(name, str):
		document = frappe.get_lazy_doc(doc, name, check_permission=True)
	else:
		document = frappe.get_doc(frappe.parse_json(doc), check_permission=True)
		cast_client_values(document)

	print_format = get_print_format_doc(print_format, meta=document.meta)

	if not print_format or (print_format and not print_format.raw_printing):
		frappe.throw(
			_("{0} is not a raw printing format.").format(print_format), frappe.TemplateNotFoundError
		)

	return {
		"raw_commands": get_rendered_template(doc=document, print_format=print_format, meta=document.meta)
	}


def get_allowed_print_settings_override(doc: "Document", settings: dict | None) -> dict:
	"""Keep only the Print Settings a caller may override: the doctype's own print toggles,
	never unrelated flags like allow_print_for_draft that the docstatus guard reads."""
	if not settings:
		return {}
	doc_settings = set(doc.get_print_settings() or []) if hasattr(doc, "get_print_settings") else set()
	page_sizes = frappe.get_meta("Print Settings").get_field("pdf_page_size").options.split("\n")
	allowed = {}
	for key, value in settings.items():
		if key in doc_settings:
			allowed[key] = cint(value)
		elif key in ("pdf_page_height", "pdf_page_width"):
			allowed[key] = flt(value)
		elif (
			(key == "pdf_page_size" and value in page_sizes)
			or (key == "page_orientation" and value in ("", "Portrait", "Landscape"))
			or (key == "print_font" and isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9 ]*", value))
		):
			allowed[key] = value
	return allowed


def validate_print_for_docstatus(doc: "Document", print_settings: dict | None = None) -> None:
	"""Block printing draft/cancelled submittable documents unless Print Settings allow it.

	Enforced for every renderer (legacy templates and the new builder renderer)."""
	if not doc.meta.is_submittable:
		return

	if print_settings is None:
		print_settings = frappe.get_cached_doc("Print Settings").as_dict()

	if doc.docstatus.is_draft() and not cint(print_settings.get("allow_print_for_draft")):
		frappe.throw(_("Not allowed to print draft documents"), frappe.PermissionError)

	if doc.docstatus.is_cancelled() and not cint(print_settings.get("allow_print_for_cancelled")):
		frappe.throw(_("Not allowed to print cancelled documents"), frappe.PermissionError)


def validate_print_permission(doc: "Document") -> None:
	if frappe.flags.ignore_print_permissions:
		return

	for ptype in ("read", "print"):
		if frappe.has_permission(doc.doctype, ptype, doc):
			return

	if frappe.has_website_permission(doc):
		return

	if (key := frappe.form_dict.key) and isinstance(key, str) and validate_key(key, doc) is not False:
		return

	for wf_name in frappe.get_all(
		"Web Form",
		filters={"doc_type": doc.doctype, "allow_print": 1, "published": 1},
		pluck="name",
	):
		wf = frappe.get_lazy_doc("Web Form", wf_name)
		if wf.has_web_form_permission(doc.doctype, doc.name):
			return

	doc._handle_permission_failure("print")


def validate_print(doc: "Document", print_settings: dict | None = None) -> None:
	"""Run both print gates for a document: permission, then draft/cancelled docstatus."""
	validate_print_permission(doc)
	validate_print_for_docstatus(doc, print_settings)


def run_before_print(doc: "Document", print_settings: dict) -> None:
	"""Prepare Link titles and markdown values and fire the document's ``before_print`` hook.

	Shared by the legacy template renderer and the builder generator so both
	prepare the document the same way before rendering."""
	from frappe.printing.doctype.stored_print.stored_print import printing_document

	doc.flags.in_print = True
	doc.flags.print_settings = print_settings
	set_link_titles(doc)
	with printing_document(doc.doctype, doc.name):
		doc.run_method("before_print", print_settings)
	convert_markdown(doc)


def has_share_key(doc: "Document | dict | None") -> bool:
	key = frappe.form_dict.key
	if not doc or not doc.get("name") or not isinstance(key, str):
		return False
	try:
		return validate_key(key, doc) is not False
	except frappe.exceptions.LinkExpired:
		return False


def validate_key(key: str, doc: "Document") -> None:
	document_key_expiry = frappe.get_cached_value(
		"Document Share Key",
		{"reference_doctype": doc.doctype, "reference_docname": doc.name, "key": key},
		["expires_on"],
	)
	if document_key_expiry is not None:
		if is_expired(document_key_expiry[0]):
			raise frappe.exceptions.LinkExpired
		else:
			return

	return False


def get_letter_head(doc: "Document", no_letterhead: bool, letterhead: str | None = None) -> dict:
	if no_letterhead:
		return {}

	letterhead_name = letterhead or doc.get("letter_head")
	if letterhead_name:
		return frappe.db.get_value(
			"Letter Head",
			letterhead_name,
			["content", "footer", "header_script", "footer_script", "custom_css"],
			as_dict=True,
		)
	else:
		return (
			frappe.db.get_value(
				"Letter Head",
				{"is_default": 1, "letter_head_for": "DocType"},
				["content", "footer", "header_script", "footer_script", "custom_css"],
				as_dict=True,
			)
			or {}
		)


def get_print_format(doctype: str, print_format: "PrintFormat") -> str:
	if print_format.disabled:
		frappe.throw(_("Print Format {0} is disabled").format(print_format.name), frappe.DoesNotExistError)

	# server, find template
	module = print_format.module or frappe.db.get_value("DocType", doctype, "module")

	is_custom_module = frappe.get_cached_value("Module Def", module, "custom")

	if not is_custom_module:
		path = os.path.join(
			get_module_path(module, "Print Format", print_format.name),
			frappe.scrub(print_format.name) + ".html",
		)
		if os.path.exists(path):
			with open(path) as pffile:
				return pffile.read()

	if print_format.raw_printing:
		return print_format.raw_commands
	if print_format.html:
		return print_format.html

	frappe.throw(_("No template found at path: {0}").format(path), frappe.TemplateNotFoundError)


def is_visible(df: "DocField", doc: "Document") -> bool:
	"""Return True if docfield is visible in print layout and does not have print_hide set."""
	if df.fieldtype in ("Section Break", "Column Break", "Button"):
		return False

	if (df.permlevel or 0) > 0 and not doc.has_permlevel_access_to(df.fieldname, df):
		return False

	return not doc.is_print_hide(df.fieldname, df)


def make_layout(doc: "Document", meta: "Meta") -> list:
	"""Build a hierarchical (pages → sections → columns → fields) layout from the
	doctype fields, consumed by server-side print templates via the `layout` arg
	and by `standard_macros.html`."""
	layout, page = [], []
	layout.append(page)

	def get_new_section():
		return {"columns": [], "has_data": False}

	def append_empty_field_dict_to_page_column(page):
		"""append empty columns dict to page layout"""
		if not page[-1]["columns"]:
			page[-1]["columns"].append({"fields": []})

	for df in meta.fields:
		if df.fieldtype in ("Section Break", "Tab Break") or page == []:
			if len(page) > 1:
				if not page[-1]["has_data"]:
					# truncate last section if empty
					del page[-1]

			section = get_new_section()
			if df.fieldtype == "Section Break" and df.label:
				section["label"] = df.label

			page.append(section)

		elif df.fieldtype == "Column Break":
			# if last column break and last column is not empty
			page[-1]["columns"].append({"fields": []})

		else:
			# add a column if not yet added
			append_empty_field_dict_to_page_column(page)

		if df.fieldtype == "HTML" and df.options:
			doc.set(df.fieldname, True)  # show this field

		if df.fieldtype == "Signature" and not doc.get(df.fieldname):
			placeholder_image = "/assets/frappe/images/signature-placeholder.png"
			doc.set(df.fieldname, placeholder_image)

		if is_visible(df, doc) and has_value(df, doc):
			append_empty_field_dict_to_page_column(page)

			page[-1]["columns"][-1]["fields"].append(df)

			# section has fields
			page[-1]["has_data"] = True

			# if table, add the row info in the field
			# if a page break is found, create a new docfield
			if df.fieldtype == "Table":
				df.rows = []
				df.start = 0
				df.end = None
				for i, row in enumerate(doc.get(df.fieldname)):
					if row.get("page_break"):
						# close the earlier row
						df.end = i

						# new page, with empty section and column
						page = [get_new_section()]
						layout.append(page)
						append_empty_field_dict_to_page_column(page)

						# continue the table in a new page
						df = copy.copy(df)
						df.start = i
						df.end = None
						page[-1]["columns"][-1]["fields"].append(df)

	return layout


def has_value(df: "DocField", doc: "Document") -> bool:
	"""Return True if given docfield (`df`) has some value in the given document (`doc`)."""
	value = doc.get(df.fieldname)
	if value in (None, ""):
		return False

	elif isinstance(value, str) and not strip_html(value).strip():
		if df.fieldtype in ["Text", "Text Editor"]:
			return True

		return False

	elif isinstance(value, list) and not len(value):
		return False

	return True


def get_print_style(
	style: str | None = None, print_format: "PrintFormat" | None = None, for_legacy: bool = False
) -> str:
	print_settings = frappe.get_cached_doc("Print Settings")

	if not style:
		style = print_settings.print_style or ""

	context = {
		"print_settings": print_settings,
		"print_style": style,
		"font": get_font(print_settings, print_format, for_legacy),
		"page_margin": get_page_margin(print_format),
	}

	css = frappe.get_template("templates/styles/standard.css").render(context)

	style_css = style and frappe.db.get_value("Print Style", {"name": style, "disabled": 0}, "css")
	if style_css:
		css = css + "\n" + style_css

	# after the Print Style, so a style that sets its own size does not win over the setting
	if flt(print_settings.font_size):
		css = css + f"\n.print-format {{ font-size: {flt(print_settings.font_size)}pt; }}"

	# move @import to top
	for at_import in list(set(re.findall(r"(@import url\([^\)]+\)[;]?)", css))):
		css = css.replace(at_import, "")

		# prepend css with at_import
		css = at_import + css

	if print_format and print_format.css:
		css += "\n\n" + print_format.css

	return css


def get_page_margin(print_format: "PrintFormat" | None = None, page_options: dict | None = None) -> str:
	if not print_format or resolve_pdf_generator(print_format) not in HTML_PDF_GENERATORS:
		return " ".join(["15mm"] * 4)

	page_rule_margins = get_page_rule_margins(print_format.css) if print_format.css else {}
	print_format_margins = {
		side: value for side, value in (page_options or {}).items() if side in PAGE_MARGIN_SIDES
	}
	margins = page_rule_margins | print_format_margins
	return " ".join(margins.get(side, "15mm") for side in PAGE_MARGIN_SIDES)


PAGE_MARGIN_SIDES = ("margin-top", "margin-right", "margin-bottom", "margin-left")


PAGE_LENGTH = r"[+-]?(\d*\.)?\d+(px|mm|cm|in)"


def get_page_rule_properties(css: str):
	import cssutils

	cssutils.log.setLog(frappe.logger("cssutils"))
	rules = list(cssutils.CSSParser(fetcher=lambda url: (None, "")).parseString(css))
	while rules:
		rule = rules.pop(0)
		if isinstance(rule, cssutils.css.CSSPageRule) and not rule.selectorText:
			yield from rule.style
		elif isinstance(rule, cssutils.css.CSSMediaRule) and {"all", "print"} & {
			medium.strip().lower() for medium in rule.media.mediaText.split(",")
		}:
			rules[:0] = list(rule.cssRules)


def get_page_rule_margins(css: str) -> dict[str, str]:
	margins = {}
	important = set()
	for prop in get_page_rule_properties(css):
		if prop.name == "margin" and (values := [v.cssText for v in prop.propertyValue]):
			top = values[0]
			right = values[1] if len(values) > 1 else top
			bottom = values[2] if len(values) > 2 else top
			left = values[3] if len(values) > 3 else right
			updates = zip(PAGE_MARGIN_SIDES, (top, right, bottom, left), strict=True)
		elif prop.name in PAGE_MARGIN_SIDES:
			updates = [(prop.name, prop.value)]
		else:
			continue
		for side, value in updates:
			if not re.fullmatch(f"0|{PAGE_LENGTH}", value.strip()):
				continue
			if prop.priority or side not in important:
				margins[side] = value
				if prop.priority:
					important.add(side)

	return margins


def get_page_rule_size(css: str) -> dict[str, str]:
	size = {}
	important = False
	for prop in get_page_rule_properties(css):
		if prop.name != "size" or (important and not prop.priority):
			continue
		if (value := parse_page_size(prop.value)) is not None:
			size = value
			important = important or bool(prop.priority)

	return size


def parse_page_size(value: str) -> dict[str, str] | None:
	from frappe.utils.pdf_generator.browser import PageSize

	page_sizes = {name.lower(): dimensions for name, dimensions in PageSize.page_sizes.items()}
	parts = value.lower().split()
	if parts == ["auto"]:
		return {}
	if 0 < len(parts) <= 2 and all(re.fullmatch(PAGE_LENGTH, part) for part in parts):
		return {"page-width": parts[0], "page-height": parts[-1]}
	size = {}
	for part in parts:
		if part in ("portrait", "landscape") and "orientation" not in size:
			size["orientation"] = part
		elif part in page_sizes and "page-width" not in size:
			width, height = sorted(page_sizes[part])
			size |= {"page-width": f"{width}mm", "page-height": f"{height}mm"}
		else:
			return None
	return size or None


def get_font(
	print_settings: "PrintSettings", print_format: "PrintFormat" | None = None, for_legacy=False
) -> str:
	default = """
	"InterVariable", "Inter", "-apple-system", "BlinkMacSystemFont",
		"Segoe UI", "Roboto", "Oxygen", "Ubuntu", "Cantarell", "Fira Sans", "Droid Sans",
		"Helvetica Neue", sans-serif;
	"""
	if for_legacy:
		return default

	font = None
	if print_format:
		if print_format.font and print_format.font != "Default":
			font = f"{print_format.font}, sans-serif"

	if not font:
		if print_settings.font and print_settings.font != "Default":
			font = f"{print_settings.font}, sans-serif"

		else:
			font = default

	return font


def get_visible_columns(data: list, table_meta: "Meta", df: "DocField") -> list["DocField"]:
	"""Return list of visible columns based on print_hide and if all columns have value."""
	columns = []
	doc = data[0] or frappe.new_doc(df.options)

	hide_in_print_layout = df.get("hide_in_print_layout") or []

	def add_column(col_df: "DocField"):
		if col_df.fieldname in hide_in_print_layout:
			return False
		return is_visible(col_df, doc) and column_has_value(data, col_df.get("fieldname"), col_df)

	if df.get("visible_columns"):
		# columns specified by column builder
		for col_df in df.get("visible_columns"):
			# load default docfield properties
			docfield = table_meta.get_field(col_df.get("fieldname"))
			if not docfield:
				continue
			newdf = docfield.as_dict().copy()
			newdf.update(col_df)
			if add_column(newdf):
				columns.append(newdf)
	else:
		for col_df in table_meta.fields:
			if add_column(col_df):
				columns.append(col_df)

	return columns


def column_has_value(data: list, fieldname: str, col_df: "DocField") -> bool:
	"""Check if at least one cell in column has non-zero and non-blank value"""
	has_value = False

	if col_df.fieldtype in ["Float", "Currency"] and not col_df.print_hide_if_no_value:
		return True

	for row in data:
		value = row.get(fieldname)
		if value:
			if isinstance(value, str):
				if strip_html(value).strip():
					has_value = True
					break
			else:
				has_value = True
				break

	return has_value


trigger_print_script = """
<script>
//allow wrapping of long tr
var elements = document.getElementsByTagName("tr");
var i = elements.length;
while (i--) {
	if(elements[i].clientHeight>300){
		elements[i].setAttribute("style", "page-break-inside: auto;");
	}
}

window.print();

// close the window after print
// NOTE: doesn't close if print is cancelled in Chrome
// Changed timeout to 5s from 1s because it blocked mobile view rendering
setTimeout(function() {
	// mobile browsers return from print() while their print dialog is still open
	if (document.hasFocus()) {
		window.close();
	} else {
		window.addEventListener("focus", function() {
			window.close();
		});
	}
}, 5000);
</script>
"""
