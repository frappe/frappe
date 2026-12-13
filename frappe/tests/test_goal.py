# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.test_db_query import setup_patched_blog_post, setup_test_user
from frappe.tests.test_helpers import setup_for_tests
from frappe.tests.utils import drop_new_doctypes_on_cleanup, make_test_objects
from frappe.utils import format_date, today
from frappe.utils.goal import get_monthly_goal_graph_data, get_monthly_results

EXTRA_TEST_RECORD_DEPENDENCIES = ["User"]


def make_events() -> list[str]:
	return make_test_objects("Event", reset=True)


class TestGoal(IntegrationTestCase):
	def setUp(self):
		# the patched blog post adds a child table DocType, which commits
		drop_new_doctypes_on_cleanup(self)

	def test_get_monthly_results(self):
		"""Test monthly aggregation values of a field"""
		self.events = make_events()
		result_dict = get_monthly_results(
			"Event",
			"subject",
			"creation",
			filters={"event_type": "Private", "name": ("in", self.events)},
			aggregation="count",
		)

		self.assertEqual(result_dict.get(format_date(today(), "MM-yyyy")), 2)

	def test_get_monthly_results_sum(self):
		"""sum/avg must aggregate the column, not a string literal -- the literal form
		(`sum('send_reminder')`) sums to 0 on MariaDB and errors on Postgres."""
		self.events = make_events()
		for name in frappe.get_all(
			"Event", filters={"event_type": "Private", "name": ("in", self.events)}, pluck="name"
		):
			frappe.db.set_value("Event", name, "send_reminder", 1)

		result_dict = get_monthly_results(
			"Event",
			"send_reminder",
			"creation",
			filters={"event_type": "Private", "name": ("in", self.events)},
			aggregation="sum",
		)

		self.assertEqual(result_dict.get(format_date(today(), "MM-yyyy")), 2)

	def test_get_monthly_results_field_permissions(self):
		setup_for_tests()
		with setup_patched_blog_post(), setup_test_user(set_user=True):
			get_monthly_results("Test Blog Post", "idx", "creation", {}, "max")

			for goal_field, date_col in (("published", "creation"), ("idx", "published")):
				with self.subTest(goal_field=goal_field, date_col=date_col):
					with self.assertRaises(frappe.PermissionError):
						get_monthly_results("Test Blog Post", goal_field, date_col, {}, "max")

	def test_get_monthly_goal_graph_data(self):
		"""Test for accurate values in graph data (based on test_get_monthly_results)"""
		make_events()
		docname = frappe.get_list("Event", filters={"subject": ["=", "_Test Event 1"]})[0]["name"]
		frappe.db.set_value("Event", docname, "description", 1)
		data = get_monthly_goal_graph_data(
			"Test",
			"Event",
			docname,
			"description",
			"description",
			"description",
			"Event",
			"",
			"description",
			"creation",
			filters={"starts_on": "2014-01-01"},
			aggregation="count",
		)
		self.assertEqual(float(data["data"]["datasets"][0]["values"][-1]), 1)
		self.assertEqual(data["fieldtype"], "Text Editor")
		self.assertIsNone(data["currency"])

	def test_monthly_goal_graph_data_for_a_standard_field(self):
		make_events()
		docname = frappe.get_list("Event", filters={"subject": ["=", "_Test Event 1"]})[0]["name"]
		data = get_monthly_goal_graph_data(
			"Test",
			"Event",
			docname,
			"idx",
			"idx",
			"description",
			"Event",
			"",
			"description",
			"creation",
			filters={"starts_on": "2014-01-01"},
			aggregation="count",
		)
		self.assertIsNone(data["fieldtype"])
		self.assertIsNone(data["currency"])
