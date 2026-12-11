# Copyright (c) 2019, Frappe Technologies and Contributors
# License: MIT. See LICENSE

import json
from datetime import datetime
from itertools import pairwise
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

import frappe
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.core.doctype.user.test_user import test_user
from frappe.desk.doctype.dashboard_chart.dashboard_chart import create_dashboard_chart, get
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import drop_test_doctypes
from frappe.utils import formatdate, get_first_day, get_last_day, get_user_by_email, getdate, now_datetime
from frappe.utils.dashboard import update_last_synced_on
from frappe.utils.dateutils import get_period, get_period_ending
from frappe.utils.logging import connection_for


class TestDashboardChart(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		doc = new_doctype(
			fields=[
				{
					"fieldname": "title",
					"fieldtype": "Text",
					"label": "Title",
					"reqd": 1,  # mandatory
				},
				{
					"fieldname": "number",
					"fieldtype": "Int",
					"label": "Number",
					"reqd": 1,  # mandatory
				},
				{
					"fieldname": "date",
					"fieldtype": "Date",
					"label": "Date",
					"reqd": 1,  # mandatory
				},
			],
		)
		doc.insert()
		cls.doctype_name = doc.name
		cls.addClassCleanup(drop_test_doctypes, doc.name)

	def test_period_ending(self):
		self.assertEqual(get_period_ending("2019-04-10", "Daily"), getdate("2019-04-10"))

		# week starts on monday
		with patch.object(frappe.utils.data, "get_first_day_of_the_week", return_value="Monday"):
			self.assertEqual(get_period_ending("2019-04-10", "Weekly"), getdate("2019-04-14"))

		self.assertEqual(get_period_ending("2019-04-10", "Monthly"), getdate("2019-04-30"))
		self.assertEqual(get_period_ending("2019-04-30", "Monthly"), getdate("2019-04-30"))
		self.assertEqual(get_period_ending("2019-03-31", "Monthly"), getdate("2019-03-31"))

		self.assertEqual(get_period_ending("2019-04-10", "Quarterly"), getdate("2019-06-30"))
		self.assertEqual(get_period_ending("2019-06-30", "Quarterly"), getdate("2019-06-30"))
		self.assertEqual(get_period_ending("2019-10-01", "Quarterly"), getdate("2019-12-31"))

	def test_refresh_enqueues_last_synced_on(self):
		chart = frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Last Synced Chart",
			chart_type="Count",
			document_type="DocType",
			based_on="creation",
			timespan="Last Year",
			time_interval="Monthly",
			filters_json="{}",
			timeseries=1,
		).insert()

		with patch("frappe.enqueue") as enqueue:
			get(chart_name=chart.name, refresh=1)

		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.kwargs["chart_name"], chart.name)

		synced_on = "2024-01-02 03:04:05"
		update_last_synced_on(chart.name, synced_on)
		self.assertEqual(str(frappe.db.get_value("Dashboard Chart", chart.name, "last_synced_on")), synced_on)

	def test_dashboard_chart(self):
		if frappe.db.exists("Dashboard Chart", "Test Dashboard Chart"):
			frappe.delete_doc("Dashboard Chart", "Test Dashboard Chart")

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Dashboard Chart",
			chart_type="Count",
			document_type="DocType",
			based_on="creation",
			timespan="Last Year",
			time_interval="Monthly",
			filters_json="{}",
			timeseries=1,
		).insert()

		# site timezone, same clock the chart uses; datetime.now() drifts a month at midnight
		cur_date = now_datetime() - relativedelta(years=1)

		result = get(chart_name="Test Dashboard Chart", refresh=1)
		uncached_result = get(chart_name="Test Dashboard Chart", no_cache=1)
		self.assertEqual(uncached_result, result)

		for idx in range(13):
			month = get_last_day(cur_date)
			month = formatdate(month.strftime("%Y-%m-%d"))
			self.assertEqual(result.get("labels")[idx], get_period(month))
			self.assertEqual(result["dates"][idx], str(get_first_day(cur_date)))
			cur_date += relativedelta(months=1)

	def _own_error_logs(self):
		"""Scope a chart to this test's own Error Logs.

		The rows live in the log database and are committed as they are written, so they
		outlast the test transaction: emptying the table to get a predictable count would
		permanently destroy a real site's logs. Filtering the chart to a value only this
		test writes makes the data deterministic without touching anything else.
		"""
		method = f"_test-{frappe.generate_hash(length=10)}"
		self.addCleanup(self._remove_error_logs, method)

		return method

	def _remove_error_logs(self, method):
		log_db = connection_for("Error Log")
		log_db.delete("Error Log", {"method": method})
		log_db.commit()

	def test_empty_dashboard_chart(self):
		if frappe.db.exists("Dashboard Chart", "Test Empty Dashboard Chart"):
			frappe.delete_doc("Dashboard Chart", "Test Empty Dashboard Chart")

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Empty Dashboard Chart",
			chart_type="Count",
			document_type="Error Log",
			based_on="creation",
			timespan="Last Year",
			time_interval="Monthly",
			filters_json=json.dumps({"method": self._own_error_logs()}),
			timeseries=1,
		).insert()

		# site timezone, same clock the chart uses; datetime.now() drifts a month at midnight
		cur_date = now_datetime() - relativedelta(years=1)

		result = get(chart_name="Test Empty Dashboard Chart", refresh=1)

		for idx in range(13):
			month = get_last_day(cur_date)
			month = formatdate(month.strftime("%Y-%m-%d"))
			self.assertEqual(result.get("labels")[idx], get_period(month))
			cur_date += relativedelta(months=1)

	def test_dashboard_chart_with_dict_filters_json(self):
		if frappe.db.exists("Dashboard Chart", "Test Dict Filters Dashboard Chart"):
			frappe.delete_doc("Dashboard Chart", "Test Dict Filters Dashboard Chart")

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Dict Filters Dashboard Chart",
			chart_type="Count",
			document_type="Error Log",
			based_on="creation",
			timespan="Last Year",
			time_interval="Monthly",
			filters_json='{"charts_based_on": "Status"}',
			timeseries=1,
		).insert()

		result = get(chart_name="Test Dict Filters Dashboard Chart", refresh=1)
		self.assertIn("labels", result)

	def test_chart_wih_one_value(self):
		if frappe.db.exists("Dashboard Chart", "Test Empty Dashboard Chart 2"):
			frappe.delete_doc("Dashboard Chart", "Test Empty Dashboard Chart 2")

		method = self._own_error_logs()

		# create one data point
		frappe.get_doc(doctype="Error Log", method=method, creation="2018-06-01 00:00:00").insert()

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Empty Dashboard Chart 2",
			chart_type="Count",
			document_type="Error Log",
			based_on="creation",
			timespan="Last Year",
			time_interval="Monthly",
			filters_json=json.dumps({"method": method}),
			timeseries=1,
		).insert()

		# site timezone, same clock the chart uses; datetime.now() drifts a month at midnight
		cur_date = now_datetime() - relativedelta(years=1)

		result = get(chart_name="Test Empty Dashboard Chart 2", refresh=1)

		for idx in range(13):
			month = get_last_day(cur_date)
			month = formatdate(month.strftime("%Y-%m-%d"))
			self.assertEqual(result.get("labels")[idx], get_period(month))
			cur_date += relativedelta(months=1)

		# only 1 data point with value
		self.assertEqual(result.get("datasets")[0].get("values")[2], 0)

	def test_group_by_chart_type(self):
		if frappe.db.exists("Dashboard Chart", "Test Group By Dashboard Chart"):
			frappe.delete_doc("Dashboard Chart", "Test Group By Dashboard Chart")

		frappe.get_doc({"doctype": "ToDo", "description": "test"}).insert()

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Group By Dashboard Chart",
			chart_type="Group By",
			document_type="ToDo",
			group_by_based_on="status",
			filters_json="[]",
		).insert()

		result = get(chart_name="Test Group By Dashboard Chart", refresh=1)
		todo_status_count = frappe.db.count("ToDo", {"status": result.get("labels")[0]})

		self.assertEqual(result.get("datasets")[0].get("values")[0], todo_status_count)

	def test_group_by_chart_labels_empty_values(self):
		email = "chart-empty-label@example.com"
		if not (user := get_user_by_email(email)):
			user = (
				frappe.get_doc(doctype="User", email=email, first_name="Chart", send_welcome_email=0)
				.insert()
				.name
			)

		chart = {
			"name": "Test Group By Empty Label",
			"chart_type": "Group By",
			"group_by_type": "Count",
			"document_type": "ToDo",
			"group_by_based_on": "role",
			"filters_json": "[]",
		}

		with self.set_user(user):
			for role in (None, None, "System Manager"):
				frappe.get_doc(doctype="ToDo", description="test", role=role).insert()

			result = get(chart=frappe.as_json(chart), no_cache=1)

		counts = dict(zip(result["labels"], result["datasets"][0]["values"], strict=True))
		self.assertEqual(counts, {"No Role": 2, "System Manager": 1})

	def test_value_based_on_required_for_sum_and_average(self):
		for chart_type in ("Sum", "Average"):
			chart = frappe.get_doc(
				doctype="Dashboard Chart",
				chart_name=f"Test {chart_type} Without Value Field",
				chart_type=chart_type,
				document_type=self.doctype_name,
				based_on="date",
				timespan="Last Year",
				time_interval="Monthly",
				filters_json="[]",
				timeseries=1,
			)
			self.assertRaises(frappe.ValidationError, chart.insert)

		chart = frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Count Without Value Field",
			chart_type="Count",
			document_type=self.doctype_name,
			based_on="date",
			timespan="Last Year",
			time_interval="Monthly",
			filters_json="[]",
			timeseries=1,
		)
		chart.insert()
		self.addCleanup(chart.delete)

	def test_daily_dashboard_chart(self):
		insert_test_records(self.doctype_name)

		if frappe.db.exists("Dashboard Chart", "Test Daily Dashboard Chart"):
			frappe.delete_doc("Dashboard Chart", "Test Daily Dashboard Chart")

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Daily Dashboard Chart",
			chart_type="Sum",
			document_type=self.doctype_name,
			based_on="date",
			value_based_on="number",
			timespan="Select Date Range",
			time_interval="Daily",
			from_date=datetime(2019, 1, 6),
			to_date=datetime(2019, 1, 11),
			filters_json="[]",
			timeseries=1,
		).insert()

		result = get(chart_name="Test Daily Dashboard Chart", refresh=1)

		self.assertEqual(result.get("datasets")[0].get("values"), [200.0, 400.0, 300.0, 0.0, 100.0, 0.0])
		self.assertEqual(
			result.get("labels"),
			["01-06-2019", "01-07-2019", "01-08-2019", "01-09-2019", "01-10-2019", "01-11-2019"],
		)

	def test_weekly_dashboard_chart(self):
		insert_test_records(self.doctype_name)

		if frappe.db.exists("Dashboard Chart", "Test Weekly Dashboard Chart"):
			frappe.delete_doc("Dashboard Chart", "Test Weekly Dashboard Chart")

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Weekly Dashboard Chart",
			chart_type="Sum",
			document_type=self.doctype_name,
			based_on="date",
			value_based_on="number",
			timespan="Select Date Range",
			time_interval="Weekly",
			from_date=datetime(2018, 12, 30),
			to_date=datetime(2019, 1, 15),
			filters_json="[]",
			timeseries=1,
		).insert()

		with patch.object(frappe.utils.data, "get_first_day_of_the_week", return_value="Monday"):
			result = get(chart_name="Test Weekly Dashboard Chart", refresh=1)

			self.assertEqual(result.get("datasets")[0].get("values"), [50.0, 300.0, 800.0, 0.0])
			self.assertEqual(result.get("labels"), ["12-30-2018", "01-06-2019", "01-13-2019", "01-20-2019"])

	def test_avg_dashboard_chart(self):
		insert_test_records(self.doctype_name)

		if frappe.db.exists("Dashboard Chart", "Test Average Dashboard Chart"):
			frappe.delete_doc("Dashboard Chart", "Test Average Dashboard Chart")

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Average Dashboard Chart",
			chart_type="Average",
			document_type=self.doctype_name,
			based_on="date",
			value_based_on="number",
			timespan="Select Date Range",
			time_interval="Weekly",
			from_date=datetime(2018, 12, 30),
			to_date=datetime(2019, 1, 15),
			filters_json="[]",
			timeseries=1,
		).insert()

		with patch.object(frappe.utils.data, "get_first_day_of_the_week", return_value="Monday"):
			result = get(chart_name="Test Average Dashboard Chart", refresh=1)
			self.assertEqual(result.get("labels"), ["12-30-2018", "01-06-2019", "01-13-2019", "01-20-2019"])
			self.assertEqual(result.get("datasets")[0].get("values"), [50.0, 150.0, 266.6666666666667, 0.0])

	def test_heatmap_dashboard_chart(self):
		insert_test_records(self.doctype_name)
		create_new_record(self.doctype_name, "Title 7", datetime(2019, 1, 1), 25)
		frappe.delete_doc_if_exists("Dashboard Chart", "Test Heatmap Dashboard Chart")

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Heatmap Dashboard Chart",
			chart_type="Sum",
			type="Heatmap",
			document_type=self.doctype_name,
			based_on="date",
			value_based_on="number",
			filters_json="[]",
		).insert()

		result = get(chart_name="Test Heatmap Dashboard Chart", heatmap_year=2019, no_cache=1)
		days_apart = [(b - a) // 86400 for a, b in pairwise(result["dataPoints"])]

		self.assertEqual(list(result["dataPoints"].values()), [25, 100, 200, 400, 300, 100])
		self.assertEqual(days_apart, [3, 2, 1, 1, 2])

	def test_heatmap_dashboard_chart_checks_permission(self):
		chart = {
			"name": "Test Heatmap",
			"chart_type": "Count",
			"type": "Heatmap",
			"document_type": self.doctype_name,
			"based_on": "date",
		}

		with self.set_user("Guest"), self.assertRaises(frappe.PermissionError):
			get(chart=frappe.as_json(chart), no_cache=1)

	def test_user_date_label_dashboard_chart(self):
		frappe.delete_doc_if_exists("Dashboard Chart", "Test Dashboard Chart Date Label")

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name="Test Dashboard Chart Date Label",
			chart_type="Count",
			document_type="DocType",
			based_on="creation",
			timespan="Select Date Range",
			time_interval="Weekly",
			from_date=datetime(2018, 12, 30),
			to_date=datetime(2019, 1, 15),
			filters_json="[]",
			timeseries=1,
		).insert()

		with patch.object(frappe.utils.data, "get_user_date_format", return_value="dd.mm.yyyy"):
			result = get(chart_name="Test Dashboard Chart Date Label")
			self.assertEqual(sorted(result.get("labels")), sorted(["05.01.2019", "12.01.2019", "19.01.2019"]))

		with patch.object(frappe.utils.data, "get_user_date_format", return_value="mm-dd-yyyy"):
			result = get(chart_name="Test Dashboard Chart Date Label")
			self.assertEqual(sorted(result.get("labels")), sorted(["01-19-2019", "01-05-2019", "01-12-2019"]))

	def test_chart_returns_data_when_last_synced_on_write_deadlocks(self):
		chart_name = "Test Dashboard Chart Sync Conflict"
		if frappe.db.exists("Dashboard Chart", chart_name):
			frappe.delete_doc("Dashboard Chart", chart_name)

		frappe.get_doc(
			doctype="Dashboard Chart",
			chart_name=chart_name,
			chart_type="Count",
			document_type="DocType",
			based_on="creation",
			timespan="Last Year",
			time_interval="Monthly",
			filters_json="{}",
			timeseries=1,
		).insert()

		set_value = frappe.db.set_value

		def deadlock_on_chart_write(doctype, *args, **kwargs):
			if doctype == "Dashboard Chart":
				raise frappe.QueryDeadlockError
			return set_value(doctype, *args, **kwargs)

		with patch("frappe.enqueue"):
			result = get(chart_name=chart_name, refresh=1)

		with patch.object(frappe.db, "set_value", side_effect=deadlock_on_chart_write):
			update_last_synced_on(chart_name, now_datetime())

		self.assertTrue(result.get("labels"))
		self.assertIsNone(frappe.db.get_value("Dashboard Chart", chart_name, "last_synced_on"))

	def test_create_dashboard_chart_is_private_without_create_permission(self):
		args = {
			"chart_name": "Test Private Chart",
			"chart_type": "Count",
			"document_type": "ToDo",
			"based_on": "creation",
			"time_interval": "Monthly",
			"timespan": "Last Year",
			"type": "Bar",
			"filters_json": "[]",
			"is_public": 1,
			"roles": [{"role": "System Manager"}],
		}

		with test_user(roles=["Desk User"]) as user, self.set_user(user.name):
			chart = create_dashboard_chart(args)
		self.addCleanup(frappe.delete_doc, "Dashboard Chart", chart.name, force=True)
		self.assertEqual((chart.is_public, len(chart.roles)), (0, 0))

		args["chart_name"] = "Test Public Chart"
		chart = create_dashboard_chart(args)
		self.addCleanup(frappe.delete_doc, "Dashboard Chart", chart.name, force=True)
		self.assertEqual((chart.is_public, len(chart.roles)), (1, 1))

	def test_create_dashboard_chart_requires_desk_user(self):
		args = {"chart_name": "Test Web Chart", "chart_type": "Count", "document_type": "ToDo"}

		with test_user(roles=[], user_type="Website User") as user, self.set_user(user.name):
			self.assertRaises(frappe.PermissionError, create_dashboard_chart, args)


def insert_test_records(doctype_name):
	create_new_record(doctype_name, "Title 1", datetime(2018, 12, 30), 50)
	create_new_record(doctype_name, "Title 2", datetime(2019, 1, 4), 100)
	create_new_record(doctype_name, "Title 3", datetime(2019, 1, 6), 200)
	create_new_record(doctype_name, "Title 4", datetime(2019, 1, 7), 400)
	create_new_record(doctype_name, "Title 5", datetime(2019, 1, 8), 300)
	create_new_record(doctype_name, "Title 6", datetime(2019, 1, 10), 100)


def create_new_record(doctype_name, title, date, number):
	doc = {
		"doctype": doctype_name,
		"title": title,
		"date": date,
		"number": number,
	}
	doc = frappe.get_doc(doc)
	if not frappe.db.exists(doctype_name, {"title": doc.title}):
		doc.insert(ignore_mandatory=True)
