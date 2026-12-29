import http
import os
import tempfile
import uuid
from io import BytesIO
from typing import TYPE_CHECKING, NamedTuple
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.core.doctype.access_log.access_log import make_access_log
from frappe.desk.link_title import get_report_link_titles
from frappe.desk.query_report import (
	add_total_row,
	format_filter_value,
	get_column_as_dict,
	get_permitted_report_print_format,
	get_report_doc,
	normalize_result,
	run,
)
from frappe.desk.utils import send_report_email
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.translate import print_language
from frappe.utils import cint, flt, get_datetime, get_link_to_form, get_system_timezone
from frappe.utils.jinja import render_template
from frappe.utils.pdf import encrypt_pdf_writer, get_pdf
from frappe.utils.print_utils import resolve_pdf_generator

if TYPE_CHECKING:
	from pypdf import PageObject, PdfWriter
	from pypdf.generic import IndirectObject

no_cache = 1

base_template_path = "www/printview.html"

from frappe.www.printview import validate_print_permission

MULTI_PDF_ASYNC_RATE_LIMIT = 10
MULTI_PDF_ASYNC_RATE_WINDOW = 60
PRINTED_PDF_FOLDER = "Home/Attachments/Printed PDFs"
POINTS_PER_MM = 72 / 25.4


def get_max_bulk_print_docs() -> int:
	"""Return the maximum documents allowed in one bulk PDF export."""
	return (
		frappe.cint(frappe.db.get_single_value("Print Settings", "max_bulk_print_docs"))
		or frappe.cint(frappe.conf.get("max_bulk_print_docs"))
		or 100
	)


def get_max_concurrent_bulk_exports() -> int:
	"""Return the maximum concurrent bulk PDF exports allowed per user."""
	return (
		frappe.cint(frappe.db.get_single_value("Print Settings", "max_concurrent_bulk_exports"))
		or frappe.cint(frappe.conf.get("max_concurrent_bulk_exports"))
		or 5
	)


def _enforce_multi_pdf_async_rate_limit():
	cache_key = frappe.cache.make_key(f"rl:multi_pdf_async:{frappe.session.user}")
	# NX makes initialisation atomic: concurrent first requests can't reset each other's count
	frappe.cache.set(cache_key, 0, nx=True, ex=MULTI_PDF_ASYNC_RATE_WINDOW)

	if frappe.cache.incrby(cache_key, 1) > MULTI_PDF_ASYNC_RATE_LIMIT:
		frappe.local.response_headers["Retry-After"] = str(max(frappe.cache.ttl(cache_key), 1))
		frappe.throw(
			_("You hit the rate limit because of too many requests. Please try after sometime."),
			frappe.RateLimitExceededError,
		)


def _get_multi_pdf_doc_count(doctype: str | dict[str, list[str]], name: str | list[str]) -> int:
	if isinstance(doctype, dict):
		return sum([len(doctype[dt]) for dt in doctype])
	return len(frappe.parse_json(name))


@frappe.whitelist(methods=["GET", "POST"])
@frappe.concurrent_limit()
def download_multi_pdf(
	doctype: str | dict[str, list[str]],
	name: str | list[str],
	format: str | None = None,
	no_letterhead: bool = False,
	letterhead: str | None = None,
	options: str | None = None,
):
	"""
	Calls _download_multi_pdf with the given parameters and returns the response
	"""
	if not (frappe.get_cached_value("User", frappe.session.user, "bulk_actions")):
		frappe.throw(_("You are not allowed to perform bulk actions."), frappe.PermissionError)

	max_docs = get_max_bulk_print_docs()
	if _get_multi_pdf_doc_count(doctype, name) > max_docs:
		frappe.throw(_("Cannot generate PDF for more than {0} documents at a time").format(max_docs))

	return _download_multi_pdf(doctype, name, format, no_letterhead, letterhead, options)


@frappe.whitelist(methods=["POST"])
def download_multi_pdf_async(
	doctype: str | dict[str, list[str]],
	name: str | list[str],
	format: str | None = None,
	no_letterhead: bool = False,
	letterhead: str | None = None,
	options: str | None = None,
	label_columns: int = 0,
	label_rows: int = 0,
	label_copies: int = 1,
	label_margin_x: float = 0,
	label_margin_y: float = 0,
	label_gap_x: float = 0,
	label_gap_y: float = 0,
):
	"""
	Calls _download_multi_pdf with the given parameters in a background job, returns task ID
	"""
	if not frappe.get_cached_value("User", frappe.session.user, "bulk_actions"):
		frappe.throw(_("You are not allowed to perform bulk actions"), frappe.PermissionError)

	_enforce_multi_pdf_async_rate_limit()

	doc_count = _get_multi_pdf_doc_count(doctype, name)
	max_docs = get_max_bulk_print_docs()
	if doc_count > max_docs:
		frappe.throw(_("Cannot generate PDF for more than {0} documents at a time").format(max_docs))

	if label_columns or label_rows:
		get_label_sheet(
			options, label_columns, label_rows, label_margin_x, label_margin_y, label_gap_x, label_gap_y
		)
		if label_copies < 1:
			frappe.throw(_("Copies must be at least 1"), title=_("Labels per Sheet"))
		validate_label_count(doc_count * label_copies)

	task_id = str(uuid.uuid4())

	job = None
	for slot in range(get_max_concurrent_bulk_exports()):
		job = frappe.enqueue(
			_download_multi_pdf,
			language=frappe.local.lang,
			doctype=doctype,
			name=name,
			task_id=task_id,
			format=format,
			no_letterhead=no_letterhead,
			letterhead=letterhead,
			options=options,
			label_columns=label_columns,
			label_rows=label_rows,
			label_copies=label_copies,
			label_margin_x=label_margin_x,
			label_margin_y=label_margin_y,
			label_gap_x=label_gap_x,
			label_gap_y=label_gap_y,
			queue="long" if doc_count > 20 else "short",
			at_front_when_starved=True,
			job_id=f"multi_pdf_async:{frappe.session.user}:{slot}",
			deduplicate=True,
		)
		if job is not None:
			break

	if job is None:
		frappe.throw(
			_(
				"You already have the maximum number of bulk PDF exports in progress. Please wait for one to finish."
			),
			frappe.RateLimitExceededError,
		)

	frappe.local.response["http_status_code"] = http.HTTPStatus.CREATED
	return {"task_id": task_id}


def page_settings(pdf_options) -> dict:
	"""The bulk print dialog's page choice, in the Print Settings terms the generator reads."""
	pdf_options = pdf_options or {}
	settings = {}
	for option, setting in (
		("page-size", "pdf_page_size"),
		("page-height", "pdf_page_height"),
		("page-width", "pdf_page_width"),
	):
		if pdf_options.get(option):
			settings[setting] = pdf_options[option]
	if "pdf_page_height" in settings and "pdf_page_size" not in settings:
		settings["pdf_page_size"] = "Custom"
	return settings


def classic_page_options(pdf_options) -> dict:
	"""The same page choice for the HTML pipeline, which takes dimensions with a unit."""
	pdf_options = dict(pdf_options or {})
	for option in ("page-height", "page-width"):
		if isinstance(pdf_options.get(option), int | float):
			pdf_options[option] = f"{pdf_options[option]}mm"
			pdf_options["page-size"] = "Custom"
	return pdf_options


class LabelSheetError(frappe.ValidationError):
	pass


class LabelSheet(NamedTuple):
	"""Label positions on a sheet, in mm."""

	width: float
	height: float
	columns: int
	rows: int
	margin_x: float
	margin_y: float
	gap_x: float
	gap_y: float
	label_width: float
	label_height: float


def get_label_sheet(
	options: str | dict | None,
	columns: int,
	rows: int,
	margin_x: float = 0,
	margin_y: float = 0,
	gap_x: float = 0,
	gap_y: float = 0,
) -> LabelSheet:
	from frappe.utils.print_format_generator import MAX_PAGE_MM, MIN_PAGE_MM, page_size_mm

	max_count = MAX_PAGE_MM // MIN_PAGE_MM
	if not (1 <= columns <= max_count and 1 <= rows <= max_count):
		frappe.throw(
			_("Columns and rows must be between 1 and {0}").format(max_count), title=_("Labels per Sheet")
		)
	if not all(0 <= value <= MAX_PAGE_MM for value in (margin_x, margin_y, gap_x, gap_y)):
		frappe.throw(
			_("Margins and gaps must be between 0 and {0} mm").format(MAX_PAGE_MM),
			title=_("Labels per Sheet"),
		)

	options = frappe.parse_json(options) or {}
	sides = [options.get(side) for side in ("page-height", "page-width")]
	if any(sides) and not all(flt(side) for side in sides):
		frappe.throw(_("Page height and width must be numbers in mm"), title=_("Labels per Sheet"))

	print_settings = frappe.get_cached_doc("Print Settings").as_dict()
	print_settings.update(page_settings(options))
	width, height = page_size_mm(print_settings)
	label_width = (width - 2 * margin_x - (columns - 1) * gap_x) / columns
	label_height = (height - 2 * margin_y - (rows - 1) * gap_y) / rows
	if not all(MIN_PAGE_MM <= value <= MAX_PAGE_MM for value in (width, height, label_width, label_height)):
		frappe.throw(
			_("{0} x {1} labels do not fit on a {2} x {3} mm page").format(
				columns, rows, flt(width, 1), flt(height, 1)
			),
			title=_("Labels per Sheet"),
		)
	return LabelSheet(
		width, height, columns, rows, margin_x, margin_y, gap_x, gap_y, label_width, label_height
	)


def validate_label_count(count: int) -> None:
	max_docs = get_max_bulk_print_docs()
	if count > max_docs:
		frappe.throw(
			_("Cannot print more than {0} labels at a time").format(max_docs),
			LabelSheetError,
			title=_("Labels per Sheet"),
		)


def validate_label_size(pages: "list[PageObject]", sheet: LabelSheet) -> None:
	# Chromium rounds a page up to whole pixels
	tolerance = 0.5
	for page in pages:
		width, height = page.cropbox.width / POINTS_PER_MM, page.cropbox.height / POINTS_PER_MM
		if width > sheet.label_width + tolerance or height > sheet.label_height + tolerance:
			frappe.throw(
				_(
					"The print format's page is {0} x {1} mm, but a label on this sheet is {2} x {3} mm. Change the page size of the print format, or the rows and columns."
				).format(
					flt(width, 1), flt(height, 1), flt(sheet.label_width, 1), flt(sheet.label_height, 1)
				),
				LabelSheetError,
				title=_("Labels per Sheet"),
			)


def add_label_form(writer: "PdfWriter", label: "PageObject") -> "IndirectObject":
	"""Move a label page's content into a Form XObject, so its copies share one stream."""
	from pypdf.generic import DecodedStreamObject, NameObject

	form = DecodedStreamObject()
	content = label.get_contents()
	form.set_data(b"" if content is None else content.get_data())
	form[NameObject("/Type")] = NameObject("/XObject")
	form[NameObject("/Subtype")] = NameObject("/Form")
	form[NameObject("/BBox")] = label.cropbox
	for key in ("/Resources", "/Group"):
		if key in label:
			form[NameObject(key)] = label[key].clone(writer)
	return writer._add_object(form.flate_encode())


def tile_labels(labels: "list[PageObject]", sheet: LabelSheet) -> "PdfWriter":
	from pypdf import PageObject, PdfWriter, Transformation
	from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NullObject

	writer = PdfWriter()
	forms = {}
	per_sheet = sheet.columns * sheet.rows
	for first in range(0, len(labels), per_sheet):
		page = writer.add_blank_page(sheet.width * POINTS_PER_MM, sheet.height * POINTS_PER_MM)
		xobjects = DictionaryObject()
		content = []
		for index, label in enumerate(labels[first : first + per_sheet]):
			row, column = divmod(index, sheet.columns)
			center_x = sheet.margin_x + column * (sheet.label_width + sheet.gap_x) + sheet.label_width / 2
			center_y = sheet.margin_y + row * (sheet.label_height + sheet.gap_y) + sheet.label_height / 2
			box = label.cropbox
			x = center_x * POINTS_PER_MM - float(box.left + box.right) / 2
			y = (sheet.height - center_y) * POINTS_PER_MM - float(box.bottom + box.top) / 2

			if id(label) not in forms:
				forms[id(label)] = add_label_form(writer, label)
			form_name = f"/Label{index}"
			xobjects[NameObject(form_name)] = forms[id(label)]
			content.append(f"q 1 0 0 1 {x:.4f} {y:.4f} cm {form_name} Do Q")

			if annotations := label.annotations:
				# an internal link would bring along the label page it points to
				links = PageObject.create_blank_page(width=box.width, height=box.height)
				links[NameObject("/Annots")] = ArrayObject(
					annotation
					for annotation in annotations
					if isinstance(
						action := annotation.get_object().get("/A", NullObject()).get_object(), dict
					)
					and "/URI" in action
				)
				page.merge_transformed_page(links, Transformation().translate(x, y))

		page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): xobjects})
		stream = DecodedStreamObject()
		stream.set_data("\n".join(content).encode())
		page[NameObject("/Contents")] = writer._add_object(stream.flate_encode())
	return writer


def publish_failure(task_id: str, error: Exception):
	"""The list view waits on task_complete alone, so a failure has to arrive there."""
	frappe.publish_realtime(
		f"task_complete:{task_id}",
		message={"error": str(error) or _("You are not permitted to print one of the selected documents")},
		user=frappe.session.user,
	)


def get_document_print_language(doctype: str, name: str, print_format: str | None = None) -> str | None:
	"""The print page's precedence: the document's own language, then the format's default."""
	doc_language = None
	if frappe.get_meta(doctype).has_field("language"):
		doc_language = frappe.db.get_value(doctype, name, "language")
	return doc_language or (
		print_format and frappe.db.get_value("Print Format", print_format, "default_print_language")
	)


def _download_multi_pdf(
	doctype: str | dict[str, list[str]],
	name: str | list[str],
	format: str | None = None,
	no_letterhead: bool = False,
	letterhead: str | None = None,
	options: str | None = None,
	task_id: str | None = None,
	language: str | None = None,
	label_columns: int = 0,
	label_rows: int = 0,
	label_copies: int = 1,
	label_margin_x: float = 0,
	label_margin_y: float = 0,
	label_gap_x: float = 0,
	label_gap_y: float = 0,
):
	"""Return a PDF compiled by concatenating multiple documents.

	The documents can be from a single DocType or multiple DocTypes.

	Note: The design may seem a little weird, but it  exists to ensure backward compatibility.
	          The correct way to use this function is to pass a dict to doctype as described below

	NEW FUNCTIONALITY
	=================
	Parameters:
	doctype (dict):
	        key (string): DocType name
	        value (list): of strings of doc names which need to be concatenated and printed
	name (string):
	        name of the pdf which is generated
	format:
	        Print Format to be used

	OLD FUNCTIONALITY - soon to be deprecated
	=========================================
	Parameters:
	doctype (string):
	        name of the DocType to which the docs belong which need to be printed
	name (string or list):
	        If string the name of the doc which needs to be printed
	        If list the list of strings of doc names which needs to be printed
	format:
	        Print Format to be used

	Returns:
	Publishes a link to the PDF to the given task ID
	"""
	filename = ""

	from pypdf import PdfWriter

	pdf_writer = PdfWriter()
	failed = []

	options = frappe.parse_json(options)
	page_options = options

	label_sheet = None
	labels = []
	if label_columns or label_rows:
		try:
			label_sheet = get_label_sheet(
				options, label_columns, label_rows, label_margin_x, label_margin_y, label_gap_x, label_gap_y
			)
		except frappe.ValidationError as e:
			if task_id:
				publish_failure(task_id, e)
			raise
		page_options = {
			key: value
			for key, value in (options or {}).items()
			if key not in ("page-size", "page-height", "page-width")
		}

	def add_labels(first_page):
		pages = pdf_writer.pages[first_page:]
		validate_label_size(pages, label_sheet)
		validate_label_count(len(labels) + len(pages) * label_copies)
		labels.extend(list(pages) * label_copies)

	def print_into_writer(print_doctype, print_name):
		"""Route one document into the shared writer — builder formats through the
		generator (which dispatches Typst), everything else through get_print."""
		with print_language(get_document_print_language(print_doctype, print_name, format) or language):
			from pypdf import PdfReader

			from frappe.printing.doctype.print_format.classic_converter import (
				get_default_print_format,
				uses_beta_renderer,
			)
			from frappe.printing.doctype.stored_print.stored_print import print_stored_pdf
			from frappe.utils.pdf_generator.pdf_merge import PDFTransformer
			from frappe.utils.print_utils import (
				_print_format_doc_or_none,
				_run_print_pdf_hooks,
				resolve_pdf_generator,
			)
			from frappe.www.printview import set_link_titles, validate_print

			def append_pdf(pdf):
				reader = PdfReader(BytesIO(pdf))
				first_new_page = len(pdf_writer.pages)
				pdf_writer.append_pages_from_reader(reader)
				PDFTransformer.resolve_internal_links(pdf_writer, reader, first_new_page)
				return pdf_writer

			if stored_pdf := print_stored_pdf(
				print_doctype,
				print_name,
				format,
				no_letterhead=no_letterhead,
				letterhead=letterhead,
				page_settings=page_settings(page_options),
			):
				return append_pdf(stored_pdf)

			pf_doc = _print_format_doc_or_none(format, print_doctype)
			if not (
				(pf_doc is None or uses_beta_renderer(pf_doc))
				and resolve_pdf_generator(pf_doc) in ("chrome", "PlutoPrint", "Typst")
			):
				return frappe.get_print(
					print_doctype,
					print_name,
					format,
					as_pdf=True,
					output=pdf_writer,
					no_letterhead=no_letterhead,
					letterhead=letterhead,
					pdf_options=classic_page_options(page_options),
				)

			from frappe.utils.print_format_generator import PrintFormatGenerator

			doc = frappe.get_doc(print_doctype, print_name)
			validate_print(doc)
			set_link_titles(doc)
			_run_print_pdf_hooks(print_doctype, print_name, format)
			pf = pf_doc or get_default_print_format(print_doctype)
			generator = PrintFormatGenerator(
				pf,
				doc,
				letterhead,
				no_letterhead=no_letterhead,
				settings=page_settings(page_options),
				ignore_pdf_standard=True,
			)
			pdf = generator.render_pdf()
			make_access_log(
				doctype=doc.doctype,
				document=doc.name,
				file_type="PDF",
				method="Print",
				page=f"Print Format: {pf.name}",
			)
			return append_pdf(pdf)

	if not isinstance(doctype, dict):
		result = frappe.parse_json(name)
		total_docs = len(result)
		filename = f"{doctype}_"
		pdf_writer.add_metadata({"/Title": doctype})

		# Concatenating pdf files
		for idx, ss in enumerate(result):
			try:
				first_page = len(pdf_writer.pages)
				pdf_writer = print_into_writer(doctype, ss)
				pdf_writer.add_outline_item(title=str(ss), page_number=first_page)
				if label_sheet:
					add_labels(first_page)
			except (frappe.PermissionError, LabelSheetError) as e:
				if task_id:
					publish_failure(task_id, e)
				raise
			except Exception:
				frappe.log_error(
					title="Error in Multi PDF download",
					reference_doctype=doctype,
					reference_name=ss,
				)
				failed.append(get_link_to_form(doctype, ss))

			# Publish progress
			if task_id:
				frappe.publish_progress(
					percent=(idx + 1) / total_docs * 100,
					title=_("PDF Generation in Progress"),
					description=_("{0}/{1} complete | Please leave this tab open until completion.").format(
						idx + 1, total_docs
					),
					task_id=task_id,
				)

		if task_id is None:
			frappe.local.response.filename = "{doctype}.pdf".format(
				doctype=doctype.replace(" ", "-").replace("/", "-")
			)

	else:
		total_docs = sum([len(doctype[dt]) for dt in doctype])
		count = 0
		pdf_writer.add_metadata({"/Title": name})
		for doctype_name in doctype:
			filename += f"{doctype_name}_"
			for doc_name in doctype[doctype_name]:
				try:
					first_page = len(pdf_writer.pages)
					pdf_writer = print_into_writer(doctype_name, doc_name)
					pdf_writer.add_outline_item(title=str(doc_name), page_number=first_page)
					if label_sheet:
						add_labels(first_page)
				except (frappe.PermissionError, LabelSheetError) as e:
					if task_id:
						publish_failure(task_id, e)
					raise
				except Exception:
					frappe.log_error(
						title="Error in Multi PDF download",
						reference_doctype=doctype_name,
						reference_name=doc_name,
					)
					failed.append(get_link_to_form(doctype_name, doc_name))

				count += 1

				if task_id:
					frappe.publish_progress(
						percent=count / total_docs * 100,
						title=_("PDF Generation in Progress"),
						description=_(
							"{0}/{1} complete | Please leave this tab open until completion."
						).format(count, total_docs),
						task_id=task_id,
					)
		if task_id is None:
			frappe.local.response.filename = f"{name}.pdf"

	if label_sheet:
		title = pdf_writer.metadata.title
		try:
			pdf_writer = tile_labels(labels, label_sheet)
		except Exception as e:
			if task_id:
				publish_failure(task_id, e)
			raise
		pdf_writer.add_metadata({"/Title": title or ""})

	with BytesIO() as merged_pdf:
		if password := (options or {}).get("password"):
			encrypt_pdf_writer(pdf_writer, password)
		pdf_writer.write(merged_pdf)
		if task_id:
			_file = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": f"{filename}{task_id}.pdf",
					"content": merged_pdf.getvalue(),
					"is_private": 1,
				}
			)
			_file.flags.skip_file_size_check = True
			_file.save()
			frappe.publish_realtime(
				f"task_complete:{task_id}",
				message={"file_url": _file.unique_url},
				user=frappe.session.user,
			)
		else:
			frappe.local.response.filecontent = merged_pdf.getvalue()
			frappe.local.response.type = "pdf"

	# after task_complete, so the list view's "PDF is ready" message cannot overwrite this title
	if failed:
		frappe.msgprint(
			failed,
			as_list=True,
			indicator="red",
			realtime=True,
			title=_("Failed to print {0} documents").format(len(failed)),
		)


from frappe.deprecation_dumpster import read_multi_pdf


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60, user_based=True)
@frappe.concurrent_limit()
def download_pdf(
	doctype: str,
	name: str,
	format: str | None = None,
	doc: Document | None = None,
	no_letterhead: bool | int = 0,
	language: str | None = None,
	letterhead: str | None = None,
	pdf_generator: str | None = None,
	style: str | None = None,
	settings: str | None = None,
):
	from frappe.printing.doctype.stored_print.stored_print import print_stored_pdf

	own_doc = doc
	doc = doc or frappe.get_doc(doctype, name)
	validate_print_permission(doc)

	with print_language(language):
		pdf_file = not own_doc and print_stored_pdf(
			doctype,
			name,
			format,
			no_letterhead=no_letterhead,
			letterhead=letterhead,
			pdf_generator=pdf_generator,
			style=style,
			settings=settings,
		)
		pdf_file = pdf_file or frappe.get_print(
			doctype,
			name,
			format,
			doc=doc,
			as_pdf=True,
			letterhead=letterhead,
			no_letterhead=no_letterhead,
			pdf_generator=pdf_generator,
			style=style,
			settings=settings,
		)

	frappe.local.response.filename = "{name}.pdf".format(name=name.replace(" ", "-").replace("/", "-"))
	frappe.local.response.filecontent = pdf_file
	frappe.local.response.type = "pdf"


@frappe.whitelist(methods=["POST"])
@frappe.concurrent_limit()
def attach_pdf(
	doctype: str,
	name: str,
	format: str | None = None,
	no_letterhead: bool | int = 0,
	language: str | None = None,
	letterhead: str | None = None,
	pdf_generator: str | None = None,
	style: str | None = None,
	settings: str | None = None,
) -> dict:
	"""Attach the printed PDF to the document as a private file, rewriting the one this method attached earlier for the same format."""
	from frappe.core.doctype.file.utils import get_safe_file_name

	doc = frappe.get_doc(doctype, name)
	validate_print_permission(doc)
	doc.check_permission("write")
	format_name = format or doc.meta.default_print_format or "Standard"

	with print_language(language or get_document_print_language(doctype, name, format_name)):
		pdf_file = frappe.get_print(
			doctype,
			name,
			format,
			doc=doc,
			as_pdf=True,
			letterhead=letterhead,
			no_letterhead=no_letterhead,
			pdf_generator=pdf_generator,
			style=style,
			settings=settings,
		)

	file_name = get_safe_file_name(f"{doc.name} - {format_name}.pdf")
	previous = frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": doc.doctype,
			"attached_to_name": doc.name,
			"folder": PRINTED_PDF_FOLDER,
			"file_name": file_name,
			"is_private": 1,
		},
		order_by="creation desc",
		limit=1,
		pluck="name",
	)
	kept_previous = bool(previous) and _attachments_are_protected(doc)

	if previous and not kept_previous:
		file = frappe.get_doc("File", previous[0])
		file.save_file(content=pdf_file, overwrite=True)
		file.file_name = file_name
		file.save()
	else:
		_create_printed_pdf_folder()
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": file_name,
				"content": pdf_file,
				"attached_to_doctype": doc.doctype,
				"attached_to_name": doc.name,
				"folder": PRINTED_PDF_FOLDER,
				"is_private": 1,
			}
		).insert()
		if file.file_name != file_name:
			file.db_set("file_name", file_name)

	return {"file_name": file.file_name, "file_url": file.file_url, "kept_previous": kept_previous}


def _attachments_are_protected(doc: Document) -> bool:
	return bool(doc.meta.protect_attached_files) and (
		doc.docstatus == 1
		or (doc.docstatus == 2 and not frappe.has_permission(doc.doctype, "delete", doc=doc))
	)


def _create_printed_pdf_folder():
	if frappe.db.exists("File", PRINTED_PDF_FOLDER):
		return
	parent_folder, folder_name = PRINTED_PDF_FOLDER.rsplit("/", 1)
	frappe.get_doc(
		{
			"doctype": "File",
			"file_name": folder_name,
			"is_folder": 1,
			"folder": parent_folder,
		}
	).insert(ignore_permissions=True, ignore_if_duplicate=True)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.concurrent_limit()
def report_to_pdf(html: str, orientation: str = "Landscape", print_format: str | None = None):
	make_access_log(file_type="PDF", method="PDF", page=html)
	frappe.local.response.filename = "report.pdf"
	frappe.local.response.filecontent = get_pdf(
		html,
		{"orientation": orientation, "block-external-requests": True, "shrink-to-fit": True},
		pdf_generator=resolve_pdf_generator(
			print_format and frappe.get_cached_doc("Print Format", print_format)
		),
	)
	frappe.local.response.type = "pdf"


@frappe.whitelist(methods=["GET", "POST"])
def render_letterhead_for_print(letterhead: str | None = None, doc: dict | str | None = None) -> dict:
	"""Render letterhead HTML (header/footer) with Jinja for report printing."""

	if not frappe.has_permission("Letter Head", "read"):
		return {}

	if isinstance(doc, str):
		try:
			doc = frappe.parse_json(doc)
		except Exception:
			doc = {}

	letter_head = frappe._dict(
		frappe.db.get_value(
			"Letter Head",
			letterhead or {"letter_head_for": "Report", "is_default": 1},
			["content", "footer", "header_script", "footer_script", "custom_css"],
			as_dict=True,
		)
		or {}
	)

	from bs4 import BeautifulSoup

	context_doc = frappe._dict(doc or {})
	rendered = {}

	# Jinja branches can leave a tag open; unbalanced, the PDF parser folds the report body into the header.
	if letter_head.content:
		header = render_template(letter_head.content, {"doc": context_doc})
		header = str(BeautifulSoup(header, "html.parser"))
		if letter_head.custom_css:
			header += f"\n<style>\n{letter_head.custom_css}\n</style>\n"
		if letter_head.header_script:
			header += f"\n<script>\n{letter_head.header_script}\n</script>\n"
		rendered["header"] = header

	if letter_head.footer:
		footer = render_template(letter_head.footer, {"doc": context_doc})
		footer = str(BeautifulSoup(footer, "html.parser"))
		if letter_head.footer_script:
			footer += f"\n<script>\n{letter_head.footer_script}\n</script>\n"
		rendered["footer"] = footer

	return rendered


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def render_report_jinja(
	print_format: str,
	data: str | list | None = None,
	columns: str | list | None = None,
	filters: str | dict | None = None,
	letterhead: str | None = None,
	no_letterhead: bool | int = 0,
) -> dict:
	"""Render a Report print format authored in Jinja, using client-supplied data."""
	pf = get_permitted_report_print_format(print_format)

	if pf.print_format_type != "Jinja":
		frappe.throw(_("Print Format {0} is not a Jinja format").format(print_format))
	if not pf.html:
		frappe.throw(_("Print Format {0} has no HTML body").format(print_format))

	filters = frappe.parse_json(filters or {})
	rows = frappe.parse_json(data or [])
	cols = frappe.parse_json(columns or [])

	rows = [frappe._dict(row) if isinstance(row, dict) else row for row in rows]

	context = {
		"report": frappe._dict(name=pf.report, report_name=pf.report),
		"filters": filters,
		"columns": cols,
		"data": rows,
		"no_letterhead": cint(no_letterhead),
		"print_settings": frappe.get_single("Print Settings").as_dict(),
	}

	html = render_template(  # nosemgrep
		pf.html, context, safe_render=True
	)
	body = f"<style>{pf.css or ''}</style>{html}"

	letter_head = (
		None
		if cint(no_letterhead)
		else (render_letterhead_for_print(letterhead=letterhead, doc=filters) or None)
	)

	return {"body": body, "letter_head": letter_head}


# Chrome fails to print a single table of tens of thousands of rows
REPORT_PDF_ROWS_PER_TABLE = 1000


@frappe.whitelist(methods=["POST"])
@frappe.concurrent_limit()
def download_report_pdf(
	report_name: str,
	filters: str | dict | None = None,
	orientation: str = "Landscape",
	print_format: str | None = None,
	letterhead: str | None = None,
	no_letterhead: bool | int = 0,
	columns: str | list[str] | None = None,
	visible_idx: str | list[int] | None = None,
	custom_columns: str | list[dict] | None = None,
	applied_filters: str | dict | None = None,
	ignore_prepared_report: bool | int = False,
	in_background: bool | int = False,
) -> None:
	"""Run the report on the server and return it as a PDF, or email a link to it when built in the background.

	`columns` are the fieldnames to print in order, `visible_idx` the row indices to print in order.
	"""
	if print_format and frappe.db.get_value("Print Format", print_format, "report") != report_name:
		frappe.throw(
			_("Print Format {0} does not belong to report {1}").format(
				frappe.bold(print_format), frappe.bold(_(report_name))
			),
			title=_("Invalid Print Format"),
		)
	ref_doctype = frappe.get_cached_value("Report", report_name, "ref_doctype")
	if not frappe.has_permission(ref_doctype, "print"):
		frappe.throw(
			_("You don't have permission to print: {0}").format(_(ref_doctype)),
			frappe.PermissionError,
		)

	if cint(in_background):
		user_email = frappe.get_cached_value("User", frappe.session.user, "email")
		frappe.enqueue(
			_download_report_pdf,
			report_name=report_name,
			filters=filters,
			orientation=orientation,
			print_format=print_format,
			letterhead=letterhead,
			no_letterhead=no_letterhead,
			columns=columns,
			visible_idx=visible_idx,
			custom_columns=custom_columns,
			applied_filters=applied_filters,
			ignore_prepared_report=ignore_prepared_report,
			user_email=user_email,
			queue="long",
		)
		frappe.msgprint(
			_(
				"Your report is being generated in the background. You will receive an email on {0} with a download link once it is ready."
			).format(user_email)
		)
		return

	return _download_report_pdf(
		report_name,
		filters,
		orientation,
		print_format,
		letterhead,
		no_letterhead,
		columns,
		visible_idx,
		custom_columns,
		applied_filters,
		ignore_prepared_report,
	)


def _download_report_pdf(
	report_name: str,
	filters: str | dict | None = None,
	orientation: str = "Landscape",
	print_format: str | None = None,
	letterhead: str | None = None,
	no_letterhead: bool | int = 0,
	columns: str | list[str] | None = None,
	visible_idx: str | list[int] | None = None,
	custom_columns: str | list[dict] | None = None,
	applied_filters: str | dict | None = None,
	ignore_prepared_report: bool | int = False,
	user_email: str | None = None,
) -> None:
	from frappe.model import numeric_fieldtypes
	from frappe.www.printview import get_print_style

	filters = frappe.parse_json(filters) or {}
	visible_idx = frappe.parse_json(visible_idx) or []
	ref_doctype = frappe.get_cached_value("Report", report_name, "ref_doctype")

	data = frappe._dict(
		run(
			report_name,
			filters,
			ignore_prepared_report=ignore_prepared_report,
			custom_columns=frappe.parse_json(custom_columns),
			are_default_filters=False,
		)
	)
	if not data.columns:
		frappe.throw(_("No data to export"), title=_("No Data"))
	make_access_log(report_name=report_name, filters=filters, file_type="PDF", method="Print")

	report_columns = [get_column_as_dict(column) for column in data.columns]
	masked_fields = {field.fieldname for field in frappe.get_meta(ref_doctype).get_masked_fields()}
	for column in report_columns:
		if column.fieldname in masked_fields:
			column.update(fieldtype="Data", options=None)
	total_row = data.result.pop() if cint(data.add_total_row) and data.result else None
	rows = [frappe._dict(row) for row in normalize_result(data.result or [], report_columns)]

	if visible_idx:
		numbered_rows = [(index + 1, rows[index]) for index in visible_idx if 0 <= index < len(rows)]
		if total_row:
			total_row = numbered_rows and add_total_row([row for _, row in numbered_rows], report_columns)[-1]
	else:
		numbered_rows = list(enumerate(rows, start=1))

	total_row_doc = None
	if total_row:
		fieldnames = [column.fieldname for column in report_columns]
		total_row_doc = frappe._dict(zip(fieldnames, total_row, strict=False), is_total_row=True)
		numbered_rows.append((None, total_row_doc))

	if print_format:
		rendered = render_report_jinja(
			print_format,
			data=[row for _, row in numbered_rows],
			columns=report_columns,
			filters=filters,
			letterhead=letterhead,
			no_letterhead=no_letterhead,
		)
		content, letter_head = rendered["body"], rendered["letter_head"]
		printed_columns = report_columns
	else:
		system_time_zone = ZoneInfo(get_system_timezone())
		user_time_zone = ZoneInfo(
			frappe.get_cached_value("User", frappe.session.user, "time_zone") or get_system_timezone()
		)
		first_row = numbered_rows[0][1] if numbered_rows else None
		report_formatter = get_report_doc(report_name).get_formatter_from_module()

		def format_value(value, column, row):
			# frappe.format caches a field's currency per (doctype, name); totals use the first row's
			doc = frappe._dict(first_row if row is total_row_doc else row, doctype=report_name, name=id(row))
			# reports put labels and placeholders in typed columns, e.g. "Opening" in a date column
			try:
				if column.fieldtype == "Datetime":
					# the desk shows datetimes in the user's time zone
					value = (
						get_datetime(value)
						.replace(tzinfo=system_time_zone)
						.astimezone(user_time_zone)
						.replace(tzinfo=None)
					)
				return frappe.format(value, column, doc)
			except (frappe.ValidationError, ValueError, TypeError):
				return value

		columns = frappe.parse_json(columns)
		printed_columns = (
			[column for fieldname in columns for column in report_columns if column.fieldname == fieldname]
			if columns
			else [column for column in report_columns if not column.hidden]
		)
		letter_head = (
			None
			if cint(no_letterhead)
			else render_letterhead_for_print(
				letterhead,
				filters | {"company": filters.get("company") or frappe.defaults.get_user_default("company")},
			)
		)
		content = frappe.get_template("templates/print_formats/report_print_grid.html").render(
			{
				"title": report_name,
				"applied_filters": {
					label: format_filter_value(value)
					for label, value in (frappe.parse_json(applied_filters) or {}).items()
				},
				"columns": printed_columns,
				"rows": numbered_rows,
				"format_value": (
					lambda value, column, row: report_formatter(value, column, row, format_value)
				)
				if report_formatter
				else format_value,
				"link_titles": get_report_link_titles(printed_columns, [row for _, row in numbered_rows]),
				"rows_per_table": REPORT_PDF_ROWS_PER_TABLE,
				"numeric_fieldtypes": numeric_fieldtypes,
			},
		)

	print_settings = frappe.get_single("Print Settings")
	html = frappe.get_template("templates/print_formats/report_print_template.html").render(
		{
			"title": _(report_name),
			"lang": frappe.local.lang,
			"landscape": orientation == "Landscape",
			"print_css": get_print_style(print_settings.print_style or "Redesign", for_legacy=True),
			"use_smaller_font": len(printed_columns) > 20
			and (not print_format or frappe.get_cached_value("Report", report_name, "is_standard") != "Yes"),
			"letter_head": letter_head,
			"repeat_header_footer": print_settings.repeat_header_footer,
			"content": content,
		},
	)

	pdf = get_pdf(
		html,
		{"orientation": orientation, "block-external-requests": True, "shrink-to-fit": True},
		pdf_generator=resolve_pdf_generator(
			print_format and frappe.get_cached_doc("Print Format", print_format)
		),
	)
	if user_email:
		send_report_email(user_email, report_name, "pdf", pdf, attached_to_name=report_name)
	else:
		frappe.local.response.filename = f"{report_name}.pdf"
		frappe.local.response.filecontent = pdf
		frappe.local.response.type = "pdf"


@frappe.whitelist(methods=["POST"])
def print_by_server(
	doctype: str,
	name: str | int,
	printer_setting: str,
	print_format: str | None = None,
	doc: Document | None = None,
	no_letterhead: bool | int = 0,
	file_path: str | None = None,  # backward compatibility
	style: str | None = None,
	settings: str | None = None,
	letterhead: str | None = None,
):
	print_settings = frappe.get_doc("Network Printer Settings", printer_setting)
	try:
		import cups
	except ImportError:
		frappe.throw(_("You need to install pycups to use this feature!"))

	file_path = None
	try:
		cups.setServer(print_settings.server_ip)
		cups.setPort(print_settings.port)
		conn = cups.Connection()

		from pypdf import PdfWriter

		from frappe.printing.doctype.stored_print.stored_print import print_stored_pdf

		stored_pdf = not doc and print_stored_pdf(
			doctype,
			name,
			print_format,
			no_letterhead=no_letterhead,
			letterhead=letterhead,
			style=style,
			settings=settings,
		)
		output = PdfWriter()
		if not stored_pdf:
			output = frappe.get_print(
				doctype,
				name,
				print_format,
				style=style,
				doc=doc,
				no_letterhead=no_letterhead,
				letterhead=letterhead,
				as_pdf=True,
				output=output,
				settings=settings,
			)
		with tempfile.NamedTemporaryFile(prefix="frappe-pdf-", suffix=".pdf", delete=False) as f:
			file_path = f.name
			if stored_pdf:
				f.write(stored_pdf)
			else:
				output.write(f)
		conn.printFile(print_settings.printer_name, file_path, name, {})
	except cups.IPPError:
		frappe.throw(_("Printing failed"))
	finally:
		if file_path:
			os.remove(file_path)
