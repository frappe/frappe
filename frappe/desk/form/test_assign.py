# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.core.doctype.user.test_user import test_user
from frappe.desk.form.assign_to import add, clear, close, get, remove, remove_multiple
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import drop_test_doctypes
from frappe.utils import set_request


class TestAssign(IntegrationTestCase):
	def test_remove_multiple_accepts_native_list(self):
		frappe.set_user("Administrator")
		frappe.db.set_value("User", "Administrator", "bulk_actions", 1)
		frappe.clear_cache(doctype="User")

		todo1 = frappe.get_doc(doctype="ToDo", description="assign 1").insert()
		todo2 = frappe.get_doc(doctype="ToDo", description="assign 2").insert()
		for todo in (todo1, todo2):
			add({"doctype": "ToDo", "name": todo.name, "assign_to": ["Administrator"]})

		# names as a native list instead of a JSON string (frappe.parse_json passthrough)
		remove_multiple("ToDo", [todo1.name, todo2.name])

		self.assertEqual(get({"doctype": "ToDo", "name": todo1.name}), [])
		self.assertEqual(get({"doctype": "ToDo", "name": todo2.name}), [])

	def test_assign_respects_user_permissions_on_assignee(self):
		with test_user(roles=["Desk User"]) as actor, test_user(roles=["Desk User"]) as hidden:
			frappe.get_doc(
				doctype="User Permission", user=actor.name, allow="User", for_value=actor.name
			).insert()
			with self.set_user(actor.name):
				todo = frappe.get_doc(doctype="ToDo", description="assign scope").insert()
				args = {"doctype": "ToDo", "name": todo.name}

				set_request(method="POST", path="/api/method/frappe.desk.form.assign_to.add")
				self.addCleanup(setattr, frappe.local, "request", None)
				with self.assertRaises(frappe.LinkValidationError):
					add({**args, "assign_to": [hidden.name]})

				frappe.local.request = None
				add({**args, "assign_to": [hidden.name]})
				add({**args, "assign_to": [actor.name]})
				self.assertEqual(len(get(args)), 2)

	def test_assign_messages_show_the_assignees_email(self):
		with (
			test_user(roles=["Desk User"]) as actor,
			test_user(roles=["Desk User"], generated_id=True) as user,
			self.set_user(actor.name),
		):
			todo = frappe.get_doc(doctype="ToDo", description="assign message").insert()
			args = {"doctype": "ToDo", "name": todo.name, "assign_to": [user.name]}
			add(args)
			frappe.clear_messages()
			add(args)

			messages = " ".join(m.get("message", "") for m in frappe.get_message_log())
			self.assertIn(user.email, messages)
			self.assertNotIn(user.name, messages)


ASSIGNED_TO_DOCTYPE = "Test Assigned To Holder"


class TestAssignedToField(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# creating a DocType commits on MariaDB, so the class rollback does not remove it
		cls.addClassCleanup(drop_test_doctypes, ASSIGNED_TO_DOCTYPE)
		if not frappe.db.exists("DocType", ASSIGNED_TO_DOCTYPE):
			assigned_to = {
				"label": "Assigned To",
				"fieldname": "assigned_to",
				"fieldtype": "Link",
				"options": "User",
			}
			new_doctype(ASSIGNED_TO_DOCTYPE, fields=[assigned_to]).insert()

	def setUp(self):
		self.users = [self.enterContext(test_user(roles=["System Manager"])).name for _ in range(3)]
		doc = frappe.new_doc(ASSIGNED_TO_DOCTYPE).insert()
		self.args = {"doctype": ASSIGNED_TO_DOCTYPE, "name": doc.name}

	def assign(self, *users):
		for user in users:
			add({**self.args, "assign_to": [user]})

	@property
	def assigned_to(self):
		return frappe.db.get_value(ASSIGNED_TO_DOCTYPE, self.args["name"], "assigned_to")

	def test_removing_the_assigned_to_user_moves_it_to_the_oldest_open_assignee(self):
		first, second, third = self.users
		self.assign(first, second, third)
		self.assertEqual(self.assigned_to, third)

		remove(ASSIGNED_TO_DOCTYPE, self.args["name"], third)
		self.assertEqual(self.assigned_to, first)

	def test_removing_another_assignee_keeps_assigned_to(self):
		first, second, never_assigned = self.users
		self.assign(first, second)

		remove(ASSIGNED_TO_DOCTYPE, self.args["name"], first)
		self.assertEqual(self.assigned_to, second)

		remove(ASSIGNED_TO_DOCTYPE, self.args["name"], never_assigned)
		self.assertEqual(self.assigned_to, second)

	def test_removing_the_last_assignee_clears_assigned_to(self):
		self.assign(self.users[0])

		remove(ASSIGNED_TO_DOCTYPE, self.args["name"], self.users[0])
		self.assertIsNone(self.assigned_to)

	def test_closing_assignments_moves_then_clears_assigned_to(self):
		first, second, _ = self.users
		self.assign(first, second)

		with self.set_user(second):
			close(ASSIGNED_TO_DOCTYPE, self.args["name"], second)
		self.assertEqual(self.assigned_to, first)

		with self.set_user(first):
			close(ASSIGNED_TO_DOCTYPE, self.args["name"], first)
		self.assertIsNone(self.assigned_to)

	def test_clear_and_remove_multiple_clear_assigned_to(self):
		self.assign(*self.users)
		clear(ASSIGNED_TO_DOCTYPE, self.args["name"])
		self.assertIsNone(self.assigned_to)

		frappe.db.set_value("User", "Administrator", "bulk_actions", 1)
		frappe.clear_cache(doctype="User")
		self.assign(*self.users)
		remove_multiple(ASSIGNED_TO_DOCTYPE, [self.args["name"]])
		self.assertIsNone(self.assigned_to)
