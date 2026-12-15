# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import base64
import json
from collections import defaultdict
from types import SimpleNamespace

import requests

import frappe
from frappe.frappeclient import FrappeClient, FrappeException
from frappe.model import default_fields
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.tests.utils import delete_audit_records, delete_committed_docs, recording_audit_records
from frappe.tests.utils.test_capabilities import TestService, requires_test_service
from frappe.utils.data import get_url


class RecordingClient(FrappeClient):
	"""Records the documents its requests create, so a test deletes those and nothing else."""

	def __init__(self, created: defaultdict[str, list[str]], *args, **kwargs):
		self.created = created
		super().__init__(*args, **kwargs)

	def insert(self, doc):
		inserted = super().insert(doc)
		self.created[doc["doctype"]].append(inserted["name"])
		return inserted

	def insert_many(self, docs):
		names = super().insert_many(docs)
		for doc, name in zip(docs, names, strict=True):
			self.created[doc["doctype"]].append(name)
		return names


@requires_test_service(TestService.WEB_SERVER)
class TestFrappeClient(IntegrationTestCase):
	PASSWORD = frappe.conf.admin_password or "admin"

	def setUp(self):
		super().setUp()
		self.audit_records = self.enterContext(recording_audit_records())
		self.created = defaultdict(list)

	def tearDown(self):
		# read what the requests committed
		frappe.db.rollback()
		delete_committed_docs("Communication", *self.communications_of_created_docs())
		for doctype, names in self.created.items():
			delete_committed_docs(doctype, *names)
		# a request that changes an event's participants deletes their communications in its process
		frappe.db.delete("Deleted Document", {"name": ("in", self.deleted_communications_of_created_docs())})
		delete_audit_records(self.audit_records)
		frappe.db.commit()  # nosemgrep

	def communications_of_created_docs(self) -> set[str]:
		"""Communications the server made for the test's documents, which deleting them only unlinks."""
		communications = set()
		for doctype, names in self.created.items():
			communications.update(
				frappe.get_all(
					"Communication",
					{"reference_doctype": doctype, "reference_name": ("in", names)},
					pluck="name",
				)
			)
			communications.update(
				frappe.get_all(
					"Communication Link",
					{"parenttype": "Communication", "link_doctype": doctype, "link_name": ("in", names)},
					pluck="parent",
				)
			)
		return communications

	def deleted_communications_of_created_docs(self) -> list[str]:
		"""Deletion records of communications that referred to the test's documents."""
		records = []
		for doctype, names in self.created.items():
			for name in names:
				# the deleted document is stored as JSON with sorted keys
				reference = f'%"reference_doctype": "{doctype}"%"reference_name": "{name}"%'
				records += frappe.get_all(
					"Deleted Document",
					{"deleted_doctype": "Communication", "data": ("like", reference)},
					pluck="name",
				)
		return records

	def client(self):
		client = RecordingClient(self.created, get_url(), "Administrator", self.PASSWORD, verify=False)
		self.addCleanup(client.logout)
		return client

	def test_insert_many(self):
		server = self.client()
		server.insert_many(
			[
				{"doctype": "Note", "title": "Sing"},
				{"doctype": "Note", "title": "a"},
				{"doctype": "Note", "title": "song"},
				{"doctype": "Note", "title": "of"},
				{"doctype": "Note", "title": "sixpence"},
			]
		)
		records = server.get_list("Note", fields=["title"])
		records = [r.get("title") for r in records]

		self.assertIn("Sing", records)
		self.assertIn("a", records)
		self.assertIn("song", records)
		self.assertIn("of", records)
		self.assertIn("sixpence", records)

	def test_create_doc(self):
		server = self.client()
		response = server.insert({"doctype": "Note", "title": "test_create"})

		for field in default_fields:
			self.assertIn(field, response)

		self.assertEqual(response.get("doctype"), "Note")
		self.assertEqual(response.get("title"), "test_create")

	def test_list_docs(self):
		server = self.client()
		server.insert({"doctype": "Note", "title": "test_list_docs"})
		doc_list = server.get_list("Note")

		self.assertTrue(len(doc_list))

	def test_list_summary(self):
		server = self.client()
		server.insert_many(
			[
				{"doctype": "Note", "title": "Sing"},
				{"doctype": "Note", "title": "a"},
				{"doctype": "Note", "title": "song"},
				{"doctype": "Note", "title": "of"},
				{"doctype": "Note", "title": "sixpence"},
			]
		)
		notes = server.get_list("Note", fields=["title"], order_by="creation desc")

		notes = [d.get("title") for d in notes]
		self.assertEqual(notes[0], "sixpence")

		getlist_users = server.get_list(
			"User",
			fields=[{"COUNT": "name", "as": "user_count"}],
			filters={"user_type": "System User"},
			group_by="user_type",
		)
		getall_users = frappe.db.get_all(
			"User",
			fields=[{"COUNT": "name", "as": "system_user_count"}],
			filters={"user_type": "System User"},
			group_by="user_type",
		)
		self.assertEqual(getlist_users[0]["user_count"], getall_users[0]["system_user_count"])

	def test_get_doc(self):
		USER = "Administrator"
		TITLE = "get_this"
		DOCTYPE = "Note"
		server = self.client()

		NAME = server.insert({"doctype": DOCTYPE, "title": TITLE}).get("name")
		doc = server.get_doc(DOCTYPE, NAME)

		for field in default_fields:
			self.assertIn(field, doc)

		self.assertEqual(doc.get("doctype"), DOCTYPE)
		self.assertEqual(doc.get("name"), NAME)
		self.assertEqual(doc.get("title"), TITLE)
		self.assertEqual(doc.get("owner"), USER)

	def test_get_value_by_filters(self):
		CONTENT = "test get value"
		server = self.client()
		server.insert({"doctype": "Note", "title": "get_value", "content": CONTENT}).get("name")

		self.assertEqual(server.get_value("Note", "content", {"title": "get_value"}).get("content"), CONTENT)

	def test_get_value_by_name(self):
		server = self.client()
		CONTENT = "test get value"
		NAME = server.insert({"doctype": "Note", "title": "get_value", "content": CONTENT}).get("name")

		self.assertEqual(server.get_value("Note", "content", NAME).get("content"), CONTENT)

	def test_get_value_with_malicious_query(self):
		server = self.client()
		server.insert({"doctype": "Note", "title": "get_value"})

		self.assertRaises(
			FrappeException,
			server.get_value,
			"Note",
			"(select (password) from(__Auth) order by name desc limit 1)",
			{"title": "get_value"},
		)

	def test_get_single(self):
		server = self.client()
		self.addCleanup(
			self.restore_website_title_prefix, frappe.db.get_single_value("Website Settings", "title_prefix")
		)
		server.set_value("Website Settings", "Website Settings", "title_prefix", "test-prefix")
		self.assertEqual(
			server.get_value("Website Settings", "title_prefix", "Website Settings").get("title_prefix"),
			"test-prefix",
		)
		self.assertEqual(
			server.get_value("Website Settings", "title_prefix").get("title_prefix"), "test-prefix"
		)

	def restore_website_title_prefix(self, title_prefix):
		frappe.db.rollback()
		frappe.db.set_single_value("Website Settings", "title_prefix", title_prefix)
		# the request wrote it, so find it by the change the test made
		frappe.db.delete(
			"Version",
			{
				"ref_doctype": "Website Settings",
				"docname": "Website Settings",
				"data": ("like", '%"test-prefix"%'),
			},
		)
		frappe.db.commit()  # nosemgrep

	def test_update_doc(self):
		server = self.client()
		resp = server.insert({"doctype": "Note", "title": "Sing"})
		doc = server.get_doc("Note", resp.get("name"))

		CONTENT = "<h1>Hello, World!</h1>"
		doc["content"] = CONTENT
		doc = server.update(doc)
		self.assertTrue(doc["content"] == CONTENT)

	def test_update_child_doc(self):
		server = self.client()

		# create multiple contacts
		server.insert_many(
			[
				{"doctype": "Contact", "first_name": "George", "last_name": "Steevens"},
				{"doctype": "Contact", "first_name": "William", "last_name": "Shakespeare"},
			]
		)

		# create an event with one of the created contacts
		event = server.insert(
			{
				"doctype": "Event",
				"subject": "Sing a song of sixpence",
				"event_participants": [
					{"reference_doctype": "Contact", "reference_docname": "George Steevens"}
				],
			}
		)

		# update the event's contact to the second contact
		server.update(
			{
				"doctype": "Event Participants",
				"name": event.get("event_participants")[0].get("name"),
				"reference_docname": "William Shakespeare",
			}
		)

		# the change should run the parent document's validations and
		# create a Communication record with the new contact
		self.assertTrue(frappe.db.exists("Communication Link", {"link_name": "William Shakespeare"}))

	def test_delete_doc(self):
		server = self.client()
		NAME_TO_DELETE = server.insert({"doctype": "Note", "title": "Sing"}).get("name")
		server.delete("Note", NAME_TO_DELETE)
		self.assertFalse(frappe.db.get_value("Note", NAME_TO_DELETE))

	def test_auth_via_api_key_secret(self):
		# Generate and read the credentials through the web process that will
		# authenticate them. This avoids cross-process SQLite snapshot races.
		server = self.client()
		keys = server.post_api("frappe.core.doctype.user.user.generate_keys", {"user": "Administrator"})
		api_key = keys["api_key"]
		generated_secret = keys["api_secret"]
		header = {"Authorization": f"token {api_key}:{generated_secret}"}
		with requests.post(
			get_url() + "/api/method/frappe.auth.get_logged_user", headers=header, timeout=30
		) as response:
			self.assertEqual(response.status_code, 200, response.text)
			self.assertEqual("Administrator", response.json()["message"])
		self.assertEqual(keys["api_secret"], generated_secret)

		header = {
			"Authorization": "Basic {}".format(
				base64.b64encode(frappe.safe_encode(f"{api_key}:{generated_secret}")).decode()
			)
		}
		with requests.post(
			get_url() + "/api/method/frappe.auth.get_logged_user", headers=header, timeout=30
		) as response:
			self.assertEqual(response.status_code, 200, response.text)
			self.assertEqual("Administrator", response.json()["message"])

		# Valid api key, invalid api secret
		api_secret = "ksk&93nxoe3os"
		header = {"Authorization": f"token {api_key}:{api_secret}"}
		with requests.post(
			get_url() + "/api/method/frappe.auth.get_logged_user", headers=header, timeout=30
		) as response:
			self.assertEqual(response.status_code, 401)

		# random api key and api secret
		api_key = "@3djdk3kld"
		api_secret = "ksk&93nxoe3os"
		header = {"Authorization": f"token {api_key}:{api_secret}"}
		with requests.post(
			get_url() + "/api/method/frappe.auth.get_logged_user", headers=header, timeout=30
		) as response:
			self.assertEqual(response.status_code, 401)


class TestFrappeClientErrors(UnitTestCase):
	def get_raised_message(self, payload):
		client = FrappeClient.__new__(FrappeClient)
		with self.assertRaises(FrappeException) as raised:
			client.post_process(SimpleNamespace(json=lambda: payload))

		return str(raised.exception)

	def test_error_outside_developer_mode(self):
		message = self.get_raised_message(
			{
				"exc_type": "PermissionError",
				"_server_messages": json.dumps([json.dumps({"message": "No permission for <b>Note</b>"})]),
			}
		)

		self.assertIn("PermissionError", message)
		self.assertIn("No permission for Note", message)

	def test_error_with_traceback(self):
		message = self.get_raised_message(
			{
				"exc_type": "ValidationError",
				"exc": json.dumps(["Traceback (most recent call last):\nValidationError: Title is required"]),
			}
		)

		self.assertIn("ValidationError: Title is required", message)

	def test_error_from_api_v2(self):
		message = self.get_raised_message(
			{"errors": [{"type": "DoesNotExistError", "message": "Note <b>get_this</b> not found"}]}
		)

		self.assertIn("DoesNotExistError", message)
		self.assertIn("Note get_this not found", message)

	def test_response_not_json(self):
		def raise_decode_error():
			raise requests.exceptions.JSONDecodeError("Expecting value", "", 0)

		client = FrappeClient.__new__(FrappeClient)
		response = SimpleNamespace(
			json=raise_decode_error, status_code=502, text="<html>502 Bad Gateway</html>"
		)
		with self.assertRaises(requests.exceptions.JSONDecodeError) as raised:
			client.post_process(response)

		note = "\n".join(raised.exception.__notes__)
		self.assertIn("HTTP 502", note)
		self.assertIn("502 Bad Gateway", note)
