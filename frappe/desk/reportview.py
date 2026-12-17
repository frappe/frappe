# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

"""build query for doclistview and return results"""

import json
import re
from collections import deque
from decimal import Decimal
from functools import lru_cache
from typing import Any

import frappe
import frappe.permissions
from frappe import _
from frappe.core.doctype.access_log.access_log import make_access_log
from frappe.deprecation_dumpster import deprecation_warning
from frappe.desk.link_title import get_report_link_titles, send_link_titles
from frappe.model import child_table_fields, default_fields, get_permitted_fields, optional_fields
from frappe.model.document import get_controller
from frappe.model.qb_query import DatabaseQuery
from frappe.model.utils import is_virtual_doctype
from frappe.utils import add_user_info, cint, cstr, format_duration, get_link_to_form
from frappe.utils.data import sbool
from frappe.utils.html_utils import clean_html

DISALLOWED_PARAMS = (
	"cmd",
	"data",
	"ignore_permissions",
	"ignore_user_permissions",
	"ignore_child_user_permissions",
	"view",
	"user",
	"csrf_token",
	"join",
)
SUPPORTED_AGGREGATE_FUNCTIONS = ("count", "sum", "avg", "min", "max")
DEFAULT_AGGREGATE_FIELDNAME = "_aggregate_column"
_FIELDNAME_RE = re.compile(r"^[a-zA-Z0-9_]+$")


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get():
	deprecation_warning(
		"2026-12-03", "v18", "frappe.desk.reportview.get is deprecated, use GET /api/v2/document/<doctype>."
	)
	args = get_form_params()
	with_link_titles = sbool(args.pop("with_link_titles", False))

	# If virtual doctype, get data from controller get_list method
	if is_virtual_doctype(args.doctype):
		# The non-virtual branch below goes through `DatabaseQuery`, which applies read
		# permissions itself. Dispatching straight to a controller skips that, so check here:
		# a controller receives no `ignore_permissions` (`frappe.call` strips it) and cannot
		# tell an internal caller from a request.
		frappe.has_permission(args.doctype, "read", throw=True)
		controller = get_controller(args.doctype)
		data = compress(frappe.call(controller.get_list, args=args, **args))
	else:
		data = compress(execute(**args), args=args)

	if with_link_titles:
		send_compressed_link_titles(args, data)

	return data


def send_compressed_link_titles(args, data):
	"""Send the titles of the Link values in a `compress`ed result with the response."""
	# `compress` returns the rows untouched when there are none, and reduces a child table
	# field to its bare fieldname, so pair the requested fields back up with its key order.
	if not isinstance(data, dict):
		return
	field_info = {
		get_result_key(field, info): info
		for field, info in zip(args.fields, get_field_info(args.fields, args.doctype), strict=True)
	}
	columns = [field_info.get(key) for key in data["keys"]]
	send_link_titles(get_report_link_titles(columns, data["values"]))


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_list():
	deprecation_warning(
		"2026-12-03",
		"v18",
		"frappe.desk.reportview.get_list is deprecated, use GET /api/v2/document/<doctype>.",
	)
	args = get_form_params()

	if is_virtual_doctype(args.doctype):
		frappe.has_permission(args.doctype, "read", throw=True)
		controller = get_controller(args.doctype)
		data = frappe.call(controller.get_list, args=args, **args)
	else:
		# uncompressed (refactored from frappe.model.db_query.get_list)
		data = execute(**args)

	return data


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_count() -> int | None:
	deprecation_warning(
		"2026-12-03",
		"v18",
		"frappe.desk.reportview.get_count is deprecated, use GET /api/v2/doctype/<doctype>/count.",
	)
	return count_from_form_dict()


@frappe.read_only()
def count_from_form_dict() -> int | None:
	"""Count the documents described by the request's form dict, as `get_count` does."""
	from frappe.query_builder.functions import Count

	args = get_form_params()

	if is_virtual_doctype(args.doctype):
		frappe.has_permission(args.doctype, "read", throw=True)
		controller = get_controller(args.doctype)
		return frappe.call(controller.get_count, args=args, **args)

	args.distinct = sbool(args.distinct)
	args.limit = cint(args.limit)
	fieldname = f"`tab{args.doctype}`.name"
	args.order_by = None

	args.fields = [fieldname]
	partial_query = execute(**args, run=0)
	count_query = frappe.qb.from_(partial_query).select(Count("*"))

	# args.limit is specified to avoid getting accurate count.
	if not args.limit:
		return count_query.run()[0][0]

	count_sql, count_params = count_query.walk()

	# Count queries are notoriously unpredictable based on the type of filters used.
	# We should not attempt to fetch accurate count for 2 entire minutes! (default timeout)
	# Very short timeout is used to here to set an upper bound on damage a bad request can do.
	# Users can request accurate count by dropping limit from arguments.
	timeout_clause = "SET STATEMENT max_statement_time=1 FOR " if frappe.db.db_type == "mariadb" else ""

	try:
		count = frappe.db.sql(timeout_clause + count_sql, count_params)[0][0]
	except Exception as e:
		if frappe.db.is_statement_timeout(e):  # Skip fetching accurate count
			count = None
		else:
			raise

	if count == args.limit or count is None:
		frappe.local.response_headers.set("Cache-Control", "private,max-age=600,stale-while-revalidate=10800")

	return count


def execute(doctype, *args, **kwargs):
	return DatabaseQuery(doctype).execute(*args, **kwargs)


def get_form_params():
	"""parse GET request parameters."""
	data = frappe._dict(frappe.local.form_dict)
	clean_params(data)
	validate_args(data)
	return data


def validate_args(data):
	parse_json(data)
	setup_group_by(data)

	validate_fields(data)
	if data.filters:
		validate_filters(data, data.filters)
	if data.or_filters:
		validate_filters(data, data.or_filters)

	data.strict = None

	return data


def validate_fields(data):
	wildcard = update_wildcard_field_param(data)

	for field in list(data.fields or []):
		# TODO: extract_fieldnames needs to handle dict fields for qb_query aggregations
		if isinstance(field, dict):
			continue

		fieldname = extract_fieldnames(field)[0]
		if not fieldname:
			raise_invalid_field(fieldname)

		if fieldname.rsplit(".", 1)[-1].strip("`") == "_comments":
			data.fields.remove(field)
			continue

		if is_standard(fieldname):
			continue

		meta, df = get_meta_and_docfield(fieldname, data)

		if not df:
			if wildcard:
				continue
			else:
				raise_invalid_field(fieldname)

		# remove the field from the query if the report hide flag is set and current view is Report
		if df.report_hide and data.view == "Report":
			data.fields.remove(field)
			continue

		if df.fieldname in [_df.fieldname for _df in meta.get_high_permlevel_fields()]:
			if df.get("permlevel") not in meta.get_permlevel_access(parenttype=data.doctype):
				data.fields.remove(field)


def validate_filters(data, filters):
	if isinstance(filters, list):
		# filters as list
		for condition in filters:
			if len(condition) == 3:
				# [fieldname, condition, value]
				fieldname = condition[0]
				if is_standard(fieldname):
					continue
				meta, df = get_meta_and_docfield(fieldname, data)
				if not df:
					raise_invalid_field(condition[0])
			else:
				# [doctype, fieldname, condition, value]
				fieldname = condition[1]
				if is_standard(fieldname):
					continue
				meta = frappe.get_meta(condition[0])
				if not meta.get_field(fieldname):
					raise_invalid_field(fieldname)

	else:
		for fieldname in filters:
			if is_standard(fieldname):
				continue
			meta, df = get_meta_and_docfield(fieldname, data)
			if not df:
				raise_invalid_field(fieldname)


def setup_group_by(data):
	"""Add columns for aggregated values e.g. count(name)"""
	if data.group_by and data.aggregate_function:
		if data.aggregate_function.lower() not in SUPPORTED_AGGREGATE_FUNCTIONS:
			frappe.throw(_("Invalid aggregate function"))

		if frappe.db.has_column(data.aggregate_on_doctype, data.aggregate_on_field):
			field = f"`tab{data.aggregate_on_doctype}`.`{data.aggregate_on_field}`"
			data.fields.append({data.aggregate_function.upper(): field, "as": DEFAULT_AGGREGATE_FIELDNAME})
		else:
			raise_invalid_field(data.aggregate_on_field)

		data.pop("aggregate_on_doctype")
		data.pop("aggregate_on_field")
		data.pop("aggregate_function")


def raise_invalid_field(fieldname):
	frappe.throw(_("Field not permitted in query") + f": {fieldname}", frappe.DataError)


def get_aggregate_fieldname(index: int) -> str:
	"""Return the alias of the aggregate column at `index`: `_aggregate_column`, `_aggregate_column_1`, ..."""
	return f"{DEFAULT_AGGREGATE_FIELDNAME}_{index}" if index else DEFAULT_AGGREGATE_FIELDNAME


def normalize_group_by_settings(group_by: dict) -> dict:
	"""Convert legacy single group by settings to the form with several group by fields and aggregates."""
	if "aggregates" in group_by:
		return group_by

	aggregate = {"aggregate_function": group_by.get("aggregate_function")}
	if group_by.get("aggregate_on"):
		aggregate["aggregate_on"] = group_by["aggregate_on"]

	return {"group_by": [group_by.get("group_by", "")], "aggregates": [aggregate]}


def _validate_group_by_field(raw: str, doctype: str) -> str:
	"""Validate a single `tabDoctype`.`fieldname` expression from saved report JSON and return its doctype."""
	if not isinstance(raw, str) or not raw:
		raise_invalid_field(raw)
	try:
		field_doctype, fieldname = parse_field(raw)
	except ValueError:
		raise_invalid_field(raw)
	field_doctype = field_doctype or doctype
	if not _FIELDNAME_RE.match(fieldname):
		raise_invalid_field(raw)
	try:
		has_col = frappe.db.has_column(field_doctype, fieldname)
	except frappe.db.TableMissingError:
		raise_invalid_field(raw)
	if not has_col:
		raise_invalid_field(raw)
	return field_doctype


def _validate_aggregate(aggregate: dict, doctype: str) -> str:
	if not isinstance(aggregate, dict):
		frappe.throw(_("Invalid aggregate function: {0}").format(aggregate), frappe.DataError)

	raw_func = aggregate.get("aggregate_function")
	if not isinstance(raw_func, str):
		frappe.throw(_("Invalid aggregate function: {0}").format(raw_func), frappe.DataError)
	func = raw_func.lower()
	if func not in SUPPORTED_AGGREGATE_FUNCTIONS:
		frappe.throw(_("Invalid aggregate function: {0}").format(func), frappe.DataError)

	if func == "count":
		return doctype

	return _validate_group_by_field(aggregate.get("aggregate_on", ""), doctype)


def _validate_group_by_args(group_by: dict, doctype: str):
	settings = normalize_group_by_settings(group_by)
	group_by_fields = settings.get("group_by")
	aggregates = settings.get("aggregates")
	if not isinstance(group_by_fields, list) or not group_by_fields:
		raise_invalid_field(group_by_fields)
	if not isinstance(aggregates, list) or not aggregates:
		frappe.throw(_("Invalid aggregate function: {0}").format(aggregates), frappe.DataError)

	group_by_doctypes = {_validate_group_by_field(field, doctype) for field in group_by_fields}
	aggregate_doctypes = {_validate_aggregate(aggregate, doctype) for aggregate in aggregates}
	field_doctypes = (group_by_doctypes | aggregate_doctypes) - {doctype}
	# only group by fields join the child table, an aggregate alone would reference a missing table
	if field_doctypes - group_by_doctypes:
		frappe.throw(
			_("Aggregate fields from a child table need a Group By field from the same child table."),
			frappe.DataError,
		)
	if len(field_doctypes) > 1:
		frappe.throw(
			_("Group By and aggregate fields can only use one child table, found: {0}").format(
				", ".join(sorted(field_doctypes))
			),
			frappe.DataError,
		)


def is_standard(fieldname):
	if "." in fieldname:
		fieldname = fieldname.split(".")[1].strip("`")
	return fieldname in default_fields or fieldname in optional_fields or fieldname in child_table_fields


@lru_cache(maxsize=1024)
def extract_fieldnames(field):
	from sql_metadata import Parser

	from frappe.database.schema import SPECIAL_CHAR_PATTERN

	if not SPECIAL_CHAR_PATTERN.findall(field):
		return [field]

	columns = Parser(f"select {field} from _dummy").columns

	if not columns:
		f = field.lower()
		if ("count(" in f or "sum(" in f or "avg(" in f) and "*" in f:
			return ["*"]

	return columns


def get_meta_and_docfield(fieldname, data):
	parenttype, fieldname = get_parenttype_and_fieldname(fieldname, data)
	meta = frappe.get_meta(parenttype)
	df = meta.get_field(fieldname)
	return meta, df


def update_wildcard_field_param(data):
	if (isinstance(data.fields, str) and data.fields == "*") or (
		isinstance(data.fields, list | tuple) and len(data.fields) == 1 and data.fields[0] == "*"
	):
		parent_type = data.parenttype or data.parent_doctype
		data.fields = get_permitted_fields(data.doctype, parenttype=parent_type, ignore_virtual=True)
		return True

	return False


def clean_params(data):
	for param in DISALLOWED_PARAMS:
		if param in data:
			del data[param]


def parse_json(data):
	if (filters := data.get("filters")) and isinstance(filters, str):
		data["filters"] = frappe.parse_json(filters)
	if (applied_filters := data.get("applied_filters")) and isinstance(applied_filters, str):
		data["applied_filters"] = frappe.parse_json(applied_filters)
	if (or_filters := data.get("or_filters")) and isinstance(or_filters, str):
		data["or_filters"] = frappe.parse_json(or_filters)
	if (fields := data.get("fields")) and isinstance(fields, str):
		data["fields"] = ["*"] if fields == "*" else frappe.parse_json(fields)
	if isinstance(data.get("docstatus"), str):
		data["docstatus"] = frappe.parse_json(data["docstatus"])
	if "save_user_settings" not in data:
		data["save_user_settings"] = True
	elif isinstance(data.get("save_user_settings"), str):
		data["save_user_settings"] = frappe.parse_json(data["save_user_settings"])
	if isinstance(data.get("start"), str):
		data["start"] = cint(data.get("start"))
	if isinstance(data.get("page_length"), str):
		data["page_length"] = cint(data.get("page_length"))


def get_parenttype_and_fieldname(field, data):
	if "." in field:
		parts = field.split(".")
		parenttype = parts[0]
		fieldname = parts[1]
		df = frappe.get_meta(data.doctype).get_field(parenttype)
		if not df and parenttype.startswith("tab"):
			# tabChild DocType.fieldname
			parenttype = parenttype[3:]
		else:
			# tablefield.fieldname
			parenttype = df.options
	else:
		parenttype = data.doctype
		fieldname = field.strip("`")

	return parenttype, fieldname


def get_result_key(field: str | dict, info: dict) -> str:
	"""Return the key a requested field gets in the result: its alias, else its fieldname."""
	if isinstance(field, str) and " as " in field:
		return field.split(" as ", 1)[1].strip(" '`\"")
	return info.get("fieldname")


def compress(data, args=None):
	"""separate keys and values"""
	from frappe.desk.query_report import add_total_row

	user_info = {}

	if not data:
		return data
	if args is None:
		args = {}
	values = []
	keys = list(data[0])
	for row in data:
		values.append([row.get(key) for key in keys])

		# add user info for assignments (avatar)
		if row.get("_assign", ""):
			for user in json.loads(row._assign):
				add_user_info(user, user_info)

	if args.get("add_total_row"):
		meta = frappe.get_meta(args.doctype)
		values = add_total_row(values, keys, meta)

	return {"keys": keys, "values": values, "user_info": user_info}


@frappe.whitelist(methods=["POST", "PUT"])
def save_report(name: str | int, doctype: str, report_settings: str):
	"""Save reports of type Report Builder from Report View"""

	if frappe.db.exists("Report", name):
		report = frappe.get_doc("Report", name)
		if report.is_standard == "Yes":
			frappe.throw(_("Standard Reports cannot be edited"))

		if report.report_type != "Report Builder":
			frappe.throw(_("Only reports of type Report Builder can be edited"))

		if report.owner != frappe.session.user and not frappe.has_permission("Report", "write", doc=report):
			frappe.throw(_("Insufficient Permissions for editing Report"), frappe.PermissionError)
	else:
		if not frappe.has_permission("Report", "create"):
			frappe.throw(_("You don't have permission to create Report records."), frappe.PermissionError)
		if not frappe.has_permission(doctype, "read"):
			frappe.throw(
				_("You don't have permission to create report for {0}").format(_(doctype)),
				frappe.PermissionError,
			)
		report = frappe.new_doc("Report")
		report.report_name = name
		report.ref_doctype = doctype

	settings = json.loads(report_settings)
	if isinstance(settings, dict) and isinstance(group_by := settings.get("group_by"), dict):
		_validate_group_by_args(group_by, report.ref_doctype)

	report.report_type = "Report Builder"
	report.json = report_settings
	report.save(ignore_permissions=True)
	frappe.msgprint(
		_("Report {0} saved").format(frappe.bold(report.name)),
		indicator="green",
		alert=True,
	)
	return report.name


@frappe.whitelist(methods=["POST", "DELETE"])
def delete_report(name: str | int):
	"""Delete reports of type Report Builder from Report View"""

	report = frappe.get_doc("Report", name)
	if report.is_standard == "Yes":
		frappe.throw(_("Standard Reports cannot be deleted"))

	if report.report_type != "Report Builder":
		frappe.throw(_("Only reports of type Report Builder can be deleted"))

	if report.owner != frappe.session.user and not frappe.has_permission("Report", "delete", doc=report):
		frappe.throw(_("Insufficient Permissions for deleting Report"), frappe.PermissionError)

	report.delete(ignore_permissions=True)
	frappe.msgprint(
		_("Report {0} deleted").format(frappe.bold(report.name)),
		indicator="green",
		alert=True,
	)


@frappe.whitelist(methods=["POST"])
@frappe.read_only()
def export_query():
	"""export from report builder"""
	from frappe.desk.utils import pop_csv_params

	form_params = get_form_params()
	form_params["limit_page_length"] = None

	form_params["as_list"] = True
	csv_params = pop_csv_params(form_params)
	# the report view sends this for its on-screen table; exports keep document names
	form_params.pop("with_link_titles", None)
	export_in_background = int(form_params.pop("export_in_background", 0))

	if export_in_background:
		if frappe.request and frappe.request.method != "POST":
			frappe.throw_permission_error()

		user = frappe.session.user
		user_email = frappe.get_cached_value("User", user, "email")
		frappe.enqueue(
			"frappe.desk.reportview.run_report_view_export_job",
			user_email=user_email,
			form_params=form_params,
			csv_params=csv_params,
			queue="long",
			now=frappe.flags.in_test,
		)

		frappe.msgprint(
			_(
				"Your report is being generated in the background. You will receive an email on {0} with a download link once it is ready."
			).format(user_email)
		)
		return

	return _export_query(form_params, csv_params)


def run_report_view_export_job(user_email, form_params, csv_params):
	from frappe.desk.utils import send_report_email

	report_name, file_extension, content = _export_query(form_params, csv_params, populate_response=False)
	send_report_email(user_email, report_name, file_extension, content, attached_to_name=report_name)


def _restrict_to_names(form_params, doctype, names):
	from frappe.types.filter import Filters

	filters = Filters(form_params.get("filters") or [], doctype=doctype)
	filters.append(("name", "in", names), doctype)
	form_params["filters"] = filters


def _export_query(form_params, csv_params, populate_response=True):
	from frappe.desk.utils import get_csv_bytes, provide_binary_file
	from frappe.utils.xlsxutils import get_default_xlsx_styles, handle_html, make_xlsx

	doctype = form_params.pop("doctype")
	check_owner = not frappe.permissions.can_export(doctype)
	if check_owner and not frappe.permissions.can_export(doctype, is_owner=True):
		raise frappe.PermissionError(_("You are not allowed to export {} doctype").format(doctype))
	if check_owner:
		owner_field = f"`tab{doctype}`.`owner`"
		if isinstance(form_params["fields"], list):
			form_params["fields"].append(owner_field)
		elif isinstance(form_params["fields"], tuple):
			form_params["fields"] = form_params["fields"] + (owner_field,)
		# such a user only reads their own rows, so grouping by owner splits no group
		if form_params.get("group_by"):
			form_params["group_by"] += f", {owner_field}"
	file_format_type = form_params.pop("file_format_type")
	title = form_params.pop("title", doctype)
	add_totals_row = cint(form_params.pop("add_totals_row", 0))
	translate_values = cint(form_params.pop("translate_values", 0))

	visible_names = form_params.pop("visible_names", None)
	if isinstance(visible_names, str):
		visible_names = frappe.parse_json(visible_names)
	if not (isinstance(visible_names, list) and visible_names):
		visible_names = None

	if selection := form_params.pop("selected_items", None):
		_restrict_to_names(form_params, doctype, frappe.parse_json(selection))

	# visible_names is the client's ordered display sequence
	# When present, take precedence over generic filters/order/pagination: fetch
	# exactly those rows, then reorder in Python below.
	# Mirrors the visible_idx pattern in Query Report.
	if visible_names:
		_restrict_to_names(form_params, doctype, visible_names)
		form_params["order_by"] = None
		form_params.pop("page_length", None)
		form_params.pop("limit_page_length", None)
		form_params.pop("start", None)

	make_access_log(
		doctype=doctype,
		file_type=file_format_type,
		report_name=form_params.report_name,
		filters=form_params.filters,
	)

	db_query = DatabaseQuery(doctype)
	ret = db_query.execute(**form_params)

	if visible_names:
		ret = _reorder_by_visible_names(ret, form_params.get("fields", []), doctype, visible_names)

	if check_owner:
		for row in ret:
			if row[-1] != frappe.session.user:
				raise frappe.PermissionError(_("You are not allowed to export {} doctype").format(doctype))
		ret = [row[:-1] for row in ret]
		db_query.fields = db_query.fields[:-1]

	if add_totals_row:
		ret = append_totals_row(ret, db_query.fields)

	fields_info = get_field_info(db_query.fields, doctype, form_params.get("group_by"))

	labels = [info["label"] for info in fields_info]
	sr_label = _("Sr")
	data = [[sr_label, *labels]]
	processed_data = []

	if frappe.local.lang == "en" or not translate_values:
		data.extend([i + 1, *list(row)] for i, row in enumerate(ret))
	elif translate_values:
		translatable_fields = [field["translatable"] for field in fields_info]
		processed_data = []
		for i, row in enumerate(ret):
			processed_row = [i + 1] + [
				_(value) if translatable_fields[idx] else value for idx, value in enumerate(row)
			]
			processed_data.append(processed_row)
		data.extend(processed_data)

	data = handle_duration_fieldtype_values(doctype, data, db_query.fields)

	if file_format_type == "CSV":
		file_extension = "csv"
		content = get_csv_bytes(
			[[handle_html(v) if isinstance(v, str) else v for v in r] for r in data],
			csv_params,
		)
	elif file_format_type == "Excel":
		file_extension = "xlsx"

		styles = get_default_xlsx_styles(
			columns=[
				{
					"fieldname": "sr",
					"label": sr_label,
					"fieldtype": "Int",
				},
				*fields_info,
			],
			data=data[1:],  # exclude header row
			has_total_row=bool(add_totals_row),
		)

		content = make_xlsx(data, doctype, styles=styles).getvalue()

	if not populate_response:
		return title, file_extension, content

	provide_binary_file(_(title), file_extension, content)


def _reorder_by_visible_names(ret, fields, doctype, visible_names):
	"""Reorder `ret` (list of row tuples, `as_list=True`) so that rows appear
	in the same order as `visible_names`. Rows whose primary key isn't in
	`visible_names` are dropped. If the primary key column can't be located in
	`fields`, `ret` is returned unchanged (server-order fallback).

	A child-table column makes several rows share one primary key, so rows are
	grouped per name and consumed in order: each occurrence of a name in
	`visible_names` takes that name's next unused row, instead of collapsing the
	group to a single row.

	Only the primary doctype's `name` column is a valid match.
	Using linked doctype's `name` as the reorder key
	would silently rebuild the export against the wrong identifier."""
	name_field = f"`tab{doctype}`.`name`"
	name_idx = None
	for i, field in enumerate(fields):
		if not isinstance(field, str):
			continue
		if field == name_field or field == "name":
			name_idx = i
			break
	if name_idx is None:
		return ret

	rows_by_name = {}
	for row in ret:
		rows_by_name.setdefault(row[name_idx], deque()).append(row)

	reordered = []
	for name in visible_names:
		group = rows_by_name.get(name)
		if group:
			reordered.append(group.popleft())
	return reordered


def append_totals_row(data, fields=None):
	if not data:
		return data
	data = list(data)
	totals = []
	totals.extend([""] * len(data[0]))
	# the total of group minimums / maximums is their minimum / maximum, not their sum
	functions = (
		[
			parse_aggregate_field(field)[0] if isinstance(field, dict) or "(" in field else None
			for field in fields
		]
		if fields
		else [None] * len(totals)
	)

	for row in data:
		for i in range(len(row)):
			if isinstance(row[i], float | int):
				if totals[i] == "" or functions[i] not in ("MIN", "MAX"):
					totals[i] = (totals[i] or 0) + (
						Decimal(str(row[i])) if isinstance(row[i], float) else row[i]
					)
				else:
					totals[i] = (min if functions[i] == "MIN" else max)(totals[i], row[i])

	totals = [float(total) if isinstance(total, Decimal) else total for total in totals]

	if not isinstance(totals[0], int | float):
		totals[0] = "Total"

	assert len(totals) == len(data[0]), "totals row must be as wide as a data row"
	data.append(totals)

	return data


def get_field_info(fields, parent_doctype, group_by: str | None = None):
	"""
	Get field's
		- fieldname
		- label
		- fieldtype
		- translatable
		- options (if any)

	:param fields: List of field names (can include child table fields and aggregate functions).
	:param parent_doctype: The main doctype from which the report is generated.
	"""
	from frappe.model.meta import get_default_df

	field_info = []

	for field in fields:
		try:
			doctype, fieldname = parse_field(field)
		except ValueError:
			# handles aggregate functions like COUNT, SUM, AVG etc.
			field_info.append(get_aggregate_field_info(field, parent_doctype, group_by))
			continue

		doctype = doctype or parent_doctype
		options = None
		ignore_user_permissions = 0

		# Special-case the primary `name` column on the parent doctype
		if doctype == parent_doctype and fieldname == "name":
			label = _("ID", context="Label of name column in report")
			fieldtype = "Data"
			translatable = True
		else:
			meta = frappe.get_meta(doctype)
			df = meta.get_field(fieldname) or get_default_df(fieldname)

			if df:
				fieldname = df.fieldname
				label = meta.get_label(fieldname) or ""
				if label:
					label = _(label, context=doctype)

				fieldtype = df.fieldtype
				translatable = df.translatable or False
				options = df.options
				ignore_user_permissions = df.ignore_user_permissions or 0

				if df.fieldtype == "Link" and options and frappe.get_meta(options).translated_doctype:
					translatable = True
			else:
				label = _(frappe.unscrub(fieldname))
				fieldtype = "Data"
				translatable = False

			if doctype != parent_doctype:
				# If the column is from a child table, append the child doctype.
				# For example, "Item Code (Sales Invoice Item)".
				label += f" ({_(doctype)})"

		field_info.append(
			{
				"fieldname": fieldname,
				"label": label,
				"fieldtype": fieldtype,
				"translatable": translatable,
				"options": options,
				"ignore_user_permissions": ignore_user_permissions,
			}
		)

	return field_info


def handle_duration_fieldtype_values(parent_doctype, data, fields):
	for field in fields:
		try:
			doctype, fieldname = parse_field(field)
		except ValueError:
			continue

		doctype = doctype or parent_doctype
		df = frappe.get_meta(doctype).get_field(fieldname)

		if df and df.fieldtype == "Duration":
			index = fields.index(field) + 1
			for i in range(1, len(data)):
				val_in_seconds = data[i][index]
				if val_in_seconds:
					duration_val = format_duration(val_in_seconds, df.hide_days)
					data[i][index] = duration_val
	return data


def parse_field(field: str | dict) -> tuple[str | None, str]:
	"""
	Parse a field into doctype and fieldname.

	:param field: The field string to parse.
	:returns: A tuple of (doctype, fieldname). Doctype is None if not specified.

	:raises ValueError: If the field contains aggregate functions.
	"""
	if isinstance(field, dict):  # for aggregates via qb
		raise ValueError

	key = field.split(" as ", 1)[0]

	if key.startswith(("count(", "sum(", "avg(")):
		raise ValueError

	if "." in key:
		table, column = key.split(".", 2)[:2]
		return table[4:-1], column.strip("`")

	return None, key.strip("`")


def parse_aggregate_field(field: str | dict) -> tuple[str, str]:
	"""
	Extract an aggregate function name (uppercase) and target SQL expression from an aggregate field.

	Example inputs and outputs:
	```
	_parse_aggregate_field("count(`tabSales Invoice`.`amount`) as _aggregate_column")
	>>> ("COUNT", "`tabSales Invoice`.`amount`")

	_parse_aggregate_field({"SUM": "`tabSales Invoice`.`amount`", "as": "_aggregate_column"})
	>>> ("SUM", "`tabSales Invoice`.`amount`")
	```
	"""
	if isinstance(field, dict):
		function = next(f for f in field if f != "as")
		return function.upper(), field[function]

	key = field.split(" as ", 1)[0]
	function, sep, rest = key.partition("(")
	return function.upper(), rest.rstrip(")") if sep else ""


def _aggregate_field_df(doctype: str, fieldname: str):
	if not doctype or not fieldname:
		return

	from frappe.model.meta import get_default_df

	meta = frappe.get_meta(doctype)
	if df := meta.get_field(fieldname):
		return df

	if df := get_default_df(fieldname):
		return df.update(label=meta.get_label(fieldname))


# NOTE: Parameter kept for handler signature consistency.
def _aggregate_count_column_info(doctype: str, fieldname: str) -> dict:
	return frappe._dict(
		{
			"label": _("Count"),
			"fieldtype": "Int",
			"translatable": False,
			"options": None,
		}
	)


def _aggregate_same_type_column_info(doctype: str, fieldname: str, function_label: str) -> dict:
	df = _aggregate_field_df(doctype, fieldname)
	label = _(df.label) if df and df.label else _(frappe.unscrub(fieldname))

	return frappe._dict(
		{
			"label": _("{0} of {1}").format(function_label, label),
			"fieldtype": df.fieldtype if df else "Float",
			"translatable": False,
			"options": df.options if df else None,
		}
	)


def _aggregate_sum_column_info(doctype: str, fieldname: str) -> dict:
	return _aggregate_same_type_column_info(doctype, fieldname, _("Sum"))


def _aggregate_min_column_info(doctype: str, fieldname: str) -> dict:
	return _aggregate_same_type_column_info(doctype, fieldname, _("Minimum"))


def _aggregate_max_column_info(doctype: str, fieldname: str) -> dict:
	return _aggregate_same_type_column_info(doctype, fieldname, _("Maximum"))


def _aggregate_avg_column_info(doctype: str, fieldname: str) -> dict:
	df = _aggregate_field_df(doctype, fieldname)
	label = _(df.label) if df and df.label else _(frappe.unscrub(fieldname))
	# average of Int can be a Float
	fieldtype = "Float" if not df or df.fieldtype == "Int" else df.fieldtype

	return frappe._dict(
		{
			"label": _("{0} of {1}").format(_("Average"), label),
			"fieldtype": fieldtype,
			"translatable": False,
			"options": df.options if df else None,
		}
	)


# Register new aggregate function handlers here.
AGGREGATE_FIELD_INFO_HANDLERS = {
	"COUNT": _aggregate_count_column_info,
	"SUM": _aggregate_sum_column_info,
	"AVG": _aggregate_avg_column_info,
	"MIN": _aggregate_min_column_info,
	"MAX": _aggregate_max_column_info,
}

assert set(AGGREGATE_FIELD_INFO_HANDLERS) == {fn.upper() for fn in SUPPORTED_AGGREGATE_FUNCTIONS}, (
	"aggregate field info handlers must stay in sync with SUPPORTED_AGGREGATE_FUNCTIONS"
)


def get_aggregate_field_info(field: str | dict, parent_doctype: str, group_by: str | None = None) -> dict:
	"""
	Build field info for an aggregate column (e.g. COUNT/SUM/AVG/MIN/MAX).

	Example:

	```
	get_aggregate_field_info("count(`tabSales Invoice`.`amount`) as total", "Sales Invoice")

	# Returns:
	{
	    "fieldname": "_aggregate_column",
	    "label": "Count",
	    "fieldtype": "Int",
	    "translatable": False,
	    "options": None,
	}
	```
	"""
	function, aggregate_on = parse_aggregate_field(field)
	doctype, fieldname = parse_field(aggregate_on)

	doctype = doctype or parent_doctype

	field_info = frappe._dict(
		{
			"label": _(function.capitalize()),
			"fieldtype": "Data",
			"translatable": False,
			"options": None,
		}
	)

	if handler := AGGREGATE_FIELD_INFO_HANDLERS.get(function):
		field_info = handler(doctype, fieldname)

	group_by_fieldnames = {parse_field(f.strip())[1] for f in group_by.split(",")} if group_by else set()
	if (
		field_info.fieldtype == "Currency"
		and field_info.options
		and ":" not in field_info.options
		and field_info.options not in group_by_fieldnames
	):
		field_info.fieldtype = "Float"
		field_info.options = None

	# dict fields carry their alias, e.g. `_aggregate_column_1` when there are several aggregates
	alias = field.get("as") if isinstance(field, dict) else None
	field_info["fieldname"] = alias or DEFAULT_AGGREGATE_FIELDNAME

	return field_info


@frappe.whitelist(methods=["POST", "DELETE"])
def delete_items():
	"""delete selected items"""
	if not (frappe.get_cached_value("User", frappe.session.user, "bulk_actions")):
		frappe.throw(_("You are not allowed to perform bulk actions."), frappe.PermissionError)

	items = sorted(frappe.parse_json(frappe.form_dict.get("items")), reverse=True)
	doctype = frappe.form_dict.get("doctype")

	if len(items) > 10:
		frappe.enqueue_task(
			method="frappe.desk.reportview.delete_bulk",
			doctype=doctype,
			items=items,
			task_name=_("Bulk Deletion"),
			queue="long",
			enqueue_after_commit=True,
		)
		return None

	return delete_bulk(doctype, items)


def delete_bulk(doctype, items):
	"""Delete documents one by one. Returns names that could not be deleted."""
	error_logs = {}
	task = frappe.get_current_task()
	undeleted_items = {}
	linked_with = {}

	for i, d in enumerate(items):
		message_count = len(frappe.message_log)
		try:
			frappe.flags.in_bulk_delete = True
			frappe.delete_doc(doctype, d)
			if task:
				task.publish_progress(
					percent=(i + 1) / len(items) * 100,
					stage=_("Deleting {0} of {1} ({2} failed)").format(
						i + 1, len(items), len(undeleted_items)
					),
				)
			elif len(items) >= 5:
				frappe.publish_realtime(
					"progress",
					dict(
						progress=[i + 1, len(items)],
						title=_("Deleting {0}").format(_(doctype)),
						description=d,
					),
					user=frappe.session.user,
				)
			# Commit after successful deletion
			frappe.db.commit()
		except Exception as e:
			# rollback if any record failed to delete
			# if not rollbacked, queries get committed on after_request method in app.py
			reasons = [
				"<br>".join(message.message) if message.as_list else cstr(message.message)
				for message in frappe.message_log[message_count:]
				if message.raise_exception
			]
			del frappe.message_log[message_count:]
			if frappe.flags.error_message:
				delete_denied = _("You need the '{0}' permission on {1} {2} to perform this action.")
				reasons.append(
					delete_denied.format(_("delete"), frappe.bold(_(doctype)), "")
					if frappe.flags.error_message
					== delete_denied.format(_("delete"), frappe.bold(_(doctype)), d)
					else frappe.flags.error_message
				)
				frappe.flags.error_message = None
			frappe.db.rollback()
			link_error = e.__context__ if isinstance(e.__context__, frappe.LinkExistsError) else e
			if isinstance(link_error, frappe.LinkExistsError) and link_error.linked_with:
				linked_with[d] = link_error.linked_with
				reasons = [] if link_error is e else [str(e)]
			elif not reasons:
				if d not in error_logs:
					error_logs[d] = frappe.log_error(
						title=f"Failed to delete {doctype} {d}", reference_doctype=doctype, reference_name=d
					)
				can_read_error_log = frappe.has_permission("Error Log")
				reasons = [
					_("Check the Error Log for more information: {0}").format(
						get_link_to_form("Error Log", error_logs[d].name)
					)
					if error_logs[d] and can_read_error_log
					else _("An unexpected error occurred. Please contact your System Manager.")
				]
			undeleted_items[d] = reasons

	if undeleted_items:
		documents_by_reason = {}
		for name, reasons in undeleted_items.items():
			for reason in reasons:
				documents_by_reason.setdefault(reason, []).append(name)

		if task:
			task.store_result(documents_by_reason)
			frappe.db.commit()  # nosemgrep: frappe-manual-commit
			if len(undeleted_items) == len(items):
				raise frappe.ValidationError(_("Failed to delete {0} documents").format(len(undeleted_items)))
			raise frappe.PartiallyCompleteError(
				_("{0} of {1} documents could not be deleted").format(len(undeleted_items), len(items))
			)

		links = {name: clean_html(get_link_to_form(doctype, name)) for name in undeleted_items}
		already_shown = set(linked_with)
		for name, reasons in undeleted_items.items():
			if any(links[name] in reason for reason in reasons):
				already_shown.add(name)

		message = []
		if linked_with:
			documents = "".join(f"<li>{links[name]}<br>{linked_with[name]}</li>" for name in linked_with)
			message.append(
				_("These documents are linked with other documents and cannot be deleted:")
				+ f"<ul>{documents}</ul>"
			)
		for reason, names in sorted(documents_by_reason.items(), key=lambda item: len(item[1])):
			documents = "".join(f"<li>{links[name]}</li>" for name in names if name not in already_shown)
			message.append(f"{reason}<ul>{documents}</ul>" if documents else reason)

		frappe.msgprint(
			message,
			as_list=True,
			indicator="red",
			is_minimizable=True,
			realtime=bool(frappe.job),
			title=_("Failed to delete {0} documents").format(len(undeleted_items)),
		)
		return list(undeleted_items)

	if not task:
		frappe.msgprint(
			_("Deleted {0} records from {1} doctype").format(len(items), doctype),
			realtime=True,
			title=_("Bulk Operation Successful"),
		)
	return []


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_sidebar_stats(
	stats: str | list[str], doctype: str, filters: str | list | dict[str, Any] | None = None
):
	if filters is None:
		filters = []

	if is_virtual_doctype(doctype):
		controller = get_controller(doctype)
		args = {"stats": stats, "filters": filters}
		data = frappe.call(controller.get_stats, args=args, **args)
	else:
		data = get_stats(stats, doctype, filters)

	return {"stats": data}


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_stats(stats: str | list, doctype: str, filters: str | list | dict | None = None):
	"""get tag info"""
	if filters is None:
		filters = []
	columns = frappe.parse_json(stats)
	if filters:
		filters = frappe.parse_json(filters)
	results = {}

	try:
		db_columns = frappe.db.get_table_columns(doctype)
	except (frappe.db.InternalError, frappe.db.ProgrammingError):
		# raised when _user_tags column is added on the fly
		# raised if its a virtual doctype
		db_columns = []

	for column in columns:
		if column not in db_columns:
			continue
		try:
			tag_count = frappe.get_list(
				doctype,
				fields=[column, {"COUNT": "*"}],
				filters=[*filters, [column, "!=", ""]],
				group_by=column,
				as_list=True,
				distinct=1,
			)

			if column == "_user_tags":
				results[column] = scrub_user_tags(tag_count)
				no_tag_count = frappe.get_list(
					doctype,
					fields=[column, {"COUNT": "1", "as": "count"}],
					filters=[*filters, [column, "in", ("", ",")]],
					group_by=column,
					order_by=column,
				)

				no_tag_count = no_tag_count[0].get("count", 0) if no_tag_count else 0

				results[column].append([_("No Tags"), no_tag_count])
			else:
				results[column] = tag_count

		except frappe.db.SQLError:
			pass
		except frappe.db.InternalError:
			# raised when _user_tags column is added on the fly
			pass

	return results


@frappe.whitelist(methods=["GET", "POST"])
@frappe.read_only()
def get_filter_dashboard_data(stats: str | list, doctype: str, filters: str | list | dict | None = None):
	"""get tags info"""
	tags = frappe.parse_json(stats)
	filters = frappe.parse_json(filters) or []
	stats = {}

	columns = frappe.db.get_table_columns(doctype)
	for tag in tags:
		if tag["name"] not in columns:
			continue
		tagcount = []
		if tag["type"] not in ["Date", "Datetime"]:
			from frappe.query_builder import Field, functions

			tagcount = frappe.get_list(
				doctype,
				fields=[tag["name"], {"COUNT": "*"}],
				filters=[*filters, functions.IfNull(Field(tag["name"]), "") != ""],
				group_by=tag["name"],
				as_list=True,
			)

		if tag["type"] not in [
			"Check",
			"Select",
			"Date",
			"Datetime",
			"Int",
			"Float",
			"Currency",
			"Percent",
		] and tag["name"] not in ["docstatus"]:
			stats[tag["name"]] = list(tagcount)
			if stats[tag["name"]]:
				data = [
					"No Data",
					frappe.get_list(
						doctype,
						fields=[tag["name"], {"COUNT": "*"}],
						filters=[*filters, "({0} = '' or {0} is null)".format(tag["name"])],
						as_list=True,
					)[0][1],
				]
				if data and data[1] != 0:
					stats[tag["name"]].append(data)
		else:
			stats[tag["name"]] = tagcount

	return stats


def scrub_user_tags(tagcount):
	"""rebuild tag list for tags"""
	rdict = {}
	tagdict = dict(tagcount)
	for t in tagdict:
		if not t:
			continue
		alltags = t.split(",")
		for tag in alltags:
			if tag:
				if tag not in rdict:
					rdict[tag] = 0

				rdict[tag] += tagdict[t]

	return [[tag, rdict[tag]] for tag in rdict]


# used in building query in queries.py
def get_match_cond(doctype, as_condition=True):
	from frappe.database.query import Engine

	engine = Engine()
	engine.get_query(doctype, db_query_compat=True)
	cond = engine.build_match_conditions(as_condition=as_condition)
	if not as_condition:
		return cond

	return ((" and (" + cond + ")") if cond else "").replace("%", "%%")


def build_match_conditions(doctype, user=None, as_condition=True):
	from frappe.database.query import Engine

	engine = Engine()
	engine.get_query(doctype, user=user, db_query_compat=True)
	match_conditions = engine.build_match_conditions(as_condition=as_condition)
	if as_condition:
		return match_conditions.replace("%", "%%")
	return match_conditions


def get_filters_cond(doctype, filters, conditions, ignore_permissions=None, with_match_conditions=False):
	filters = frappe.parse_json(filters)

	if filters:
		flt = filters
		if isinstance(filters, dict):
			filters = filters.items()
			flt = []
			for f in filters:
				if isinstance(f[1], str) and f[1][0] == "!":
					flt.append([doctype, f[0], "!=", f[1][1:]])
				elif isinstance(f[1], list | tuple) and f[1][0].lower() in (
					"=",
					">",
					"<",
					">=",
					"<=",
					"!=",
					"like",
					"not like",
					"in",
					"not in",
					"between",
					"is",
				):
					flt.append([doctype, f[0], f[1][0], f[1][1]])
				else:
					flt.append([doctype, f[0], "=", f[1]])

		from frappe.database.query import Engine

		engine = Engine()
		engine.get_query(doctype, ignore_permissions=ignore_permissions, db_query_compat=True)

		if with_match_conditions:
			if match_cond := engine.build_match_conditions():
				conditions.append(match_cond)

		engine.build_filter_conditions(flt, conditions)

		cond = " and " + " and ".join(conditions) if conditions else ""
	else:
		cond = ""
	return cond
