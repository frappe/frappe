# Copyright (c) 2019, Frappe Technologies and contributors
# License: MIT. See LICENSE

import os
from typing import Any

from rq.command import send_stop_job_command
from rq.exceptions import InvalidJobOperation, NoSuchJobError
from rq.timeouts import JobTimeoutException

import frappe
from frappe import _
from frappe.client import count as count_documents
from frappe.core.doctype.data_import.exporter import Exporter, get_export_filters
from frappe.core.doctype.data_import.importer import UPSERT, Importer
from frappe.core.doctype.file.utils import find_file_by_url
from frappe.model import CORE_DOCTYPES
from frappe.model.document import Document
from frappe.model.utils.user_settings import get_user_settings
from frappe.modules.import_file import import_file_by_path
from frappe.utils import cint, cstr
from frappe.utils.background_jobs import enqueue, get_redis_conn, is_job_enqueued
from frappe.utils.csvutils import validate_google_sheets_url

BLOCKED_DOCTYPES = CORE_DOCTYPES - {"User", "Role", "Print Format"}


def _value_mapping_state(doc) -> list[tuple[str, str, str, str]]:
	"""Sorted mapping tuples used to detect whether Fix Issues targets changed."""
	return sorted(
		(
			row.fieldname or "",
			row.parent_field or "",
			row.source_value or "",
			(row.target_value or "").strip(),
		)
		for row in (doc.get("value_mappings") or [])
	)


def _import_source_fingerprint(doc) -> str:
	"""Parse inputs; when these change, saved template warnings are stale."""
	return "|".join(
		[
			cstr(doc.import_file),
			cstr(doc.google_sheets_url),
			cstr(cint(doc.use_csv_sniffer)),
			cstr(cint(doc.custom_delimiters)),
			cstr(doc.delimiter_options),
			cstr(doc.template_options),
		]
	)


class DataImport(Document):
	_DOCTYPE_NAME = "Data Import"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.core.doctype.data_import_skipped_row.data_import_skipped_row import DataImportSkippedRow
		from frappe.core.doctype.data_import_value_mapping.data_import_value_mapping import (
			DataImportValueMapping,
		)
		from frappe.types import DF

		custom_delimiters: DF.Check
		delimiter_options: DF.Data | None
		google_sheets_url: DF.Data | None
		import_file: DF.Attach | None
		import_type: DF.Literal["Insert New Records", "Update Existing Records", "Insert or Update Records"]
		mute_emails: DF.Check
		payload_count: DF.Int
		reference_doctype: DF.Link
		skipped_rows: DF.Table[DataImportSkippedRow]
		status: DF.Literal["Pending", "In Progress", "Success", "Partial Success", "Error", "Timed Out"]
		submit_after_import: DF.Check
		template_options: DF.Code | None
		template_warnings: DF.Code | None
		tree_parent_overrides: DF.Code | None
		use_csv_sniffer: DF.Check
		value_mappings: DF.Table[DataImportValueMapping]
	# end: auto-generated types

	def validate(self):
		doc_before_save = self.get_doc_before_save()
		if (
			not (self.import_file or self.google_sheets_url)
			or (doc_before_save and doc_before_save.import_file != self.import_file)
			or (doc_before_save and doc_before_save.google_sheets_url != self.google_sheets_url)
		):
			self.template_options = ""
			self.template_warnings = ""
			self.value_mappings = []
			self.skipped_rows = []
			# Tree overrides are keyed by sheet row number, so a new file invalidates them.
			self.tree_parent_overrides = ""

		# Overrides belong to one DocType's tree.
		if doc_before_save and doc_before_save.reference_doctype != self.reference_doctype:
			self.tree_parent_overrides = ""

		self.clear_stale_template_warnings(doc_before_save)
		self.set_delimiters_flag()
		self.validate_doctype()
		self.validate_google_sheets_url()
		importer = self.get_importer() if (self.import_file or self.google_sheets_url) else None
		if importer:
			self.set_payload_count(importer)
			self.warn_if_no_column_matches(importer)
			# The same URL can serve new content; changed mappings mean the warnings are stale.
			mappings_before_sync = _value_mapping_state(self)
			self.sync_value_mappings_from_import(importer)
			if self.template_warnings and _value_mapping_state(self) != mappings_before_sync:
				self.template_warnings = ""
		else:
			self.set_payload_count()

	def warn_if_no_column_matches(self, importer: Importer) -> None:
		"""A file with no column for the record itself still saves, so its columns can be mapped next."""
		if self.reference_doctype in (doctype for doctype, table_df in importer.import_file.header.doctypes):
			return
		frappe.msgprint(
			_(
				"None of the columns in your file match {0}. Check that it is the right file; if it is, map its columns to {0} fields in the next step."
			).format(_(self.reference_doctype)),
			alert=True,
			indicator="orange",
		)

	def clear_stale_template_warnings(self, doc_before_save) -> None:
		"""Clear saved warnings once the file or mappings change, or the wizard stays on Fix Issues."""
		if not self.template_warnings or not doc_before_save:
			return

		if _import_source_fingerprint(self) != _import_source_fingerprint(doc_before_save):
			self.template_warnings = ""
			return

		# skipped_rows-only edits keep the warnings, so Undo Skip stays available.
		if _value_mapping_state(self) != _value_mapping_state(doc_before_save):
			self.template_warnings = ""

	def sync_value_mappings_from_import(self, importer: Importer | None = None) -> bool:
		"""Parse the import file and populate invalid Link/Select values in the child table."""
		if not (self.import_file or self.google_sheets_url):
			return False

		from frappe.core.doctype.data_import.value_mapping import sync_value_mappings

		if importer is None:
			importer = self.get_importer()
		return sync_value_mappings(self, importer.import_file)

	def set_delimiters_flag(self):
		if not (self.import_file or self.google_sheets_url):
			return

		if self.custom_delimiters and self.delimiter_options:
			frappe.flags.delimiter_options = self.delimiter_options
		elif self.use_csv_sniffer:
			frappe.flags.delimiter_options = self.delimiter_options or ",;\t|"
		else:
			frappe.flags.delimiter_options = None

	def validate_doctype(self):
		if self.reference_doctype in BLOCKED_DOCTYPES:
			frappe.throw(_("Importing {0} is not allowed.").format(self.reference_doctype))

		meta = frappe.get_meta(self.reference_doctype)
		if not cint(meta.allow_import):
			frappe.throw(
				_("Data Import is not allowed for {0}. Enable 'Allow Import' in DocType settings.").format(
					self.reference_doctype
				)
			)

		if not frappe.has_permission(self.reference_doctype, "import"):
			frappe.throw(
				_("You do not have import permission for {0}").format(self.reference_doctype),
				frappe.PermissionError,
			)

	def validate_google_sheets_url(self):
		if not self.google_sheets_url:
			return
		validate_google_sheets_url(self.google_sheets_url)

	def set_payload_count(self, importer: Importer | None = None):
		if self.import_file:
			if importer is None:
				importer = self.get_importer()
			payloads = importer.import_file.get_payloads_for_import()
			self.payload_count = len(payloads)

	@frappe.whitelist(methods=["GET", "POST"])
	def get_preview_from_template(self, import_file: str | None = None, google_sheets_url: str | None = None):
		if import_file:
			self.import_file = import_file

		if google_sheets_url:
			self.google_sheets_url = google_sheets_url

		if not (self.import_file or self.google_sheets_url):
			return

		self.set_delimiters_flag()
		return self.get_importer().get_data_for_import_preview()

	def start_import(self):
		from frappe.utils.scheduler import is_scheduler_inactive

		run_now = frappe.in_test or frappe.conf.developer_mode
		if is_scheduler_inactive() and not run_now:
			frappe.throw(_("Scheduler is inactive. Cannot import data."), title=_("Scheduler Inactive"))

		job_id = f"data_import||{self.name}"

		if not is_job_enqueued(job_id):
			enqueue(
				start_import,
				queue="default",
				timeout=10000,
				event="data_import",
				job_id=job_id,
				data_import=self.name,
				now=run_now,
			)
			return True

		return False

	def export_errored_rows(self):
		return self.get_importer().export_errored_rows()

	def export_skipped_rows(self):
		return self.get_importer().export_skipped_rows()

	def download_import_log(self):
		return self.get_importer().export_import_log()

	def get_importer(self):
		# the importer reads google_sheets_url first, and also looks it up as a File url
		if self.google_sheets_url:
			validate_google_sheets_url(self.google_sheets_url)
		elif self.import_file and not find_file_by_url(self.import_file):
			frappe.throw(_("You are not permitted to access this file."), frappe.PermissionError)

		return Importer(self.reference_doctype, data_import=self, use_sniffer=self.use_csv_sniffer)

	def on_trash(self):
		frappe.db.delete("Data Import Log", {"data_import": self.name})


@frappe.whitelist(methods=["GET", "POST"])
def get_preview_from_template(
	data_import: str, import_file: str | None = None, google_sheets_url: str | None = None
):
	di: DataImport = frappe.read_doc("Data Import", data_import)
	return di.get_preview_from_template(import_file, google_sheets_url)


@frappe.whitelist(methods=["POST"])
def form_start_import(data_import: str):
	di: DataImport = frappe.get_doc("Data Import", data_import)
	di.check_permission("write")
	return di.start_import()


@frappe.whitelist(methods=["POST"])
def stop_data_import(doc_name: str):
	"""Stop a running Data Import job."""
	data_import = frappe.get_doc("Data Import", doc_name)
	data_import.check_permission("write")

	rq_job_id = f"{frappe.local.site}||data_import||{doc_name}"
	job_id = rq_job_id.replace(":", "|")  # patching the change in job id format (for timestamp part)
	job_was_running = True
	try:
		send_stop_job_command(connection=get_redis_conn(), job_id=job_id)
	except (InvalidJobOperation, NoSuchJobError):
		# The job already finished or the worker died, so there is nothing to stop.
		job_was_running = False

	# A killed worker may never write a status; only In Progress is ours to overwrite.
	frappe.db.set_value(
		"Data Import",
		{"name": data_import.name, "status": "In Progress"},
		{"status": "Error"},
	)

	frappe.publish_realtime(
		"data_import_refresh",
		{"data_import": data_import.name},
		doctype="Data Import",
		docname=data_import.name,
		after_commit=True,
	)

	if not job_was_running:
		return {"status": "not_running", "message": _("Job was not running; status updated.")}
	return {"status": "success", "message": _("Job stopped successfully")}


def start_import(data_import):
	"""This method runs in background job"""
	data_import = frappe.get_doc("Data Import", data_import)
	# Apply same delimiter/sniffer settings as preview so CSV is parsed correctly (e.g. EU ";" delimiter)
	data_import.set_delimiters_flag()
	i = None
	try:
		i = data_import.get_importer()
		i.import_data()
	except JobTimeoutException:
		frappe.db.rollback()
		data_import.db_set("status", "Timed Out")
	except Exception:
		frappe.db.rollback()
		data_import.db_set("status", "Error")
		data_import.log_error("Data import failed")
		try:
			frappe.logger("data_import").error(f"Data import {data_import.name} failed", exc_info=True)
		except Exception:
			pass
	finally:
		frappe.flags.in_import = False

	# A blocked run already sent `data_import_blocked`; a refresh too would reload twice.
	if not (i and i.blocked_by_warnings):
		# After the commit, so a reload reads the final status and not In Progress.
		frappe.publish_realtime(
			"data_import_refresh",
			{"data_import": data_import.name},
			doctype="Data Import",
			docname=data_import.name,
			after_commit=True,
		)

		# list_update is muted while in_import, so send one for the list once the import ends.
		if data_import.reference_doctype and data_import.status in ("Success", "Partial Success"):
			data = {"doctype": data_import.reference_doctype, "name": None, "user": frappe.session.user}
			frappe.publish_realtime("list_update", data, after_commit=True)  # nosemgrep


@frappe.whitelist(methods=["GET", "POST"])
def get_import_fields(doctype: str):
	"""The provider's ``get_import_fields`` schema for the field picker, or None to use meta."""
	if not doctype:
		return None
	frappe.has_permission(doctype, "read", throw=True)
	from frappe.core.doctype.data_import.import_provider import get_import_provider

	provider = get_import_provider(doctype)
	return provider.get_import_fields() if provider else None


@frappe.whitelist(methods=["GET", "POST"])
def download_template(
	doctype: str,
	export_fields: str | dict[str, list[str]] | None = None,
	export_records: str | None = None,
	export_filters: str | dict[str, Any] | list[list[Any]] | None = None,
	file_type: str = "CSV",
):
	"""
	Download template from Exporter
	        :param doctype: Document Type
	        :param export_fields=None: Fields to export as dict {'Sales Invoice': ['name', 'customer'], 'Sales Invoice Item': ['item_code']}
	        :param export_records=None: One of 'all', 'by_filter', 'blank_template'
	        :param export_filters: Filter dict
	        :param file_type: File type to export into
	"""
	frappe.has_permission(doctype, "read", throw=True)

	export_fields = frappe.parse_json(export_fields)
	export_filters = frappe.parse_json(export_filters)
	export_data = export_records != "blank_template"

	list_settings = frappe.parse_json(get_user_settings(doctype)).get("List", {})
	sort_by = list_settings.get("sort_by")
	sort_order = list_settings.get("sort_order")

	if sort_by and not frappe.get_meta(doctype).get_field(sort_by):
		sort_by = None

	if sort_order and sort_order.upper() not in ("ASC", "DESC"):
		sort_order = None

	order_by = f"{sort_by} {sort_order}" if sort_by and sort_order else None

	e = Exporter(
		doctype,
		export_fields=export_fields,
		export_data=export_data,
		export_filters=export_filters,
		file_type=file_type,
		export_page_length=5 if export_records == "5_records" else None,
		order_by=order_by,
	)
	e.build_response()


@frappe.whitelist(methods=["GET", "POST"])
def get_export_count(
	doctype: str,
	filters: str | dict[str, Any] | list[list[Any]] | None = None,
) -> int:
	return count_documents(doctype, get_export_filters(doctype, filters))


@frappe.whitelist(methods=["GET", "POST"])
def download_errored_template(data_import_name: str):
	data_import: DataImport = frappe.read_doc("Data Import", data_import_name)
	data_import.export_errored_rows()


@frappe.whitelist(methods=["GET", "POST"])
def download_skipped_rows(data_import_name: str):
	data_import: DataImport = frappe.read_doc("Data Import", data_import_name)
	data_import.export_skipped_rows()


@frappe.whitelist(methods=["GET", "POST"])
def download_import_log(data_import_name: str):
	data_import: DataImport = frappe.read_doc("Data Import", data_import_name)
	data_import.download_import_log()


@frappe.whitelist(methods=["GET", "POST"])
def get_import_status(data_import_name: str):
	from frappe.core.doctype.data_import.importer import ACTION_INSERT, ACTION_UPDATE

	data_import: DataImport = frappe.read_doc("Data Import", data_import_name)

	import_status = {
		"status": data_import.status,
		"total_records": data_import.payload_count,
	}
	is_upsert = data_import.import_type == UPSERT
	group_by = "success, import_action" if is_upsert else "success"
	log_fields = [{"COUNT": "*", "as": "count"}, "success"]
	if is_upsert:
		log_fields.append("import_action")

	for log in frappe.get_all(
		"Data Import Log",
		fields=log_fields,
		filters={"data_import": data_import_name},
		group_by=group_by,
	):
		count = log.get("count")
		if log.get("success"):
			import_status["success"] = import_status.get("success", 0) + count
			if is_upsert:
				if log.get("import_action") == ACTION_INSERT:
					import_status["inserted"] = count
				elif log.get("import_action") == ACTION_UPDATE:
					import_status["updated"] = count
		else:
			import_status["failed"] = count

	if is_upsert:
		import_status.setdefault("inserted", 0)
		import_status.setdefault("updated", 0)

	logged_total = import_status.get("success", 0) + import_status.get("failed", 0)
	import_status["processed_records"] = logged_total
	if logged_total and not import_status.get("total_records"):
		import_status["total_records"] = logged_total

	return import_status


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_import_log_count(data_import: str):
	frappe.read_doc("Data Import", data_import)

	return frappe.db.count("Data Import Log", {"data_import": data_import})


@frappe.whitelist(methods=["GET", "POST"])
def get_import_logs(data_import: str, status: str | None = None):
	"""Up to 1000 log rows; ``status`` is "all" (default), "success" or "failed"."""
	frappe.read_doc("Data Import", data_import)

	filters: dict[str, Any] = {"data_import": data_import}
	status_key = (status or "all").lower()
	if status_key == "success":
		filters["success"] = 1
	elif status_key == "failed":
		filters["success"] = 0

	return frappe.get_all(
		"Data Import Log",
		fields=["success", "docname", "messages", "exception", "row_indexes", "import_action"],
		filters=filters,
		limit=1000,
		order_by="log_index",
	)


def import_file(doctype, file_path, import_type, submit_after_import=False, console=False):
	"""
	Import documents in from CSV or XLSX using data import.

	:param doctype: DocType to import
	:param file_path: Path to .csv, .xls, or .xlsx file to import
	:param import_type: One of "Insert", "Update", or "Upsert"
	:param submit_after_import: Whether to submit documents after import
	:param console: Set to true if this is to be used from command line. Will print errors or progress to stdout.
	"""

	data_import = frappe.new_doc("Data Import")
	data_import.reference_doctype = doctype
	data_import.import_file = file_path
	data_import.submit_after_import = submit_after_import
	import_type_lower = import_type.lower()
	if import_type_lower == "insert":
		data_import.import_type = "Insert New Records"
	elif import_type_lower == "upsert":
		data_import.import_type = UPSERT
	else:
		data_import.import_type = "Update Existing Records"

	frappe.set_user_lang(frappe.session.user)
	i = Importer(doctype=doctype, file_path=file_path, data_import=data_import, console=console)
	data_import.set_payload_count(i)
	i.import_data()


def import_doc(path, pre_process=None, sort=False):
	if os.path.isdir(path):
		files = [os.path.join(path, f) for f in os.listdir(path)]
		if sort:
			files.sort()
	else:
		files = [path]

	for f in files:
		if f.endswith(".json"):
			frappe.flags.mute_emails = True
			import_file_by_path(
				f, data_import=True, force=True, pre_process=pre_process, reset_permissions=True
			)
			frappe.flags.mute_emails = False
			frappe.db.commit()
		else:
			raise NotImplementedError("Only .json files can be imported")


def export_json(doctype, path, filters=None, or_filters=None, name=None, order_by="creation asc"):
	def post_process(out):
		# lft/rgt are DB-managed; exporting them would corrupt the tree, so skip them
		del_keys = ("modified_by", "creation", "owner", "idx", "lft", "rgt")
		for doc in out:
			for key in del_keys:
				if key in doc:
					del doc[key]
			for v in doc.values():
				if isinstance(v, list):
					for child in v:
						for key in (
							*del_keys,
							"docstatus",
							"doctype",
							"modified",
							"name",
							"parent",
							"parentfield",
							"parenttype",
						):
							if key in child:
								del child[key]

	out = []
	if name:
		out.append(frappe.get_doc(doctype, name).as_dict())
	elif frappe.db.get_value("DocType", doctype, "issingle"):
		out.append(frappe.get_doc(doctype).as_dict())
	else:
		for doc in frappe.get_all(
			doctype,
			fields=["name"],
			filters=filters,
			or_filters=or_filters,
			limit_page_length=0,
			order_by=order_by,
		):
			out.append(frappe.get_doc(doctype, doc.name).as_dict())
	post_process(out)

	dirname = os.path.dirname(path)
	if not os.path.exists(dirname):
		path = os.path.join("..", path)

	with open(path, "w") as outfile:
		outfile.write(frappe.as_json(out, ensure_ascii=False))


def export_csv(doctype, path):
	from frappe.core.doctype.data_export.exporter import export_data

	with open(path, "wb") as csvfile:
		export_data(doctype=doctype, all_doctypes=True, template=True, with_data=True)
		csvfile.write(frappe.response.result.encode("utf-8"))
