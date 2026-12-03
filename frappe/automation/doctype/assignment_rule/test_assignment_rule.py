# Copyright (c) 2021, Frappe Technologies and Contributors
# License: MIT. See LICENSE

from unittest.mock import patch

import frappe
from frappe.automation.doctype.assignment_rule.assignment_rule import reopen_closed_assignment
from frappe.core.doctype.user.test_user import test_user
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import delete_committed_docs, drop_test_doctypes, make_test_records
from frappe.utils import get_user_by_email

TEST_DOCTYPE = "Assignment Test"
SUBMITTABLE_DOCTYPE = "Assignment Test Submittable"


class TestAutoAssign(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		create_test_doctype(TEST_DOCTYPE)
		create_test_doctype(SUBMITTABLE_DOCTYPE)
		dt = frappe.get_doc("DocType", SUBMITTABLE_DOCTYPE)
		dt.is_submittable = 1
		dt.save()

	@classmethod
	def tearDownClass(cls):
		try:
			doctypes = (TEST_DOCTYPE, SUBMITTABLE_DOCTYPE)
			rules = frappe.get_all("Assignment Rule", {"document_type": ("in", doctypes)}, pluck="name")
			delete_committed_docs("Assignment Rule", *rules)
			drop_test_doctypes(*doctypes)
		finally:
			super().tearDownClass()

	def setUp(self):
		frappe.set_user("Administrator")
		make_test_records("User")
		self.user = get_user_by_email("test@example.com")
		self.user1 = get_user_by_email("test1@example.com")
		self.user2 = get_user_by_email("test2@example.com")
		self.user3 = get_user_by_email("test3@example.com")
		days = [
			dict(day="Sunday"),
			dict(day="Monday"),
			dict(day="Tuesday"),
			dict(day="Wednesday"),
			dict(day="Thursday"),
			dict(day="Friday"),
			dict(day="Saturday"),
		]
		self.days = days
		self.assignment_rule = get_assignment_rule([days, days])
		clear_assignments()

	def test_round_robin(self):
		# check if auto assigned to first user
		record = _make_test_record(public=1)
		self.assertEqual(
			frappe.db.get_value(
				"ToDo",
				dict(reference_type=TEST_DOCTYPE, reference_name=record.name, status="Open"),
				"allocated_to",
			),
			self.user,
		)

		# check if auto assigned to second user
		record = _make_test_record(public=1)
		self.assertEqual(
			frappe.db.get_value(
				"ToDo",
				dict(reference_type=TEST_DOCTYPE, reference_name=record.name, status="Open"),
				"allocated_to",
			),
			self.user1,
		)

		clear_assignments()

		# check if auto assigned to third user, even if
		# previous assignments where closed
		record = _make_test_record(public=1)
		self.assertEqual(
			frappe.db.get_value(
				"ToDo",
				dict(reference_type=TEST_DOCTYPE, reference_name=record.name, status="Open"),
				"allocated_to",
			),
			self.user2,
		)

		# check loop back to first user
		record = _make_test_record(public=1)
		self.assertEqual(
			frappe.db.get_value(
				"ToDo",
				dict(reference_type=TEST_DOCTYPE, reference_name=record.name, status="Open"),
				"allocated_to",
			),
			self.user,
		)

	def test_users_are_required_only_on_an_enabled_rotation(self):
		rule = frappe.get_doc(
			doctype="Assignment Rule",
			name=f"For {TEST_DOCTYPE} without users",
			document_type=TEST_DOCTYPE,
			assign_condition="public == 1",
			rule="Round Robin",
			priority=2,
			assignment_days=self.days,
			disabled=1,
		).insert()

		rule.disabled = 0
		self.assertRaises(frappe.MandatoryError, rule.save)

	def test_round_robin_ignores_stale_last_user(self):
		frappe.db.set_value("Assignment Rule", self.assignment_rule.name, "last_user", self.user)

		self.assertEqual(self.assignment_rule.get_user_round_robin(), self.user1)

	def test_load_balancing(self):
		self.assignment_rule.rule = "Load Balancing"
		self.assignment_rule.save()

		for _ in range(30):
			_make_test_record(public=1)

		# check if each user has 10 assignments (?)
		for user in (self.user, self.user1, self.user2):
			self.assertEqual(
				len(frappe.get_all("ToDo", dict(allocated_to=user, reference_type=TEST_DOCTYPE))), 10
			)

		# clear 5 assignments for first user
		# can't do a limit in "delete" since postgres does not support it
		for d in frappe.get_all("ToDo", dict(reference_type=TEST_DOCTYPE, allocated_to=self.user), limit=5):
			frappe.db.delete("ToDo", {"name": d.name})

		# add 5 more assignments
		for _ in range(5):
			_make_test_record(public=1)

		# check if each user still has 10 assignments
		for user in (self.user, self.user1, self.user2):
			self.assertEqual(
				len(frappe.get_all("ToDo", dict(allocated_to=user, reference_type=TEST_DOCTYPE))), 10
			)

	def test_weighted_distribution(self):
		self.assignment_rule.rule = "Weighted Distribution"
		self.assignment_rule.weighted_users.clear()
		self.assignment_rule.append("weighted_users", dict(user=self.user, weight=1))
		self.assignment_rule.append("weighted_users", dict(user=self.user1, weight=2))
		self.assignment_rule.save()

		for _ in range(5):
			_make_test_record(public=1)

		# check if users are assigned based on weights (out of 5,
		# test@example.com should have 2 assignments and test1@example.com should have 3 assignments )
		self.assertEqual(
			len(frappe.get_all("ToDo", dict(allocated_to=self.user, reference_type=TEST_DOCTYPE))), 2
		)
		self.assertEqual(
			len(frappe.get_all("ToDo", dict(allocated_to=self.user1, reference_type=TEST_DOCTYPE))),
			3,
		)

	def test_assingment_on_guest_submissions(self):
		"""Sometimes documents are inserted as guest, check if assignment rules run on them. Use case: Web Forms"""
		with self.set_user("Guest"):
			doc = _make_test_record(ignore_permissions=True, public=1)

		# check assignment to *anyone*
		self.assertTrue(
			frappe.db.get_value(
				"ToDo",
				{"reference_type": TEST_DOCTYPE, "reference_name": doc.name, "status": "Open"},
				"allocated_to",
			),
		)

	def test_based_on_field(self):
		self.assignment_rule.rule = "Based on Field"
		self.assignment_rule.field = "owner"
		self.assignment_rule.save()

		for user in (self.user1, self.user2):
			frappe.set_user(user)
			note = _make_test_record(public=1)
			# check if auto assigned to doc owner, test1@example.com
			self.assertEqual(
				frappe.db.get_value(
					"ToDo",
					dict(reference_type=TEST_DOCTYPE, reference_name=note.name, status="Open"),
					"owner",
				),
				user,
			)

	def test_based_on_field_holding_an_email(self):
		self.assignment_rule.rule = "Based on Field"
		self.assignment_rule.field = "content"
		self.assignment_rule.save()

		with test_user(roles=["System Manager"], generated_id=True) as user:
			note = _make_test_record(public=1, content=user.email)
			self.assertEqual(
				frappe.db.get_value(
					"ToDo",
					dict(reference_type=TEST_DOCTYPE, reference_name=note.name, status="Open"),
					"allocated_to",
				),
				user.name,
			)

	def test_assign_condition(self):
		# check condition
		note = _make_test_record(public=0)

		self.assertEqual(
			frappe.db.get_value(
				"ToDo",
				dict(reference_type=TEST_DOCTYPE, reference_name=note.name, status="Open"),
				"allocated_to",
			),
			None,
		)

	def test_clear_assignment(self):
		note = _make_test_record(public=1)

		# check if auto assigned to first user
		todo = frappe.get_list(
			"ToDo", dict(reference_type=TEST_DOCTYPE, reference_name=note.name, status="Open"), limit=1
		)[0]

		todo = frappe.get_doc("ToDo", todo["name"])
		self.assertEqual(todo.allocated_to, self.user)

		# test auto unassign
		note.public = 0
		note.save()

		todo.load_from_db()

		# check if todo is cancelled
		self.assertEqual(todo.status, "Cancelled")

	def test_close_assignment(self):
		note = _make_test_record(public=1, content="valid")

		# check if auto assigned
		todo = frappe.get_list(
			"ToDo", dict(reference_type=TEST_DOCTYPE, reference_name=note.name, status="Open"), limit=1
		)[0]

		todo = frappe.get_doc("ToDo", todo["name"])
		self.assertEqual(todo.allocated_to, self.user)

		note.content = "Closed"
		note.save()

		todo.load_from_db()

		# check if todo is closed
		self.assertEqual(todo.status, "Closed")
		# check if closed todo retained assignment
		self.assertEqual(todo.allocated_to, self.user)

	def test_closed_assignments_looked_up_once_per_save(self):
		frappe.set_user("test@example.com")
		note = _make_test_record(public=1, content="valid")

		with patch(
			"frappe.automation.doctype.assignment_rule.assignment_rule.reopen_closed_assignment",
			wraps=reopen_closed_assignment,
		) as lookup:
			note.save()

		self.assertEqual(lookup.call_count, 1)

	def check_multiple_rules(self):
		note = _make_test_record(public=1, notify_on_login=1)

		# check if auto assigned to test3 (2nd rule is applied, as it has higher priority)
		self.assertEqual(
			frappe.db.get_value(
				"ToDo",
				dict(reference_type=TEST_DOCTYPE, reference_name=note.name, status="Open"),
				"allocated_to",
			),
			self.user,
		)

	def check_assignment_rule_scheduling(self):
		frappe.db.delete("Assignment Rule")

		days_1 = [dict(day="Sunday"), dict(day="Monday"), dict(day="Tuesday")]

		days_2 = [dict(day="Wednesday"), dict(day="Thursday"), dict(day="Friday"), dict(day="Saturday")]

		get_assignment_rule([days_1, days_2], ["public == 1", "public == 1"])

		frappe.flags.assignment_day = "Monday"
		note = _make_test_record(public=1)

		self.assertIn(
			frappe.db.get_value(
				"ToDo",
				dict(reference_type=TEST_DOCTYPE, reference_name=note.name, status="Open"),
				"allocated_to",
			),
			[self.user, self.user1, self.user2],
		)

		frappe.flags.assignment_day = "Friday"
		note = _make_test_record(public=1)

		self.assertIn(
			frappe.db.get_value(
				"ToDo",
				dict(reference_type=TEST_DOCTYPE, reference_name=note.name, status="Open"),
				"allocated_to",
			),
			[self.user3],
		)

	def test_assignment_rule_condition(self):
		frappe.db.delete("Assignment Rule")

		assignment_rule = frappe.get_doc(
			name="Assignment with Due Date",
			doctype="Assignment Rule",
			document_type=TEST_DOCTYPE,
			assign_condition="public == 0",
			due_date_based_on="expiry_date",
			assignment_days=self.days,
			users=[
				dict(user=self.user),
			],
		).insert()

		expiry_date = frappe.utils.add_days(frappe.utils.nowdate(), 2)
		note1 = _make_test_record(expiry_date=expiry_date)
		note2 = _make_test_record(expiry_date=expiry_date)

		note1_todo = frappe.get_all(
			"ToDo", filters=dict(reference_type=TEST_DOCTYPE, reference_name=note1.name, status="Open")
		)[0]

		note1_todo_doc = frappe.get_doc("ToDo", note1_todo.name)
		self.assertEqual(frappe.utils.get_date_str(note1_todo_doc.date), expiry_date)

		# due date should be updated if the reference doc's date is updated.
		note1.expiry_date = frappe.utils.add_days(expiry_date, 2)
		note1.save()
		note1_todo_doc.reload()
		self.assertEqual(frappe.utils.get_date_str(note1_todo_doc.date), note1.expiry_date)

		# saving one note's expiry should not update other note todo's due date
		note2_todo = frappe.get_all(
			"ToDo",
			filters=dict(reference_type=TEST_DOCTYPE, reference_name=note2.name, status="Open"),
			fields=["name", "date"],
		)[0]
		self.assertNotEqual(frappe.utils.get_date_str(note2_todo.date), note1.expiry_date)
		self.assertEqual(frappe.utils.get_date_str(note2_todo.date), expiry_date)
		assignment_rule.delete()

	def test_submittable_assignment(self):
		submittable_doctype = SUBMITTABLE_DOCTYPE

		# create a rule for the submittable doctype
		assignment_rule = frappe.new_doc("Assignment Rule")
		assignment_rule.name = f"For {submittable_doctype}"
		assignment_rule.document_type = submittable_doctype
		assignment_rule.rule = "Round Robin"
		assignment_rule.extend("assignment_days", self.days)
		assignment_rule.append("users", {"user": self.user})
		assignment_rule.assign_condition = "docstatus == 1"
		assignment_rule.unassign_condition = "docstatus == 2"
		assignment_rule.save()

		# create a submittable doc
		doc = frappe.new_doc(submittable_doctype)
		doc.save()
		doc.submit()

		# check if todo is created
		todos = frappe.get_all(
			"ToDo",
			filters={
				"reference_type": submittable_doctype,
				"reference_name": doc.name,
				"status": "Open",
				"allocated_to": self.user,
			},
		)
		self.assertEqual(len(todos), 1)

		# check if todo is closed on cancel
		doc.cancel()
		todos = frappe.get_all(
			"ToDo",
			filters={
				"reference_type": submittable_doctype,
				"reference_name": doc.name,
				"status": "Cancelled",
				"allocated_to": self.user,
			},
		)
		self.assertEqual(len(todos), 1)


def clear_assignments():
	frappe.db.delete("ToDo", {"reference_type": TEST_DOCTYPE})


def get_assignment_rule(days, assign=None):
	frappe.delete_doc_if_exists("Assignment Rule", f"For {TEST_DOCTYPE} 1")

	if not assign:
		assign = ["public == 1", "notify_on_login == 1"]

	assignment_rule = frappe.get_doc(
		name=f"For {TEST_DOCTYPE} 1",
		doctype="Assignment Rule",
		priority=0,
		document_type=TEST_DOCTYPE,
		assign_condition=assign[0],
		unassign_condition="public == 0 or notify_on_login == 1",
		close_condition='"Closed" in content',
		rule="Round Robin",
		assignment_days=days[0],
		users=[
			dict(user=get_user_by_email("test@example.com")),
			dict(user=get_user_by_email("test1@example.com")),
			dict(user=get_user_by_email("test2@example.com")),
		],
	).insert()

	frappe.delete_doc_if_exists("Assignment Rule", f"For {TEST_DOCTYPE} 2")

	# 2nd rule
	frappe.get_doc(
		name=f"For {TEST_DOCTYPE} 2",
		doctype="Assignment Rule",
		priority=1,
		document_type=TEST_DOCTYPE,
		assign_condition=assign[1],
		unassign_condition="notify_on_login == 0",
		rule="Round Robin",
		assignment_days=days[1],
		users=[dict(user=get_user_by_email("test3@example.com"))],
	).insert()

	return assignment_rule


def _make_test_record(
	*,
	ignore_permissions=False,
	**kwargs,
):
	doc = frappe.new_doc(TEST_DOCTYPE)

	if kwargs:
		doc.update(kwargs)

	return doc.insert(ignore_permissions=ignore_permissions)


def create_test_doctype(doctype: str):
	"""Create custom doctype."""
	frappe.delete_doc("DocType", doctype)

	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": doctype,
			"module": "Custom",
			"custom": 1,
			"fields": [
				{
					"fieldname": "expiry_date",
					"label": "Expiry Date",
					"fieldtype": "Date",
				},
				{
					"fieldname": "notify_on_login",
					"label": "Notify on Login",
					"fieldtype": "Check",
				},
				{
					"fieldname": "public",
					"label": "Public",
					"fieldtype": "Check",
				},
				{
					"fieldname": "content",
					"label": "Content",
					"fieldtype": "Text",
				},
			],
			"permissions": [
				{
					"create": 1,
					"delete": 1,
					"email": 1,
					"export": 1,
					"print": 1,
					"read": 1,
					"report": 1,
					"role": "All",
					"share": 1,
					"write": 1,
				},
			],
		}
	).insert()
