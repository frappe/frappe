import http
import os
import tempfile
import uuid
from functools import partial
from io import BytesIO
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.cache_manager import get_doctype_map
from frappe.core.doctype.access_log.access_log import make_access_log
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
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
from frappe.utils import cint, get_datetime, get_link_to_form, get_system_timezone
from frappe.utils.jinja import render_template
from frappe.utils.pdf import PDF_ENCRYPTION_ALGORITHM, get_pdf
from frappe.utils.print_utils import resolve_pdf_generator

no_cache = 1

base_template_path = "www/printview.html"

from frappe.www.printview import validate_print_permission

MULTI_PDF_ASYNC_RATE_LIMIT = 10
MULTI_PDF_ASYNC_RATE_WINDOW = 60
PRINTED_PDF_FOLDER = "Home/Attachments/Printed PDFs"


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


@frappe.whitelist()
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


@frappe.whitelist()
def download_multi_pdf_async(
	doctype: str | dict[str, list[str]],
	name: str | list[str],
	format: str | None = None,
	no_letterhead: bool = False,
	letterhead: str | None = None,
	options: str | None = None,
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

	def print_into_writer(print_doctype, print_name):
		"""Route one document into the shared writer — builder formats through the
		generator (which dispatches Typst), everything else through get_print."""
		with print_language(get_document_print_language(print_doctype, print_name, format) or language):
			from frappe.printing.doctype.print_format.classic_converter import (
				get_default_print_format,
				uses_beta_renderer,
			)
			from frappe.utils.print_utils import (
				_print_format_doc_or_none,
				_run_print_pdf_hooks,
				resolve_pdf_generator,
			)
			from frappe.www.printview import set_link_titles, validate_print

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
					pdf_options=classic_page_options(options),
				)

			from pypdf import PdfReader

			from frappe.utils.pdf_generator.pdf_merge import PDFTransformer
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
				settings=page_settings(options),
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
			reader = PdfReader(BytesIO(pdf))
			first_new_page = len(pdf_writer.pages)
			pdf_writer.append_pages_from_reader(reader)
			PDFTransformer.resolve_internal_links(pdf_writer, reader, first_new_page)
			return pdf_writer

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
				pdf_writer.add_outline_item(str(ss), first_page)
			except frappe.PermissionError as e:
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
					pdf_writer.add_outline_item(str(doc_name), first_page)
				except frappe.PermissionError as e:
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

	with BytesIO() as merged_pdf:
		if password := (options or {}).get("password"):
			pdf_writer.encrypt(password, algorithm=PDF_ENCRYPTION_ALGORITHM)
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
	doc = doc or frappe.get_doc(doctype, name)
	validate_print_permission(doc)

	with print_language(language):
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

	file_name = _get_printed_pdf_name(doc, format_name)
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
		file = _insert_printed_pdf(doc, file_name, pdf_file, folder=PRINTED_PDF_FOLDER)

	return {"file_name": file.file_name, "file_url": file.file_url, "kept_previous": kept_previous}


def _get_printed_pdf_name(doc: Document, format_name: str) -> str:
	from frappe.core.doctype.file.utils import get_safe_file_name

	return get_safe_file_name(f"{doc.name} - {format_name}.pdf")


def _insert_printed_pdf(
	doc: Document,
	file_name: str,
	content: bytes,
	folder: str | None = None,
	ignore_permissions: bool = False,
) -> Document:
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"content": content,
			"attached_to_doctype": doc.doctype,
			"attached_to_name": doc.name,
			"folder": folder,
			"is_private": 1,
		}
	).insert(ignore_permissions=ignore_permissions)
	if file.file_name != file_name:
		file.db_set("file_name", file_name)
	return file


def attach_pdf_on_submit(doc: Document, method: str | None = None):
	flags = frappe.local.flags
	if flags.in_import or flags.in_patch or flags.in_install or flags.in_migrate:
		return
	for print_format in _get_formats_to_attach(doc.doctype):
		frappe.db.after_commit.add(
			partial(
				_enqueue_submitted_pdf,
				doc.doctype,
				doc.name,
				print_format,
				frappe.session.user,
				job_id=f"attach_pdf_on_submit::{doc.doctype}::{doc.name}::{doc.creation}::{print_format}",
			)
		)


def _get_formats_to_attach(doctype: str) -> list[str]:
	# the column is missing between a deploy and its migrate
	if not frappe.get_meta("Print Format").has_field("attach_pdf_on_submit"):
		return []
	formats = get_doctype_map(
		"Print Format",
		doctype,
		filters={"doc_type": doctype, "attach_pdf_on_submit": 1, "disabled": 0},
	)
	return [row.name for row in formats]


def _enqueue_submitted_pdf(doctype: str, name: str | int, print_format: str, submitted_by: str, job_id: str):
	messages = len(frappe.local.message_log)
	try:
		frappe.enqueue(
			_attach_submitted_pdf,
			queue="long",
			job_id=job_id,
			deduplicate=True,
			doctype=doctype,
			name=name,
			print_format=print_format,
			submitted_by=submitted_by,
		)
	except frappe.QueueOverloaded:
		_report_unattached_pdf(doctype, name, print_format, submitted_by, defer_insert=True)
	finally:
		# the document is already submitted, so the queue's error must not reach the user
		del frappe.local.message_log[messages:]


def _attach_submitted_pdf(doctype: str, name: str | int, print_format: str, submitted_by: str):
	try:
		doc = frappe.get_doc(doctype, name)
	except frappe.DoesNotExistError:
		frappe.log_error(
			title="PDF not attached on submit",
			message=f"{doctype} {name} was renamed or deleted before its PDF was attached.",
		)
		return
	if not doc.docstatus.is_submitted():
		return
	if print_format not in _get_formats_to_attach(doctype):
		_report_unattached_pdf(
			doctype,
			name,
			print_format,
			submitted_by,
			message=f"{print_format} was renamed, deleted, disabled or no longer attaches its PDF on submit.",
		)
		return

	session_user = frappe.session.user
	frappe.set_user(submitted_by)  # nosemgrep: frappe-setuser
	try:
		content = _print_submitted_pdf(doc, print_format)
		_insert_printed_pdf(doc, _get_printed_pdf_name(doc, print_format), content, ignore_permissions=True)
	except (frappe.QueryDeadlockError, frappe.QueryTimeoutError, frappe.RetryBackgroundJobError):
		raise
	except Exception:
		frappe.db.rollback()
		_report_unattached_pdf(doctype, name, print_format, submitted_by)
	finally:
		frappe.set_user(session_user)  # nosemgrep: frappe-setuser


def _print_submitted_pdf(doc: Document, print_format: str) -> bytes:
	from frappe.translate import get_user_lang

	language = get_document_print_language(doc.doctype, doc.name, print_format) or get_user_lang()
	frappe.local.flags.ignore_print_permissions = True
	try:
		with print_language(language):
			return frappe.get_print(doc.doctype, doc.name, print_format, doc=doc, as_pdf=True)
	finally:
		frappe.local.flags.ignore_print_permissions = False


def _report_unattached_pdf(
	doctype: str,
	name: str | int,
	print_format: str,
	submitted_by: str,
	message: str | None = None,
	defer_insert: bool = False,
):
	frappe.log_error(
		title="PDF not attached on submit",
		message=message,
		reference_doctype=doctype,
		reference_name=name,
		defer_insert=defer_insert,
	)
	enqueue_create_notification(
		[submitted_by],
		{
			"type": "Alert",
			"document_type": doctype,
			"document_name": name,
			"subject": _("The PDF of {0} {1} could not be attached with {2}").format(
				_(doctype), frappe.bold(str(name)), frappe.bold(print_format)
			),
		},
	)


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


@frappe.whitelist()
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


@frappe.whitelist()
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


@frappe.whitelist()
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


@frappe.whitelist()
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

		output = PdfWriter()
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
			output.write(f)
		conn.printFile(print_settings.printer_name, file_path, name, {})
	except cups.IPPError:
		frappe.throw(_("Printing failed"))
	finally:
		if file_path:
			os.remove(file_path)
