import http
import json
import os
import tempfile
import uuid
from io import BytesIO
from typing import Literal
from urllib.parse import urlparse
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
	normalize_result,
	run,
)
from frappe.model.document import Document
from frappe.translate import print_language
from frappe.utils import cint, get_datetime, get_link_to_form, get_system_timezone
from frappe.utils.jinja import render_template
<<<<<<< HEAD
from frappe.utils.pdf import get_pdf
=======
from frappe.utils.pdf import PDF_ENCRYPTION_ALGORITHM, get_pdf
from frappe.utils.print_utils import resolve_pdf_generator
>>>>>>> 1b4d168 (fix(security): encrypt PDFs with AES-256 and raise PBKDF2 rounds to 600k)

no_cache = 1

base_template_path = "www/printview.html"
standard_format = "templates/print_formats/standard.html"

from frappe.www.printview import validate_print_permission

MULTI_PDF_ASYNC_RATE_LIMIT = 10
MULTI_PDF_ASYNC_RATE_WINDOW = 60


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
	# nosemgrep: frappe-semgrep-rules.rules.frappe-cache-breaks-multitenancy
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
	pdf_options = dict(pdf_options or {})
	for option in ("page-height", "page-width"):
		if isinstance(pdf_options.get(option), int | float):
			pdf_options[option] = f"{pdf_options[option]}mm"
			pdf_options["page-size"] = "Custom"
	return pdf_options


def publish_failure(task_id, error):
	if task_id:
		frappe.publish_realtime(
			f"task_complete:{task_id}",
			message={
				"error": str(error) or _("You are not permitted to print one of the selected documents")
			},
			user=frappe.session.user,
		)


def _download_multi_pdf(
	doctype: str | dict[str, list[str]],
	name: str | list[str],
	format: str | None = None,
	no_letterhead: bool = False,
	letterhead: str | None = None,
	options: str | None = None,
	task_id: str | None = None,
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

	if isinstance(options, str):
		options = json.loads(options)

	format_language = format and frappe.db.get_value("Print Format", format, "default_print_language")

	def print_into_writer(print_doctype, print_name):
		with print_language(format_language):
			return _print_into_writer(print_doctype, print_name)

	def _print_into_writer(print_doctype, print_name):
		from frappe.utils.print_utils import (
			_print_format_doc_or_none,
			_run_print_pdf_hooks,
			renders_through_generator,
		)

		pf_doc = _print_format_doc_or_none(format, print_doctype if format else None)
		if not renders_through_generator(pf_doc):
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

		from frappe.printing.doctype.print_format.classic_converter import uses_legacy_weasyprint
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.www.printview import set_link_titles, validate_print

		doc = frappe.get_doc(print_doctype, print_name)
		validate_print(doc)
		_run_print_pdf_hooks(print_doctype, print_name, format)
		if uses_legacy_weasyprint(pf_doc):
			from frappe.utils.weasyprint import legacy_generator

			pdf = legacy_generator(pf_doc, doc, letterhead).render_pdf()
		else:
			set_link_titles(doc)
			generator = PrintFormatGenerator(
				pf_doc, doc, letterhead, no_letterhead=no_letterhead, settings=page_settings(options)
			)
			pdf = generator.render_pdf()
		make_access_log(
			doctype=doc.doctype,
			document=doc.name,
			file_type="PDF",
			method="Print",
			page=f"Print Format: {pf_doc.name}",
		)
		for page in PdfReader(BytesIO(pdf)).pages:
			pdf_writer.add_page(page)
		return pdf_writer

	if not isinstance(doctype, dict):
		result = json.loads(name)
		total_docs = len(result)
		filename = f"{doctype}_"

		# Concatenating pdf files
		for idx, ss in enumerate(result):
			try:
				first_page = len(pdf_writer.pages)
				pdf_writer = print_into_writer(doctype, ss)
				pdf_writer.add_outline_item(str(ss), first_page)
			except frappe.PermissionError as e:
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
		for doctype_name in doctype:
			filename += f"{doctype_name}_"
			for doc_name in doctype[doctype_name]:
				try:
					first_page = len(pdf_writer.pages)
					pdf_writer = print_into_writer(doctype_name, doc_name)
					pdf_writer.add_outline_item(str(doc_name), first_page)
				except frappe.PermissionError as e:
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

	if password := (options or {}).get("password"):
		pdf_writer.encrypt(password)

	with BytesIO() as merged_pdf:
<<<<<<< HEAD
=======
		if password := (options or {}).get("password"):
			pdf_writer.encrypt(password, algorithm=PDF_ENCRYPTION_ALGORITHM)
>>>>>>> 1b4d168 (fix(security): encrypt PDFs with AES-256 and raise PBKDF2 rounds to 600k)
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

	if failed:
		frappe.msgprint(
			failed,
			as_list=True,
			indicator="red",
			realtime=True,
			title=_("Failed to print {0} documents").format(len(failed)),
		)


from frappe.deprecation_dumpster import read_multi_pdf


# nosemgrep: frappe-semgrep-rules.rules.security.guest-whitelisted-method
@frappe.whitelist(allow_guest=True)
@frappe.concurrent_limit()
def download_pdf(
	doctype: str,
	name: str,
	format: str | None = None,
	doc: Document | None = None,
	no_letterhead: bool | int = 0,
	language: str | None = None,
	letterhead: str | None = None,
	pdf_generator: Literal["wkhtmltopdf", "chrome", "PlutoPrint", "Typst", "WeasyPrint"] | None = None,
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


@frappe.whitelist()
@frappe.concurrent_limit()
def report_to_pdf(html: str, orientation: str = "Landscape"):
	make_access_log(file_type="PDF", method="PDF", page=html)
	frappe.local.response.filename = "report.pdf"
	frappe.local.response.filecontent = get_pdf(
		html,
		{
			"orientation": orientation,
			"proxy": "http://0.0.0.0:0",
			"bypass-proxy-for": _pdf_bypass_proxy_hosts(),
			"load-error-handling": "ignore",
		},
		smart_shrinking=True,
	)
	frappe.local.response.type = "pdf"


def _pdf_bypass_proxy_hosts() -> list[str]:
	"""Hosts wkhtmltopdf is allowed to fetch from while rendering a report PDF.

	The report HTML is built client-side and posted back, so its asset URLs are
	absolute against whichever domain the user is browsing. wkhtmltopdf is pinned
	to a dead proxy and only bypasses it for these hosts, so a site reached via a
	secondary domain would otherwise fail every asset fetch with UnknownNetworkError.

	Always allows the canonical host. Additional hosts (e.g. a site's alternate
	domains) can be allowed via the `domains` site config key. The bypass list is
	limited to these, so genuinely external resources stay blocked.
	"""
	hosts = {_hostname(frappe.utils.get_url(allow_header_override=False))}
	hosts.update(
		_hostname(domain["domain"] if isinstance(domain, dict) else domain)
		for domain in (frappe.conf.domains or [])
	)
	hosts.discard(None)
	return sorted(hosts)


def _hostname(value: str) -> str | None:
	"""Bare hostname for a `--bypass-proxy-for` entry.

	wkhtmltopdf wants a bare host, but config values may arrive as a full URL,
	with a scheme, or with a port (e.g. "https://a.com", "a.com:443"). urlparse
	only finds the host in the netloc, so give bare values one before parsing —
	otherwise an un-normalized entry silently fails the bypass for that domain.
	"""
	if "://" not in value:
		value = "//" + value
	return urlparse(value).hostname


@frappe.whitelist()
def render_letterhead_for_print(letterhead: str | None = None, doc: dict | str | None = None) -> dict:
	"""Render letterhead HTML (header/footer) with Jinja for report printing."""

	if not frappe.has_permission("Letter Head", "read"):
		return {}

	if isinstance(doc, str):
		try:
			doc = json.loads(doc)
		except Exception:
			doc = {}

	letter_head = frappe._dict(
		frappe.db.get_value(
			"Letter Head",
			letterhead or {"is_default": 1},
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
) -> None:
	"""Run the report on the server and return it as a PDF.

	`columns` are the fieldnames to print in order, `visible_idx` the row indices to print in order.
	"""
	from frappe.model import numeric_fieldtypes
	from frappe.www.printview import get_print_style

	filters = frappe.parse_json(filters) or {}
	visible_idx = frappe.parse_json(visible_idx) or []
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
	rows = normalize_result(data.result or [], report_columns)

	if visible_idx:
		numbered_rows = [(index + 1, rows[index]) for index in visible_idx if 0 <= index < len(rows)]
		if total_row:
			total_row = numbered_rows and add_total_row([row for _, row in numbered_rows], report_columns)[-1]
	else:
		numbered_rows = list(enumerate(rows, start=1))

	if total_row:
		fieldnames = [column.fieldname for column in report_columns]
		numbered_rows.append(
			(None, frappe._dict(zip(fieldnames, total_row, strict=False), is_total_row=True))
		)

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

		def format_value(value, column, row):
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
				return frappe.format(value, column, row)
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
				"first_row": numbered_rows[0][1] if numbered_rows else None,
				"row_doc": frappe._dict,
				"format_value": format_value,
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

	frappe.local.response.filename = f"{report_name}.pdf"
	frappe.local.response.filecontent = get_pdf(
		html,
		{
			"orientation": orientation,
			"proxy": "http://0.0.0.0:0",
			"bypass-proxy-for": _pdf_bypass_proxy_hosts(),
			"load-error-handling": "ignore",
		},
		smart_shrinking=True,
	)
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
