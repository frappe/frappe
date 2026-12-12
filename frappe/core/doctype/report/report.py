# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import datetime
import json
import math
import threading
from typing import TYPE_CHECKING

import frappe
from frappe import _, scrub
from frappe.core.doctype.custom_role.custom_role import get_custom_allowed_roles
from frappe.core.doctype.page.page import delete_custom_role
from frappe.desk.query_report import _run
from frappe.desk.reportview import (
	DEFAULT_AGGREGATE_FIELDNAME,
	append_totals_row,
	get_aggregate_field_info,
	get_aggregate_fieldname,
	normalize_group_by_settings,
)
from frappe.model.create_new import get_static_default_value
from frappe.model.document import Document
from frappe.model.file_script import FileScriptMixin
from frappe.modules import make_boilerplate
from frappe.modules.export_file import export_to_files
from frappe.utils import cast, cint, cstr, get_datetime, get_timedelta, now, nowtime, sbool

if TYPE_CHECKING:
	from frappe.utils.xlsxutils import XLSXMetadata

FRAMEWORK_FILTER_KEYS = ("translate_data", "prepared_report_name")


class Report(FileScriptMixin, Document):
	_DOCTYPE_NAME = "Report"
	file_script_field = "report_script"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.core.doctype.doctype_to_sync.doctype_to_sync import DoctypeToSync
		from frappe.core.doctype.has_role.has_role import HasRole
		from frappe.core.doctype.report_column.report_column import ReportColumn
		from frappe.core.doctype.report_filter.report_filter import ReportFilter
		from frappe.types import DF

		add_total_row: DF.Check
		add_translate_data: DF.Check
		columns: DF.Table[ReportColumn]
		default_letter_head: DF.Link | None
		default_print_format: DF.Link | None
		description: DF.SmallText | None
		disable_prepared_report_automation: DF.Check
		disabled: DF.Check
		doctype_to_sync: DF.Table[DoctypeToSync]
		documentation_url: DF.Data | None
		filters: DF.Table[ReportFilter]
		generate_csv: DF.Check
		is_standard: DF.Literal["No", "Yes"]
		javascript: DF.Code | None
		json: DF.Code | None
		module: DF.Link | None
		prepared_report: DF.Check
		query: DF.Code | None
		ref_doctype: DF.Link
		reference_report: DF.Data | None
		report_name: DF.Data
		report_script: DF.Code | None
		report_type: DF.Literal["Report Builder", "Query Report", "Script Report", "Custom Report"]
		roles: DF.Table[HasRole]
		script_source: DF.Literal["Database", "File"]
		site_print_defaults: DF.Check
		snapshot_report: DF.Check
		timeout: DF.Int
		validate_filters: DF.Check
	# end: auto-generated types

	def validate(self):
		"""only administrator can save standard report"""
		if not self.module:
			self.module = frappe.db.get_value("DocType", self.ref_doctype, "module")

		if not self.is_standard:
			self.is_standard = "No"
			if (
				frappe.session.user == "Administrator"
				and getattr(frappe.local.conf, "developer_mode", 0) == 1
			):
				self.is_standard = "Yes"

		if self.is_standard == "No":
			# allow only script manager to edit scripts
			if self.report_type not in ("Report Builder", "Custom Report"):
				frappe.only_for("Script Manager", True)

			if frappe.db.get_value("Report", self.name, "is_standard") == "Yes":
				frappe.throw(_("Cannot edit a standard report. Please duplicate and create a new report"))

		if self.is_standard == "Yes":
			self.validate_standard_report()

		if self.report_type == "Report Builder":
			self.update_report_json()

		if self.default_print_format and self.has_value_changed("default_print_format"):
			self.validate_default_print_format()

		if self.default_letter_head and self.has_value_changed("default_letter_head"):
			self.validate_default_letter_head()

		if self.validate_filters:
			self.validate_filter_rows()
		else:
			self.validate_list_filter_types()

		if self.is_file_script and (self.report_type != "Script Report" or self.is_standard != "No"):
			frappe.throw(_("Only non-standard Script Reports can keep their script in a File"))
		self.validate_file_script()

	def validate_filter_rows(self):
		for row in self.filters:
			if row.fieldtype == "Link" and not row.options:
				frappe.throw(
					_("Row #{0}: Link filter {1} needs a DocType in Options").format(
						row.idx, frappe.bold(_(row.label))
					),
					title=_("Invalid Filters"),
				)
			if row.wildcard_filter and row.fieldtype in ("MultiSelectList", "DateRange"):
				frappe.throw(
					_("Row #{0}: Wildcard Filter does not work for filter type {1}").format(
						row.idx, _(row.fieldtype)
					),
					title=_("Invalid Filters"),
				)

	def validate_list_filter_types(self):
		for row in self.filters:
			if row.fieldtype in ("MultiSelectList", "DateRange"):
				frappe.throw(
					_("Row #{0}: Filter type {1} needs {2} to be enabled").format(
						row.idx, _(row.fieldtype), frappe.bold(_("Validate Filters"))
					),
					title=_("Invalid Filters"),
				)

	def before_insert(self):
		self.set_doctype_roles()

	def onload(self):
		self.load_file_script()

	def on_update(self):
		self.export_doc()
		self.ensure_file_stub()

	def after_delete(self):
		self.remove_file_script()

	def before_export(self, doc):
		doc.prepared_report = 0
		doc.site_print_defaults = 0

	def on_trash(self):
		if self.is_standard == "Yes":
			if (
				not cint(getattr(frappe.local.conf, "developer_mode", 0))
				and not frappe.flags.in_migrate
				and not frappe.flags.in_patch
			):
				frappe.throw(_("You are not allowed to delete Standard Report"))

			if frappe.conf.developer_mode and not frappe.flags.in_test:
				frappe.db.after_commit(self.delete_report_folder)

		delete_custom_role("report", self.name)

	def clear_cache(self):
		from frappe.desk.doctype.sidebar.sidebar import clear_computed_base_for

		self.update_report_cache()
		# a module with no `Sidebar` has its sidebar computed from reports like this one
		clear_computed_base_for(self)
		return super().clear_cache()

	def update_report_cache(self):
		frappe.cache.delete_key("bootinfo")

	def delete_report_folder(self):
		from frappe.modules.export_file import delete_folder

		delete_folder(self.module, "Report", self.name)

	def get_permission_log_options(self, event=None):
		return {"fields": ["roles"]}

	def get_columns(self):
		return [d.as_dict(no_default_fields=True, no_child_table_fields=True) for d in self.columns]

	@frappe.whitelist(methods=["POST"])
	def set_doctype_roles(self):
		if not self.get("roles") and self.is_standard == "No":
			meta = frappe.get_meta(self.ref_doctype)
			if not meta.istable:
				roles = [{"role": d.role} for d in meta.permissions if d.permlevel == 0]
				self.set("roles", roles)

	def is_permitted(self, user=None):
		"""Return True if `Has Role` is not set or the user is allowed."""
		from frappe.utils import has_common

		allowed = [d.role for d in frappe.get_all("Has Role", fields=["role"], filters={"parent": self.name})]

		custom_roles = get_custom_allowed_roles("report", self.name)

		if custom_roles:
			allowed = custom_roles

		if not allowed:
			return True

		if has_common(frappe.get_roles(user), allowed):
			return True

	def update_report_json(self):
		if not self.json:
			self.json = "{}"

	def export_doc(self):
		if frappe.flags.in_import:
			return

		if self.is_standard == "Yes" and frappe.conf.developer_mode:
			export_to_files(record_list=[["Report", self.name]], record_module=self.module, create_init=True)

			self.create_report_py()

	def create_report_py(self):
		if self.report_type == "Script Report":
			make_boilerplate("controller.py", self, {"name": self.name})
			make_boilerplate("controller.js", self, {"name": self.name})

	def execute_query_report(self, filters):
		if not self.query:
			frappe.throw(_("Must specify a Query to run"), title=_("Report Document Error"))

		from frappe.utils.safe_exec import check_safe_sql_query

		check_safe_sql_query(self.query)

		frappe.db.begin(read_only=True)
		try:
			result = [list(t) for t in frappe.db.sql(self.query, filters)]
			columns = self.get_columns() or [cstr(c[0]) for c in frappe.db.get_description()]
		finally:
			# a raised query would leave the transaction open, blocking every later write
			frappe.db.rollback()

		return [columns, result]

	def execute_script_report(self, filters):
		# save the timestamp to automatically set to prepared
		threshold = 15

		executed_report = self.get("custom_report") or self.name

		start_time = datetime.datetime.now()
		prepared_report_watcher = None
		if not self.prepared_report and not self.disable_prepared_report_automation:
			prepared_report_watcher = threading.Timer(
				interval=threshold,
				function=enable_prepared_report,
				kwargs={"report": executed_report, "site": frappe.local.site},
			)
			prepared_report_watcher.start()

		# The JOB
		try:
			if self.is_standard == "Yes":
				if self.snapshot_report:
					res = self.execute_snapshot_report(filters)
				else:
					res = self.execute_module(filters)
			else:
				res = self.execute_script(filters)
		finally:
			prepared_report_watcher and prepared_report_watcher.cancel()

		execution_time = (datetime.datetime.now() - start_time).total_seconds()

		frappe.cache.hset("report_execution_time", executed_report, execution_time)

		return res

	def get_module_method(self, method):
		if method not in ("execute", "execute_snapshot_report", "get_xlsx_styles", "formatter"):
			raise Exception("Unknown report method")

		module = self.module or frappe.db.get_value("DocType", self.ref_doctype, "module")
		method_path = get_report_module_dotted_path(module, self.name) + "." + method
		return frappe.get_attr(method_path)

	def execute_module(self, filters):
		# report in python module
		return self.get_module_method("execute")(frappe._dict(filters))

	def execute_script(self, filters):
		from frappe.utils.safe_exec import safe_exec

		# server script
		loc = {"filters": frappe._dict(filters), "data": None, "result": None}
		if self.is_file_script:
			self.run_file_script(loc)
		else:
			safe_exec(self.report_script, None, loc, script_filename=f"Report {self.name}")
		if loc["data"]:
			return loc["data"]
		else:
			return self.get_columns(), loc["result"]

	def execute_snapshot_report(self, filters):
		try:
			execute_snapshot_report = self.get_module_method("execute_snapshot_report")
		except AttributeError:
			return [], []
		return execute_snapshot_report(frappe._dict(filters))

	def get_data(
		self,
		filters=None,
		limit=None,
		user=None,
		as_dict=False,
		ignore_prepared_report=False,
		are_default_filters=True,
	):
		if self.report_type in ("Query Report", "Script Report", "Custom Report"):
			columns, result = self.run_query_report(
				filters, user, ignore_prepared_report, are_default_filters
			)
		else:
			columns, result = self.run_standard_report(filters, limit, user)

		if as_dict:
			result = self.build_data_dict(result, columns)

		return columns, result

	def run_query_report(
		self, filters=None, user=None, ignore_prepared_report=False, are_default_filters=True
	):
		columns, result = [], []
		data = _run(
			report_name=self.name,
			filters=filters,
			user=user,
			ignore_prepared_report=ignore_prepared_report,
			are_default_filters=are_default_filters,
		)

		for d in data.get("columns"):
			if isinstance(d, dict):
				col = frappe._dict(d)
				if not col.fieldname:
					col.fieldname = col.label
				columns.append(col)
			else:
				fieldtype, options = "Data", None
				parts = d.split(":")
				if len(parts) > 1:
					if parts[1]:
						fieldtype, options = parts[1], None
						if fieldtype and "/" in fieldtype:
							fieldtype, options = fieldtype.split("/")

				columns.append(
					frappe._dict(label=parts[0], fieldtype=fieldtype, fieldname=parts[0], options=options)
				)

		result += data.get("result")

		return columns, result

	def run_standard_report(self, filters, limit, user):
		params = json.loads(self.json)
		columns = self.get_standard_report_columns(params)
		result = []
		order_by, group_by, aggregate_fields = self.get_standard_report_order_by(params)

		fields = [
			aggregate_fields.get(fieldname) or Report._format([doctype, fieldname])
			for fieldname, doctype in columns
		]
		_result = frappe.get_list(
			self.ref_doctype,
			fields=fields,
			filters=self.get_standard_report_filters(params, filters),
			order_by=order_by,
			group_by=group_by,
			as_list=True,
			limit=limit,
			user=user,
		)

		columns = self.build_standard_report_columns(columns, aggregate_fields, group_by)

		result = result + [list(d) for d in _result]

		if params.get("add_totals_row"):
			result = append_totals_row(result, fields)

		return columns, result

	@staticmethod
	def _format(parts):
		# sort by is saved as DocType.fieldname, covert it to sql
		return "`tab{}`.`{}`".format(*parts)

	def get_standard_report_columns(self, params) -> list[list[str, str]]:
		"""
		Return [[fieldname, doctype], ...] for standard report based on the fields/columns.
		"""
		if params.get("fields"):
			columns = params.get("fields")
		elif params.get("columns"):
			columns = params.get("columns")
		else:
			columns = [["name", self.ref_doctype]]
			columns.extend(
				[df.fieldname, self.ref_doctype]
				for df in frappe.get_meta(self.ref_doctype).fields
				if df.in_list_view
			)
		return columns

	def get_standard_report_filters(self, params, filters):
		_filters = params.get("filters") or []

		if filters:
			for key, value in filters.items():
				condition, _value = "=", value
				if isinstance(value, list | tuple):
					condition, _value = value
				_filters.append([key, condition, _value])

		return _filters

	def get_standard_report_order_by(self, params):
		aggregate_fields = {}
		if params.get("sort_by"):
			order_by = Report._format(params.get("sort_by").split(".")) + " " + params.get("sort_order")

		elif params.get("order_by"):
			order_by = params.get("order_by")
		else:
			order_by = Report._format([self.ref_doctype, "creation"]) + " desc"

		if params.get("sort_by_next"):
			order_by += (
				", "
				+ Report._format(params.get("sort_by_next").split("."))
				+ " "
				+ params.get("sort_order_next")
			)

		group_by = None
		if params.get("group_by"):
			group_by_settings = normalize_group_by_settings(params["group_by"])
			group_by = ", ".join(group_by_settings["group_by"])
			aggregate_fields = {
				get_aggregate_fieldname(i): get_group_by_field(aggregate, get_aggregate_fieldname(i))
				for i, aggregate in enumerate(group_by_settings["aggregates"])
			}
			order_by = f"{DEFAULT_AGGREGATE_FIELDNAME} desc"

		return order_by, group_by, aggregate_fields

	def build_standard_report_columns(self, columns, aggregate_fields, group_by):
		from frappe.model.meta import get_default_df

		report_columns = []

		for fieldname, doctype in columns:
			meta = frappe.get_meta(doctype)

			if meta_df := meta.get_field(fieldname):
				column = meta_df.as_dict()
			elif default_df := get_default_df(fieldname):
				column = default_df.copy()

				if not column.get("label"):
					column.label = meta.get_label(fieldname)

				# since name is the primary key for a document, it will always be a Link datatype
				if fieldname == "name":
					column.fieldtype = "Link"
					column.options = doctype
			else:
				if fieldname in aggregate_fields:
					column = get_aggregate_field_info(aggregate_fields[fieldname], doctype, group_by)
				else:
					column = frappe._dict(
						fieldname=fieldname,
						label=_(frappe.unscrub(fieldname)),
						fieldtype="Data",
					)

			report_columns.append(column)

		return report_columns

	def build_data_dict(self, result, columns):
		data = []
		for row in result:
			if isinstance(row, list | tuple):
				_row = frappe._dict()
				for i, val in enumerate(row):
					_row[columns[i].get("fieldname")] = val
			elif isinstance(row, dict):
				# no need to convert from dict to dict
				_row = frappe._dict(row)
			data.append(_row)

		return data

	def validate_standard_report(self):
		if frappe.session.user != "Administrator":
			frappe.throw(_("Only Administrator can save a standard report. Please rename and save."))

		if not cint(frappe.conf.developer_mode):
			frappe.throw(_("Standard reports can only be created in developer mode."))

	def validate_default_print_format(self):
		if not self.default_print_format:
			return

		pf = frappe.db.get_value(
			"Print Format",
			self.default_print_format,
			["report", "print_format_for", "disabled"],
			as_dict=True,
		)

		if not pf or pf.report != self.name or pf.print_format_for != "Report" or pf.disabled:
			frappe.throw(_("Selected Print Format is invalid for this Report."))

	def validate_default_letter_head(self, standard_only: bool = True) -> None:
		if not self.default_letter_head:
			return

		letter_head = frappe.db.get_value(
			"Letter Head",
			self.default_letter_head,
			["letter_head_for", "standard", "disabled"],
			as_dict=True,
		)

		if (
			not letter_head
			or letter_head.letter_head_for != "Report"
			or (standard_only and self.is_standard == "Yes" and letter_head.standard != "Yes")
			or letter_head.disabled
		):
			frappe.throw(
				_("Selected Letter Head '{0}' is invalid for '{1}' Report.").format(
					self.default_letter_head, self.name
				)
			)

	@frappe.whitelist(methods=["POST"])
	def set_print_defaults(self, print_format: str | None = None, letter_head: str | None = None) -> None:
		if not self.has_permission("write"):
			frappe.throw(_("You are not allowed to edit the report."))

		self.default_print_format = print_format
		self.default_letter_head = letter_head
		self.validate_default_print_format()
		self.validate_default_letter_head(standard_only=False)
		self.db_set(
			{
				"default_print_format": print_format,
				"default_letter_head": letter_head,
				"site_print_defaults": 1,
			},
			update_modified=False,
		)

	@frappe.whitelist(methods=["POST"])
	def toggle_disable(self, disable: bool):
		if not frappe.has_permission(self.doctype, "write", doc=self):
			frappe.throw(_("You are not allowed to edit the report."))

		self.db_set("disabled", cint(disable))

	def get_validated_filters(self, filters: dict, user: str) -> frappe._dict:
		"""Return the filter values with defaults applied, checked against the Report Filter rows and cast to their fieldtypes."""
		if not isinstance(filters, dict):
			frappe.throw(_("Filters must be an object of field names and values"), title=_("Invalid Filters"))

		rows_by_fieldname = {row.fieldname: row for row in self.filters}
		allowed_keys = set(rows_by_fieldname) | set(FRAMEWORK_FILTER_KEYS)
		if unknown_keys := set(filters) - allowed_keys:
			frappe.throw(
				_("Unknown filters: {0}").format(", ".join(sorted(unknown_keys))), title=_("Invalid Filters")
			)

		validated = frappe._dict({key: filters[key] for key in FRAMEWORK_FILTER_KEYS if key in filters})
		for row in sorted(self.filters, key=lambda row: row.options in rows_by_fieldname):
			value = filters[row.fieldname] if row.fieldname in filters else get_filter_default(row, user)
			if value in (None, "", []):
				if row.mandatory:
					frappe.throw(
						_("{0} is mandatory").format(frappe.bold(_(row.label))), title=_("Missing Filters")
					)
				continue

			if row.fieldtype == "MultiSelectList" and row.options in rows_by_fieldname:
				doctype_row = rows_by_fieldname[row.options]
				if not validated.get(doctype_row.fieldname):
					frappe.throw(
						_("{0} needs a value for {1}").format(
							frappe.bold(_(row.label)), frappe.bold(_(doctype_row.label))
						),
						title=_("Missing Filters"),
					)
				row = frappe._dict(row.as_dict(), options=validated[doctype_row.fieldname])

			validated[row.fieldname] = get_validated_value(row, value, user)

		return validated

	def get_xlsx_styles_from_module(self, metadata: XLSXMetadata) -> dict:
		if self.is_standard != "Yes" or self.report_type not in ("Query Report", "Script Report"):
			return

		try:
			method = self.get_module_method("get_xlsx_styles")
		except (AttributeError, ModuleNotFoundError):
			# Ignore if hook(method) is not defined
			return

		return method(metadata)

	def get_formatter_from_module(self):
		"""Return the module's `formatter(value, column, data, default_formatter)`, used by PDFs built on the server."""
		if self.is_standard != "Yes" or self.report_type != "Script Report":
			return

		try:
			return self.get_module_method("formatter")
		except AttributeError:
			return


def get_filter_default(row, user):
	if row.default == "__user":
		default = user
	elif row.default == "user_fullname":
		default = frappe.get_cached_value("User", user, "full_name")
	elif not row.default and row.fieldtype == "Link" and row.options != "User":
		default = get_link_user_default(row, user)
	elif row.fieldtype == "Datetime" and cstr(row.default).lower() == "now":
		default = now()
	elif row.fieldtype == "Time" and cstr(row.default).lower() == "now":
		default = nowtime()
	elif row.default:
		default = get_static_default_value(row, [], [])
	else:
		# A Select without a default stays empty: its first option is not a default.
		default = None

	if default and row.fieldtype == "MultiSelectList":
		return [default]
	if default and row.fieldtype == "DateRange":
		start, _sep, end = default.partition(",")
		return [start, end or start]
	return default


def get_link_user_default(row, user):
	user_default = frappe.defaults.get_user_default(row.fieldname, user)
	if (
		user_default
		and frappe.db.exists(row.options, user_default)
		and has_link_permission(row.options, user_default, user)
	):
		return user_default


def get_validated_value(row, value, user):
	if row.fieldtype in ("MultiSelectList", "DateRange"):
		item_type = str | datetime.date if row.fieldtype == "DateRange" else str
		if not isinstance(value, list | tuple) or not all(isinstance(item, item_type) for item in value):
			frappe.throw(
				_("{0} must be a list of values").format(frappe.bold(_(row.label))),
				title=_("Invalid Filters"),
			)

		if row.fieldtype == "DateRange":
			if len(value) != 2 or not all(value):
				frappe.throw(
					_("{0} must have a start and an end date").format(frappe.bold(_(row.label))),
					title=_("Invalid Filters"),
				)
			start, end = (get_validated_date(row, "Date", item) for item in value)
			if start > end:
				frappe.throw(
					_("{0} must not start after its end date").format(frappe.bold(_(row.label))),
					title=_("Invalid Filters"),
				)
			return [start, end]

		if row.options:
			for item in value:
				validate_link_value(row.options, item, user)
		return list(value)

	if row.fieldtype in ("Date", "Datetime", "Time"):
		return get_validated_date(row, row.fieldtype, value)

	if not isinstance(value, str | int | float):
		frappe.throw(
			_("{0} must be a single value").format(frappe.bold(_(row.label))),
			title=_("Invalid Filters"),
		)

	if row.fieldtype == "Select" and cstr(value) not in (options := (row.options or "").split("\n")):
		frappe.throw(
			_('Filter {0} cannot be "{1}". It should be one of "{2}"').format(
				frappe.bold(_(row.label)), value, '", "'.join(_(option) for option in options)
			),
			title=_("Invalid Filters"),
		)

	if row.fieldtype in ("Int", "Float", "Currency"):
		return get_validated_number(row, value)

	if row.fieldtype == "Check" and sbool(value) not in (0, 1):
		frappe.throw(
			_("{0} must be 0 or 1").format(frappe.bold(_(row.label))),
			title=_("Invalid Filters"),
		)

	if row.fieldtype == "Link" and not row.wildcard_filter:
		validate_link_value(row.options, cstr(value), user)

	return cast(row.fieldtype, value)


def get_validated_number(row, value):
	try:
		number = float(value)
	except ValueError:
		number = math.nan

	if not math.isfinite(number) or (row.fieldtype == "Int" and not number.is_integer()):
		frappe.throw(
			_("{0} must be a valid {1}").format(frappe.bold(_(row.label)), _(row.fieldtype)),
			title=_("Invalid Filters"),
		)

	return int(number) if row.fieldtype == "Int" else number


def get_validated_date(row, fieldtype, value):
	native_type = datetime.timedelta if fieldtype == "Time" else datetime.date
	parsed = None
	if isinstance(value, str | native_type):
		try:
			parsed = get_timedelta(value) if fieldtype == "Time" else get_datetime(value)
		except (ValueError, OverflowError):
			pass

	if parsed is None:
		frappe.throw(
			_("{0} must be a valid {1}").format(frappe.bold(_(row.label)), _(fieldtype)),
			title=_("Invalid Filters"),
		)

	return parsed.date() if fieldtype == "Date" else parsed


def validate_link_value(doctype, value, user):
	if not frappe.db.exists(doctype, value):
		frappe.throw(
			_("{0} {1} not found").format(_(doctype), value),
			frappe.LinkValidationError,
			title=_("Invalid Filters"),
		)

	if not has_link_permission(doctype, value, user):
		frappe.throw(
			_("You do not have permission to access {0}: {1}.").format(_(doctype), value),
			frappe.PermissionError,
			title=_("Invalid Filters"),
		)


def has_link_permission(doctype, value, user):
	return frappe.has_permission(doctype, "read", value, user=user) or frappe.has_permission(
		doctype, "select", value, user=user
	)


def is_prepared_report_enabled(report):
	return cint(frappe.db.get_value("Report", report, "prepared_report"))


def get_report_module_dotted_path(module, report_name):
	return (
		frappe.local.module_app[scrub(module)]
		+ "."
		+ scrub(module)
		+ ".report."
		+ scrub(report_name)
		+ "."
		+ scrub(report_name)
	)


def get_group_by_field(group_by_args: dict, fieldname: str = DEFAULT_AGGREGATE_FIELDNAME) -> dict:
	"""
	Build the group by field based on the aggregate function and aggregate on field.
	"""
	func_name = group_by_args["aggregate_function"].upper()
	aggregate_on = "*" if func_name == "COUNT" else group_by_args["aggregate_on"]

	return {func_name: aggregate_on, "as": fieldname}


def enable_prepared_report(report: str, site: str):
	frappe.init(site)
	frappe.connect()
	frappe.db.set_value("Report", report, "prepared_report", 1)
	frappe.db.commit()
	frappe.destroy()


def get_permission_query_conditions(user=None):
	"""Hide reports whose Has Role table is set but does not include any role held by the
	current user — mirroring the gate applied on the run path by get_report_doc()."""
	user = user or frappe.session.user
	user_roles = frappe.get_roles(user)
	escaped_roles = ", ".join(frappe.db.escape(r) for r in user_roles)

	if frappe.db.db_type == "postgres":
		role_condition = f"""(
			EXISTS (
				SELECT 1 FROM "tabCustom Role" cr
				JOIN "tabHas Role" hr ON hr.parent = cr.name AND hr.parenttype = 'Custom Role'
				WHERE cr.report = "tabReport"."name" AND hr.role IN ({escaped_roles})
			)
			OR (
				NOT EXISTS (
					SELECT 1 FROM "tabCustom Role" cr
					JOIN "tabHas Role" hr ON hr.parent = cr.name AND hr.parenttype = 'Custom Role'
					WHERE cr.report = "tabReport"."name"
				)
				AND (
					NOT EXISTS (
						SELECT 1 FROM "tabHas Role"
						WHERE "parenttype" = 'Report' AND "parent" = "tabReport"."name"
					)
					OR EXISTS (
						SELECT 1 FROM "tabHas Role"
						WHERE "parenttype" = 'Report' AND "parent" = "tabReport"."name"
						AND "role" IN ({escaped_roles})
					)
				)
			)
		)"""
		return role_condition

	role_condition = f"""(
		EXISTS (
			SELECT 1 FROM `tabCustom Role` cr
			JOIN `tabHas Role` hr ON hr.parent = cr.name AND hr.parenttype = 'Custom Role'
			WHERE cr.report = `tabReport`.`name` AND hr.role IN ({escaped_roles})
		)
		OR (
			NOT EXISTS (
				SELECT 1 FROM `tabCustom Role` cr
				JOIN `tabHas Role` hr ON hr.parent = cr.name AND hr.parenttype = 'Custom Role'
				WHERE cr.report = `tabReport`.`name`
			)
			AND (
				NOT EXISTS (
					SELECT 1 FROM `tabHas Role`
					WHERE `parenttype` = 'Report' AND `parent` = `tabReport`.`name`
				)
				OR EXISTS (
					SELECT 1 FROM `tabHas Role`
					WHERE `parenttype` = 'Report' AND `parent` = `tabReport`.`name`
					AND `role` IN ({escaped_roles})
				)
			)
		)
	)"""
	return role_condition


def has_permission(doc, ptype=None, user=None, debug=False):
	if ptype in ("read", "report") and not doc.is_permitted(user):
		return False
	return True
