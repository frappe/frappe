# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors

<<<<<<< HEAD
=======
import warnings
from contextlib import suppress
>>>>>>> cd21260 (fix: check the HTTP method of methods called through search, tree and mapper)
from unittest.mock import patch

import frappe
from frappe.tests.ui_test_helpers import whitelist_for_tests
from frappe.tests.utils import FrappeTestCase
from frappe.utils import get_site_url


@whitelist_for_tests(methods=["GET"])
def _get_only_marker():
	return "executed"


<<<<<<< HEAD
class TestClient(FrappeTestCase):
=======
@whitelist_for_tests(methods=["POST"])
def _post_only_marker(*args, **kwargs):
	frappe.flags.post_only_marker_ran = True
	return []


class TestClient(IntegrationTestCase):
>>>>>>> cd21260 (fix: check the HTTP method of methods called through search, tree and mapper)
	def test_get_doc_permissions_does_not_reveal_unreadable_documents(self):
		email = "doc-perm-probe@example.com"
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Probe",
				"user_type": "Website User",
				"send_welcome_email": 0,
			}
		).insert()
		self.addCleanup(frappe.delete_doc, "User", user.name, force=True)

		with self.set_user(user.name):
			existing = frappe.client.get_doc_permissions("User", "Administrator")
			missing = frappe.client.get_doc_permissions("User", "missing@example.com")
		self.assertEqual(existing, missing)

	def test_get_doc_permissions_for_readable_document(self):
		permissions = frappe.client.get_doc_permissions("User", "Administrator")["permissions"]
		self.assertTrue(permissions["read"])

	def test_set_value(self):
		todo = frappe.get_doc(dict(doctype="ToDo", description="test")).insert()
		frappe.set_value("ToDo", todo.name, "description", "test 1")
		self.assertEqual(frappe.get_value("ToDo", todo.name, "description"), "test 1")

		frappe.set_value("ToDo", todo.name, {"description": "test 2"})
		self.assertEqual(frappe.get_value("ToDo", todo.name, "description"), "test 2")

	def test_delete(self):
		from frappe.client import delete
		from frappe.desk.doctype.note.note import Note

		note = frappe.get_doc(
			doctype="Note",
			title=frappe.generate_hash(length=8),
			content="test",
			seen_by=[{"user": "Administrator"}],
		).insert()

		child_row_name = note.seen_by[0].name

		with patch.object(Note, "save") as save:
			delete("Note Seen By", child_row_name)
			save.assert_called()

		delete("Note", note.name)

		self.assertFalse(frappe.db.exists("Note", note.name))
		self.assertRaises(frappe.DoesNotExistError, delete, "Note", note.name)
		self.assertRaises(frappe.DoesNotExistError, delete, "Note Seen By", child_row_name)

	def test_http_valid_method_access(self):
		from frappe.client import delete
		from frappe.handler import execute_cmd

		frappe.set_user("Administrator")

		frappe.local.request = frappe._dict()
		frappe.local.request.method = "POST"

		frappe.local.form_dict = frappe._dict(
			{"doc": dict(doctype="ToDo", description="Valid http method"), "cmd": "frappe.client.save"}
		)
		todo = execute_cmd("frappe.client.save")

		self.assertEqual(todo.get("description"), "Valid http method")

		delete("ToDo", todo.name)

	def test_http_invalid_method_access(self):
		from frappe.handler import execute_cmd

		frappe.set_user("Administrator")

		frappe.local.request = frappe._dict()
		frappe.local.request.method = "GET"

		frappe.local.form_dict = frappe._dict(
			{"doc": dict(doctype="ToDo", description="Invalid http method"), "cmd": "frappe.client.save"}
		)

		self.assertRaises(frappe.PermissionError, execute_cmd, "frappe.client.save")

	def test_upload_file_respects_method_http_restriction(self):
		"""`upload_file`'s `method` param must respect the target's HTTP method policy."""
		from frappe.handler import upload_file

		frappe.set_user("Administrator")

		frappe.local.request = frappe._dict(method="POST", files={})
		frappe.local.form_dict = frappe._dict(method="frappe.tests.test_client._get_only_marker")

		self.assertRaises(frappe.PermissionError, upload_file)

	def test_dispatchers_respect_method_http_restriction(self):
		"""A dispatcher runs the method it is given only for HTTP methods that method accepts."""
		from frappe.desk.search import search_widget
		from frappe.desk.treeview import get_all_nodes
		from frappe.model.mapper import make_mapped_doc, map_docs

		path = "frappe.tests.test_client._post_only_marker"
		dispatchers = {
			"search_widget": lambda: search_widget("ToDo", "", query=path),
			"get_all_nodes": lambda: get_all_nodes("ToDo", "ToDo", "", path),
			"make_mapped_doc": lambda: make_mapped_doc(path, "x"),
			"map_docs": lambda: map_docs(path, '["x"]', "{}"),
		}
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		with self.set_user("test@example.com"):
			for name, dispatch in dispatchers.items():
				for http_method, runs in (("GET", False), ("POST", True)):
					with self.subTest(name, http_method=http_method):
						frappe.local.request = frappe._dict(method=http_method)
						frappe.flags.post_only_marker_ran = False
						with suppress(frappe.PermissionError):
							dispatch()
						self.assertEqual(frappe.flags.post_only_marker_ran, runs)

	def test_run_doc_method(self):
		from frappe.handler import execute_cmd

		if not frappe.db.exists("Report", "Test Run Doc Method"):
			report = frappe.get_doc(
				{
					"doctype": "Report",
					"ref_doctype": "User",
					"report_name": "Test Run Doc Method",
					"report_type": "Query Report",
					"is_standard": "No",
					"roles": [{"role": "System Manager"}],
				}
			).insert()
		else:
			report = frappe.get_doc("Report", "Test Run Doc Method")

		frappe.local.request = frappe._dict()
		frappe.local.request.method = "GET"

		# Whitelisted, works as expected
		frappe.local.form_dict = frappe._dict(
			{
				"dt": report.doctype,
				"dn": report.name,
				"method": "toggle_disable",
				"cmd": "run_doc_method",
				"args": 0,
			}
		)

		execute_cmd(frappe.local.form_dict.cmd)

		# Not whitelisted, throws permission error
		frappe.local.form_dict = frappe._dict(
			{
				"dt": report.doctype,
				"dn": report.name,
				"method": "create_report_py",
				"cmd": "run_doc_method",
				"args": 0,
			}
		)

		self.assertRaises(frappe.PermissionError, execute_cmd, frappe.local.form_dict.cmd)

	def test_array_values_in_request_args(self):
		import requests

		from frappe.auth import CookieManager, LoginManager

		frappe.utils.set_request(path="/")
		frappe.local.cookie_manager = CookieManager()
		frappe.local.login_manager = LoginManager()
		frappe.local.login_manager.login_as("Administrator")
		params = {
			"doctype": "DocType",
			"fields": ["name", "modified"],
			"sid": frappe.session.sid,
		}
		headers = {
			"accept": "application/json",
			"content-type": "application/json",
		}
		url = get_site_url(frappe.local.site)
		url += "/api/method/frappe.client.get_list"

		res = requests.post(url, json=params, headers=headers)
		self.assertEqual(res.status_code, 200)
		data = res.json()
		first_item = data["message"][0]
		self.assertTrue("name" in first_item)
		self.assertTrue("modified" in first_item)

	def test_client_get(self):
		from frappe.client import get

		todo = frappe.get_doc(doctype="ToDo", description="test").insert()
		filters = {"name": todo.name}
		filters_json = frappe.as_json(filters)

		self.assertEqual(get("ToDo", filters=filters).description, "test")
		self.assertEqual(get("ToDo", filters=filters_json).description, "test")
		self.assertEqual(get("System Settings", "", "").doctype, "System Settings")
		self.assertEqual(get("ToDo", filters={}), get("ToDo", filters="{}"))
		todo.delete()

	def test_client_validatate_link(self):
		from frappe.client import validate_link

		# Basic test
		self.assertTrue(validate_link("User", "Guest"))

		# fixes capitalization
		if frappe.db.db_type == "mariadb":
			self.assertEqual(validate_link("User", "GueSt"), {"name": "Guest"})

		# Fetch
		self.assertEqual(validate_link("User", "Guest", fields=["enabled"]), {"name": "Guest", "enabled": 1})

		# Permissions
		with self.set_user("Guest"), self.assertRaises(frappe.PermissionError):
			self.assertEqual(
				validate_link("User", "Guest", fields=["enabled"]), {"name": "Guest", "enabled": 1}
			)

	def test_validate_link_fetches_child_table_field(self):
		from frappe.client import validate_link

		role_row = frappe.get_doc("User", "Administrator").roles[0]
		self.assertEqual(
			validate_link("Has Role", role_row.name, fields=["role"]),
			{"name": role_row.name, "role": role_row.role},
		)

	def test_client_insert(self):
		from frappe.client import insert

		def get_random_title():
			return f"test-{frappe.generate_hash()}"

		# test insert dict
		doc = {"doctype": "Note", "title": get_random_title(), "content": "test"}
		note1 = insert(doc)
		self.assertTrue(note1)

		# test insert json
		doc["title"] = get_random_title()
		json_doc = frappe.as_json(doc)
		note2 = insert(json_doc)
		self.assertTrue(note2)

		# test insert child doc without parent fields
		child_doc = {"doctype": "Note Seen By", "user": "Administrator"}
		with self.assertRaises(frappe.ValidationError):
			insert(child_doc)

		# test insert child doc with parent fields
		child_doc = {
			"doctype": "Note Seen By",
			"user": "Administrator",
			"parenttype": "Note",
			"parent": note1.name,
			"parentfield": "seen_by",
		}
		note3 = insert(child_doc)
		self.assertTrue(note3)

		# cleanup
		frappe.delete_doc("Note", note1.name)
		frappe.delete_doc("Note", note2.name)

	def test_client_insert_many(self):
		from frappe.client import insert, insert_many

		def get_random_title():
			return f"test-{frappe.generate_hash(length=5)}"

		# insert a (parent) doc
		note1 = {"doctype": "Note", "title": get_random_title(), "content": "test"}
		note1 = insert(note1)

		doc_list = [
			{
				"doctype": "Note Seen By",
				"user": "Administrator",
				"parenttype": "Note",
				"parent": note1.name,
				"parentfield": "seen_by",
			},
			{
				"doctype": "Note Seen By",
				"user": "Administrator",
				"parenttype": "Note",
				"parent": note1.name,
				"parentfield": "seen_by",
			},
			{
				"doctype": "Note Seen By",
				"user": "Administrator",
				"parenttype": "Note",
				"parent": note1.name,
				"parentfield": "seen_by",
			},
			{"doctype": "Note", "title": "not-a-random-title", "content": "test"},
			{"doctype": "Note", "title": get_random_title(), "content": "test"},
			{"doctype": "Note", "title": get_random_title(), "content": "test"},
			{"doctype": "Note", "title": "another-note-title", "content": "test"},
		]

		# insert all docs
		docs = insert_many(doc_list)

		self.assertEqual(len(docs), 7)
		self.assertEqual(frappe.db.get_value("Note", docs[3], "title"), "not-a-random-title")
		self.assertEqual(frappe.db.get_value("Note", docs[6], "title"), "another-note-title")
		self.assertIn(note1.name, docs)

		# cleanup
		for doc in docs:
			frappe.delete_doc("Note", doc)

	def test_get_value_on_single_respects_permlevel(self):
		from frappe.core.doctype.doctype.test_doctype import new_doctype

		user = frappe.get_doc(
			doctype="User",
			email="single.permlevel@example.com",
			first_name="Single Permlevel",
			roles=[{"role": "Desk User"}],
			send_welcome_email=0,
		).insert(ignore_if_duplicate=True)
		single = new_doctype(
			fields=[
				{"fieldname": "title", "fieldtype": "Data", "label": "Title"},
				{"fieldname": "secret", "fieldtype": "Data", "label": "Secret", "permlevel": 1},
			],
			permissions=[
				{"role": "Desk User", "read": 1, "write": 1, "permlevel": 0},
				{"role": "System Manager", "read": 1, "write": 1, "permlevel": 0},
				{"role": "System Manager", "read": 1, "write": 1, "permlevel": 1},
			],
			issingle=1,
		).insert()
		doc = frappe.get_doc(single.name)
		doc.title = "visible"
		doc.secret = "hidden"
		doc.save()

		with self.set_user(user.name):
			self.assertEqual(frappe.client.get_value(single.name, ["title", "secret"]), {"title": "visible"})
			self.assertEqual(frappe.client.get_value(single.name, "title", single.name), {"title": "visible"})
			self.assertEqual(frappe.client.get_value(single.name, "secret", as_dict=False), None)
			self.assertEqual(
				frappe.client.get_value(single.name, "title", {"title": "visible"}), {"title": "visible"}
			)
			with self.assertRaises(frappe.PermissionError):
				frappe.client.get_value(single.name, "title", {"secret": "hidden"})

		self.assertEqual(frappe.client.get_value(single.name, "secret"), {"secret": "hidden"})

	def test_get_value_scientific_notation_docname(self):
		from frappe.client import get_value

		tag = frappe.get_doc({"doctype": "Tag", "name": "3E002"}).insert(ignore_if_duplicate=True)
		try:
			self.assertEqual(get_value("Tag", ["name"], "3E002"), {"name": "3E002"})
		finally:
			tag.delete()
