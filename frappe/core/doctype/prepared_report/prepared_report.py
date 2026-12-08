# Copyright (c) 2018, Frappe Technologies and contributors
# License: MIT. See LICENSE
import gzip
import json
import resource
from contextlib import suppress
from typing import Any

from rq import get_current_job
from rq.command import send_stop_job_command
from rq.exceptions import InvalidJobOperation

import frappe
from frappe import _
from frappe.database.utils import dangerously_reconnect_on_connection_abort
from frappe.desk.form.load import get_attachments
from frappe.desk.query_report import generate_report_result, get_reference_report, get_user_facing_error
from frappe.model.document import Document
from frappe.monitor import add_data_to_monitor
from frappe.utils import add_to_date, get_url_to_report_with_filters, now
from frappe.utils.background_jobs import enqueue, get_redis_conn

# If prepared report runs for longer than this time it's automatically considered as failed
FAILURE_THRESHOLD = 6 * 60 * 60
REPORT_TIMEOUT = 25 * 60


class PreparedReport(Document):
	_DOCTYPE_NAME = "Prepared Report"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		error_message: DF.Code | None
		filters: DF.SmallText | None
		job_id: DF.Data | None
		peak_memory_usage: DF.Int
		report_end_time: DF.Datetime | None
		report_name: DF.Data
		status: DF.Literal["Error", "Queued", "Completed", "Started", "Cancelled"]
	# end: auto-generated types

	@property
	def queued_by(self):
		return self.owner

	@property
	def queued_at(self):
		return self.creation

	@staticmethod
	def clear_old_logs(days=30):
		prepared_reports_to_delete = frappe.get_all(
			"Prepared Report",
			filters={"creation": ["<", frappe.utils.add_days(frappe.utils.now(), -days)]},
		)

		for batch in frappe.utils.create_batch(prepared_reports_to_delete, 100):
			enqueue(method=delete_prepared_reports, reports=batch)

	def before_insert(self):
		self.status = "Queued"

	def on_trash(self):
		"""Remove pending job from queue, if already running then kill the job."""
		if self.status not in ("Started", "Queued"):
			return

		with suppress(Exception):
			job = frappe.get_doc("RQ Job", self.job_id)
			job.stop_job() if self.status == "Started" else job.delete()

	def after_insert(self):
		timeout = frappe.get_value("Report", self.report_name, "timeout")
		frappe.enqueue_task(
			method="frappe.core.doctype.prepared_report.prepared_report.generate_report",
			prepared_report=self.name,
			task_name=self.report_name,
			ref_doctype=self.doctype,
			ref_docname=self.name,
			timeout=timeout or REPORT_TIMEOUT,
			show_progress_bar=False,
			enqueue_after_commit=True,
			at_front_when_starved=True,
			queue="long",
		)

	def get_prepared_data(self, with_file_name=False, format="json"):
		attachments = get_attachments(self.doctype, self.name)
		if not attachments:
			frappe.throw(_("No attachment found for the prepared report"), title=_("Attachment Not Found"))

		attachment = None
		is_format_json = format == "json"

		def check_attachment_condition(f, is_format_json=is_format_json):
			if is_format_json:
				return f.file_name.endswith(".gz")
			return f.file_name.startswith("csv_") and f.file_name.endswith(".csv")

		for f in attachments or []:
			if check_attachment_condition(f, is_format_json):
				attachment = f
				break

		attached_file = frappe.get_doc("File", attachment.name)
		file_to_send = None
		if is_format_json:
			file_to_send = gzip.decompress(attached_file.get_content())
		else:
			file_to_send = attached_file.get_content()

		if with_file_name:
			return (file_to_send, attachment.file_name)
		return file_to_send


def generate_report(prepared_report):
	previous_isolation_level = frappe.db.isolation_level
	frappe.db.set_isolation_level("repeatable read")
	try:
		_generate_report(prepared_report)
	finally:
		frappe.db.set_isolation_level(previous_isolation_level)


def _generate_report(prepared_report):
	update_job_id(prepared_report)

	instance: PreparedReport = frappe.get_doc("Prepared Report", prepared_report)
	report = frappe.get_doc("Report", instance.report_name)

	add_data_to_monitor(report=instance.report_name)

	try:
		report.custom_columns = []

		if report.report_type == "Custom Report":
			custom_report_doc = report
			report = get_reference_report(custom_report_doc)
			report.custom_report = instance.report_name
			report.prepared_report = custom_report_doc.prepared_report
			report.disable_prepared_report_automation = custom_report_doc.disable_prepared_report_automation
			if custom_report_doc.json:
				data = json.loads(custom_report_doc.json)
				if data:
					report.custom_columns = data["columns"]

		result = generate_report_result(report=report, filters=instance.filters, user=instance.owner)

		create_json_gz_file(result, instance.doctype, instance.name, instance.report_name)

		if report.generate_csv:
			_enqueue_json_to_csv_conversion(prepared_report)

		instance.status = "Completed"

	except Exception:
		frappe.db.rollback()
		# we need to ensure that error gets stored
		_save_error(instance, error=frappe.get_traceback(with_context=True))
		notify_report_status(instance)
		# reraise so 'Background Task' can capture
		frappe.db.commit()
		raise

	instance.reload()
	instance.status = "Completed"
	instance.report_end_time = frappe.utils.now()
	instance.peak_memory_usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
	add_data_to_monitor(peak_memory_usage=instance.peak_memory_usage)
	instance.save(ignore_permissions=True)

	notify_report_status(instance)


def notify_report_status(instance: PreparedReport):
	"""Notify the owner that the report is done, successfully or not."""

	if instance.status not in ("Completed", "Error"):
		return

	if instance.status == "Completed":
		subject = _("Report {0} is ready.").format(frappe.bold(instance.report_name))
	else:
		subject = _("Report {0} failed to generate.").format(frappe.bold(instance.report_name))
		if error := get_user_facing_error(instance.error_message):
			subject = _("{0} Error: {1}", context="Prepared Report Notification").format(subject, error)

	link = get_url_to_report_with_filters(instance.report_name, f"prepared_report_name={instance.name}")

	frappe.get_doc(
		{
			"doctype": "Notification Log",
			"subject": subject,
			"for_user": instance.owner,
			"document_type": "Report",
			"document_name": instance.report_name,
			"link": link,
		}
	).insert(ignore_permissions=True)

	frappe.publish_realtime(
		"report_processed",
		{"report_name": instance.report_name, "name": instance.name},
		user=instance.owner,
		after_commit=True,
	)


@dangerously_reconnect_on_connection_abort
def _save_error(instance, error):
	instance.reload()
	instance.status = "Error"
	instance.error_message = error
	instance.report_end_time = frappe.utils.now()
	instance.save(ignore_permissions=True)


def update_job_id(prepared_report):
	job = get_current_job()

	frappe.db.set_value(
		"Prepared Report",
		prepared_report,
		{
			"job_id": job and job.id,
			"status": "Started",
		},
	)

	frappe.db.commit()


@frappe.whitelist()
def make_prepared_report(report_name: str, filters: dict[str, Any] | str | list | None = None):
	"""run reports in background"""
	from frappe.desk.query_report import get_report_doc as validate_report_permission

	validate_report_permission(report_name)
	prepared_report = frappe.get_doc(
		{
			"doctype": "Prepared Report",
			"report_name": report_name,
			"filters": process_filters_for_prepared_report(filters),
		}
	).insert(ignore_permissions=True)

	return {"name": prepared_report.name}


@frappe.whitelist()
def stop_prepared_report(report_name: str):
	"""Stop a running Prepared Report job."""
	from rq.job import Job, JobStatus

	prepared_report = frappe.get_doc("Prepared Report", report_name)
	prepared_report.check_permission("write")

	if prepared_report.owner != frappe.session.user and "System Manager" not in frappe.get_roles():
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	job_id = prepared_report.job_id
	if job_id:
		if not job_id.startswith(f"{frappe.local.site}||"):
			frappe.throw(f"Invalid job_id: must start with {frappe.local.site}")

		conn = get_redis_conn()
		job = Job.fetch(job_id, connection=conn)
		if job.get_status(refresh=True) == JobStatus.STARTED:
			send_stop_job_command(connection=conn, job_id=job_id)

	if prepared_report.status != "Completed":
		frappe.db.set_value(
			"Prepared Report",
			prepared_report.name,
			{"status": "Cancelled"},
		)
		if tasks := frappe.db.get_all(
			"Background Task",
			{
				"ref_doctype": "Prepared Report",
				"ref_docname": report_name,
				"status": ["in", ["Queued", "Running"]],
			},
			pluck="name",
		):
			frappe.db.set_value("Background Task", {"name": ["in", tasks]}, "status", "Cancelled")
			for task in tasks:
				task_doc = frappe.get_doc("Background Task", task)
				task_doc._publish({"task_id": task_doc.task_id, "status": "Cancelled"})


def process_filters_for_prepared_report(filters: dict[str, Any] | str) -> str:
	if isinstance(filters, str):
		filters = json.loads(filters)

	# This looks like an insanity but, without this it'd be very hard to find Prepared Reports matching given condition
	# We're ensuring that spacing is consistent. e.g. JS seems to put no spaces after ":", Python on the other hand does.
	# We are also ensuring that order of keys is same so generated JSON string will be identical too.
	# PS: frappe.as_json sorts keys
	return frappe.as_json(filters, indent=None, separators=(",", ":"))


@frappe.whitelist()
def get_reports_in_queued_state(report_name: str, filters: dict[str, Any] | str | list):
	return frappe.get_all(
		"Prepared Report",
		filters={
			"report_name": report_name,
			"filters": process_filters_for_prepared_report(filters),
			"status": ("in", ("Queued", "Started")),
			"owner": frappe.session.user,
		},
	)


def get_last_processed_prepared_report(filters, user, report_name):
	return frappe.db.get_value(
		"Prepared Report",
		filters={
			"status": ("in", ("Completed", "Error")),
			"filters": process_filters_for_prepared_report(filters),
			"owner": user,
			"report_name": report_name,
		},
		order_by="creation desc",
	)


def expire_stalled_report():
	stalled_reports = frappe.get_all(
		"Prepared Report",
		filters={
			"status": "Started",
			"creation": ("<", add_to_date(now(), seconds=-FAILURE_THRESHOLD, as_datetime=True)),
		},
		fields=["name", "report_name", "owner"],
	)

	if not stalled_reports:
		return

	status = "Error"
	error_message = _("Report timed out.")

	frappe.db.set_value(
		"Prepared Report",
		{"name": ("in", [instance.name for instance in stalled_reports])},
		{
			"status": status,
			"error_message": error_message,
			"report_end_time": now(),
		},
		update_modified=False,
	)

	for instance in stalled_reports:
		instance.status = status
		instance.error_message = error_message
		notify_report_status(instance)


@frappe.whitelist()
def delete_prepared_reports(reports: str | list[dict[str, Any]]):
	reports = frappe.parse_json(reports)
	for report in reports:
		prepared_report = frappe.get_doc("Prepared Report", report["name"])
		prepared_report.check_permission("read")
		prepared_report.delete(ignore_permissions=True, delete_permanently=True)


def create_json_gz_file(data, dt, dn, report_name):
	# Storing data in CSV file causes information loss
	# Reports like P&L Statement were completely unsuable because of this
	json_filename = "{}_{}.json.gz".format(
		frappe.scrub(report_name), frappe.utils.data.format_datetime(frappe.utils.now(), "Y-m-d-H-M")
	)
	encoded_content = frappe.safe_encode(frappe.as_json(data, indent=None, separators=(",", ":")))
	compressed_content = gzip.compress(encoded_content, compresslevel=5)

	# Call save() file function to upload and attach the file
	_file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": json_filename,
			"attached_to_doctype": dt,
			"attached_to_name": dn,
			"content": compressed_content,
			"is_private": 1,
		}
	)
	_file.flags.skip_file_size_check = True
	_file.save(ignore_permissions=True)


@frappe.whitelist()
@frappe.read_only()
def download_attachment(dn: str, format: str):
	pr = frappe.read_doc("Prepared Report", dn)

	data, file_name = pr.get_prepared_data(with_file_name=True, format=format)
	frappe.local.response.filename = file_name[:-3]
	frappe.local.response.filecontent = data
	frappe.local.response.type = "binary"


def get_permission_query_condition(user):
	if not user:
		user = frappe.session.user
	if user == "Administrator":
		return None

	from frappe.utils.user import UserPermissions

	user_perms = UserPermissions(user)

	if "System Manager" in user_perms.roles:
		return None

	reports = [frappe.db.escape(report) for report in user_perms.get_all_reports().keys()]

	reports = ",".join(reports)
	owner = frappe.db.escape(user)

	return f"""`tabPrepared Report`.report_name in ({reports}) and `tabPrepared Report`.owner = {owner}"""


def has_permission(doc, user):
	if not user:
		user = frappe.session.user
	if user == "Administrator":
		return True

	from frappe.utils.user import UserPermissions

	user = UserPermissions(user)

	if "System Manager" in user.roles:
		return True

	return doc.report_name in user.get_all_reports().keys() and doc.owner == user.name


@frappe.whitelist()
def enqueue_json_to_csv_conversion(prepared_report_name: str):
	"""Call this to enqueue the conversion in background."""
	frappe.read_doc("Prepared Report", prepared_report_name)
	_enqueue_json_to_csv_conversion(prepared_report_name)


def _enqueue_json_to_csv_conversion(prepared_report_name: str):
	enqueue(method=convert_json_to_csv, queue="long", prepared_report_name=prepared_report_name)


def convert_json_to_csv(prepared_report_name):
	"""Background job: Fetch JSON file, convert to CSV, attach CSV to Prepared Report."""

	import csv
	from io import StringIO

	from frappe.utils.csvutils import escape_formula_injection

	doc = frappe.get_doc("Prepared Report", prepared_report_name)
	json_content, file_name = doc.get_prepared_data(with_file_name=True)

	if not json_content:
		frappe.log_error(f"No JSON content found for {prepared_report_name}", "CSV Conversion")
		return

	parsed = json.loads(json_content)

	columns = parsed.get("columns", [])
	result = parsed.get("result", [])

	if not columns or not result:
		frappe.log_error("Columns or result is empty", "CSV Conversion")
		return

	fieldnames = [col.get("fieldname") for col in columns if col.get("fieldname")]

	output = StringIO()
	writer = csv.DictWriter(output, fieldnames=fieldnames)
	writer.writerow({field: escape_formula_injection(field) for field in fieldnames})
	for row in result:
		if isinstance(row, dict):
			writer.writerow({key: escape_formula_injection(row.get(key, "")) for key in fieldnames})
		else:
			writer.writerow(
				{field: escape_formula_injection(row[idx]) for idx, field in enumerate(fieldnames)}
			)

	csv_content = output.getvalue().encode("utf-8")

	_file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"csv_{file_name[:-8]}.csv",
			"attached_to_doctype": "Prepared Report",
			"attached_to_name": prepared_report_name,
			"content": csv_content,
			"is_private": 1,
		}
	)
	_file.flags.skip_file_size_check = True
	_file.save(ignore_permissions=True)

	frappe.get_doc(
		{
			"doctype": "Notification Log",
			"subject": "Your CSV file is ready for download",
			"email_content": f'Click <a href="{_file.file_url}" target="_blank">here</a> to download the file.',
			"for_user": frappe.session.user,
			"document_type": "File",
			"document_name": _file.name,
			"link": _file.file_url,
		}
	).insert(ignore_permissions=True)
