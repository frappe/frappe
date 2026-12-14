import itertools
import typing
from random import choice
from unittest.mock import patch

import requests

import frappe
from frappe.api import API_URL_MAP, discovery
from frappe.api.v2 import read_doc, run_doc_method
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.core.doctype.user.user import generate_keys
from frappe.desk.doctype.todo.todo import ToDo
from frappe.installer import update_site_config
from frappe.permissions import add_permission, update_permission_property
from frappe.tests.test_api import FrappeAPITestCase, make_request, suppress_stdout
from frappe.tests.utils import toggle_test_mode, wait_for_job, whitelist_for_tests
from frappe.tests.utils.test_capabilities import TestService, requires_test_service
from frappe.utils import get_test_client, get_user_by_email, set_request

authorization_token = None


resource_key = {
	"": "resource",
	"v1": "resource",
	"v2": "document",
}


class TestResourceAPIV2(FrappeAPITestCase):
	version = "v2"
	DOCTYPE = "ToDo"
	GENERATED_DOCUMENTS: typing.ClassVar[list] = []

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for _ in range(20):
			doc = frappe.get_doc({"doctype": "ToDo", "description": frappe.mock("paragraph")}).insert()
			cls.GENERATED_DOCUMENTS = []
			cls.GENERATED_DOCUMENTS.append(doc.name)
		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		frappe.db.commit()
		for name in cls.GENERATED_DOCUMENTS:
			frappe.delete_doc_if_exists(cls.DOCTYPE, name)
		frappe.db.commit()

	@requires_test_service(TestService.WEB_SERVER)
	def test_unauthorized_call_v2(self):
		# test 1: fetch documents without auth
		response = requests.get(self.resource(self.DOCTYPE))
		self.assertEqual(response.status_code, 403)

	def test_get_list_v2(self):
		# test 2: fetch documents without params
		response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid})
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(response.json, dict)
		self.assertIn("data", response.json)

	def test_get_list_limit_v2(self):
		# test 3: fetch data with limit
		response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid, "limit": 2})
		self.assertEqual(response.status_code, 200)
		self.assertEqual(len(response.json["data"]), 2)

	def test_get_list_dict_v2(self):
		# test 4: fetch response as (not) dict
		response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid, "as_dict": True})
		json = frappe._dict(response.json)
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(json.data, list)
		self.assertIsInstance(json.data[0], dict)

		response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid, "as_dict": False})
		json = frappe._dict(response.json)
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(json.data, list)
		self.assertIsInstance(json.data[0], list)

	def test_get_list_default_order_by_v2(self):
		# without an explicit order_by, results should fall back to the
		# doctype's configured sort order (ToDo => creation desc)
		response = self.get(
			self.resource(self.DOCTYPE),
			{"sid": self.sid, "fields": '["creation"]', "limit": 5},
		)
		self.assertEqual(response.status_code, 200)
		creations = [row["creation"] for row in response.json["data"]]
		self.assertEqual(creations, sorted(creations, reverse=True))

	def test_get_list_filters_match_empty_values_v2(self):
		todo = frappe.get_doc({"doctype": "ToDo", "description": "no reference"}).insert()
		frappe.db.commit()
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.delete_doc, "ToDo", todo.name)
		self.assertIsNone(frappe.db.get_value("ToDo", todo.name, "reference_type"))

		for value in ("", ["!=", "User"], ["not in", ["User"]]):
			filters = {"name": todo.name, "reference_type": value}
			response = self.get(
				self.resource(self.DOCTYPE), {"sid": self.sid, "filters": frappe.as_json(filters)}
			)
			self.assertEqual(response.status_code, 200)
			self.assertEqual([row["name"] for row in response.json["data"]], [todo.name], value)

	def test_get_list_fields_v2(self):
		# test 6: fetch response with fields
		response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid, "fields": '["description"]'})
		self.assertEqual(response.status_code, 200)
		json = frappe._dict(response.json)
		self.assertIn("description", json.data[0])

	def test_get_list_virtual_doctype_v2(self):
		response = self.get(self.resource("RQ Worker"), {"sid": self.sid, "limit": 1})
		self.assertEqual(response.status_code, 200)
		self.assertEqual(
			[row["name"] for row in response.json["data"]],
			[row.name for row in frappe.get_list("RQ Worker", limit=1)],
		)

	def test_get_list_log_doctype_v2(self):
		method = frappe.generate_hash()
		for _ in range(3):
			frappe.log_error(title=method, message="test")
		frappe.db.commit()
		names = frappe.get_all("Error Log", filters={"method": method}, pluck="name")
		for name in names:
			self.addCleanup(frappe.delete_doc, "Error Log", name)

		response = self.get(
			self.resource("Error Log"),
			{"sid": self.sid, "filters": frappe.as_json({"method": method}), "limit": 2},
		)
		self.assertEqual(response.status_code, 200)
		self.assertEqual([row["name"] for row in response.json["data"]], names[:2])
		self.assertTrue(response.json["has_next_page"])

	def test_get_list_controller_hook_v2(self):
		name = self.GENERATED_DOCUMENTS[0]

		def get_list(query):
			return query.where(frappe.qb.DocType(self.DOCTYPE).name == name)

		with patch.object(ToDo, "get_list", staticmethod(get_list), create=True):
			response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid})
		self.assertEqual(response.status_code, 200)
		self.assertEqual([row["name"] for row in response.json["data"]], [name])

		def failing_get_list(query):
			raise NotImplementedError

		with patch.object(ToDo, "get_list", staticmethod(failing_get_list), create=True), suppress_stdout():
			response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid})
		self.assertIn("NotImplementedError", response.json["errors"][0]["message"])

	def test_get_document_fields_v2(self):
		name = self.GENERATED_DOCUMENTS[0]
		response = self.get(
			self.resource(self.DOCTYPE, name),
			{"sid": self.sid, "fields": '["description", "status", "lable"]'},
		)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(
			response.json["data"],
			dict(frappe.db.get_value(self.DOCTYPE, name, ["description", "status"], as_dict=True)),
		)

	def test_get_document_child_table_fields_v2(self):
		response = self.get(
			self.resource("User", "Administrator"),
			{"sid": self.sid, "fields": '["name", {"roles": ["role"]}]'},
		)
		self.assertEqual(response.status_code, 200)
		data = response.json["data"]
		self.assertEqual(set(data), {"name", "roles"})
		roles = frappe.get_all("Has Role", {"parent": "Administrator", "parenttype": "User"}, pluck="role")
		self.assertEqual(sorted(row["role"] for row in data["roles"]), sorted(roles))
		self.assertTrue(all(set(row) == {"role"} for row in data["roles"]))
		response = self.get(
			self.resource("User", "Administrator"), {"sid": self.sid, "fields": '[{"roles": ["role"]}, "*"]'}
		)
		self.assertTrue(all(set(row) == {"role"} for row in response.json["data"]["roles"]))
		response = self.get(self.resource("User", "Administrator"), {"sid": self.sid, "fields": '["*"]'})
		self.assertEqual(
			response.json["data"],
			self.get(self.resource("User", "Administrator"), {"sid": self.sid}).json["data"],
		)

	def test_get_document_invalid_fields_v2(self):
		name = self.GENERATED_DOCUMENTS[0]
		for fields in (
			'{"description": 1}',
			'[{"roles": "role"}]',
			'[["name"]]',
			'["name as n"]',
			'["owner.full_name"]',
		):
			with self.subTest(fields=fields), suppress_stdout():
				response = self.get(self.resource(self.DOCTYPE, name), {"sid": self.sid, "fields": fields})
				self.assertEqual(response.status_code, 417)

	def test_create_document_v2(self):
		data = {"description": frappe.mock("paragraph"), "sid": self.sid}
		response = self.post(self.resource(self.DOCTYPE), data)
		self.assertEqual(response.status_code, 200)
		docname = response.json["data"]["name"]
		self.assertIsInstance(docname, str)
		self.GENERATED_DOCUMENTS.append(docname)

	def test_copy_document_v2(self):
		doc = frappe.get_doc(self.DOCTYPE, self.GENERATED_DOCUMENTS[0])

		# disabled temporarily to assert that `docstatus` is not copied outside of tests
		toggle_test_mode(False)
		try:
			response = self.get(self.resource(self.DOCTYPE, doc.name, "copy"))
		finally:
			toggle_test_mode(True)

		self.assertEqual(response.status_code, 200)
		data = response.json["data"]

		self.assertEqual(data["doctype"], self.DOCTYPE)
		self.assertEqual(data["description"], doc.description)
		self.assertEqual(data["status"], doc.status)
		self.assertEqual(data["priority"], doc.priority)

		self.assertNotIn("name", data)
		self.assertNotIn("creation", data)
		self.assertNotIn("modified", data)
		self.assertNotIn("modified_by", data)
		self.assertNotIn("owner", data)
		self.assertNotIn("docstatus", data)

	def test_delete_document_v2(self):
		doc_to_delete = choice(self.GENERATED_DOCUMENTS)
		response = self.delete(self.resource(self.DOCTYPE, doc_to_delete), data={"sid": self.sid})
		self.assertEqual(response.status_code, 202)
		self.assertDictEqual(response.json, {"data": "ok"})

		response = self.get(self.resource(self.DOCTYPE, doc_to_delete))
		self.assertEqual(response.status_code, 404)
		self.GENERATED_DOCUMENTS.remove(doc_to_delete)

	def test_execute_doc_method_v2(self):
		response = self.get(self.resource("Website Theme", "Standard", "method", "get_apps"))
		self.assertEqual(response.json["data"][0]["name"], "frappe")

	def test_execute_doc_method_v2_validates_http_method(self):
		doc = frappe.get_doc("Website Theme", "Standard")
		method = getattr(doc.get_apps, "__func__", doc.get_apps)

		with (
			patch.dict(frappe.allowed_http_methods_for_whitelisted_func, {method: ["POST"]}),
			suppress_stdout(),
		):
			response = self.get(
				self.resource("Website Theme", "Standard", "method", "get_apps"), {"sid": self.sid}
			)

		self.assertEqual(response.status_code, 403)

	def test_update_document_v2(self):
		generated_desc = frappe.mock("paragraph")
		data = {"description": generated_desc, "sid": self.sid}
		random_doc = choice(self.GENERATED_DOCUMENTS)

		response = self.patch(self.resource(self.DOCTYPE, random_doc), data=data)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json["data"]["description"], generated_desc)

		response = self.get(self.resource(self.DOCTYPE, random_doc))
		self.assertEqual(response.json["data"]["description"], generated_desc)

	def test_document_route_matches_name_with_slashes_v2(self):
		urls = API_URL_MAP.bind("localhost")
		for name in ("/abc", "abc/", "a/b", "a%b#c? d"):
			self.assertEqual(
				urls.match(f"/api/v2/document/ToDo/{name}/", method="GET"),
				(read_doc, {"doctype": "ToDo", "name": name}),
			)

	def test_delete_document_non_existing_v2(self):
		non_existent_doc = frappe.generate_hash(length=12)
		with suppress_stdout():
			response = self.delete(self.resource(self.DOCTYPE, non_existent_doc))
		self.assertEqual(response.status_code, 404)
		self.assertEqual(response.json["errors"][0]["type"], "DoesNotExistError")
		# 404s dont return exceptions
		self.assertFalse(response.json["errors"][0].get("exception"))


class TestApiV2UpdatePermissions(FrappeAPITestCase):
	version = "v2"

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		email = "api.permissions@example.com"
		self.user = get_user_by_email(email)
		self.created_user = not self.user
		if self.created_user:
			self.user = (
				frappe.get_doc(
					doctype="User", email=email, first_name="API Permissions", send_welcome_email=0
				)
				.insert()
				.name
			)
		keys = generate_keys(self.user)
		self.authorization = f"token {keys['api_key']}:{keys['api_secret']}"
		self.names = []
		for allocated_to in (self.user, None):
			doc = frappe.get_doc(
				doctype="ToDo", description="API v2 permission fixture", allocated_to=allocated_to
			).insert()
			self.names.append(doc.name)
		# Requests use a separate connection and must see these fixtures.
		frappe.db.commit()  # nosemgrep

	def tearDown(self):
		try:
			frappe.set_user("Administrator")
			for name in self.names:
				frappe.delete_doc_if_exists("ToDo", name)
			if self.created_user:
				frappe.delete_doc("User", self.user)
			frappe.db.commit()  # nosemgrep
		finally:
			super().tearDown()

	def update_document(self, name, data):
		return make_request(
			get_test_client(use_cookies=False).put,
			args=(self.resource("ToDo", name),),
			kwargs={"json": data, "headers": {"Authorization": self.authorization}},
			site=frappe.local.site,
		)

	def test_update_cannot_grant_access_using_payload(self):
		name = self.names[1]
		for field in ("allocated_to", "assigned_by", "owner"):
			with self.subTest(field=field):
				before = frappe.db.get_value("ToDo", name, field)
				response = self.update_document(name, {field: self.user})
				self.assertEqual(response.status_code, 403)
				self.assertEqual(frappe.db.get_value("ToDo", name, field), before)

	def test_permitted_update_still_succeeds(self):
		name = self.names[0]
		response = self.update_document(name, {"description": "Permitted API update"})
		self.assertEqual(response.status_code, 200)
		self.assertEqual(frappe.db.get_value("ToDo", name, "description"), "Permitted API update")

	def test_virtual_doctype_list_checks_permission(self):
		response = make_request(
			get_test_client(use_cookies=False).get,
			args=(self.resource("Error Log"),),
			kwargs={"headers": {"Authorization": self.authorization}},
			site=frappe.local.site,
		)
		self.assertEqual(response.status_code, 403)


class TestApiChildRows(FrappeAPITestCase):
	"""A child row created, updated or deleted over REST is saved through its parent."""

	paths = ("/api/resource", "/api/v2/document")

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		email = "api.childinsert@example.com"
		if not (user := get_user_by_email(email)):
			user = (
				frappe.get_doc(
					doctype="User",
					email=email,
					first_name="API Child Insert",
					roles=[{"role": "Desk User"}],
					send_welcome_email=0,
				)
				.insert()
				.name
			)
		self.user = user
		keys = generate_keys(self.user)
		self.authorization = f"token {keys['api_key']}:{keys['api_secret']}"
		self.child = (
			new_doctype(
				fields=[{"fieldname": "item", "fieldtype": "Data", "label": "Item"}],
				istable=1,
				permissions=[],
			)
			.insert()
			.name
		)
		self.doctype = (
			new_doctype(
				fields=[
					{"fieldname": "rows", "fieldtype": "Table", "label": "Rows", "options": self.child},
					{
						"fieldname": "locked_rows",
						"fieldtype": "Table",
						"label": "Locked Rows",
						"options": self.child,
						"permlevel": 1,
					},
				],
				is_submittable=1,
				permissions=[{"role": "Desk User", "read": 1, "write": 1, "create": 1, "permlevel": 0}],
			)
			.insert()
			.name
		)
		self.name = frappe.get_doc(doctype=self.doctype, rows=[{"item": "first"}]).insert().name
		frappe.db.commit()  # nosemgrep

	def tearDown(self):
		try:
			frappe.set_user("Administrator")
			frappe.db.rollback()
			frappe.delete_doc("DocType", self.doctype, force=True)
			frappe.delete_doc("DocType", self.child, force=True)
			frappe.delete_doc_if_exists("User", self.user)
			frappe.db.commit()  # nosemgrep
		finally:
			super().tearDown()

	def insert_row(self, path, parent, parentfield="rows", **values):
		response = make_request(
			get_test_client(use_cookies=False).post,
			args=(f"{path}/{self.child}",),
			kwargs={
				"json": {"parenttype": self.doctype, "parent": parent, "parentfield": parentfield, **values},
				"headers": {"Authorization": self.authorization},
			},
			site=frappe.local.site,
		)
		# read what the request committed
		frappe.db.rollback()
		return response

	def update_row(self, via, row, values):
		"""Update `row` through one of the update routes and return the response."""
		requests = {
			"v1": ("put", f"/api/resource/{self.child}/{row}", values),
			"v2": ("patch", f"/api/v2/document/{self.child}/{row}", values),
			"set_value": (
				"post",
				"/api/method/frappe.client.set_value",
				{"doctype": self.child, "name": row, "fieldname": values},
			),
			"bulk_docs": (
				"post",
				f"/api/v2/document/{self.child}/bulk_update",
				{"docs": [{"name": row, **values}]},
			),
			"bulk": (
				"post",
				"/api/v2/method/bulk_update",
				{"docs": [{"doctype": self.child, "name": row, **values}]},
			),
			"save": (
				"post",
				"/api/method/frappe.client.save",
				{"doc": {"doctype": self.child, "name": row, **values}},
			),
			"client_bulk": (
				"post",
				"/api/method/frappe.client.bulk_update",
				{"docs": [{"doctype": self.child, "docname": row, **values}]},
			),
		}
		method, path, body = requests[via]
		response = make_request(
			getattr(get_test_client(use_cookies=False), method),
			args=(path,),
			kwargs={"json": body, "headers": {"Authorization": self.authorization}},
			site=frappe.local.site,
		)
		frappe.db.rollback()
		return response

	@staticmethod
	def bulk_errors(via, response):
		"""The errors a bulk route reported for its one document."""
		if via == "client_bulk":
			return [failed["exc"] for failed in response.json["message"]["failed_docs"]]
		return [failed["error"] for failed in response.json["data"]["failed"]]

	def updated(self, via, response):
		if via in self.bulk_routes:
			return response.status_code == 200 and not self.bulk_errors(via, response)
		return response.status_code == 200

	bulk_routes = ("bulk_docs", "bulk", "client_bulk")
	update_routes = ("v1", "v2", "set_value", "save", *bulk_routes)

	def items(self, parent):
		return frappe.get_all(self.child, {"parent": parent}, pluck="item", order_by="idx")

	def test_insert_saves_parent(self):
		for path in self.paths:
			with self.subTest(path=path):
				response = self.insert_row(path, self.name, item=path)
				self.assertEqual(response.status_code, 200)
				self.assertEqual(self.items(self.name)[-1], path)
		self.assertEqual(frappe.db.get_value(self.doctype, self.name, "modified_by"), self.user)
		self.assertEqual(
			frappe.get_all(self.child, {"parent": self.name}, pluck="idx", order_by="idx"), [1, 2, 3]
		)

	def test_insert_needs_write_on_parent(self):
		update_permission_property(self.doctype, "Desk User", 0, "write", 0)
		frappe.db.commit()  # nosemgrep
		for path in self.paths:
			with self.subTest(path=path):
				self.assertEqual(self.insert_row(path, self.name, item="x").status_code, 403)
		response = make_request(
			get_test_client(use_cookies=False).post,
			args=("/api/method/frappe.client.save",),
			kwargs={
				"json": {
					"doc": {
						"doctype": self.child,
						"parenttype": self.doctype,
						"parent": self.name,
						"parentfield": "rows",
						"item": "x",
					}
				},
				"headers": {"Authorization": self.authorization},
			},
			site=frappe.local.site,
		)
		frappe.db.rollback()
		self.assertEqual(response.status_code, 403)
		self.assertEqual(self.items(self.name), ["first"])

	def test_insert_into_submitted_parent_fails(self):
		update_permission_property(self.doctype, "Desk User", 0, "submit", 1)
		frappe.get_doc(self.doctype, self.name).submit()
		frappe.db.commit()  # nosemgrep
		for path in self.paths:
			with self.subTest(path=path):
				response = self.insert_row(path, self.name, item="x")
				self.assertEqual(response.status_code, 417)
				self.assertIn("UpdateAfterSubmitError", response.get_data(as_text=True))
		self.assertEqual(self.items(self.name), ["first"])

	def test_delete_from_submitted_parent_fails(self):
		for ptype in ("submit", "delete"):
			update_permission_property(self.doctype, "Desk User", 0, ptype, 1)
		frappe.get_doc(self.doctype, self.name).submit()
		row = frappe.db.get_value(self.child, {"parent": self.name})
		frappe.db.commit()  # nosemgrep
		for path in self.paths:
			with self.subTest(path=path):
				response = make_request(
					get_test_client(use_cookies=False).delete,
					args=(f"{path}/{self.child}/{row}",),
					kwargs={"headers": {"Authorization": self.authorization}},
					site=frappe.local.site,
				)
				frappe.db.rollback()
				self.assertNotEqual(response.status_code, 202)
		for path, body in (
			(f"/api/v2/document/{self.child}/bulk_delete", {"names": [row]}),
			("/api/v2/method/bulk_delete", {"docs": [{"doctype": self.child, "name": row}]}),
		):
			with self.subTest(path=path):
				response = make_request(
					get_test_client(use_cookies=False).post,
					args=(path,),
					kwargs={"json": body, "headers": {"Authorization": self.authorization}},
					site=frappe.local.site,
				)
				frappe.db.rollback()
				self.assertEqual(response.json["data"]["failure_count"], 1)
		self.assertEqual(self.items(self.name), ["first"])

	def test_delete_orphaned_row(self):
		# as left behind when its custom table field or its parent doctype is removed
		orphans = (("parentfield", "removed_rows"), ("parenttype", "Removed Parent DocType"))
		for path, (field, value) in itertools.product(self.paths, orphans):
			with self.subTest(path=path, field=field):
				parent = frappe.get_doc(self.doctype, self.name)
				row = parent.append("rows", {"item": "orphan"})
				parent.save()
				frappe.db.set_value(self.child, row.name, field, value)
				frappe.db.commit()  # nosemgrep
				response = make_request(
					get_test_client(use_cookies=False).delete,
					args=(f"{path}/{self.child}/{row.name}",),
					kwargs={"headers": {"Authorization": self.authorization}},
					site=frappe.local.site,
				)
				frappe.db.rollback()
				self.assertEqual(response.status_code, 403)
				self.assertTrue(frappe.db.exists(self.child, row.name))
				response = self.delete(f"{path}/{self.child}/{row.name}", query_string={"sid": self.sid})
				frappe.db.rollback()
				self.assertEqual(response.status_code, 202)
				self.assertFalse(frappe.db.exists(self.child, row.name))

	def test_shared_parent_insert_and_delete(self):
		update_permission_property(self.doctype, "Desk User", 0, "write", 0)
		frappe.share.add(self.doctype, self.name, self.user, write=1, notify=0)
		frappe.db.commit()  # nosemgrep
		for path in self.paths:
			with self.subTest(path=path):
				response = self.insert_row(path, self.name, item=path)
				self.assertEqual(response.status_code, 200)
				row = response.json["data"]["name"]
				response = make_request(
					get_test_client(use_cookies=False).delete,
					args=(f"{path}/{self.child}/{row}",),
					kwargs={"headers": {"Authorization": self.authorization}},
					site=frappe.local.site,
				)
				frappe.db.rollback()
				self.assertEqual(response.status_code, 202)
		self.assertEqual(self.items(self.name), ["first"])

	def test_delete_needs_write_on_table_permlevel(self):
		parent = frappe.get_doc(self.doctype, self.name)
		parent.append("locked_rows", {"item": "locked"})
		parent.save()
		row = parent.locked_rows[0].name
		frappe.db.commit()  # nosemgrep
		for path in self.paths:
			with self.subTest(path=path):
				response = make_request(
					get_test_client(use_cookies=False).delete,
					args=(f"{path}/{self.child}/{row}",),
					kwargs={"headers": {"Authorization": self.authorization}},
					site=frappe.local.site,
				)
				frappe.db.rollback()
				self.assertEqual(response.status_code, 403)
		self.assertTrue(frappe.db.exists(self.child, row))

	def test_update_saves_parent(self):
		row = frappe.db.get_value(self.child, {"parent": self.name})
		for via in self.update_routes:
			with self.subTest(via=via):
				before = frappe.db.get_value(self.doctype, self.name, "modified")
				self.assertTrue(self.updated(via, self.update_row(via, row, {"item": via})))
				self.assertEqual(self.items(self.name), [via])
				self.assertGreater(frappe.db.get_value(self.doctype, self.name, "modified"), before)

	def test_update_does_not_move_row(self):
		update_permission_property(self.doctype, "Desk User", 0, "submit", 1)
		draft = frappe.get_doc(doctype=self.doctype, rows=[{"item": "draft"}]).insert()
		submitted = frappe.get_doc(doctype=self.doctype, rows=[{"item": "submitted"}]).insert()
		submitted.submit()
		row = frappe.db.get_value(self.child, {"parent": self.name})
		frappe.db.commit()  # nosemgrep
		for via, target in itertools.product(self.update_routes, (draft.name, submitted.name)):
			with self.subTest(via=via, target=target):
				response = self.update_row(via, row, {"parent": target, "item": via})
				self.assertTrue(self.updated(via, response))
				self.assertEqual(self.items(self.name), [via])
		self.assertEqual(self.items(draft.name), ["draft"])
		self.assertEqual(self.items(submitted.name), ["submitted"])

	def test_bulk_action_on_child_rows(self):
		update_permission_property(self.doctype, "Desk User", 0, "submit", 1)
		frappe.db.set_value("User", self.user, "bulk_actions", 1)
		other = frappe.get_doc(doctype=self.doctype, rows=[{"item": "other"}]).insert().name
		row = frappe.db.get_value(self.child, {"parent": self.name})
		frappe.db.commit()  # nosemgrep

		def bulk_action(action, data=None):
			response = make_request(
				get_test_client(use_cookies=False).post,
				args=(
					"/api/method/frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs",
				),
				kwargs={
					"json": {"doctype": self.child, "docnames": [row], "action": action, "data": data},
					"headers": {"Authorization": self.authorization},
				},
				site=frappe.local.site,
			)
			frappe.db.rollback()
			return response.json["message"]

		self.assertEqual(bulk_action("update", {"parent": other, "item": "bulk"}), [])
		self.assertEqual(self.items(self.name), ["bulk"])
		self.assertEqual(self.items(other), ["other"])

		frappe.get_doc(self.doctype, self.name).submit()
		frappe.db.commit()  # nosemgrep
		self.assertEqual(bulk_action("cancel"), [row])
		self.assertEqual(frappe.db.get_value(self.child, row, "docstatus"), 1)

	def test_autoincrement_child_rows(self):
		child = new_doctype(
			fields=[{"fieldname": "item", "fieldtype": "Data", "label": "Item"}],
			istable=1,
			autoname="autoincrement",
			permissions=[],
		).insert()
		parent = new_doctype(
			fields=[{"fieldname": "rows", "fieldtype": "Table", "label": "Rows", "options": child.name}],
			permissions=[{"role": "Desk User", "read": 1, "write": 1, "create": 1, "permlevel": 0}],
		).insert()
		self.addCleanup(frappe.delete_doc, "DocType", child.name, force=True)
		self.addCleanup(frappe.delete_doc, "DocType", parent.name, force=True)
		doc = frappe.get_doc(doctype=parent.name, rows=[{"item": "first"}, {"item": "second"}]).insert()
		first, second = (row.name for row in doc.rows)
		frappe.db.commit()  # nosemgrep

		def request(method, path, body=None):
			response = make_request(
				getattr(get_test_client(use_cookies=False), method),
				args=(f"{path}/{child.name}/{first if method != 'delete' else second}",),
				kwargs={"json": body, "headers": {"Authorization": self.authorization}},
				site=frappe.local.site,
			)
			frappe.db.rollback()
			return response.status_code

		self.assertEqual(request("put", "/api/resource", {"item": "v1"}), 200)
		self.assertEqual(frappe.db.get_value(child.name, first, "item"), "v1")
		self.assertEqual(request("patch", "/api/v2/document", {"item": "v2"}), 200)
		self.assertEqual(frappe.db.get_value(child.name, first, "item"), "v2")
		self.assertEqual(request("delete", "/api/v2/document"), 202)
		self.assertFalse(frappe.db.exists(child.name, second))

	def test_update_needs_write_on_table_permlevel(self):
		parent = frappe.get_doc(self.doctype, self.name)
		parent.append("locked_rows", {"item": "locked"})
		parent.save()
		row = parent.locked_rows[0].name
		frappe.db.commit()  # nosemgrep
		for via in self.update_routes:
			with self.subTest(via=via):
				response = self.update_row(via, row, {"item": "changed"})
				if via in self.bulk_routes:
					self.assertEqual(response.status_code, 200)
					self.assertEqual(len(self.bulk_errors(via, response)), 1)
				else:
					self.assertEqual(response.status_code, 403)
		self.assertEqual(frappe.db.get_value(self.child, row, "item"), "locked")

	def test_insert_needs_write_on_table_permlevel(self):
		for path in self.paths:
			with self.subTest(path=path):
				response = self.insert_row(path, self.name, parentfield="locked_rows", item="x")
				self.assertEqual(response.status_code, 403)
		self.assertEqual(frappe.db.count(self.child, {"parent": self.name}), 1)

	def test_insert_does_not_move_existing_row(self):
		other = frappe.get_doc(doctype=self.doctype, rows=[{"item": "other"}]).insert().name
		row = frappe.db.get_value(self.child, {"parent": other})
		frappe.db.commit()  # nosemgrep
		for path in self.paths:
			with self.subTest(path=path):
				self.insert_row(path, self.name, name=row, item="moved")
		response = make_request(
			get_test_client(use_cookies=False).post,
			args=("/api/method/frappe.client.insert",),
			kwargs={
				"json": {
					"doc": {
						"doctype": self.child,
						"parenttype": self.doctype,
						"parent": self.name,
						"parentfield": "rows",
						"name": row,
						"item": "moved",
					}
				},
				"headers": {"Authorization": self.authorization},
			},
			site=frappe.local.site,
		)
		frappe.db.rollback()
		self.assertEqual(response.status_code, 200)
		self.assertEqual(frappe.db.get_value(self.child, row, ["parent", "item"]), (other, "other"))
		self.assertEqual(self.items(self.name)[-1], "moved")


class TestApiV2CreateFieldLevelRead(FrappeAPITestCase):
	version = "v2"

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		email = "api.fieldlevel@example.com"
		if not (user := get_user_by_email(email)):
			user = (
				frappe.get_doc(
					doctype="User",
					email=email,
					first_name="API Field Level",
					roles=[{"role": "Desk User"}],
					send_welcome_email=0,
				)
				.insert()
				.name
			)
		self.user = user
		keys = generate_keys(self.user)
		self.authorization = f"token {keys['api_key']}:{keys['api_secret']}"
		self.doctype = (
			new_doctype(
				fields=[
					{"fieldname": "title", "fieldtype": "Data", "label": "Title"},
					{
						"fieldname": "secret",
						"fieldtype": "Data",
						"label": "Secret",
						"permlevel": 1,
						"default": "hidden",
					},
				],
				is_submittable=1,
				permissions=[
					{"role": "Desk User", "read": 1, "write": 1, "create": 1, "submit": 1, "permlevel": 0}
				],
			)
			.insert()
			.name
		)
		self.name = frappe.get_doc(doctype=self.doctype).insert().name
		self.webhooks = [
			frappe.get_doc(
				doctype="Webhook",
				name=frappe.generate_hash(),
				webhook_doctype=self.doctype,
				webhook_docevent=event,
				request_url="https://example.com/hook",
				request_structure="JSON",
				webhook_json='{"secret": "{{ doc.secret }}"}',
			).insert()
			for event in ("after_insert", "on_update", "on_submit")
		]
		frappe.db.commit()  # nosemgrep
		frappe.client_cache.delete_value("webhooks")
		self.sent = []
		send = patch(
			"frappe.integrations.doctype.webhook.webhook.send_webhook_request",
			side_effect=lambda method, url, headers, data, timeout: self.sent.append(data),
		)
		send.start()
		self.addCleanup(send.stop)

	def tearDown(self):
		try:
			frappe.set_user("Administrator")
			frappe.db.rollback()
			for webhook in self.webhooks:
				for log in frappe.get_all("Webhook Request Log", {"webhook": webhook.name}, pluck="name"):
					frappe.delete_doc("Webhook Request Log", log, force=True)
				frappe.delete_doc("Webhook", webhook.name, force=True)
			frappe.client_cache.delete_value("webhooks")
			frappe.delete_doc("DocType", self.doctype, force=True)
			frappe.delete_doc_if_exists("User", self.user)
			frappe.db.commit()  # nosemgrep
		finally:
			super().tearDown()

	def request(self, method, *path, data=None, url=None):
		response = make_request(
			getattr(get_test_client(use_cookies=False), method),
			args=(url or self.resource(self.doctype, *path),),
			kwargs={"json": data or {}, "headers": {"Authorization": self.authorization}},
			site=frappe.local.site,
		)
		self.assertEqual(response.status_code, 200)
		self.assertTrue(self.sent)
		for payload in self.sent:
			self.assertEqual(payload, {"secret": "hidden"})
		return response.json

	def test_create_omits_fields_without_read_permission(self):
		self.assertIsNone(self.request("post")["data"].get("secret"))

	def test_update_omits_fields_without_read_permission(self):
		self.assertIsNone(self.request("put", self.name)["data"].get("secret"))

	def test_copy_only_when_fields_are_hidden(self):
		doc = frappe.get_doc(self.doctype, self.name)
		frappe.set_user(self.user)
		masked = doc.copy_with_fieldlevel_read_permissions()
		self.assertIsNot(masked, doc)
		self.assertIsNone(masked.get("secret"))
		self.assertEqual(doc.secret, "hidden")

		with patch.object(type(doc), "get_permlevel_access", return_value=[0, 1]):
			self.assertIs(doc.copy_with_fieldlevel_read_permissions(), doc)

		todo = frappe.get_doc(doctype="ToDo", description="x")
		self.assertIs(todo.copy_with_fieldlevel_read_permissions(), todo)

	def test_execute_doc_method_omits_fields_without_read_permission(self):
		response = self.request("post", self.name, "method", "submit")
		self.assertEqual(response["docs"][0]["docstatus"], 1)
		self.assertIsNone(response["docs"][0].get("secret"))
		self.assertEqual(response["data"]["name"], self.name)
		self.assertIsNone(response["data"].get("secret"))

	def test_bulk_update_docs_omits_fields_without_read_permission(self):
		response = self.request("post", "bulk_update", data={"docs": [{"name": self.name, "title": "y"}]})
		self.assertEqual(response["data"]["success_count"], 1)
		self.assertIsNone(response["docs"][0].get("secret"))

	def test_bulk_update_omits_fields_without_read_permission(self):
		docs = [{"doctype": self.doctype, "name": self.name, "title": "y"}]
		response = self.request("post", data={"docs": docs}, url=self.method("bulk_update"))
		self.assertEqual(response["data"]["success_count"], 1)
		self.assertIsNone(response["docs"][0].get("secret"))

	def test_run_doc_method_omits_fields_without_read_permission(self):
		document = frappe.get_doc(self.doctype, self.name).as_dict(convert_dates_to_str=True)
		response = self.request(
			"post", data={"document": document, "method": "submit"}, url=self.method("run_doc_method")
		)
		self.assertIsNone(response["docs"][0].get("secret"))
		self.assertEqual(response["data"]["name"], self.name)
		self.assertIsNone(response["data"].get("secret"))


class TestApiV2ListArgs(FrappeAPITestCase):
	version = "v2"

	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		email = "api.listargs@example.com"
		if not (user := get_user_by_email(email)):
			user = (
				frappe.get_doc(
					doctype="User",
					email=email,
					first_name="API List Args",
					roles=[{"role": "Desk User"}],
					send_welcome_email=0,
				)
				.insert()
				.name
			)
		self.user = user
		keys = generate_keys(self.user)
		self.headers = {"Authorization": f"token {keys['api_key']}:{keys['api_secret']}"}
		self.description = frappe.generate_hash()
		self.todos = [
			frappe.get_doc(doctype="ToDo", description=self.description, allocated_to=self.user).insert().name
			for _ in range(3)
		]
		note = frappe.get_doc(
			doctype="Note", title=self.description, public=1, seen_by=[{"user": self.user}]
		).insert()
		self.note, self.note_row = note.name, note.seen_by[0].name
		frappe.db.commit()  # nosemgrep

	def tearDown(self):
		try:
			frappe.set_user("Administrator")
			for name in self.todos:
				frappe.delete_doc_if_exists("ToDo", name)
			frappe.delete_doc_if_exists("Note", self.note)
			frappe.db.commit()  # nosemgrep
		finally:
			super().tearDown()

	def list(self, doctype, **params):
		response = self.get(self.resource(doctype), params, headers=self.headers)
		self.assertEqual(response.status_code, 200, response.json)
		return response

	def test_limit_zero_returns_all_rows(self):
		response = self.list("ToDo", filters={"description": self.description}, limit=0)
		self.assertCountEqual([row["name"] for row in response.json["data"]], self.todos)
		self.assertFalse(response.json["has_next_page"])

	def test_or_filters(self):
		response = self.list(
			"ToDo",
			filters={"description": self.description},
			or_filters=[["name", "=", self.todos[0]], ["name", "=", self.todos[1]]],
		)
		self.assertCountEqual([row["name"] for row in response.json["data"]], self.todos[:2])

	def test_child_table_with_parent_doctype(self):
		response = self.list("Note Seen By", parent_doctype="Note", limit=0)
		frappe.set_user(self.user)
		expected = frappe.get_list("Note Seen By", parent_doctype="Note", limit=0)
		frappe.set_user("Administrator")
		self.assertIn(self.note_row, [row["name"] for row in response.json["data"]])
		self.assertCountEqual(response.json["data"], expected)

	def test_distinct(self):
		response = self.list(
			"ToDo", fields=["description"], filters={"description": self.description}, distinct=1
		)
		self.assertEqual(response.json["data"], [{"description": self.description}])

	def test_as_dict_false_in_query_string_returns_lists(self):
		query = {"fields": '["name"]', "filters": frappe.as_json({"description": self.description})}
		response = self.get(
			self.resource("ToDo"), headers=self.headers, query_string={**query, "as_dict": "0", "limit": "0"}
		)
		self.assertEqual(response.status_code, 200, response.json)
		self.assertCountEqual(response.json["data"], [[name] for name in self.todos])

	def test_with_comment_count(self):
		for content in ("first", "second"):
			frappe.get_doc(
				doctype="Comment",
				comment_type="Comment",
				reference_doctype="ToDo",
				reference_name=self.todos[0],
				content=content,
			).insert()
		frappe.db.commit()  # nosemgrep
		response = self.list(
			"ToDo",
			fields=["name", "_comments"],
			filters={"description": self.description},
			with_comment_count=1,
		)
		counts = {row["name"]: row["_comment_count"] for row in response.json["data"]}
		self.assertEqual(counts, {self.todos[0]: 2, self.todos[1]: 0, self.todos[2]: 0})
		self.assertFalse(any("_comments" in row for row in response.json["data"]))

	def test_with_user_info(self):
		frappe.db.set_value("ToDo", self.todos[0], "_assign", frappe.as_json([self.user]))
		frappe.db.commit()  # nosemgrep
		query = {"fields": ["name", "_assign"], "filters": {"description": self.description}}
		self.assertNotIn("user_info", self.list("ToDo", **query).json)
		user_info = self.list("ToDo", **query, with_user_info=1).json["user_info"]
		self.assertEqual(list(user_info), [self.user])
		self.assertEqual(user_info[self.user]["fullname"], "API List Args")

	def test_with_link_titles(self):
		query = {"fields": ["name", "allocated_to"], "filters": {"description": self.description}}
		self.assertNotIn("_link_titles", self.list("ToDo", **query).json)
		titles = self.list("ToDo", **query, with_link_titles=1).json["_link_titles"]
		self.assertEqual(titles, {f"User::{self.user}": "API List Args"})

	def test_with_link_titles_for_each_field_form(self):
		title = {f"User::{self.user}": "API List Args"}
		for fields in (
			["name", "allocated_to.full_name", "allocated_to"],
			["name", "`tabToDo`.`allocated_to`"],
			["name", "tabToDo.allocated_to"],
			["name", "allocated_to as assignee"],
			["name", "`tabToDo`.`allocated_to` AS 'ToDo:allocated_to'"],
			["*"],
			["name", "allocated_to", {"NOW": None}],
		):
			with self.subTest(fields=fields):
				response = self.list(
					"ToDo", fields=fields, filters={"description": self.description}, with_link_titles=1
				)
				self.assertEqual(
					response.json["_link_titles"].get(f"User::{self.user}"), title[f"User::{self.user}"]
				)

	def test_with_link_titles_and_child_table_fields(self):
		query = {"fields": ["name", {"seen_by": ["user"]}], "filters": {"name": self.note}}
		without_titles = self.list("Note", **query).json["data"]
		self.assertEqual(self.list("Note", **query, with_link_titles=1).json["data"], without_titles)

	def test_with_link_titles_for_aliased_child_table_column(self):
		response = self.get(
			self.resource("Note"),
			{
				"sid": self.sid,
				"fields": frappe.as_json(["name", "`tabNote Seen By`.`user` as 'Note Seen By:user'"]),
				"filters": frappe.as_json({"name": self.note}),
				"with_link_titles": 1,
			},
		)
		self.assertEqual(response.json["data"], [{"name": self.note, "Note Seen By:user": self.user}])
		self.assertEqual(response.json["_link_titles"], {f"User::{self.user}": "API List Args"})

	def test_with_comment_count_and_distinct(self):
		response = self.list(
			"ToDo",
			fields=["name"],
			filters={"description": self.description},
			distinct=1,
			with_comment_count=1,
		)
		self.assertEqual([row["_comment_count"] for row in response.json["data"]], [0, 0, 0])


class TestMethodAPIV2(FrappeAPITestCase):
	version = "v2"

	def setUp(self) -> None:
		self.post(self.method("login"), {"sid": self.sid})
		return super().setUp()

	def test_ping_v2(self):
		response = self.get(self.method("ping"))
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(response.json, dict)
		self.assertEqual(response.json["data"], "pong")

	def test_get_user_info_v2(self):
		# server-to-server only
		response = self.get(self.method("frappe.realtime.get_user_info"))
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json.get("data"), {})

	def test_auth_cycle_v2(self):
		global authorization_token

		generate_admin_keys()
		user = frappe.get_doc("User", "Administrator")
		api_key, api_secret = user.api_key, user.get_password("api_secret")
		authorization_token = f"{api_key}:{api_secret}"
		response = self.get(self.method("frappe.auth.get_logged_user"))

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json["data"], "Administrator")

		authorization_token = None

	def test_404s_v2(self):
		response = self.get(self.get_path("rest"), {"sid": self.sid})
		self.assertEqual(response.status_code, 404)
		response = self.get(self.resource("User", "NonExistent@s.com"), {"sid": self.sid})
		self.assertEqual(response.status_code, 404)

	def test_shorthand_controller_methods_v2(self):
		shorthand_response = self.get(self.method("User", "get_all_roles"), {"sid": self.sid})
		self.assertIn("Website Manager", shorthand_response.json["data"])

		expanded_response = self.get(
			self.method("frappe.core.doctype.user.user.get_all_roles"), {"sid": self.sid}
		)
		self.assertEqual(expanded_response.data, shorthand_response.data)

	def test_logout_v2(self):
		self.post(self.method("logout"), {"sid": self.sid})
		response = self.get(self.method("ping"))
		self.assertFalse(response.request.cookies["sid"])

	def test_run_doc_method_in_memory_v2(self):
		dns = frappe.get_doc("Document Naming Settings")

		# Check that simple API can be called.
		response = self.get(
			self.method("run_doc_method"),
			{
				"sid": self.sid,
				"document": dns.as_dict(),
				"method": "get_transactions_and_prefixes",
			},
		)
		self.assertTrue(response.json["data"])
		self.assertGreaterEqual(len(response.json["docs"]), 1)

		# Call with known and unknown arguments, only known should get passed
		response = self.get(
			self.method("run_doc_method"),
			{
				"sid": self.sid,
				"document": dns.as_dict(),
				"method": "get_options",
				"kwargs": {"doctype": "Webhook", "unknown": "what"},
			},
		)
		self.assertEqual(response.status_code, 200)

	def test_run_doc_method_on_unsaved_doc_needs_create_v2(self):
		self.addCleanup(frappe.clear_cache, doctype="Email Group")
		role = frappe.get_doc({"doctype": "Role", "role_name": "Email Group Creator"}).insert()
		add_permission("Email Group", role.name, ptype="create")
		update_permission_property("Email Group", role.name, 0, "read", 1)
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "email-group-creator@example.com",
				"first_name": "Creator",
				"send_welcome_email": 0,
			}
		)
		user.append_roles(role.name)
		user.insert()

		group = {"doctype": "Email Group", "welcome_url": "https://example.com"}
		saved = frappe.get_doc({**group, "title": "Saved Group"}).insert()

		with self.set_user(user.name), patch.object(frappe.local, "request", None, create=True):
			set_request(method="POST")
			unsaved = {**group, "title": "Unsaved Group", "__islocal": 1}
			self.assertEqual(run_doc_method("preview_welcome_url", unsaved), "https://example.com")

			# a saved doc still needs write, even when the client marks it as local
			with self.assertRaises(frappe.PermissionError):
				run_doc_method("preview_welcome_url", {**saved.as_dict(), "__islocal": 1})

	def test_run_doc_method_on_single_needs_write_v2(self):
		self.addCleanup(frappe.clear_cache, doctype="Document Naming Settings")
		role = frappe.get_doc({"doctype": "Role", "role_name": "Naming Settings Creator"}).insert()
		add_permission("Document Naming Settings", role.name, ptype="create")
		update_permission_property("Document Naming Settings", role.name, 0, "read", 1)
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "naming-settings-creator@example.com",
				"first_name": "Creator",
				"send_welcome_email": 0,
			}
		)
		user.append_roles(role.name)
		user.insert()

		with self.set_user(user.name), patch.object(frappe.local, "request", None, create=True):
			set_request(method="POST")
			# a Single exists whatever name the client sends
			settings = {"doctype": "Document Naming Settings", "name": "not-the-single", "__islocal": 1}
			with self.assertRaises(frappe.PermissionError):
				run_doc_method("update_series", settings)

	def test_logs_v2(self):
		method = "frappe.tests.test_api.test"

		expected_message = "Failed v2"
		response = self.get(self.method(method), {"sid": self.sid, "message": expected_message}).json

		self.assertIsInstance(response["messages"], list)
		self.assertEqual(response["messages"][0]["message"], expected_message)

		# Cause handled failured
		with suppress_stdout():
			response = self.get(
				self.method(method), {"sid": self.sid, "message": expected_message, "fail": True}
			).json
		self.assertIsInstance(response["errors"], list)
		self.assertEqual(response["errors"][0]["message"], expected_message)
		self.assertEqual(response["errors"][0]["type"], "ValidationError")
		self.assertIn("Traceback", response["errors"][0]["exception"])

		# Cause handled failured
		with suppress_stdout():
			response = self.get(
				self.method(method),
				{"sid": self.sid, "message": expected_message, "fail": True, "handled": False},
			).json

		self.assertIsInstance(response["errors"], list)
		self.assertEqual(response["errors"][0]["type"], "ZeroDivisionError")
		self.assertIn("Traceback", response["errors"][0]["exception"])

	def test_add_comment_v2(self):
		comment_txt = frappe.generate_hash()
		response = self.post(
			self.resource("User", "Administrator", "method", "add_comment"), {"text": comment_txt}
		).json
		self.assertEqual(response["data"]["content"], comment_txt)


class TestBulkOperationsV2(FrappeAPITestCase):
	"""Test bulk delete and bulk update endpoints"""

	version = "v2"
	DOCTYPE = "ToDo"

	def setUp(self) -> None:
		self.post(self.method("login"), {"sid": self.sid})
		return super().setUp()

	def cleanup_docs(self, docs: list, job_id: str | None = None):
		"""Delete `docs`, waiting for `job_id` first: the job touches these same rows."""
		if job_id:
			wait_for_job(job_id)
		for doc in docs:
			frappe.delete_doc_if_exists(self.DOCTYPE, doc.name)
		frappe.db.commit()  # nosemgrep

	def test_bulk_delete_docs_single_doctype_v2(self):
		# Create docs to delete
		doc1 = frappe.get_doc({"doctype": self.DOCTYPE, "description": "To delete 1"}).insert()
		doc2 = frappe.get_doc({"doctype": self.DOCTYPE, "description": "To delete 2"}).insert()
		frappe.db.commit()  # nosemgrep

		# Bulk delete
		response = self.post(
			self.resource(self.DOCTYPE, "bulk_delete"),
			{"names": [doc1.name, doc2.name], "sid": self.sid},
		)

		self.assertEqual(response.status_code, 200)
		data = response.json["data"]
		self.assertEqual(data["total"], 2)
		self.assertEqual(data["success_count"], 2)
		self.assertEqual(data["failure_count"], 0)
		self.assertIn(doc1.name, data["deleted"])
		self.assertIn(doc2.name, data["deleted"])

		# Verify deletion
		self.assertFalse(frappe.db.exists(self.DOCTYPE, doc1.name))
		self.assertFalse(frappe.db.exists(self.DOCTYPE, doc2.name))

	def test_bulk_delete_docs_partial_failure_v2(self):
		# Create one valid doc
		doc = frappe.get_doc({"doctype": self.DOCTYPE, "description": "To delete"}).insert()
		frappe.db.commit()  # nosemgrep

		# Try to delete valid and non-existent doc
		non_existent = "non-existent-todo"
		response = self.post(
			self.resource(self.DOCTYPE, "bulk_delete"),
			{"names": [doc.name, non_existent], "sid": self.sid},
		)

		self.assertEqual(response.status_code, 200)
		data = response.json["data"]
		self.assertEqual(data["total"], 2)
		self.assertEqual(data["success_count"], 1)
		self.assertEqual(data["failure_count"], 1)
		self.assertIn(doc.name, data["deleted"])
		self.assertEqual(len(data["failed"]), 1)
		self.assertEqual(data["failed"][0]["name"], non_existent)

	def test_bulk_delete_cross_doctype_v2(self):
		# Create docs of different types
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Test"}).insert()
		note = frappe.get_doc({"doctype": "Note", "title": "Test Note", "content": "Test"}).insert()
		frappe.db.commit()  # nosemgrep

		# Bulk delete across doctypes
		response = self.post(
			self.method("bulk_delete"),
			{
				"docs": [
					{"doctype": "ToDo", "name": todo.name},
					{"doctype": "Note", "name": note.name},
				],
				"sid": self.sid,
			},
		)

		self.assertEqual(response.status_code, 200)
		data = response.json["data"]
		self.assertEqual(data["total"], 2)
		self.assertEqual(data["success_count"], 2)
		self.assertEqual(data["failure_count"], 0)

		# Verify deletion
		self.assertFalse(frappe.db.exists("ToDo", todo.name))
		self.assertFalse(frappe.db.exists("Note", note.name))

	def test_bulk_delete_invalid_format_v2(self):
		# Test with invalid format (not a list)
		response = self.post(
			self.method("bulk_delete"),
			{"docs": {"doctype": "ToDo", "name": "test"}, "sid": self.sid},
		)
		self.assertEqual(response.status_code, 417)
		self.assertIn("'docs' must be a list", response.json["errors"][0]["exception"])

		# Test with invalid document format (not dict)
		response = self.post(
			self.method("bulk_delete"),
			{"docs": ["invalid-item"], "sid": self.sid},
		)
		self.assertEqual(response.status_code, 200)
		data = response.json["data"]
		self.assertEqual(data["failure_count"], 1)
		self.assertIn("must be a dictionary", data["failed"][0]["error"])

	def test_bulk_update_docs_single_doctype_v2(self):
		# Create fresh docs for this test
		doc1 = frappe.get_doc({"doctype": self.DOCTYPE, "description": "Original 1"}).insert()
		doc2 = frappe.get_doc({"doctype": self.DOCTYPE, "description": "Original 2"}).insert()
		frappe.db.commit()  # nosemgrep

		try:
			# Bulk update
			response = self.post(
				self.resource(self.DOCTYPE, "bulk_update"),
				{
					"docs": [
						{"name": doc1.name, "description": "Updated description 1", "priority": "High"},
						{"name": doc2.name, "description": "Updated description 2", "priority": "Low"},
					],
					"sid": self.sid,
				},
			)

			self.assertEqual(response.status_code, 200)
			data = response.json["data"]
			self.assertEqual(data["total"], 2)
			self.assertEqual(data["success_count"], 2)
			self.assertEqual(data["failure_count"], 0)
			self.assertIn(doc1.name, data["updated"])
			self.assertIn(doc2.name, data["updated"])

			# Verify updates
			updated_doc1 = frappe.get_doc(self.DOCTYPE, doc1.name)
			updated_doc2 = frappe.get_doc(self.DOCTYPE, doc2.name)
			self.assertEqual(updated_doc1.description, "Updated description 1")
			self.assertEqual(updated_doc1.priority, "High")
			self.assertEqual(updated_doc2.description, "Updated description 2")
			self.assertEqual(updated_doc2.priority, "Low")
		finally:
			frappe.delete_doc_if_exists(self.DOCTYPE, doc1.name)
			frappe.delete_doc_if_exists(self.DOCTYPE, doc2.name)
			frappe.db.commit()  # nosemgrep

	def test_bulk_update_cross_doctype_v2(self):
		# Create test documents
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Test"}).insert()
		note = frappe.get_doc({"doctype": "Note", "title": "Test", "content": "Test"}).insert()
		frappe.db.commit()  # nosemgrep

		try:
			# Bulk update across doctypes
			response = self.post(
				self.method("bulk_update"),
				{
					"docs": [
						{"doctype": "ToDo", "name": todo.name, "description": "Updated ToDo"},
						{"doctype": "Note", "name": note.name, "title": "Updated Note"},
					],
					"sid": self.sid,
				},
			)

			self.assertEqual(response.status_code, 200)
			data = response.json["data"]
			self.assertEqual(data["total"], 2)
			self.assertEqual(data["success_count"], 2)
			self.assertEqual(data["failure_count"], 0)

			# Verify updates
			updated_todo = frappe.get_doc("ToDo", todo.name)
			updated_note = frappe.get_doc("Note", note.name)
			self.assertEqual(updated_todo.description, "Updated ToDo")
			self.assertEqual(updated_note.title, "Updated Note")
		finally:
			frappe.delete_doc_if_exists("ToDo", todo.name)
			frappe.delete_doc_if_exists("Note", note.name)
			frappe.db.commit()  # nosemgrep

	def test_bulk_update_partial_failure_v2(self):
		# Create a fresh doc for this test
		doc = frappe.get_doc({"doctype": self.DOCTYPE, "description": "Original"}).insert()
		frappe.db.commit()  # nosemgrep
		valid_doc = doc.name
		non_existent = "non-existent-todo"

		try:
			# Try to update valid and non-existent doc
			response = self.post(
				self.resource(self.DOCTYPE, "bulk_update"),
				{
					"docs": [
						{"name": valid_doc, "description": "Updated"},
						{"name": non_existent, "description": "Should fail"},
					],
					"sid": self.sid,
				},
			)

			self.assertEqual(response.status_code, 200)
			data = response.json["data"]
			self.assertEqual(data["total"], 2)
			self.assertEqual(data["success_count"], 1)
			self.assertEqual(data["failure_count"], 1)
			self.assertIn(valid_doc, data["updated"])
			self.assertEqual(len(data["failed"]), 1)
			self.assertEqual(data["failed"][0]["name"], non_existent)

			# Verify successful update
			updated_doc = frappe.get_doc(self.DOCTYPE, valid_doc)
			self.assertEqual(updated_doc.description, "Updated")
		finally:
			frappe.delete_doc_if_exists(self.DOCTYPE, valid_doc)
			frappe.db.commit()  # nosemgrep

	def test_bulk_update_invalid_format_v2(self):
		# Test with invalid format (not a list)
		response = self.post(
			self.resource(self.DOCTYPE, "bulk_update"),
			{"docs": {"name": "test", "description": "test"}, "sid": self.sid},
		)
		self.assertEqual(response.status_code, 417)
		self.assertIn("'docs' must be a list", response.json["errors"][0]["exception"])

		# Test with missing name field
		response = self.post(
			self.resource(self.DOCTYPE, "bulk_update"),
			{"docs": [{"description": "test"}], "sid": self.sid},
		)
		self.assertEqual(response.status_code, 200)
		data = response.json["data"]
		self.assertEqual(data["failure_count"], 1)
		self.assertIn("'name' must be a string or integer", data["failed"][0]["error"])

	def test_bulk_enqueue_v2(self):
		# Create 25 docs
		docs = [
			frappe.get_doc({"doctype": self.DOCTYPE, "description": f"To delete {i}"}).insert()
			for i in range(25)
		]
		frappe.db.commit()  # nosemgrep

		# Late-bound on purpose: cleanup sees the job_id assigned below.
		job_id = None
		self.addCleanup(lambda: self.cleanup_docs(docs, job_id))

		# Bulk delete > 20 docs
		names = [doc.name for doc in docs]
		response = self.post(
			self.resource(self.DOCTYPE, "bulk_delete"),
			{"names": names, "sid": self.sid},
		)

		self.assertEqual(response.status_code, 202)
		self.assertIn("job_id", response.json["data"])
		job_id = response.json["data"]["job_id"]

	def test_bulk_update_enqueue_v2(self):
		# Create 25 docs
		docs = [
			frappe.get_doc({"doctype": self.DOCTYPE, "description": f"To update {i}"}).insert()
			for i in range(25)
		]
		frappe.db.commit()  # nosemgrep

		# Late-bound on purpose: cleanup sees the job_id assigned below.
		job_id = None
		self.addCleanup(lambda: self.cleanup_docs(docs, job_id))

		# Bulk update > 20 docs
		updates = [{"name": doc.name, "description": "Updated"} for doc in docs]
		response = self.post(
			self.resource(self.DOCTYPE, "bulk_update"),
			{"docs": updates, "sid": self.sid},
		)

		self.assertEqual(response.status_code, 202)
		self.assertIn("job_id", response.json["data"])
		job_id = response.json["data"]["job_id"]


class TestDocTypeAPIV2(FrappeAPITestCase):
	version = "v2"

	def setUp(self) -> None:
		self.post(self.method("login"), {"sid": self.sid})
		return super().setUp()

	def test_meta_v2(self):
		response = self.get(self.doctype_path("ToDo", "meta"))
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json["data"]["name"], "ToDo")

	def test_count_v2(self):
		response = self.get(self.doctype_path("ToDo", "count"))
		self.assertIsInstance(response.json["data"], int)


class TestDiscoveryAPIV2(FrappeAPITestCase):
	version = "v2"
	DESK_USER = "api-discovery-desk-user@example.com"
	WEBSITE_USER = "api-discovery-website-user@example.com"

	@classmethod
	def tearDownClass(cls):
		for email in (cls.DESK_USER, cls.WEBSITE_USER):
			if user := get_user_by_email(email):
				frappe.delete_doc("User", user, force=True)
		frappe.db.commit()  # nosemgrep
		super().tearDownClass()

	def setUp(self) -> None:
		self.post(self.method("login"), {"sid": self.sid})
		discovery.clear_cache()
		discovery.build_cache()
		return super().setUp()

	def discovery_path(self, *parts):
		return self.get_path("discovery", *parts)

	def user_sid(self, email: str, *roles: str) -> str:
		from frappe.auth import CookieManager, LoginManager
		from frappe.utils import set_request

		if not (user_id := get_user_by_email(email)):
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "API Discovery User",
					"send_welcome_email": 0,
				}
			)
			user.append_roles(*roles)
			user.insert(ignore_permissions=True)
			user_id = user.name
			# HTTP requests use another connection and must see this user.
			frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit

		set_request(path="/")
		frappe.local.cookie_manager = CookieManager()
		frappe.local.login_manager = LoginManager()
		frappe.local.login_manager.login_as(user_id)
		return frappe.session.sid

	def discovery_paths(self):
		return (
			self.discovery_path(),
			self.discovery_path("search"),
			self.discovery_path("method"),
			self.discovery_path("method", "frappe.tests.test_api.test"),
			self.discovery_path("doctype", "User"),
			self.discovery_path("doctype", "User", "method", "add_comment"),
		)

	def test_after_migrate_warms_the_cache_v2(self):
		self.assertIn(
			"frappe.api.discovery.build_cache_in_background",
			frappe.get_hooks("after_migrate", app_name="frappe"),
		)

	def test_cache_lasts_a_day_or_an_hour_in_developer_mode_v2(self):
		key = frappe.cache.make_key(discovery.PYTHON_METHOD_CACHE_KEY)
		for developer_mode, ttl in ((0, discovery.CACHE_TTL), (1, discovery.DEVELOPER_MODE_CACHE_TTL)):
			with (
				self.subTest(developer_mode=developer_mode),
				patch.dict(frappe.conf, developer_mode=developer_mode),
			):
				discovery.build_cache()
				self.assertAlmostEqual(frappe.cache.ttl(key), ttl, delta=60)

	def test_server_script_changes_show_on_a_warm_cache_v2(self):
		def paths():
			self.assertIsNotNone(frappe.cache.get_value(discovery.PYTHON_METHOD_CACHE_KEY, expires=True))
			return [item.get("path") for item in discovery.search("test_discovery_server_script")["results"]]

		script = frappe.get_doc(
			doctype="Server Script",
			name="test_discovery_server_script",
			script_type="API",
			api_method="test_discovery_server_script",
			script="frappe.response['message'] = 'ok'",
		).insert()
		self.addCleanup(frappe.delete_doc_if_exists, "Server Script", script.name, force=True)
		self.assertIn("test_discovery_server_script", paths())

		script.disabled = 1
		script.save()
		self.assertNotIn("test_discovery_server_script", paths())

		script.disabled = 0
		script.save()
		self.assertIn("test_discovery_server_script", paths())

		script.delete()
		self.assertNotIn("test_discovery_server_script", paths())

	def test_search_v2(self):
		response = self.get(
			self.discovery_path("search"),
			{"sid": self.sid, "q": "test_api test"},
		)
		self.assertEqual(response.status_code, 200)
		results = response.json["data"]["results"]
		self.assertTrue(
			any(
				item.get("path") == "frappe.tests.test_api.test" and item["kind"] == "rpc" for item in results
			)
		)
		self.assertTrue(all("docstring" not in item for item in results))

		docstring_response = self.get(
			self.discovery_path("search"),
			{"sid": self.sid, "q": "parameter metadata"},
		)
		self.assertEqual(docstring_response.status_code, 200)
		self.assertTrue(
			any(
				item.get("path") == "frappe.tests.test_api.test"
				for item in docstring_response.json["data"]["results"]
			)
		)

		controller_response = self.get(
			self.discovery_path("search"),
			{"sid": self.sid, "q": "User populate_role_profile_roles"},
		)
		self.assertEqual(controller_response.status_code, 200)
		self.assertTrue(
			all(item["kind"] == "doctype" for item in controller_response.json["data"]["results"])
		)
		self.assertIn(
			{
				"type": "method",
				"doctype": "User",
				"method": "populate_role_profile_roles",
			},
			[
				{key: item[key] for key in ("type", "doctype", "method")}
				for item in controller_response.json["data"]["results"]
				if item.get("doctype")
			],
		)
		user_response = self.get(
			self.discovery_path("search"),
			{"sid": self.sid, "q": "User"},
		)
		self.assertTrue(
			any(
				item.get("doctype") == "User" and item.get("method") == "populate_role_profile_roles"
				for item in user_response.json["data"]["results"]
			)
		)
		inherited_response = self.get(
			self.discovery_path("search"),
			{"sid": self.sid, "q": "User add_comment"},
		)
		self.assertFalse(
			any(
				item.get("doctype") == "User" and item.get("method") == "add_comment"
				for item in inherited_response.json["data"]["results"]
			)
		)

	def test_doctype_methods_v2(self):
		response = self.get(self.discovery_path("doctype", "User"), {"sid": self.sid})
		self.assertEqual(response.status_code, 200)
		methods = {item["method"]: item for item in response.json["data"]["methods"]}

		self.assertEqual(methods["populate_role_profile_roles"]["kind"], "doctype")
		self.assertNotIn("submit", methods)

		submittable_response = self.get(self.discovery_path("doctype", "DuckDB Sync"), {"sid": self.sid})
		self.assertEqual(submittable_response.status_code, 200)
		self.assertTrue(
			any(item["method"] == "submit" for item in submittable_response.json["data"]["methods"])
		)

	def test_doctype_method_document_v2(self):
		response = self.get(
			self.discovery_path("doctype", "User", "method", "add_comment"),
			{"sid": self.sid},
		)
		self.assertEqual(response.status_code, 200)
		data = response.json["data"]
		self.assertEqual(data["type"], "method")
		self.assertEqual(data["kind"], "doctype")
		self.assertEqual(data["doctype"], "User")
		self.assertEqual(data["method"], "add_comment")
		self.assertEqual(data["defined_in"], "frappe.model.document.Document")
		self.assertEqual(data["endpoint"], "/api/v2/document/User/{name}/method/add_comment")
		self.assertEqual(data["http_methods"], ["POST"])
		self.assertEqual(data["permission"], {"GET": "read", "POST": "write"})
		self.assertTrue(any(param["name"] == "comment_type" for param in data["params"]))
		self.assertIn("source", data)
		self.assertIn("def add_comment(", data["source"])

	def test_doctype_method_not_found_v2(self):
		paths = (
			self.discovery_path("doctype", "Missing DocType"),
			self.discovery_path("doctype", "User", "method", "validate"),
		)
		for path in paths:
			with self.subTest(path=path), suppress_stdout():
				response = self.get(path, {"sid": self.sid})
			self.assertEqual(response.status_code, 404)

	def test_methods_v2(self):
		root_response = self.get(self.discovery_path(), {"sid": self.sid})
		self.assertEqual(root_response.status_code, 200)
		self.assertGreater(root_response.json["data"]["resources"]["doctype_methods"], 0)
		self.assertEqual(
			root_response.json["data"]["links"]["doctype_method"],
			"/api/v2/discovery/doctype/{doctype}/method/{method}",
		)

		index_response = self.get(self.discovery_path("method"), {"sid": self.sid})
		self.assertEqual(index_response.status_code, 200)
		method = next(
			item
			for item in index_response.json["data"]["methods"]
			if item.get("path") == "frappe.tests.test_api.test"
		)
		self.assertEqual(method["kind"], "rpc")
		self.assertEqual(method["description"], "Exercise RPC success and failure responses.")
		doctype_method = next(
			item
			for item in index_response.json["data"]["methods"]
			if item.get("doctype") == "User" and item.get("method") == "populate_role_profile_roles"
		)
		self.assertEqual(doctype_method["kind"], "doctype")
		self.assertFalse(
			any(
				item.get("doctype") == "User" and item.get("method") == "add_comment"
				for item in index_response.json["data"]["methods"]
			)
		)

		method_response = self.get(
			self.discovery_path("method", "frappe.tests.test_api.test"), {"sid": self.sid}
		)
		self.assertEqual(method_response.status_code, 200)
		data = method_response.json["data"]
		self.assertEqual(data["kind"], "rpc")
		self.assertEqual(data["path"], "frappe.tests.test_api.test")
		self.assertEqual(
			data["docstring"],
			"Exercise RPC success and failure responses.\n\n"
			"Used by API discovery tests to verify parameter metadata.",
		)
		self.assertTrue(any(param["name"] == "message" for param in data["params"]))
		self.assertTrue(all("kind" not in param for param in data["params"]))
		self.assertTrue(
			any(
				param["name"] == "optional_message" and param["type"] == "str | None"
				for param in data["params"]
			)
		)
		# frappe opts into source exposure via the `expose_discovery_source` hook
		self.assertIn("source", data)
		self.assertIn("def test(", data["source"])
		self.assertNotIn("replaced_by", data)
		self.assertNotIn("ui_only", data)

	def test_replaced_method_is_described_but_not_searched_v2(self):
		path = "frappe.tests.test_api_v2.replaced_discovery_method"
		search_response = self.get(
			self.discovery_path("search"), {"sid": self.sid, "q": "replaced_discovery_method"}
		)
		self.assertEqual(search_response.status_code, 200)
		self.assertEqual(search_response.json["data"]["results"], [])

		index_response = self.get(self.discovery_path("method"), {"sid": self.sid})
		indexed = next(item for item in index_response.json["data"]["methods"] if item.get("path") == path)
		self.assertEqual(indexed["replaced_by"], "frappe.tests.test_api.test")

		method_response = self.get(self.discovery_path("method", path), {"sid": self.sid})
		self.assertEqual(method_response.status_code, 200)
		self.assertEqual(method_response.json["data"]["replaced_by"], "frappe.tests.test_api.test")

	def test_ui_only_method_is_described_but_not_searched_v2(self):
		path = "frappe.tests.test_api_v2.ui_only_discovery_method"
		search_response = self.get(
			self.discovery_path("search"), {"sid": self.sid, "q": "ui_only_discovery_method"}
		)
		self.assertEqual(search_response.status_code, 200)
		self.assertEqual(search_response.json["data"]["results"], [])

		index_response = self.get(self.discovery_path("method"), {"sid": self.sid})
		indexed = next(item for item in index_response.json["data"]["methods"] if item.get("path") == path)
		self.assertTrue(indexed["ui_only"])

		method_response = self.get(self.discovery_path("method", path), {"sid": self.sid})
		self.assertEqual(method_response.status_code, 200)
		self.assertTrue(method_response.json["data"]["ui_only"])

	def test_method_source_hidden_without_hook_v2(self):
		real_get_hooks = frappe.get_hooks

		def get_hooks(hook=None, *args, **kwargs):
			if hook == "expose_discovery_source":
				return []
			return real_get_hooks(hook, *args, **kwargs)

		with patch.object(frappe, "get_hooks", side_effect=get_hooks):
			response = self.get(
				self.discovery_path("method", "frappe.tests.test_api.test"), {"sid": self.sid}
			)
			doctype_response = self.get(
				self.discovery_path("doctype", "User", "method", "add_comment"),
				{"sid": self.sid},
			)
		self.assertEqual(response.status_code, 200)
		self.assertNotIn("source", response.json["data"])
		self.assertEqual(doctype_response.status_code, 200)
		self.assertNotIn("source", doctype_response.json["data"])

	def test_cold_cache_returns_retryable_response_v2(self):
		discovery.clear_cache()
		with (
			suppress_stdout(),
			patch("frappe.utils.error.log_error") as log_error,
			patch("frappe.enqueue") as enqueue,
		):
			response = self.get(self.discovery_path(), {"sid": self.sid})
		self.assertEqual(response.status_code, 503)
		enqueue.assert_any_call(
			"frappe.api.discovery.build_cache",
			queue="default",
			job_id=discovery.DISCOVERY_BUILD_JOB_ID,
			deduplicate=True,
		)
		self.assertNotIn("Retry-After", response.headers)
		log_error.assert_not_called()

	def test_discovery_allows_desk_user_v2(self):
		sid = self.user_sid(self.DESK_USER, "Website Manager")
		for path in self.discovery_paths():
			with self.subTest(path=path):
				response = self.get(path, {"sid": sid})
				self.assertEqual(response.status_code, 200)

	def test_discovery_rejects_website_user_v2(self):
		sid = self.user_sid(self.WEBSITE_USER)
		for path in self.discovery_paths():
			with self.subTest(path=path):
				with suppress_stdout():
					response = self.get(path, {"sid": sid})
				self.assertEqual(response.status_code, 403)


class TestReadOnlyMode(FrappeAPITestCase):
	"""During migration if read only mode can be enabled.
	Test if reads work well and writes are blocked"""

	version = "v2"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(update_site_config, "maintenance_mode", 0)
		update_site_config("maintenance_mode", 1)

	def test_reads_v2(self):
		response = self.get(self.resource("ToDo"), {"sid": self.sid})
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(response.json, dict)
		self.assertIsInstance(response.json["data"], list)

	def test_blocked_writes_v2(self):
		with suppress_stdout():
			response = self.post(
				self.resource("ToDo"), {"description": frappe.mock("paragraph"), "sid": self.sid}
			)
		self.assertEqual(response.status_code, 503)
		self.assertEqual(response.json["errors"][0]["type"], "InReadOnlyMode")


def generate_admin_keys():
	from frappe.core.doctype.user.user import generate_keys

	generate_keys("Administrator")
	frappe.db.commit()  # nosemgrep


@whitelist_for_tests()
def test(*, fail: int | bool = False, handled: int | bool = True, message: str = "Failed"):
	if fail:
		if handled:
			frappe.throw(message)
		else:
			1 / 0
	else:
		frappe.msgprint(message)


@whitelist_for_tests()
def replaced_discovery_method() -> str:
	"""Old path kept for API discovery tests."""
	return "replaced"


replaced_discovery_method.replaced_by = "frappe.tests.test_api.test"


@whitelist_for_tests()
def ui_only_discovery_method() -> str:
	"""Method kept for an app's own UI, used by API discovery tests."""
	return "ui only"


ui_only_discovery_method.ui_only = True
