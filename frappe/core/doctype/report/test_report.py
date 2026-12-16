# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import json
import os
import threading
from unittest.mock import MagicMock, patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.custom.doctype.customize_form.customize_form import reset_customization
from frappe.desk.query_report import add_total_row, run, save_report
from frappe.desk.reportview import delete_report
from frappe.desk.reportview import save_report as _save_report
from frappe.model import file_script
from frappe.tests import IntegrationTestCase

EXTRA_TEST_RECORD_DEPENDENCIES = ["User"]


class TestReport(IntegrationTestCase):
	@classmethod
	def setUpClass(cls) -> None:
		cls.enterClassContext(cls.enable_safe_exec())
		return super().setUpClass()

	def setUp(self):
		frappe.local.has_run_sandboxed_code = False

	def test_aggregate_column_field_info(self):
		"""Aggregate column gets proper label and fieldtype"""
		from frappe.core.doctype.report.report import get_group_by_field
		from frappe.desk.reportview import get_aggregate_field_info

		cases = [
			({"aggregate_function": "count"}, "Count", "Int"),
			(
				{"aggregate_function": "sum", "aggregate_on": "`tabUser`.`simultaneous_sessions`"},
				"Sum of Simultaneous Sessions",
				"Int",
			),
			(
				{"aggregate_function": "avg", "aggregate_on": "`tabUser`.`simultaneous_sessions`"},
				"Average of Simultaneous Sessions",
				"Float",
			),
			(
				{"aggregate_function": "min", "aggregate_on": "`tabUser`.`simultaneous_sessions`"},
				"Minimum of Simultaneous Sessions",
				"Int",
			),
			(
				{"aggregate_function": "max", "aggregate_on": "`tabUser`.`last_active`"},
				"Maximum of Last Active",
				"Datetime",
			),
			(
				{"aggregate_function": "max", "aggregate_on": "`tabUser`.`creation`"},
				"Maximum of Created On",
				"Datetime",
			),
		]

		for args, expected_label, expected_fieldtype in cases:
			with self.subTest(aggregate_function=args["aggregate_function"]):
				info = get_aggregate_field_info(get_group_by_field(args), "User")
				self.assertEqual(info["label"], expected_label)
				self.assertEqual(info["fieldtype"], expected_fieldtype)

	def test_aggregate_column_drops_currency_the_grouped_row_cannot_resolve(self):
		from frappe.core.doctype.report.report import get_group_by_field
		from frappe.desk.reportview import get_aggregate_field_info

		grand_total = frappe._dict(fieldtype="Currency", options="currency", label="Grand Total")
		for group_by, expected_fieldtype in (("customer", "Float"), ("currency", "Currency")):
			with self.subTest(group_by=group_by):
				with patch("frappe.desk.reportview._aggregate_field_df", return_value=grand_total):
					info = get_aggregate_field_info(
						get_group_by_field(
							{"aggregate_function": "sum", "aggregate_on": "`tabSales Invoice`.`grand_total`"}
						),
						"Sales Invoice",
						f"`tabSales Invoice`.`{group_by}`",
					)
				self.assertEqual(info["fieldtype"], expected_fieldtype)

	def test_parse_aggregate_field(self):
		"""parse_aggregate_field extracts function name and target from aggregate field"""
		from frappe.desk.reportview import parse_aggregate_field

		cases = [
			# dict form (produced by setup_group_by for qb)
			(
				{"COUNT": "`tabSales Invoice`.`name`", "as": "_aggregate_column"},
				("COUNT", "`tabSales Invoice`.`name`"),
			),
			(
				{"SUM": "`tabSales Invoice`.`amount`", "as": "_aggregate_column"},
				("SUM", "`tabSales Invoice`.`amount`"),
			),
			# lowercase function in dict is normalized to uppercase
			(
				{"avg": "`tabSales Invoice`.`amount`"},
				("AVG", "`tabSales Invoice`.`amount`"),
			),
			# string form with " as " alias
			(
				"count(`tabSales Invoice`.`amount`) as _aggregate_column",
				("COUNT", "`tabSales Invoice`.`amount`"),
			),
			# string form without alias
			(
				"sum(`tabSales Invoice`.`amount`)",
				("SUM", "`tabSales Invoice`.`amount`"),
			),
		]

		for field, expected in cases:
			with self.subTest(field=field):
				self.assertEqual(parse_aggregate_field(field), expected)

	def test_report_builder(self):
		if frappe.db.exists("Report", "User Activity Report"):
			frappe.delete_doc("Report", "User Activity Report")

		with open(os.path.join(os.path.dirname(__file__), "user_activity_report.json")) as f:
			frappe.get_doc(json.loads(f.read())).insert()

		report = frappe.get_doc("Report", "User Activity Report")
		columns, data = report.get_data()
		self.assertEqual(columns[0].get("label"), "ID")
		self.assertEqual(columns[1].get("label"), "User Type")
		self.assertTrue("Administrator" in [d[0] for d in data])

	def test_report_builder_multiple_group_by_and_aggregates(self):
		report = frappe.get_doc(
			{
				"doctype": "Report",
				"report_name": frappe.generate_hash(),
				"ref_doctype": "User",
				"report_type": "Report Builder",
				"is_standard": "No",
				"json": json.dumps(
					{
						"fields": [
							["user_type", "User"],
							["enabled", "User"],
							["_aggregate_column", "User"],
							["_aggregate_column_1", "User"],
						],
						"group_by": {
							"group_by": ["`tabUser`.`user_type`", "`tabUser`.`enabled`"],
							"aggregates": [
								{"aggregate_function": "count"},
								{
									"aggregate_function": "sum",
									"aggregate_on": "`tabUser`.`simultaneous_sessions`",
								},
							],
						},
					}
				),
			}
		).insert()
		self.addCleanup(report.delete)

		columns, data = report.get_data()
		self.assertEqual(
			[c.fieldname for c in columns],
			["user_type", "enabled", "_aggregate_column", "_aggregate_column_1"],
		)
		self.assertEqual(columns[2].label, "Count")
		self.assertEqual(columns[3].label, "Sum of Simultaneous Sessions")

		from frappe.desk.reportview import get_field_info

		export_info = get_field_info(
			[
				"`tabUser`.`user_type`",
				{"COUNT": "*", "as": "_aggregate_column"},
				{"SUM": "`tabUser`.`simultaneous_sessions`", "as": "_aggregate_column_1"},
			],
			"User",
			"`tabUser`.`user_type`, `tabUser`.`enabled`",
		)
		self.assertEqual(
			[i.get("fieldname") for i in export_info],
			["user_type", "_aggregate_column", "_aggregate_column_1"],
		)

		expected = frappe.get_all(
			"User",
			fields=["user_type", "enabled", {"COUNT": "*", "as": "count"}],
			group_by="user_type, enabled",
			as_list=True,
		)
		self.assertEqual(
			sorted((row[0], row[1], row[2]) for row in data), sorted(tuple(row) for row in expected)
		)

	def test_saved_report_with_multiple_group_by_runs_as_user(self):
		user = create_user("test_report_group_by@example.com", "System Manager")

		def save(name, group_by, fields):
			settings = {
				"filters": [],
				"fields": [[fieldname, "User"] for fieldname in fields],
				"order_by": "_aggregate_column desc",
				"group_by": group_by,
			}
			return frappe.get_doc("Report", _save_report(name, "User", json.dumps(settings)))

		with self.set_user(user.name):
			report = save(
				"Test Multi Group By",
				{
					"group_by": ["`tabUser`.`user_type`", "`tabUser`.`enabled`"],
					"aggregates": [
						{"aggregate_function": "count"},
						{"aggregate_function": "avg", "aggregate_on": "`tabUser`.`simultaneous_sessions`"},
					],
				},
				["user_type", "enabled", "_aggregate_column", "_aggregate_column_1"],
			)
			columns, data = report.get_data()
			self.assertEqual(
				[(c.fieldname, c.label) for c in columns],
				[
					("user_type", "User Type"),
					("enabled", "Enabled"),
					("_aggregate_column", "Count"),
					("_aggregate_column_1", "Average of Simultaneous Sessions"),
				],
			)
			expected = frappe.get_list(
				"User",
				fields=[
					"user_type",
					"enabled",
					{"COUNT": "*", "as": "count"},
					{"AVG": "simultaneous_sessions", "as": "average"},
				],
				group_by="user_type, enabled",
				as_list=True,
			)
			self.assertEqual(sorted(map(tuple, data)), sorted(map(tuple, expected)))

			legacy_report = save(
				"Test Legacy Group By",
				{
					"group_by": "`tabUser`.`user_type`",
					"aggregate_function": "sum",
					"aggregate_on": "`tabUser`.`simultaneous_sessions`",
				},
				["user_type", "_aggregate_column"],
			)
			columns, data = legacy_report.get_data()
			self.assertEqual(columns[-1].fieldname, "_aggregate_column")
			self.assertEqual(columns[-1].label, "Sum of Simultaneous Sessions")
			expected = frappe.get_list(
				"User",
				fields=["user_type", {"SUM": "simultaneous_sessions", "as": "total"}],
				group_by="user_type",
				as_list=True,
			)
			self.assertEqual(sorted((row[0], row[-1]) for row in data), sorted(map(tuple, expected)))

			min_max_report = save(
				"Test Min Max Group By",
				{
					"group_by": ["`tabUser`.`user_type`"],
					"aggregates": [
						{"aggregate_function": "min", "aggregate_on": "`tabUser`.`simultaneous_sessions`"},
						{"aggregate_function": "max", "aggregate_on": "`tabUser`.`last_active`"},
					],
				},
				["user_type", "_aggregate_column", "_aggregate_column_1"],
			)
			columns, data = min_max_report.get_data()
			self.assertEqual(
				[(c.fieldname, c.label, c.fieldtype) for c in columns[1:]],
				[
					("_aggregate_column", "Minimum of Simultaneous Sessions", "Int"),
					("_aggregate_column_1", "Maximum of Last Active", "Datetime"),
				],
			)
			expected = frappe.get_list(
				"User",
				fields=[
					"user_type",
					{"MIN": "simultaneous_sessions", "as": "minimum"},
					{"MAX": "last_active", "as": "maximum"},
				],
				group_by="user_type",
				as_list=True,
			)
			self.assertEqual(sorted(map(tuple, data)), sorted(map(tuple, expected)))

			for invalid in (
				{"group_by": ["`tabUser`.`user_type`"], "aggregates": [{"aggregate_function": "median"}]},
				{"group_by": ["`tabUser`.`no_such_field`"], "aggregates": [{"aggregate_function": "count"}]},
				{
					"group_by": ["`tabHas Role`.`role`"],
					"aggregates": [
						{"aggregate_function": "count"},
						{"aggregate_function": "sum", "aggregate_on": "`tabBlock Module`.`idx`"},
					],
				},
				{
					"group_by": ["`tabUser`.`user_type`"],
					"aggregates": [{"aggregate_function": "sum", "aggregate_on": "`tabHas Role`.`idx`"}],
				},
			):
				with self.subTest(group_by=invalid), self.assertRaises(frappe.DataError):
					save("Test Invalid Group By", invalid, ["user_type"])

	def test_normalize_legacy_group_by_settings(self):
		from frappe.desk.reportview import normalize_group_by_settings

		self.assertEqual(
			normalize_group_by_settings(
				{
					"group_by": "`tabUser`.`user_type`",
					"aggregate_function": "sum",
					"aggregate_on": "`tabUser`.`simultaneous_sessions`",
				}
			),
			{
				"group_by": ["`tabUser`.`user_type`"],
				"aggregates": [
					{"aggregate_function": "sum", "aggregate_on": "`tabUser`.`simultaneous_sessions`"}
				],
			},
		)

	def test_query_report(self):
		report = frappe.get_doc("Report", "Permitted Documents For User")
		columns, data = report.get_data(filters={"user": "Administrator", "doctype": "DocType"})
		self.assertEqual(columns[0].get("label"), "Name")
		self.assertEqual(columns[1].get("label"), "Module")
		self.assertTrue("User" in [d.get("name") for d in data])

	def test_failed_query_report_leaves_connection_writable(self):
		"""A failing query must not strand the connection in the read only transaction."""
		report = frappe.get_doc(
			{
				"doctype": "Report",
				"report_name": frappe.generate_hash(),
				"ref_doctype": "ToDo",
				"report_type": "Query Report",
				"is_standard": "No",
				"query": "select * from `tabNoSuchTable`",
			}
		).insert()
		self.addCleanup(report.delete)

		with self.assertRaises(Exception):
			report.execute_query_report({})

		# the assertion: this insert raises InReadOnlyMode if the transaction is still open
		todo = frappe.get_doc({"doctype": "ToDo", "description": frappe.generate_hash()}).insert()
		self.addCleanup(todo.delete)

	def test_save_or_delete_report(self):
		"""Test for validations when editing / deleting report of type Report Builder"""

		try:
			report = frappe.get_doc(
				{
					"doctype": "Report",
					"ref_doctype": "User",
					"report_name": "Test Delete Report",
					"report_type": "Report Builder",
					"is_standard": "No",
				}
			).insert()

			# Check for PermissionError
			create_user("test_report_owner@example.com", "Website Manager")
			frappe.set_user("test_report_owner@example.com")
			self.assertRaises(frappe.PermissionError, delete_report, report.name)

			# Check for Report Type
			frappe.set_user("Administrator")
			report.db_set("report_type", "Custom Report")
			self.assertRaisesRegex(
				frappe.ValidationError,
				"Only reports of type Report Builder can be deleted",
				delete_report,
				report.name,
			)

			# Check if creating and deleting works with proper validations
			frappe.set_user("test@example.com")
			report_name = _save_report(
				"Dummy Report",
				"User",
				json.dumps(
					[
						{
							"fieldname": "email",
							"fieldtype": "Data",
							"label": "Email",
							"insert_after_index": 0,
							"link_field": "name",
							"doctype": "User",
							"options": "Email",
							"width": 100,
							"id": "email",
							"name": "Email",
						}
					]
				),
			)

			doc = frappe.get_doc("Report", report_name)
			delete_report(doc.name)

		finally:
			frappe.set_user("Administrator")
			frappe.db.rollback()

	def test_custom_report(self):
		reset_customization("User")
		custom_report_name = save_report(
			"Permitted Documents For User",
			"Permitted Documents For User Custom",
			json.dumps(
				[
					{
						"fieldname": "email",
						"fieldtype": "Data",
						"label": "Email",
						"insert_after_index": 0,
						"link_field": "name",
						"doctype": "User",
						"options": "Email",
						"width": 100,
						"id": "email",
						"name": "Email",
					}
				]
			),
			json.dumps({"user": "Administrator", "doctype": "User"}),
		)
		custom_report = frappe.get_doc("Report", custom_report_name)
		columns, result = custom_report.run_query_report(user=frappe.session.user)

		self.assertListEqual(["email"], [column.get("fieldname") for column in columns])
		admin_dict = frappe.core.utils.find(result, lambda d: d["name"] == "Administrator")
		self.assertDictEqual(
			{
				"name": "Administrator",
				"user_type": "System User",
				"email": "admin@example.com",
			},
			admin_dict,
		)

	def test_report_with_custom_column(self):
		reset_customization("User")
		response = run(
			"Permitted Documents For User",
			filters={"user": "Administrator", "doctype": "User"},
			custom_columns=[
				{
					"fieldname": "full_name",
					"fieldtype": "Data",
					"label": "Full Name",
					"insert_after_index": 0,
					"link_field": "name",
					"doctype": "User",
					"width": 100,
					"id": "full_name",
					"name": "Full Name",
				}
			],
		)
		result = response.get("result")
		columns = response.get("columns")
		self.assertListEqual(
			["name", "full_name", "email", "user_type"],
			[column.get("fieldname") for column in columns],
		)
		admin_dict = frappe.core.utils.find(result, lambda d: d["name"] == "Administrator")
		self.assertDictEqual(
			{
				"name": "Administrator",
				"full_name": "Administrator",
				"user_type": "System User",
				"email": "admin@example.com",
			},
			admin_dict,
		)

	def test_report_permissions(self):
		# create role "Test Has Role"
		if not frappe.db.exists("Role", "Test Has Role"):
			frappe.get_doc({"doctype": "Role", "role_name": "Test Has Role"}).insert(ignore_permissions=True)

		# create report "Test Report"
		if not frappe.db.exists("Report", "Test Report"):
			report = frappe.get_doc(
				{
					"doctype": "Report",
					"ref_doctype": "User",
					"report_name": "Test Report",
					"report_type": "Query Report",
					"is_standard": "No",
					"roles": [{"role": "Test Has Role"}],
				}
			).insert(ignore_permissions=True)
		else:
			report = frappe.get_doc("Report", "Test Report")

		with self.set_user("test@example.com"):
			# remove role "Test Has Role" from user if found
			frappe.db.delete("Has Role", {"parent": frappe.session.user, "role": "Test Has Role"})
			self.assertNotEqual(report.is_permitted(), True)

	def test_report_custom_permissions(self):
		# delete custom role if exists
		frappe.db.delete("Custom Role", {"report": "Test Custom Role Report"})

		# create report if not exists
		if not frappe.db.exists("Report", "Test Custom Role Report"):
			report = frappe.get_doc(
				{
					"doctype": "Report",
					"ref_doctype": "User",
					"report_name": "Test Custom Role Report",
					"report_type": "Query Report",
					"is_standard": "No",
					"roles": [{"role": "_Test Role"}, {"role": "System Manager"}],
				}
			).insert(ignore_permissions=True)
		else:
			report = frappe.get_doc("Report", "Test Custom Role Report")

		# check report is permitted without custom role created
		with self.set_user("test@example.com"):
			self.assertEqual(report.is_permitted(), True)

		# create custom role for report
		frappe.get_doc(
			{
				"doctype": "Custom Role",
				"report": "Test Custom Role Report",
				"roles": [{"role": "_Test Role 2"}],
				"ref_doctype": "User",
			}
		).insert(ignore_permissions=True)

		# check report is not permitted with custom role created
		with self.set_user("test@example.com"):
			self.assertNotEqual(report.is_permitted(), True)

	# test for the `_format` method if report data doesn't have sort_by parameter
	def test_format_method(self):
		if frappe.db.exists("Report", "User Activity Report Without Sort"):
			frappe.delete_doc("Report", "User Activity Report Without Sort")
		with open(os.path.join(os.path.dirname(__file__), "user_activity_report_without_sort.json")) as f:
			frappe.get_doc(json.loads(f.read())).insert()

		report = frappe.get_doc("Report", "User Activity Report Without Sort")
		columns, data = report.get_data()

		self.assertEqual(columns[0].get("label"), "ID")
		self.assertEqual(columns[1].get("label"), "User Type")
		self.assertTrue("Administrator" in [d[0] for d in data])
		frappe.delete_doc("Report", "User Activity Report Without Sort")

	def test_non_standard_script_report(self):
		report_name = "Test Non Standard Script Report"
		if not frappe.db.exists("Report", report_name):
			report = frappe.get_doc(
				{
					"doctype": "Report",
					"ref_doctype": "User",
					"report_name": report_name,
					"report_type": "Script Report",
					"is_standard": "No",
				}
			).insert(ignore_permissions=True)
		else:
			report = frappe.get_doc("Report", report_name)

		report.report_script = """
totals = {}
for user in frappe.get_all('User', fields = ['name', 'user_type', 'creation']):
    if not user.user_type in totals:
        totals[user.user_type] = 0
    totals[user.user_type] = totals[user.user_type] + 1

data = [
    [
        {'fieldname': 'type', 'label': 'Type'},
        {'fieldname': 'value', 'label': 'Value'}
    ],
    [
        {"type":key, "value": value} for key, value in totals.items()
    ]
]
"""
		report.save()
		data = report.get_data()

		# check columns
		self.assertEqual(data[0][0]["label"], "Type")

		# check values
		self.assertTrue("System User" in [d.get("type") for d in data[1]])

	def test_script_report_with_columns(self):
		report_name = "Test Script Report With Columns"

		if frappe.db.exists("Report", report_name):
			frappe.delete_doc("Report", report_name)

		report = frappe.get_doc(
			{
				"doctype": "Report",
				"ref_doctype": "User",
				"report_name": report_name,
				"report_type": "Script Report",
				"is_standard": "No",
				"columns": [
					dict(fieldname="type", label="Type", fieldtype="Data"),
					dict(fieldname="value", label="Value", fieldtype="Int"),
				],
			}
		).insert(ignore_permissions=True)

		report.report_script = """
totals = {}
for user in frappe.get_all('User', fields = ['name', 'user_type', 'creation']):
    if not user.user_type in totals:
        totals[user.user_type] = 0
    totals[user.user_type] = totals[user.user_type] + 1

result = [
        {"type":key, "value": value} for key, value in totals.items()
    ]
"""

		report.save()
		data = report.get_data()

		# check columns
		self.assertEqual(data[0][0]["label"], "Type")

		# check values
		self.assertTrue("System User" in [d.get("type") for d in data[1]])

	def test_file_script_report_runs_plain_python(self):
		report = frappe.get_doc(
			doctype="Report",
			ref_doctype="User",
			report_name="Test File Script Report",
			report_type="Script Report",
			is_standard="No",
			script_source="File",
			columns=[dict(fieldname="user_type", label="User Type", fieldtype="Data")],
		).insert(ignore_permissions=True)
		path = file_script.get_path(report)
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		self.assertTrue(path.endswith("scripts/report/Test File Script Report.py"))
		self.assertTrue(os.path.exists(path))

		with open(path, "w") as f:
			f.write("from frappe.utils import cstr\nresult = [{'user_type': cstr(filters.user_type)}]\n")
		columns, result = report.get_data(filters={"user_type": "System User"})

		self.assertEqual(columns[0]["label"], "User Type")
		self.assertEqual(result, [{"user_type": "System User"}])
		self.assertFalse(frappe.db.get_value("Report", report.name, "report_script"))

		report.delete()
		frappe.db.before_commit.run()
		frappe.db.transaction_writes = 0
		frappe.db.after_commit.run()
		self.assertFalse(os.path.exists(path))

	def test_file_script_report_cannot_replace_request_flags(self):
		report = frappe.get_doc(
			doctype="Report",
			ref_doctype="User",
			report_name="Test File Script Flags",
			report_type="Script Report",
			is_standard="No",
			script_source="File",
		).insert(ignore_permissions=True)
		self.addCleanup(report.delete)
		path = file_script.get_path(report)
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		request_flags = frappe.flags

		with open(path, "w") as f:
			f.write("frappe.flags = frappe._dict()\nresult = []\n")
		with self.assertRaises(frappe.ValidationError) as raised:
			report.get_data()

		self.assertIs(frappe.flags, request_flags)
		self.assertIn("cannot replace frappe.flags", str(raised.exception))
		self.assertNotIn("frappe.response", str(raised.exception))

	def test_file_script_report_code_shows_to_its_editors(self):
		report = frappe.get_doc(
			doctype="Report",
			ref_doctype="User",
			report_name="Test File Script Editors",
			report_type="Script Report",
			is_standard="No",
			script_source="File",
		).insert(ignore_permissions=True)
		self.addCleanup(report.delete)
		with open(file_script.get_path(report), "w") as f:
			f.write("result = []\n")
		report_manager = frappe.get_doc(
			doctype="User",
			email="test-report-manager@example.com",
			first_name="Report Manager",
			send_welcome_email=0,
			roles=[{"role": "Report Manager"}],
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "User", report_manager.name, force=True)

		for user, expected in ((report_manager.name, "result = []\n"), ("Guest", "")):
			with self.set_user(user):
				form = frappe.get_doc("Report", report.name)
				form.run_method("onload")
				self.assertEqual(form.report_script, expected)

	def test_only_script_reports_keep_their_script_in_a_file(self):
		report = frappe.get_doc(
			doctype="Report",
			ref_doctype="User",
			report_name="Test File Query Report",
			report_type="Query Report",
			is_standard="No",
			script_source="File",
		)
		with self.assertRaises(frappe.ValidationError):
			report.insert(ignore_permissions=True)

	def test_prepared_report_automation_targets_the_report_that_ran(self):
		"""A custom report auto-enables prepared report on itself, not on its reference report."""
		reference_report = "Permitted Documents For User"
		filters = {"user": "Administrator", "doctype": "User"}
		custom_report = save_report(
			reference_report, "Permitted Documents For User Prepared", "[]", json.dumps(filters)
		)
		frappe.cache.hdel("report_execution_time", [reference_report, custom_report])

		def prepared_report_watcher_targets():
			timer = MagicMock()
			with patch.object(threading, "Timer", timer):
				run(report_name=custom_report, filters=filters, are_default_filters=False)
			return [call.kwargs["kwargs"]["report"] for call in timer.call_args_list]

		self.assertEqual(prepared_report_watcher_targets(), [custom_report])
		self.assertIsNotNone(frappe.cache.hget("report_execution_time", custom_report))
		self.assertIsNone(frappe.cache.hget("report_execution_time", reference_report))

		frappe.db.set_value("Report", custom_report, "disable_prepared_report_automation", 1)
		self.assertEqual(prepared_report_watcher_targets(), [])

	def test_toggle_disabled(self):
		"""Make sure that authorization is respected."""
		# Assuming that there will be reports in the system.
		reports = frappe.get_all(doctype="Report", limit=1)
		report_name = reports[0]["name"]
		doc = frappe.get_doc("Report", report_name)
		status = doc.disabled

		# User has write permission on reports and should pass through
		frappe.set_user("test@example.com")
		doc.toggle_disable(not status)
		doc.reload()
		self.assertNotEqual(status, doc.disabled)

		# User has no write permission on reports, permission error is expected.
		frappe.set_user("test1@example.com")
		doc = frappe.get_doc("Report", report_name)
		with self.assertRaises(frappe.exceptions.ValidationError):
			doc.toggle_disable(1)

		# Set user back to administrator
		frappe.set_user("Administrator")

	def test_default_print_format_accepts_jinja_and_js(self):
		"""Report print formats may be authored in either templating language."""
		report = frappe.get_doc(
			{
				"doctype": "Report",
				"ref_doctype": "User",
				"report_name": "Test Default Print Format Report",
				"report_type": "Query Report",
				"is_standard": "No",
				"query": "select name from `tabUser` limit 1",
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)

		for print_format_type in ("Jinja", "JS"):
			with self.subTest(print_format_type):
				print_format = frappe.get_doc(
					{
						"doctype": "Print Format",
						"name": f"Test Default {print_format_type} Format",
						"print_format_for": "Report",
						"report": report.name,
						"print_format_type": print_format_type,
						"standard": "No",
						"custom_format": 1,
						"html": "<p>body</p>",
					}
				).insert(ignore_permissions=True, ignore_if_duplicate=True)

				report.default_print_format = print_format.name
				report.save(ignore_permissions=True)

		other_report = frappe.get_doc(
			{
				"doctype": "Report",
				"ref_doctype": "User",
				"report_name": "Test Default Print Format Other Report",
				"report_type": "Query Report",
				"is_standard": "No",
				"query": "select name from `tabUser` limit 1",
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)

		other_report.default_print_format = "Test Default Jinja Format"
		self.assertRaises(frappe.ValidationError, other_report.save, ignore_permissions=True)

		frappe.db.rollback()

	def test_add_total_row_for_tree_reports(self):
		report_settings = {"tree": True, "parent_field": "parent_value"}

		columns = [
			{
				"fieldname": "parent_column",
				"label": "Parent Column",
				"fieldtype": "Data",
				"width": 10,
			},
			{
				"fieldname": "column_1",
				"label": "Column 1",
				"fieldtype": "Float",
				"width": 10,
			},
			{
				"fieldname": "column_2",
				"label": "Column 2",
				"fieldtype": "Float",
				"width": 10,
			},
		]

		result = [
			{"parent_column": "Parent 1", "column_1": 200, "column_2": 150.50},
			{
				"parent_column": "Child 1",
				"column_1": 100,
				"column_2": 75.25,
				"parent_value": "Parent 1",
			},
			{
				"parent_column": "Child 2",
				"column_1": 100,
				"column_2": 75.25,
				"parent_value": "Parent 1",
			},
		]

		result = add_total_row(
			result,
			columns,
			meta=None,
			is_tree=report_settings["tree"],
			parent_field=report_settings["parent_field"],
		)
		self.assertEqual(result[-1][0], "Total")
		self.assertEqual(result[-1][1], 200)
		self.assertEqual(result[-1][2], 150.50)

	def test_add_total_row_skips_columns_with_disable_total(self):
		columns = [
			{"fieldname": "item", "label": "Item", "fieldtype": "Data"},
			{"fieldname": "qty", "label": "Qty", "fieldtype": "Float", "disable_total": 1},
			{"fieldname": "stock_qty", "label": "Stock Qty", "fieldtype": "Float"},
		]
		result = [
			{"item": "Item A", "qty": 10, "stock_qty": 10},
			{"item": "Item B", "qty": 2, "stock_qty": 24},
		]

		total_row = add_total_row(result, columns)[-1]
		self.assertEqual(total_row, ["Total", "", 34])

	def test_add_total_row_sums_without_float_noise(self):
		columns = [
			{"fieldname": "item", "label": "Item", "fieldtype": "Data"},
			{"fieldname": "stock_qty", "label": "Stock Qty", "fieldtype": "Float"},
		]
		result = [
			{"item": "Copper Wire", "stock_qty": 0.1},
			{"item": "Steel Rod", "stock_qty": 0.2},
		]

		total_row = add_total_row(result, columns)[-1]
		self.assertEqual(total_row, ["Total", 0.3])

	def test_read_path_blocked_by_has_role(self):
		"""has_permission hook raises PermissionError for unpermitted user on frappe.get_doc."""
		role = "Test Read Path Role"
		report_name = "Test Read Path Block Report"
		try:
			if not frappe.db.exists("Role", role):
				frappe.get_doc({"doctype": "Role", "role_name": role}).insert(ignore_permissions=True)

			frappe.get_doc(
				{
					"doctype": "Report",
					"report_name": report_name,
					"ref_doctype": "User",
					"report_type": "Query Report",
					"is_standard": "No",
					"query": "select name from tabUser limit 1",
					"roles": [{"role": role}],
				}
			).insert(ignore_permissions=True)

			unpermitted = create_user("test_read_blocked@example.com", "Website Manager")
			permitted = create_user("test_read_allowed@example.com", role)

			with self.set_user(unpermitted.email):
				with self.assertRaises(frappe.PermissionError):
					frappe.get_doc("Report", report_name, check_permission=True)

			with self.set_user(permitted.email):
				doc = frappe.get_doc("Report", report_name, check_permission=True)
				self.assertEqual(doc.name, report_name)

		finally:
			frappe.set_user("Administrator")
			frappe.db.delete("Report", {"name": report_name})

	def test_get_list_filtered_by_has_role(self):
		"""get_permission_query_conditions excludes restricted reports from list for unpermitted users."""
		role = "Test List Filter Role"
		report_name = "Test List Filter Report"
		try:
			if not frappe.db.exists("Role", role):
				frappe.get_doc({"doctype": "Role", "role_name": role}).insert(ignore_permissions=True)

			frappe.get_doc(
				{
					"doctype": "Report",
					"report_name": report_name,
					"ref_doctype": "User",
					"report_type": "Query Report",
					"is_standard": "No",
					"query": "select name from tabUser limit 1",
					"roles": [{"role": role}],
				}
			).insert(ignore_permissions=True)

			unpermitted = create_user("test_list_blocked@example.com", "Website Manager")
			permitted = create_user("test_list_allowed@example.com", role)

			with self.set_user(unpermitted.email):
				results = frappe.get_list("Report", filters={"name": report_name}, fields=["name", "query"])
				self.assertEqual(results, [])

			with self.set_user(permitted.email):
				results = frappe.get_list("Report", filters={"name": report_name}, fields=["name", "query"])
				self.assertEqual(len(results), 1)
				self.assertEqual(results[0].name, report_name)
				self.assertEqual(results[0].query, "select name from tabUser limit 1")

		finally:
			frappe.set_user("Administrator")
			frappe.db.delete("Report", {"name": report_name})

	def test_report_cache_invalidation(self):
		import frappe.sessions
		from frappe.utils import set_request

		frappe.set_user("test@example.com")
		set_request(method="GET", path="/app")

		try:
			frappe.sessions.get()

			report_name = _save_report(
				"Test Cache Invalidation Report",
				"User",
				json.dumps([{"fieldname": "email", "fieldtype": "Data", "label": "Email"}]),
			)

			cached_bootinfo = frappe.sessions.get()
			self.assertIn(report_name, cached_bootinfo["allowed_reports"])

			doc = frappe.get_doc("Report", report_name)
			delete_report(doc.name)

			cached_bootinfo = frappe.sessions.get()
			self.assertNotIn(report_name, cached_bootinfo["allowed_reports"])

		finally:
			frappe.local.request = None
			frappe.set_user("Administrator")

	def test_save_report_group_by_validation(self):
		"""save_report rejects invalid group_by settings and accepts valid ones"""

		def _settings(group_by):
			return json.dumps(
				{
					"filters": [],
					"fields": [["user_type", "User"], ["_aggregate_column", "User"]],
					"order_by": "_aggregate_column desc",
					"group_by": group_by,
				}
			)

		# invalid

		with self.assertRaises(frappe.DataError):
			_save_report(
				"Test Invalid 1",
				"User",
				_settings(
					{
						"group_by": "`tabUser`.`user_type`",
						"aggregate_function": "avg",
						"aggregate_on": "length(name)",
					}
				),
			)

		with self.assertRaises(frappe.DataError):
			_save_report(
				"Test Invalid 2",
				"User",
				_settings(
					{
						"group_by": "length(name)",
						"aggregate_function": "avg",
						"aggregate_on": "`tabUser`.`name`",
					}
				),
			)

		with self.assertRaises(frappe.DataError):
			_save_report(
				"Test Invalid 3",
				"User",
				_settings(
					{
						"group_by": "`tabUser`.`user_type`",
						"aggregate_function": "SLEEP(5)",
						"aggregate_on": "`tabUser`.`name`",
					}
				),
			)

		with self.assertRaises(frappe.DataError):
			_save_report(
				"Test Invalid 4",
				"User",
				_settings(
					{
						"group_by": "`tabUser`.`user_type`",
						"aggregate_function": "sum",
						"aggregate_on": "`tabUser`.`nonexistent_field`",
					}
				),
			)

		with self.assertRaises(frappe.DataError):
			_save_report(
				"Test Invalid 5",
				"User",
				_settings(
					{
						"group_by": "`tabFakeDoctype`.`name`",
						"aggregate_function": "count",
					}
				),
			)

		with self.assertRaises(frappe.DataError):
			_save_report(
				"Test Invalid 6",
				"User",
				_settings(
					{
						"group_by": "`tabUser`.`user_type`",
						"aggregate_function": ["sum"],
						"aggregate_on": "`tabUser`.`name`",
					}
				),
			)

		with self.assertRaises(frappe.DataError):
			_save_report(
				"Test Invalid 7",
				"User",
				_settings(
					{
						"group_by": "`tabUser`.`user_type`",
						"aggregate_function": None,
						"aggregate_on": "`tabUser`.`name`",
					}
				),
			)

		with self.assertRaises(frappe.DataError):
			_save_report(
				"Test Invalid 8",
				"User",
				_settings(
					{
						"group_by": ["`tabHas Role`.`role`", "`tabBlock Module`.`module`"],
						"aggregates": [{"aggregate_function": "count"}],
					}
				),
			)

		with self.assertRaises(frappe.DataError):
			_save_report(
				"Test Invalid 9",
				"User",
				_settings(
					{
						"group_by": ["`tabUser`.`user_type`"],
						"aggregates": [
							{"aggregate_function": "count"},
							{"aggregate_function": "sum", "aggregate_on": "length(name)"},
						],
					}
				),
			)

		# valid cases

		try:
			report_name = _save_report(
				"Test Valid 1",
				"User",
				_settings(
					{
						"group_by": "`tabUser`.`user_type`",
						"aggregate_function": "avg",
						"aggregate_on": "`tabUser`.`name`",
					}
				),
			)
			self.assertTrue(frappe.db.exists("Report", report_name))

			_save_report(
				report_name,
				"User",
				_settings(
					{
						"group_by": "`tabUser`.`user_type`",
						"aggregate_function": "sum",
						"aggregate_on": "`tabUser`.`name`",
					}
				),
			)

			_save_report(
				report_name,
				"User",
				_settings(
					{
						"group_by": "`tabUser`.`user_type`",
						"aggregate_function": "count",
					}
				),
			)

			_save_report(
				report_name,
				"User",
				_settings(
					{
						"group_by": ["`tabUser`.`user_type`", "`tabHas Role`.`role`"],
						"aggregates": [
							{"aggregate_function": "count"},
							{
								"aggregate_function": "sum",
								"aggregate_on": "`tabUser`.`simultaneous_sessions`",
							},
						],
					}
				),
			)

			list_report_name = _save_report(
				"Test Valid 2",
				"User",
				json.dumps([{"fieldname": "email", "fieldtype": "Data", "label": "Email"}]),
			)
			self.assertTrue(frappe.db.exists("Report", list_report_name))

		finally:
			frappe.db.rollback()
