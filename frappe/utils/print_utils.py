import re
from typing import TYPE_CHECKING, Literal

import frappe
from frappe.utils.data import cint, cstr

if TYPE_CHECKING:
	from pypdf import PdfWriter

	from frappe.model.document import Document

# Chromium download/setup helpers were moved to `frappe.utils.chromium.download`.


def _print_format_doc_or_none(print_format: str | None, doctype: str | None = None):
	"""Return the Print Format doc, or None for an empty/"Standard"/deleted name.

	With a doctype, an empty name means the doctype's default print format, the one
	printview renders, so the PDF engine is picked for the format that is printed.

	Degrading a missing name to None (instead of raising DoesNotExistError) keeps
	notifications and scheduled jobs that reference a removed format from breaking
	mid-send — they fall back to the Standard render.
	"""
	from frappe.printing.doctype.print_format.print_format import can_print_with, check_print_format_roles

	default = frappe.get_meta(doctype).default_print_format if doctype else None
	requested = print_format and print_format != default
	print_format = print_format or default
	if not print_format or print_format == "Standard":
		return None
	try:
		doc = frappe.get_cached_doc("Print Format", print_format)
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		return None
	if requested:
		check_print_format_roles(doc)
	return doc if can_print_with(doc) else None


def get_pdf_generators() -> list[str]:
	"""PDF engines a Print Format can pick, including ones apps add as options."""
	return (frappe.get_meta("Print Format").get_field("pdf_generator").options or "").split("\n")


HTML_PDF_GENERATORS = ("chrome", "PlutoPrint")


def resolve_pdf_generator(print_format=None, pdf_generator: str | None = None) -> str:
	"""Pick the PDF engine for a render.

	A beta format that picked Typst always renders with Typst. Otherwise an explicit
	choice wins, then the format's own setting, then the PDF Generator in Print
	Settings. PlutoPrint falls back to Chromium for a format it cannot render.

	A beta format's Typst choice dispatches through the `pdf_generator` hook, so the
	HTML pipeline's PDF consumers reach the Typst renderer too.
	"""
	from frappe.printing.doctype.print_format.classic_converter import uses_beta_renderer
	from frappe.utils.pdf_generator.pluto import plutoprint_blockers

	if print_format and uses_beta_renderer(print_format) and print_format.get("pdf_generator") == "Typst":
		return "Typst"
	known = get_pdf_generators()
	generator = next(
		(g for g in (pdf_generator, print_format and print_format.get("pdf_generator")) if g and g in known),
		None,
	)
	generator = generator or frappe.db.get_single_value("Print Settings", "pdf_generator") or "PlutoPrint"
	if generator == "PlutoPrint" and plutoprint_blockers(print_format):
		return "chrome"
	return generator


def _run_print_pdf_hooks(doctype, name, print_format):
	from frappe.printing.doctype.stored_print.stored_print import printing_document

	with printing_document(doctype, name):
		for hook in frappe.get_hooks("on_print_pdf"):
			# nosemgrep: frappe-semgrep-rules.rules.security.frappe-codeinjection-eval
			frappe.call(hook, doctype=doctype, name=name, print_format=print_format)


def run_after_print(
	doc: "Document", pdf: bytes, password: str | None = None, output: "PdfWriter | None" = None
) -> "bytes | PdfWriter":
	if hasattr(doc, "after_print"):
		pdf = doc.after_print(pdf) or pdf

	hooks = frappe.get_doc_hooks()
	frappe.db._disable_transaction_control += 1
	try:
		for path in hooks.get(doc.doctype, {}).get("after_print", []) + hooks.get("*", {}).get(
			"after_print", []
		):
			pdf = frappe.get_attr(path)(doc, "after_print", pdf) or pdf
	finally:
		frappe.db._disable_transaction_control -= 1

	if password and output is None:
		from frappe.utils.pdf import encrypt_pdf

		pdf = encrypt_pdf(pdf, password)

	if output is None:
		return pdf

	from io import BytesIO

	from pypdf import PdfReader

	from frappe.utils.pdf_generator.pdf_merge import PDFTransformer

	reader = PdfReader(BytesIO(pdf))
	first_new_page = len(output.pages)
	output.append_pages_from_reader(reader)
	PDFTransformer.resolve_internal_links(output, reader, first_new_page)
	return output


def get_print(
	doctype=None,
	name=None,
	print_format=None,
	style=None,
	as_pdf=False,
	doc=None,
	output=None,
	no_letterhead=0,
	password=None,
	pdf_options=None,
	letterhead=None,
	pdf_generator: Literal["chrome", "PlutoPrint", "Typst"] | None = None,
	settings=None,
):
	"""Get Print Format for given document.
	:param doctype: DocType of document.
	:param name: Name of document.
	:param print_format: Print Format name. Default 'Standard',
	:param style: Print Format style.
	:param as_pdf: Return as PDF. Default False.
	:param password: Password to encrypt the pdf with. Default None
	:param pdf_generator: PDF generator to use. Default is the PDF Generator in Print Settings
	"""

	"""
	local.form_dict.pdf_generator is set from before_request hook (print designer app) for download_pdf endpoint
	if it is not set (internal function call) then set it
	"""
	import copy

	from frappe.printing.doctype.print_format.print_format import get_copy_labels
	from frappe.utils.pdf import get_pdf
	from frappe.utils.pdf_generator.pdf_merge import merge_copies
	from frappe.website.serve import get_response_without_exception_handling
	from frappe.www.printview import get_print_doc

	local = frappe.local
	pf_doc = _print_format_doc_or_none(print_format, doctype)
	generator = resolve_pdf_generator(pf_doc, local.form_dict.get("pdf_generator") or pdf_generator)

	settings = settings or local.form_dict.get("settings")

	def get_printview_html():
		response = get_response_without_exception_handling("printview", 200)
		return str(response.data, "utf-8")

	is_frappe_generator = generator in ("chrome", "PlutoPrint", "Typst")

	def render_pdf(html, options, output=None):
		"""Return the PDF and whether a custom generator made it.

		A custom generator applies the password and `output` itself. All other PDFs
		are plain bytes that still need `run_after_print`."""
		plain_options = {key: value for key, value in options.items() if key != "password"}
		hook_func = frappe.get_hooks("pdf_generator")
		for hook in hook_func:
			"""
			check pdf_generator value in your hook function.
			if it matches run and return pdf else return None
			"""
			# nosemgrep: frappe-semgrep-rules.rules.security.frappe-codeinjection-eval
			pdf = frappe.call(
				hook,
				print_format=print_format,
				html=html,
				options=plain_options if generator in HTML_PDF_GENERATORS else options,
				output=None if is_frappe_generator else output,
				pdf_generator=generator,
			)
			# if hook returns a value, assume it was the correct pdf_generator and return it
			if pdf:
				if is_frappe_generator:
					return pdf, False
				if output and isinstance(pdf, bytes):
					from io import BytesIO

					from pypdf import PdfReader

					reader = PdfReader(BytesIO(pdf))
					for page in reader.pages:
						output.add_page(page)
					return output, True
				return pdf, True

		return get_pdf(html, options=plain_options, output=None, print_format=print_format), False

	original_form_dict = copy.deepcopy(local.form_dict)
	try:
		doc = doc or get_print_doc(doctype, name)
		local.form_dict.pdf_generator = generator
		local.form_dict.doctype = doctype
		local.form_dict.name = name
		local.form_dict.format = print_format
		local.form_dict.style = style
		local.form_dict.doc = doc
		local.form_dict.no_letterhead = no_letterhead
		local.form_dict.letterhead = letterhead
		local.form_dict.settings = settings

		pdf_options = pdf_options or {}
		if password:
			pdf_options["password"] = password

		from frappe.printing.doctype.print_format.classic_converter import uses_beta_renderer

		standard_pdf_options = set(pdf_options) <= {"password"}
		if (
			as_pdf
			and (generator in HTML_PDF_GENERATORS or (pf_doc and generator == "Typst"))
			and ((pf_doc is None and standard_pdf_options) or (pf_doc and uses_beta_renderer(pf_doc)))
		):
			from frappe.core.doctype.access_log.access_log import make_access_log
			from frappe.printing.doctype.print_format.classic_converter import get_default_print_format
			from frappe.www.printview import validate_print

			validate_print(doc)
			_run_print_pdf_hooks(doctype, name, print_format)
			render_format = pf_doc or get_default_print_format(doc.doctype)
			pdf = _render_builder_pdf(
				render_format,
				doc,
				letterhead,
				no_letterhead,
				None if output else pdf_options.get("password"),
				style,
				settings=settings,
				pdf_generator=generator,
			)
			make_access_log(
				doctype=doc.doctype,
				document=doc.name,
				file_type="PDF",
				method="Print",
				page=f"Print Format: {render_format.name}",
			)
			if output:
				from io import BytesIO

				from pypdf import PdfReader

				for page in PdfReader(BytesIO(pdf)).pages:
					output.add_page(page)
				return output
			return pdf

		# the Typst renderer prints the copies of a builder format itself
		renders_copies = pf_doc and generator == "Typst" and pf_doc.print_format_builder_beta
		copy_labels = get_copy_labels(pf_doc) if as_pdf and pf_doc and not renders_copies else []
		if len(copy_labels) > 1:
			pdf_options = dict(pdf_options)
			password = pdf_options.pop("password", None)
			local.form_dict.trigger_print = None
			printed = []
			for copy_index in range(len(copy_labels)):
				doc_copy = copy_print_doc(doc)
				doc_copy.flags.copy_index = copy_index
				local.form_dict.doc = doc_copy
				printed.append((doc_copy, get_printview_html()))
			_run_print_pdf_hooks(doctype, name, print_format)
			pdfs = []
			for doc_copy, html in printed:
				local.form_dict.doc = doc_copy
				pdf, from_custom_generator = render_pdf(html, dict(pdf_options))
				pdfs.append(pdf)
			if from_custom_generator:
				return merge_copies(pdfs, password, output)
			first_copy = printed[0][0]
			return run_after_print(doc=first_copy, pdf=merge_copies(pdfs), password=password, output=output)

		html = get_printview_html()
		if not as_pdf:
			return html

		_run_print_pdf_hooks(doctype, name, print_format)
		pdf, from_custom_generator = render_pdf(html, pdf_options, output)
		if from_custom_generator:
			return pdf
		return run_after_print(doc=doc, pdf=pdf, password=pdf_options.get("password"), output=output)
	finally:
		local.form_dict = original_form_dict


def copy_print_doc(doc):
	"""A document of its own for each copy, because `before_print` and templates may change it."""
	import copy

	doc_copy = copy.deepcopy(doc)
	for row in doc_copy.get_all_children():
		row.parent_doc = doc_copy
	return doc_copy


def _render_builder_pdf(
	print_format, doc, letterhead, no_letterhead, password=None, style=None, settings=None, pdf_generator=None
):
	"""PDF of a builder format through its own renderer, which applies the format's margins."""
	from frappe.utils.print_format_generator import PrintFormatGenerator

	generator = PrintFormatGenerator(
		print_format,
		doc,
		letterhead,
		style=style,
		settings=frappe.parse_json(settings) if settings else None,
		no_letterhead=no_letterhead,
	)
	return generator.render_pdf(password=password, pdf_generator=pdf_generator)


def attach_print(
	doctype,
	name,
	file_name=None,
	print_format=None,
	style=None,
	html=None,
	doc=None,
	lang=None,
	print_letterhead=True,
	password=None,
	letterhead=None,
	settings=None,
):
	from frappe.printing.doctype.stored_print.stored_print import print_stored_pdf
	from frappe.translate import print_language
	from frappe.utils import scrub_urls
	from frappe.utils.pdf import get_pdf

	print_settings = frappe.db.get_singles_dict("Print Settings")
	kwargs = dict(
		print_format=print_format,
		style=style,
		doc=doc,
		no_letterhead=not print_letterhead,
		letterhead=letterhead,
		password=password,
		settings=settings,
	)

	frappe.local.flags.ignore_print_permissions = True

	from frappe.printing.doctype.print_format.classic_converter import (
		get_default_print_format,
		uses_beta_renderer,
	)

	pf_doc = _print_format_doc_or_none(print_format, doctype)
	render_via_generator = pf_doc is None or uses_beta_renderer(pf_doc)

	try:
		with print_language(lang):
			content = ""
			if cint(print_settings.send_print_as_pdf):
				ext = ".pdf"
				stored_pdf = not (html or doc) and print_stored_pdf(
					doctype,
					name,
					print_format,
					no_letterhead=not print_letterhead,
					letterhead=letterhead,
					style=style,
					settings=settings,
					password=password,
				)
				if html:
					doc_obj = doc or frappe.get_doc(doctype, name)
					pdf = get_pdf(html)
					content = run_after_print(doc=doc_obj, pdf=pdf, password=password)
				elif stored_pdf:
					content = stored_pdf
				elif render_via_generator:
					from frappe.core.doctype.access_log.access_log import make_access_log
					from frappe.www.printview import validate_print_for_docstatus

					doc_obj = doc or frappe.get_doc(doctype, name)
					validate_print_for_docstatus(doc_obj)
					_run_print_pdf_hooks(doctype, name, print_format)
					render_format = pf_doc or get_default_print_format(doc_obj.doctype)
					content = _render_builder_pdf(
						render_format,
						doc_obj,
						letterhead if print_letterhead else None,
						not print_letterhead,
						password,
						style=style,
						settings=settings,
					)
					make_access_log(
						doctype=doc_obj.doctype,
						document=doc_obj.name,
						file_type="PDF",
						method="Print",
						page=f"Print Format: {render_format.name}",
					)
				else:
					kwargs["as_pdf"] = True
					content = get_print(doctype, name, **kwargs)
			else:
				ext = ".html"
				content = html or scrub_urls(get_print(doctype, name, **kwargs)).encode("utf-8")
	finally:
		frappe.local.flags.ignore_print_permissions = False

	if not file_name:
		file_name = name
	file_name = cstr(file_name).replace(" ", "").replace("/", "-") + ext

	return {"fname": file_name, "fcontent": content}


def parse_float_and_unit(input_text, default_unit="px"):
	if isinstance(input_text, int | float):
		return {"value": input_text, "unit": default_unit}
	if not isinstance(input_text, str):
		return

	number = float(re.search(r"[+-]?([0-9]*[.])?[0-9]+", input_text).group())
	valid_units = [r"px", r"mm", r"cm", r"in"]
	unit = [match.group() for rx in valid_units if (match := re.search(rx, input_text))]

	return {"value": number, "unit": unit[0] if len(unit) == 1 else default_unit}


def convert_uom(
	number: float,
	from_uom: Literal["px", "mm", "cm", "in"] = "px",
	to_uom: Literal["px", "mm", "cm", "in"] = "px",
	only_number: bool = False,
) -> float:
	unit_values = {
		"px": 1,
		"mm": 3.7795275591,
		"cm": 37.795275591,
		"in": 96,
	}
	from_px = (
		{
			"to_px": 1,
			"to_mm": unit_values["px"] / unit_values["mm"],
			"to_cm": unit_values["px"] / unit_values["cm"],
			"to_in": unit_values["px"] / unit_values["in"],
		},
	)
	from_mm = (
		{
			"to_mm": 1,
			"to_px": unit_values["mm"] / unit_values["px"],
			"to_cm": unit_values["mm"] / unit_values["cm"],
			"to_in": unit_values["mm"] / unit_values["in"],
		},
	)
	from_cm = (
		{
			"to_cm": 1,
			"to_px": unit_values["cm"] / unit_values["px"],
			"to_mm": unit_values["cm"] / unit_values["mm"],
			"to_in": unit_values["cm"] / unit_values["in"],
		},
	)
	from_in = (
		{
			"to_in": 1,
			"to_px": unit_values["in"] / unit_values["px"],
			"to_mm": unit_values["in"] / unit_values["mm"],
			"to_cm": unit_values["in"] / unit_values["cm"],
		},
	)
	converstion_factor = ({"from_px": from_px, "from_mm": from_mm, "from_cm": from_cm, "from_in": from_in},)
	if only_number:
		return round(number * converstion_factor[0][f"from_{from_uom}"][0][f"to_{to_uom}"], 3)
	return f"{round(number * converstion_factor[0][f'from_{from_uom}'][0][f'to_{to_uom}'], 3)}{to_uom}"
