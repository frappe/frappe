import json
import sys
import typing
from contextlib import contextmanager
from functools import cached_property
from random import choice
from threading import Thread
from time import time
from unittest.mock import patch
from urllib.parse import urlencode, urljoin

import requests
from filetype import guess_mime
from werkzeug.test import TestResponse

import frappe
from frappe.installer import update_site_config
from frappe.model.document import Document
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import delete_committed_docs, drop_test_doctypes, whitelist_for_tests
from frappe.tests.utils.test_capabilities import TestService, requires_test_service
from frappe.utils import cint, get_test_client, get_url, get_user_by_email

try:
	_site = frappe.local.site
except Exception:
	_site = None

authorization_token = None


@contextmanager
def suppress_stdout():
	"""Supress stdout for tests which expectedly make noise
	but that you don't need in tests"""
	sys.stdout = None
	try:
		yield
	finally:
		sys.stdout = sys.__stdout__


def make_request(
	target: str,
	args: tuple | None = None,
	kwargs: dict | None = None,
	site: str | None = None,
) -> TestResponse:
	# The WSGI request runs in another thread with its own connection. SQLite
	# cannot let that connection write while this one retains an uncommitted
	# fixture and its writer lock, so publish SQLite setup before starting it.
	if getattr(frappe.local, "db", None) and frappe.db.db_type == "sqlite":
		frappe.db.commit()  # nosemgrep

	t = ThreadWithReturnValue(target=target, args=args, kwargs=kwargs, site=site)
	t.start()
	t.join()
	return t._return


def patch_request_header(key, *args, **kwargs):
	if key == "Authorization":
		return f"token {authorization_token}"


class ThreadWithReturnValue(Thread):
	def __init__(self, group=None, target=None, name=None, args=(), kwargs=None, *, site=None):
		if kwargs is None:
			kwargs = {}
		Thread.__init__(self, group, target, name, args, kwargs)
		self._return = None
		self.site = site or _site

	def run(self):
		if self._target is not None:
			with patch("frappe.app.get_site_name", return_value=self.site):
				header_patch = patch("frappe.get_request_header", new=patch_request_header)
				if authorization_token:
					header_patch.start()
				try:
					response = self._target(*self._args, **self._kwargs)
					try:
						# Materialize the body before closing the WSGI iterator. Closing it
						# runs Frappe's after-response callbacks and destroys this thread's
						# database connection instead of leaking a SQLite transaction.
						response.get_data()
					finally:
						response.close()
					self._return = response
				finally:
					if authorization_token:
						header_patch.stop()

	def join(self, *args):
		Thread.join(self, *args)
		return self._return


resource_key = {
	"": "resource",
	"v1": "resource",
	"v2": "document",
}


class FrappeAPITestCase(IntegrationTestCase):
	version = ""  # Empty implies v1
	TEST_CLIENT = get_test_client()

	@property
	def site_url(self):
		return get_url()

	def resource(self, *parts):
		return self.get_path(resource_key[self.version], *parts)

	def method(self, *method):
		return self.get_path("method", *method)

	def doctype_path(self, *method):
		return self.get_path("doctype", *method)

	def get_path(self, *parts):
		return urljoin(self.site_url, "/".join(("api", self.version, *parts)))

	@cached_property
	def sid(self) -> str:
		from frappe.auth import CookieManager, LoginManager
		from frappe.utils import set_request

		# the fake request's "localhost" host changes what get_url() returns, restore afterwards
		with patch.object(frappe.local, "request", None, create=True):
			set_request(path="/")
			frappe.local.cookie_manager = CookieManager()
			frappe.local.login_manager = LoginManager()
			frappe.local.login_manager.login_as("Administrator")
			return frappe.session.sid

	def get(self, path: str, params: dict | None = None, **kwargs) -> TestResponse:
		return make_request(target=self.TEST_CLIENT.get, args=(path,), kwargs={"json": params, **kwargs})

	def post(self, path, data, **kwargs) -> TestResponse:
		return make_request(target=self.TEST_CLIENT.post, args=(path,), kwargs={"json": data, **kwargs})

	def put(self, path, data, **kwargs) -> TestResponse:
		return make_request(target=self.TEST_CLIENT.put, args=(path,), kwargs={"json": data, **kwargs})

	def patch(self, path, data, **kwargs) -> TestResponse:
		return make_request(target=self.TEST_CLIENT.patch, args=(path,), kwargs={"json": data, **kwargs})

	def delete(self, path, **kwargs) -> TestResponse:
		return make_request(target=self.TEST_CLIENT.delete, args=(path,), kwargs=kwargs)

	def query(self, path, data, **kwargs) -> TestResponse:
		return make_request(
			target=self.TEST_CLIENT.open, args=(path,), kwargs={"method": "QUERY", "json": data, **kwargs}
		)

	def tearDown(self) -> None:
		frappe.db.rollback()
		return super().tearDown()


class TestResourceAPI(FrappeAPITestCase):
	DOCTYPE = "ToDo"
	GENERATED_DOCUMENTS: typing.ClassVar[list] = []
	TEST_USER = "test@restapi.com"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.GENERATED_DOCUMENTS = []
		user = frappe.get_doc(
			{"doctype": "User", "email": cls.TEST_USER, "first_name": "Test User", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
		cls.user = user.name

		for _ in range(20):
			doc = frappe.get_doc(
				{
					"doctype": "ToDo",
					"description": frappe.mock("paragraph"),
					"allocated_to": user.name,
				}
			).insert()
			cls.GENERATED_DOCUMENTS.append(doc.name)
		# API requests run on another connection and must see the class fixtures.
		frappe.db.commit()  # nosemgrep

	@classmethod
	def tearDownClass(cls):
		delete_committed_docs(cls.DOCTYPE, *cls.GENERATED_DOCUMENTS)
		delete_committed_docs("User", cls.user)

	@requires_test_service(TestService.WEB_SERVER)
	def test_unauthorized_call_v1(self):
		# test 1: fetch documents without auth
		response = requests.get(self.resource("User"))
		self.assertEqual(response.status_code, 403)

	def test_get_list_v1(self):
		# test 2: fetch documents without params
		response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid})
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(response.json, dict)
		self.assertIn("data", response.json)

	def test_get_list_expand_v1(self):
		response = self.get(
			self.resource(self.DOCTYPE),
			{
				"sid": self.sid,
				"filters": json.dumps([["name", "=", self.GENERATED_DOCUMENTS[0]]]),
				"fields": json.dumps(["allocated_to", "name"]),
				"expand": json.dumps(["allocated_to"]),
			},
		)
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(response.json, dict)
		self.assertIn("data", response.json)
		self.assertIn("allocated_to", response.json["data"][0])
		self.assertIsInstance(response.json["data"][0]["allocated_to"], dict)
		self.assertIn("name", response.json["data"][0]["allocated_to"])

	def test_get_doc_expand_v1(self):
		response = self.get(
			self.resource(self.DOCTYPE, self.GENERATED_DOCUMENTS[0]),
			{
				"expand_links": json.dumps(True),
			},
		)
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(response.json, dict)
		self.assertIn("data", response.json)
		self.assertIsInstance(response.json["data"]["allocated_to"], dict)

	def test_get_list_limit_v1(self):
		# test 3: fetch data with limit
		response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid, "limit": 2})
		self.assertEqual(response.status_code, 200)
		self.assertEqual(len(response.json["data"]), 2)

	def test_get_list_dict_v1(self):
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

	def test_get_list_debug_v1(self):
		# test 5: fetch response with debug
		response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid, "debug": True})
		self.assertEqual(response.status_code, 200)
		self.assertIn("_debug_messages", response.json)
		self.assertIsInstance(response.json["_debug_messages"], str)
		self.assertIsInstance(json.loads(response.json["_debug_messages"]), list)

	def test_get_list_fields_v1(self):
		# test 6: fetch response with fields
		response = self.get(self.resource(self.DOCTYPE), {"sid": self.sid, "fields": '["description"]'})
		self.assertEqual(response.status_code, 200)
		json = frappe._dict(response.json)
		self.assertIn("description", json.data[0])

	def test_get_list_default_order_by_v1(self):
		# without an explicit order_by, results should fall back to the
		# doctype's configured sort order (ToDo => creation desc)
		response = self.get(
			self.resource(self.DOCTYPE),
			{"sid": self.sid, "fields": '["creation"]', "limit": 5},
		)
		self.assertEqual(response.status_code, 200)
		creations = [row["creation"] for row in response.json["data"]]
		self.assertEqual(creations, sorted(creations, reverse=True))

	def test_create_document_v1(self):
		data = {"description": frappe.mock("paragraph"), "sid": self.sid}
		response = self.post(self.resource(self.DOCTYPE), data)
		self.assertEqual(response.status_code, 200)
		docname = response.json["data"]["name"]
		self.assertIsInstance(docname, str)
		self.GENERATED_DOCUMENTS.append(docname)

	def test_update_document_v1(self):
		generated_desc = frappe.mock("paragraph")
		data = {"description": generated_desc, "sid": self.sid}
		random_doc = choice(self.GENERATED_DOCUMENTS)

		response = self.put(self.resource(self.DOCTYPE, random_doc), data=data)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json["data"]["description"], generated_desc)

		response = self.get(self.resource(self.DOCTYPE, random_doc))
		self.assertEqual(response.json["data"]["description"], generated_desc)

	def test_delete_document_v1(self):
		doc_to_delete = choice(self.GENERATED_DOCUMENTS)
		self.addCleanup(delete_committed_docs, self.DOCTYPE, doc_to_delete)
		response = self.delete(self.resource(self.DOCTYPE, doc_to_delete))
		self.assertEqual(response.status_code, 202)
		self.assertDictEqual(response.json, {"data": "ok"})

		response = self.get(self.resource(self.DOCTYPE, doc_to_delete))
		self.assertEqual(response.status_code, 404)
		self.GENERATED_DOCUMENTS.remove(doc_to_delete)

	def test_run_doc_method_v1(self):
		# test 10: Run whitelisted method on doc via /api/resource
		# status_code is 403 if no other tests are run before this - it's not logged in
		self.post(self.resource("Website Theme", "Standard"), {"run_method": "get_apps"})
		response = self.get(self.resource("Website Theme", "Standard"), {"run_method": "get_apps"})

		self.assertIn(response.status_code, (403, 200))

		if response.status_code == 403:
			self.assertTrue(set(response.json.keys()) == {"exc_type", "exception", "exc", "_server_messages"})
			self.assertEqual(response.json.get("exc_type"), "PermissionError")
			self.assertEqual(
				response.json.get("exception"), "frappe.exceptions.PermissionError: Not permitted"
			)
			self.assertIsInstance(response.json.get("exc"), str)

		elif response.status_code == 200:
			data = response.json.get("data")
			self.assertIsInstance(data, list)
			self.assertIsInstance(data[0], dict)

	def test_run_doc_method_v1_validates_http_method(self):
		doc = frappe.get_doc("Website Theme", "Standard")
		method = getattr(doc.get_apps, "__func__", doc.get_apps)

		with (
			patch.dict(frappe.allowed_http_methods_for_whitelisted_func, {method: ["POST"]}),
			suppress_stdout(),
		):
			response = self.get(
				self.resource("Website Theme", "Standard"),
				{"run_method": "get_apps", "sid": self.sid},
			)

		self.assertEqual(response.status_code, 403)


class TestWriteResponsesFieldLevelRead(FrappeAPITestCase):
	def setUp(self):
		super().setUp()
		from frappe.core.doctype.doctype.test_doctype import new_doctype
		from frappe.core.doctype.user.user import generate_keys

		frappe.set_user("Administrator")
		email = "api.writeresponse@example.com"
		if not (user := get_user_by_email(email)):
			user = (
				frappe.get_doc(
					doctype="User",
					email=email,
					first_name="API Write Response",
					roles=[{"role": "Desk User"}],
					send_welcome_email=0,
				)
				.insert()
				.name
			)
		self.user = user
		keys = generate_keys(self.user)
		self.headers = {"Authorization": f"token {keys['api_key']}:{keys['api_secret']}"}

		fields = [
			{"fieldname": "title", "fieldtype": "Data", "label": "Title"},
			{
				"fieldname": "secret",
				"fieldtype": "Data",
				"label": "Secret",
				"permlevel": 1,
				"default": "hidden",
			},
			{"fieldname": "token", "fieldtype": "Data", "label": "Token", "mask": 1, "default": "abc123"},
		]
		perms = [
			{
				"role": "Desk User",
				"read": 1,
				"write": 1,
				"create": 1,
				"submit": 1,
				"cancel": 1,
				"permlevel": 0,
			}
		]
		self.child = new_doctype(fields=fields, istable=1, permissions=[]).insert().name
		self.doctype = (
			new_doctype(
				fields=[
					*fields,
					{"fieldname": "rows", "fieldtype": "Table", "label": "Rows", "options": self.child},
				],
				is_submittable=1,
				permissions=perms,
			)
			.insert()
			.name
		)
		self.name = frappe.get_doc(doctype=self.doctype, rows=[{}]).insert().name
		self.row = frappe.db.get_value(self.child, {"parent": self.name})
		self.webhooks = [
			frappe.get_doc(
				doctype="Webhook",
				name=frappe.generate_hash(),
				webhook_doctype=self.doctype,
				webhook_docevent=event,
				request_url="https://example.com/hook",
				request_structure="JSON",
				webhook_json='{"secret": "{{ doc.secret }}", "token": "{{ doc.token }}"}',
			).insert()
			for event in ("after_insert", "on_update", "on_submit", "on_cancel")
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

		def save_and_return_self(doc: Document) -> Document:
			doc.save()
			return doc

		def save_and_return_rows(doc: Document) -> dict:
			doc.save()
			return {"rows": doc.rows}

		for name, fn in (
			("save_and_return_self", save_and_return_self),
			("save_and_return_rows", save_and_return_rows),
		):
			method = patch.object(Document, name, create=True, new=whitelist_for_tests(methods=["POST"])(fn))
			method.start()
			self.addCleanup(method.stop)

	def tearDown(self):
		try:
			frappe.set_user("Administrator")
			frappe.db.rollback()
			webhooks = [webhook.name for webhook in self.webhooks]
			logs = frappe.get_all("Webhook Request Log", {"webhook": ("in", webhooks)}, pluck="name")
			delete_committed_docs("Webhook Request Log", *logs)
			delete_committed_docs("Webhook", *webhooks)
			frappe.client_cache.delete_value("webhooks")
			drop_test_doctypes(self.doctype, self.child)
			delete_committed_docs("User", self.user)
		finally:
			super().tearDown()

	def request(self, method, path, data):
		response = make_request(
			getattr(get_test_client(use_cookies=False), method),
			args=(path,),
			kwargs={"json": data, "headers": self.headers},
			site=frappe.local.site,
		)
		self.assertEqual(response.status_code, 200, response.text)
		self.assertTrue(self.sent)
		for payload in self.sent:
			self.assertEqual(payload, {"secret": "hidden", "token": "abc123"})
		return response.json.get("data") or response.json["message"]

	def assertMasked(self, doc):
		for d in (doc, *(doc.get("rows") or [])):
			self.assertIsNone(d.get("secret"))
			self.assertNotEqual(d.get("token"), "abc123")

	def saved_doc(self, **kwargs):
		return frappe.get_doc(self.doctype, self.name).as_dict(**kwargs)

	def test_v1_create_doc(self):
		doc = self.request("post", f"/api/resource/{self.doctype}", {"rows": [{}]})
		self.assertEqual(len(doc["rows"]), 1)
		self.assertMasked(doc)

	def test_v1_update_doc(self):
		doc = self.request("put", f"/api/resource/{self.doctype}/{self.name}", {"title": "x"})
		self.assertEqual(doc["title"], "x")
		self.assertMasked(doc)

	def test_v1_update_doc_child_row(self):
		doc = self.request("put", f"/api/resource/{self.child}/{self.row}", {"title": "x"})
		self.assertEqual(doc["title"], "x")
		self.assertMasked(doc)

	def test_client_insert(self):
		doc = self.request(
			"post", "/api/method/frappe.client.insert", {"doc": {"doctype": self.doctype, "rows": [{}]}}
		)
		self.assertEqual(len(doc["rows"]), 1)
		self.assertMasked(doc)

	def test_client_insert_child_returns_masked_parent(self):
		child = {
			"doctype": self.child,
			"parenttype": self.doctype,
			"parent": self.name,
			"parentfield": "rows",
		}
		doc = self.request("post", "/api/method/frappe.client.insert", {"doc": child})
		self.assertEqual(doc["doctype"], self.doctype)
		self.assertEqual(len(doc["rows"]), 2)
		self.assertMasked(doc)

	def test_client_save(self):
		doc = self.request(
			"post", "/api/method/frappe.client.save", {"doc": frappe.as_json(self.saved_doc())}
		)
		self.assertMasked(doc)

	def test_client_submit(self):
		doc = self.request(
			"post", "/api/method/frappe.client.submit", {"doc": frappe.as_json(self.saved_doc())}
		)
		self.assertEqual(doc["docstatus"], 1)
		self.assertMasked(doc)

	def test_client_cancel(self):
		frappe.get_doc(self.doctype, self.name).submit()
		frappe.db.commit()  # nosemgrep
		doc = self.request(
			"post", "/api/method/frappe.client.cancel", {"doctype": self.doctype, "name": self.name}
		)
		self.assertEqual(doc["docstatus"], 2)
		self.assertMasked(doc)

	def test_v2_execute_doc_method_returning_the_document(self):
		path = f"/api/v2/document/{self.doctype}/{self.name}/method/save_and_return_self"
		self.assertMasked(self.request("post", path, {}))

	def test_v2_execute_doc_method_returning_child_rows(self):
		path = f"/api/v2/document/{self.doctype}/{self.name}/method/save_and_return_rows"
		self.assertMasked({"rows": self.request("post", path, {})["rows"]})

	def test_v2_run_doc_method_returning_the_document(self):
		data = {"document": self.saved_doc(convert_dates_to_str=True), "method": "save_and_return_self"}
		self.assertMasked(self.request("post", "/api/v2/method/run_doc_method", data))

	def test_v2_run_doc_method_returning_child_rows(self):
		data = {"document": self.saved_doc(convert_dates_to_str=True), "method": "save_and_return_rows"}
		self.assertMasked({"rows": self.request("post", "/api/v2/method/run_doc_method", data)["rows"]})

	def test_client_set_value_child_row(self):
		doc = self.request(
			"post",
			"/api/method/frappe.client.set_value",
			{"doctype": self.child, "name": self.row, "fieldname": "title", "value": "z"},
		)
		self.assertEqual(doc["doctype"], self.doctype)
		self.assertEqual(doc["rows"][0]["title"], "z")
		self.assertMasked(doc)

	def test_client_set_value(self):
		doc = self.request(
			"post",
			"/api/method/frappe.client.set_value",
			{"doctype": self.doctype, "name": self.name, "fieldname": "title", "value": "y"},
		)
		self.assertEqual(doc["title"], "y")
		self.assertMasked(doc)


class TestMethodAPI(FrappeAPITestCase):
	def test_ping_v1(self):
		# test 2: test for /api/method/ping
		response = self.get(self.method("ping"))
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(response.json, dict)
		self.assertEqual(response.json["message"], "pong")

	def test_get_user_info_v1(self):
		# test 3: test for /api/method/frappe.realtime.get_user_info (server-to-server only)
		response = self.get(self.method("frappe.realtime.get_user_info"))
		self.assertEqual(response.status_code, 200)
		message = response.json.get("message")
		self.assertEqual(message, {})

	def test_auth_cycle_v1(self):
		# test 4: Pass authorization token in request
		global authorization_token
		generate_admin_keys()
		user = frappe.get_doc("User", "Administrator")
		api_key, api_secret = user.api_key, user.get_password("api_secret")
		authorization_token = f"{api_key}:{api_secret}"
		response = self.get(self.method("frappe.auth.get_logged_user"))

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json["message"], "Administrator")

		authorization_token = f"{api_key}:INCORRECT"
		response = self.get(self.method("frappe.auth.get_logged_user"))
		self.assertEqual(response.status_code, 401)

		authorization_token = "NonExistentKey:INCORRECT"
		response = self.get(self.method("frappe.auth.get_logged_user"))
		self.assertEqual(response.status_code, 401)

		authorization_token = None

	def test_404s_v1(self):
		response = self.get(self.get_path("rest"), {"sid": self.sid})
		self.assertEqual(response.status_code, 404)
		response = self.get(self.resource("User", "NonExistent@s.com"), {"sid": self.sid})
		self.assertEqual(response.status_code, 404)

	def test_logs_v1(self):
		method = "frappe.tests.test_api.test"

		def get_message(resp, msg_type):
			return frappe.parse_json(frappe.parse_json(frappe.parse_json(resp.json)[msg_type])[0])

		expected_message = "Failed"
		response = self.get(self.method(method), {"sid": self.sid, "message": expected_message})
		self.assertEqual(get_message(response, "_server_messages").message, expected_message)

		# Cause handled failured
		with suppress_stdout():
			response = self.get(
				self.method(method), {"sid": self.sid, "message": expected_message, "fail": True}
			)
		self.assertEqual(get_message(response, "_server_messages").message, expected_message)
		self.assertEqual(response.json["exc_type"], "ValidationError")
		self.assertIn("Traceback", response.json["exc"])

		# Cause handled failured
		with suppress_stdout():
			response = self.get(
				self.method(method),
				{"sid": self.sid, "message": expected_message, "fail": True, "handled": False},
			)
		self.assertNotIn("_server_messages", response.json)
		self.assertIn("ZeroDivisionError", response.json["exception"])  # WHY?
		self.assertIn("Traceback", response.json["exc"])

	def test_array_response_v1(self):
		method = "frappe.tests.test_api.test_array"

		test_data = list(range(5))
		response = self.post(self.method(method), test_data)

		self.assertEqual(response.json["message"], test_data)


class TestWebsiteUserAccess(IntegrationTestCase):
	def test_website_user_needs_opt_in(self):
		with self.set_user(get_test_user("Website User")):
			self.assertRaises(frappe.WebsiteUserNotAllowedError, frappe.is_whitelisted, desk_only_method)
			frappe.is_whitelisted(website_user_method)
			frappe.is_whitelisted(test_array)

	def test_website_user_link_query_is_checked(self):
		from frappe.desk.search import search_widget

		with self.set_user(get_test_user("Website User")):
			self.assertRaises(
				frappe.WebsiteUserNotAllowedError,
				search_widget,
				"ToDo",
				"",
				query=f"{__name__}.desk_only_mapped_method",
			)
			search_widget("ToDo", "", query=f"{__name__}.website_user_mapped_method")

	def test_website_user_run_doc_method_checks_the_method_before_permissions(self):
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request

		from frappe.api.v2 import run_doc_method as run_doc_method_v2
		from frappe.handler import run_doc_method

		todo = frappe.get_doc({"doctype": "ToDo", "description": "Website user method check"}).insert()
		frappe.local.request = Request(EnvironBuilder(path="/", method="POST").get_environ())
		self.addCleanup(delattr, frappe.local, "request")

		with self.set_user(get_test_user("Website User")):
			self.assertRaises(
				frappe.WebsiteUserNotAllowedError, run_doc_method, "add_comment", dt="ToDo", dn=todo.name
			)
			self.assertRaises(frappe.PermissionError, run_doc_method, "submit", dt="ToDo", dn=todo.name)
			self.assertRaises(
				frappe.WebsiteUserNotAllowedError, run_doc_method_v2, "add_comment", todo.as_dict()
			)
			self.assertRaises(frappe.PermissionError, run_doc_method_v2, "submit", todo.as_dict())

	def test_website_user_upload_handler_checks_the_override(self):
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request

		from frappe.handler import upload_file

		website_user_path = f"{__name__}.website_user_mapped_method"
		desk_only_path = f"{__name__}.desk_only_mapped_method"

		def upload(method):
			frappe.local.form_dict = frappe._dict(method=method)
			return upload_file()

		self.addCleanup(setattr, frappe.local, "form_dict", frappe.local.form_dict)
		frappe.local.request = Request(EnvironBuilder(path="/", base_url="http://localhost").get_environ())
		self.addCleanup(delattr, frappe.local, "request")

		with self.set_user(get_test_user("Website User")):
			with self.patch_hooks({"override_whitelisted_methods": {website_user_path: [desk_only_path]}}):
				self.assertRaises(frappe.WebsiteUserNotAllowedError, upload, website_user_path)

			with self.patch_hooks({"override_whitelisted_methods": {desk_only_path: [website_user_path]}}):
				self.assertEqual(upload(desk_only_path), [])

	def test_website_user_check_follows_the_app_of_the_method(self):
		from frappe.apps import get_installed_apps

		get_hooks = frappe.get_hooks

		def whitelisted_in(module):
			def method():
				pass

			method.__module__ = module
			frappe.whitelisted.add(method)
			self.addCleanup(frappe.whitelisted.discard, method)
			return method

		unchecked_app_method = whitelisted_in("unchecked_app.api")
		outside_any_app_method = whitelisted_in("json")
		installed_apps = patch(
			"frappe.apps.get_installed_apps", return_value=[*get_installed_apps(), "unchecked_app"]
		)

		for value in ([], [False]):

			def hooks(hook=None, default="_KEEP_DEFAULT_LIST", app_name=None):
				if hook == "enforce_website_user_check" and app_name == "unchecked_app":
					return value
				return get_hooks(hook, default, app_name)

			with (
				self.subTest(hook=value),
				installed_apps,
				patch.object(frappe, "get_hooks", hooks),
				self.set_user(get_test_user("Website User")),
			):
				frappe.is_whitelisted(unchecked_app_method)
				self.assertRaises(frappe.WebsiteUserNotAllowedError, frappe.is_whitelisted, desk_only_method)
				self.assertRaises(
					frappe.WebsiteUserNotAllowedError, frappe.is_whitelisted, outside_any_app_method
				)

	def test_other_user_types_unaffected(self):
		for user_type in ("System User", "_Test Custom User Type"):
			with self.subTest(user_type=user_type), self.set_user(get_test_user(user_type)):
				frappe.is_whitelisted(desk_only_method)


class TestQueryMethod(FrappeAPITestCase):
	"""QUERY (RFC 10008) is a safe method with a request body: parsed like POST,
	but DB transactions are rolled back like GET."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.todo = frappe.get_doc(
			{"doctype": "ToDo", "description": f"query method test {frappe.generate_hash()}"}
		).insert()
		# Publish the document before QUERY requests read it on another connection.
		frappe.db.commit()  # nosemgrep

	@classmethod
	def tearDownClass(cls):
		delete_committed_docs("ToDo", cls.todo.name)
		super().tearDownClass()

	def test_document_list_v1(self):
		response = self.query(
			self.resource("ToDo"),
			{
				"sid": self.sid,
				"fields": ["name", "description"],
				"filters": [["ToDo", "description", "=", self.todo.description]],
			},
		)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(len(response.json["data"]), 1)
		self.assertEqual(response.json["data"][0]["name"], self.todo.name)

	def test_document_list_v2(self):
		response = self.query(
			"/api/v2/document/ToDo",
			{
				"sid": self.sid,
				"fields": ["name"],
				"filters": {"description": self.todo.description},
			},
		)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(len(response.json["data"]), 1)
		self.assertEqual(response.json["data"][0]["name"], self.todo.name)

	def test_count_v2(self):
		response = self.query(
			"/api/v2/doctype/ToDo/count",
			{"sid": self.sid, "filters": {"description": self.todo.description}},
		)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json["data"], 1)

	def test_rpc_call(self):
		response = self.query(self.method("frappe.tests.test_api.test"), {"sid": self.sid, "message": "hi"})
		self.assertEqual(response.status_code, 200)

	def test_get_only_endpoints_accept_query(self):
		# get_boot_translations is whitelisted with methods=["GET"]
		response = self.query(
			self.method("frappe.translate.get_boot_translations"),
			{"sid": self.sid, "lang": "en"},
		)
		self.assertEqual(response.status_code, 200)

	def test_respects_allowed_methods(self):
		method = frappe.get_attr("frappe.tests.test_api.test")

		with (
			patch.dict(frappe.allowed_http_methods_for_whitelisted_func, {method: ["POST"]}),
			suppress_stdout(),
		):
			response = self.query(self.method("frappe.tests.test_api.test"), {"sid": self.sid})

		self.assertEqual(response.status_code, 403)

	def test_execute_doc_method_v1(self):
		response = self.query(
			self.resource("Website Theme", "Standard"),
			{"sid": self.sid, "run_method": "get_apps"},
		)
		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.json["data"])

	def test_execute_doc_method_v2(self):
		response = self.query(
			"/api/v2/document/Website Theme/Standard/method/get_apps",
			{"sid": self.sid},
		)
		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.json["data"])

	def test_run_doc_method_v2(self):
		dns = frappe.get_doc("Document Naming Settings")
		response = self.query(
			"/api/v2/method/run_doc_method",
			{
				"sid": self.sid,
				"document": dns.as_dict(),
				"method": "get_transactions_and_prefixes",
			},
		)
		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.json["data"])
		self.assertGreaterEqual(len(response.json["docs"]), 1)

	def test_writes_are_rolled_back(self):
		description = f"must not persist {frappe.generate_hash()}"
		response = self.query(
			self.method("frappe.tests.test_api.create_todo_for_testing"),
			{"sid": self.sid, "description": description},
		)
		self.assertEqual(response.status_code, 200)
		name = response.json["message"]
		self.assertTrue(name)

		frappe.db.rollback()  # discard our own snapshot so we see the latest committed state
		self.assertFalse(frappe.db.exists("ToDo", name))
		self.assertFalse(frappe.db.exists("ToDo", {"description": description}))

	def test_website_routes_not_served(self):
		response = self.query("/login", {"sid": self.sid})
		self.assertEqual(response.status_code, 404)


class TestReadOnlyMode(FrappeAPITestCase):
	"""During migration if read only mode can be enabled.
	Test if reads work well and writes are blocked"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.addClassCleanup(update_site_config, "maintenance_mode", 0)
		# XXX: this has potential to crumble rest of the test suite.
		update_site_config("maintenance_mode", 1)

	def test_reads_v1(self):
		response = self.get(self.resource("ToDo"), {"sid": self.sid})
		self.assertEqual(response.status_code, 200)
		self.assertIsInstance(response.json, dict)
		self.assertIsInstance(response.json["data"], list)

	def test_blocked_writes_v1(self):
		with suppress_stdout():
			response = self.post(
				self.resource("ToDo"), {"description": frappe.mock("paragraph"), "sid": self.sid}
			)
		self.assertEqual(response.status_code, 503)
		self.assertEqual(response.json["exc_type"], "InReadOnlyMode")


class TestWSGIApp(FrappeAPITestCase):
	def test_request_hooks_v1(self):
		self.addCleanup(lambda: _test_REQ_HOOK.clear())

		with self.patch_hooks(
			{
				"before_request": ["frappe.tests.test_api.before_request"],
				"after_request": ["frappe.tests.test_api.after_request"],
			}
		):
			self.assertIsNone(_test_REQ_HOOK.get("before_request"))
			self.assertIsNone(_test_REQ_HOOK.get("after_request"))
			res = self.get("/api/method/ping")
			self.assertEqual(res.json, {"message": "pong"})
			self.assertLess(_test_REQ_HOOK.get("before_request"), _test_REQ_HOOK.get("after_request"))


_test_REQ_HOOK = {}


def before_request(*args, **kwargs):
	_test_REQ_HOOK["before_request"] = time()


def after_request(*args, **kwargs):
	_test_REQ_HOOK["after_request"] = time()


class TestAPIResponse(FrappeAPITestCase):
	@requires_test_service(TestService.WEB_SERVER)
	def test_generate_pdf_v1(self):
		response = self.get(
			"/api/method/frappe.utils.print_format.download_pdf",
			{"sid": self.sid, "doctype": "User", "name": "Guest"},
		)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.headers["content-type"], "application/pdf")
		self.assertGreater(cint(response.headers["content-length"]), 0)

		self.assertEqual(guess_mime(response.data), "application/pdf")

	def test_binary_and_csv_response_v1(self):
		def download_template(file_type):
			filters = json.dumps({})
			fields = json.dumps({"User": ["name"]})
			return self.post(
				"/api/method/frappe.core.doctype.data_import.data_import.download_template",
				{
					"sid": self.sid,
					"doctype": "User",
					"export_fields": fields,
					"export_filters": filters,
					"file_type": file_type,
				},
			)

		response = download_template("Excel")
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.headers["content-type"], "application/octet-stream")
		self.assertGreater(cint(response.headers["content-length"]), 0)
		self.assertEqual(
			guess_mime(response.data), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
		)

		response = download_template("CSV")
		self.assertEqual(response.status_code, 200)
		self.assertIn("text/csv", response.headers["content-type"])
		self.assertGreater(cint(response.headers["content-length"]), 0)

		from frappe.desk.utils import provide_binary_file
		from frappe.utils.response import build_response

		filename = "دفتر الأستاذ العام"
		encoded_filename = filename.encode("utf-8").decode("unicode-escape", "ignore") + ".xlsx"
		provide_binary_file(filename, "xlsx", "content")

		response = build_response("binary")
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.headers["content-type"], "application/octet-stream")
		self.assertGreater(cint(response.headers["content-length"]), 0)
		self.assertEqual(
			response.headers["content-disposition"], f'attachment; filename="{encoded_filename}"'
		)

	def test_download_private_file_with_unique_url_v1(self):
		test_content = frappe.generate_hash()
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": test_content,
				"content": test_content,
				"is_private": 1,
			}
		)
		file.insert()
		self.addCleanup(delete_committed_docs, "File", file.name)

		self.assertEqual(self.get(file.unique_url, {"sid": self.sid}).text, test_content)
		self.assertEqual(self.get(file.file_url, {"sid": self.sid}).text, test_content)

	def test_login_redirects_v1(self):
		expected_redirects = {
			"/desk/user": "http://localhost/desk/user",
			"/desk/user?enabled=1": "http://localhost/desk/user?enabled=1",
			"http://example.com": "http://localhost/desk",  # No external redirect
			"https://google.com": "http://localhost/desk",
			"http://localhost:8000": "http://localhost/desk",
			"http://localhost/app": "http://localhost/app",
			"////example.com": "http://localhost//example.com",  # malicious redirect attempt
		}

		for redirect, expected_redirect in expected_redirects.items():
			response = self.get(f"/login?{urlencode({'redirect-to': redirect})}", {"sid": self.sid})
			self.assertEqual(response.location, expected_redirect)


def generate_admin_keys():
	from frappe.core.doctype.user.user import generate_keys

	generate_keys("Administrator")
	# API requests authenticate on another connection and need these credentials.
	frappe.db.commit()  # nosemgrep


@whitelist_for_tests()
def test(
	*,
	fail: int | bool = False,
	handled: int | bool = True,
	message: str = "Failed",
	optional_message: typing.Union[str, None] = None,  # noqa: UP007
):
	"""Exercise RPC success and failure responses.

	Used by API discovery tests to verify parameter metadata.
	"""
	if fail:
		if handled:
			frappe.throw(optional_message or message)
		else:
			1 / 0
	else:
		frappe.msgprint(message)


@whitelist_for_tests(allow_guest=True, methods=["POST"], rate_limit=None)
def test_array(data: typing.Any):
	return data


@whitelist_for_tests()
def create_todo_for_testing(description: str):
	return frappe.get_doc({"doctype": "ToDo", "description": description}).insert().name


@whitelist_for_tests()
def desk_only_method():
	pass


@whitelist_for_tests(allow_website_user=True)
def website_user_method():
	pass


@whitelist_for_tests()
def desk_only_mapped_method(*args, **kwargs):
	return []


@whitelist_for_tests(allow_website_user=True)
def website_user_mapped_method(*args, **kwargs):
	return []


def get_test_user(user_type: str) -> str:
	email = f"api-{frappe.scrub(user_type)}@example.com"
	user = frappe.db.exists("User", {"email": email})
	if not user:
		user = (
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": user_type, "send_welcome_email": 0}
			)
			.insert()
			.name
		)
	frappe.db.set_value("User", user, "user_type", user_type)
	return user
