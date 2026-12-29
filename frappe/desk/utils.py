# Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe

EXPORTED_REPORT_FOLDER_PATH = "Home/Exported Reports"


def validate_route_conflict(doctype, name, old_name=None):
	"""
	Raises exception if name clashes with routes from other documents for /app routing
	"""

	if frappe.flags.in_migrate:
		return

	all_names = []
	for _doctype in ["Page", "Workspace", "DocType"]:
		all_names.extend(
			[
				slug(d)
				for d in frappe.get_all(_doctype, pluck="name")
				if not (doctype == _doctype and d in (name, old_name))
			]
		)

	if slug(name) in all_names:
		frappe.msgprint(frappe._("Name already taken, please set a new name"))
		raise frappe.NameError


def slug(name):
	return name.lower().replace(" ", "-")


def is_item_allowed(name, item_type, ctx):
	"""Return whether the user may see a sidebar/workspace item.

	`ctx` is any object exposing the per-user view-permission caches (`can_read`,
	`allowed_pages`, `allowed_reports`, `allowed_dashboards`, `allowed_workspaces`,
	`restricted_doctypes`, `restricted_pages`) — in practice a
	`frappe.desk.desk_views.DeskViews` instance.
	"""
	item_type = item_type.lower()

	if item_type in ("help", "url"):
		return True

	if not name:
		return False

	# Asked of everyone, Administrator included, because it is not only a permission question: a
	# row can name a workspace that no longer exists, and `allowed_workspaces` is the list of pages
	# there are. A row naming a deleted page used to render for Administrator as a link to nothing.
	#
	# So Administrator no longer returns before reading anything, which is what the early return
	# below otherwise promises. The read it pays for is `get_workspaces`, which is `@request_cache`d
	# and which a desk boot builds anyway, so it costs one build per request at most.
	if item_type == "workspace":
		return name in (ctx.allowed_workspaces or [])

	if frappe.session.user == "Administrator":
		return True

	if item_type == "doctype":
		try:
			return (
				name in (ctx.can_read or [])
				and name in (ctx.restricted_doctypes or [])
				and frappe.has_permission(name)
			)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()
			return False
	if item_type == "page":
		# `restricted_pages` is None while a patch, install or migrate is running, the same as
		# `restricted_doctypes` above, so it is coalesced rather than iterated blindly.
		return name in (ctx.allowed_pages or {}) and name in (ctx.restricted_pages or [])
	if item_type == "report":
		return not frappe.db.get_value("Report", name, "disabled", cache=True) and name in ctx.allowed_reports
	if item_type == "dashboard":
		return name in (ctx.allowed_dashboards or [])

	return False


def pop_csv_params(form_dict):
	"""Pop csv params from form_dict and return them as a dict."""
	from csv import QUOTE_NONNUMERIC

	from frappe.utils.data import cint, cstr

	return {
		"delimiter": cstr(form_dict.pop("csv_delimiter", ","))[0],
		"quoting": cint(form_dict.pop("csv_quoting", QUOTE_NONNUMERIC)),
		"decimal_sep": cstr(form_dict.pop("csv_decimal_sep", ".")),
	}


def get_csv_bytes(data: list[list], csv_params: dict) -> bytes:
	"""Convert data to csv bytes."""
	from csv import writer
	from io import StringIO

	from frappe.utils.csvutils import escape_formula_injection

	decimal_sep = csv_params.pop("decimal_sep", None)

	_data = [[escape_formula_injection(v) for v in row] for row in data]
	if decimal_sep:
		_data = apply_csv_decimal_sep(_data, decimal_sep)

	file = StringIO()
	csv_writer = writer(file, **csv_params)
	csv_writer.writerows(_data)

	return file.getvalue().encode("utf-8")


def apply_csv_decimal_sep(data: list[list], decimal_sep: str) -> list[list]:
	"""Apply decimal separator to csv data."""
	if decimal_sep == ".":
		return data

	return [
		[str(value).replace(".", decimal_sep, 1) if isinstance(value, float) else value for value in row]
		for row in data
	]


def provide_binary_file(filename: str, extension: str, content: bytes) -> None:
	"""Provide a binary file to the client."""
	from frappe import _

	frappe.response["type"] = "binary"
	frappe.response["filecontent"] = content
	frappe.response["filename"] = f"{_(filename)}.{extension}"


def send_report_email(
	user_email: str, report_name: str, file_extension: str, content: bytes, attached_to_name: str
):
	create_exported_report_folder_if_not_exists()
	_file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{report_name}.{file_extension}",
			"attached_to_doctype": "Report",
			"attached_to_name": attached_to_name,
			"content": content,
			"is_private": 1,
			"folder": EXPORTED_REPORT_FOLDER_PATH,
		}
	)
	_file.flags.skip_file_size_check = True
	_file.save(ignore_permissions=True)

	file_url = frappe.utils.get_url(_file.get_url())
	file_retention_hours = frappe.get_system_settings("delete_background_exported_reports_after") or 48

	frappe.sendmail(
		recipients=[user_email],
		subject=frappe._("Your exported report: {0}").format(report_name),
		message=frappe._(
			"The report you requested has been generated.<br><br>"
			"Click here to download:<br>"
			"<a href='{0}'>{0}</a><br><br>"
			"This link will expire in {1} hours."
		).format(file_url, file_retention_hours),
		now=True,
	)


def delete_old_exported_report_files():
	file_retention_hours = frappe.get_system_settings("delete_background_exported_reports_after") or 48

	cutoff = frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-file_retention_hours)
	old_files = frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": "Report",
			"creation": ("<", cutoff),
			"folder": EXPORTED_REPORT_FOLDER_PATH,
		},
		pluck="name",
	)

	for file_name in old_files:
		try:
			frappe.delete_doc("File", file_name)
		except Exception:
			frappe.log_error(f"Failed to delete old report file {file_name}")


def create_exported_report_folder_if_not_exists():
	parent_folder, folder_name = EXPORTED_REPORT_FOLDER_PATH.split("/")
	folder = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": folder_name,
			"is_folder": 1,
			"folder": parent_folder,
			"is_private": 1,
		}
	)
	folder.insert(ignore_permissions=True, ignore_if_duplicate=True)
