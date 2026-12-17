# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors and Contributors
# License: MIT. See LICENSE

from unittest.mock import patch

import frappe
<<<<<<< HEAD
from frappe.tests.utils import FrappeTestCase

test_records = frappe.get_test_records("Note")
=======
from frappe.auth import CookieManager, LoginManager
from frappe.sessions import hash_sid
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import FrappeAPITestCase
from frappe.utils import set_request
>>>>>>> 9c6c994 (fix(Note): keep the session when marking a note as seen)


class TestNote(FrappeTestCase):
	def insert_note(self):
		frappe.db.delete("Version")
		frappe.db.delete("Note")
		frappe.db.delete("Note Seen By")

		return frappe.get_doc(dict(doctype="Note", title="test note", content="test note content")).insert()

	def test_version(self):
		note = self.insert_note()
		note.title = "test note 1"
		note.content = "1"
		note.save(ignore_version=False)

		version = frappe.get_doc("Version", dict(docname=note.name))
		data = version.get_data()

		self.assertTrue(("title", "test note", "test note 1"), data["changed"])
		self.assertTrue(("content", "test note content", "1"), data["changed"])

	def test_rows(self):
		note = self.insert_note()

		# test add
		note.append("seen_by", {"user": "Administrator"})
		note.save(ignore_version=False)

		version = frappe.get_doc("Version", dict(docname=note.name))
		data = version.get_data()

		self.assertEqual(len(data.get("added")), 1)
		self.assertEqual(len(data.get("removed")), 0)
		self.assertEqual(len(data.get("changed")), 0)

		for row in data.get("added"):
			self.assertEqual(row[0], "seen_by")
			self.assertEqual(row[1]["user"], "Administrator")

		# test row change
		note.seen_by[0].user = "Guest"
		note.save(ignore_version=False)

		version = frappe.get_doc("Version", dict(docname=note.name))
		data = version.get_data()

		self.assertEqual(len(data.get("row_changed")), 1)
		for row in data.get("row_changed"):
			self.assertEqual(row[0], "seen_by")
			self.assertEqual(row[1], 0)
			self.assertEqual(row[2], note.seen_by[0].name)
			self.assertEqual(row[3], [["user", "Administrator", "Guest"]])

		# test remove
		note.seen_by = []
		note.save(ignore_version=False)

		version = frappe.get_doc("Version", dict(docname=note.name))
		data = version.get_data()

		self.assertEqual(len(data.get("removed")), 1)
		for row in data.get("removed"):
			self.assertEqual(row[0], "seen_by")
			self.assertEqual(row[1]["user"], "Guest")

		# self.assertTrue(('title', 'test note', 'test note 1'), data['changed'])
		# self.assertTrue(('content', 'test note content', '1'), data['changed'])
<<<<<<< HEAD
=======

	def test_pasted_image_is_saved_as_file(self):
		png = (
			"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
		)
		note = frappe.get_doc(
			doctype="Note", title="image note", content=f'<p><img src="data:image/png;base64,{png}"></p>'
		).insert()

		self.assertNotIn("data:", note.content)
		self.assertRegex(note.content, r'<img src="/private/files/[^"]+\.png')
		self.assertTrue(
			frappe.db.exists("File", {"attached_to_doctype": "Note", "attached_to_name": note.name})
		)


class TestMarkAsSeen(FrappeAPITestCase):
	def login(self, user: str) -> str:
		with patch.object(frappe.local, "request", None, create=True):
			set_request(path="/")
			frappe.local.cookie_manager = CookieManager()
			frappe.local.login_manager = LoginManager()
			frappe.local.login_manager.login_as(user)
			return frappe.session.sid

	def stored_session_data(self, sid: str) -> dict:
		frappe.db.rollback()  # see what the request committed
		stored = frappe.db.get_value("Sessions", {"sid": hash_sid(sid)}, "sessiondata", order_by=None)
		session_data = frappe.parse_json(stored)
		session_data.pop("last_updated")
		return session_data

	def test_mark_as_seen_keeps_the_session(self):
		note = frappe.get_doc(doctype="Note", title="session note", public=1).insert()
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.delete_doc, "Note", note.name, force=True)
		self.addCleanup(frappe.set_user, "Administrator")

		sid = self.login("test@example.com")
		session_data = self.stored_session_data(sid)
		self.assertTrue(session_data.csrf_token)

		path = self.method("frappe.desk.doctype.note.note.mark_as_seen")
		response = self.post(path, {"note": note.name, "sid": sid})

		self.assertEqual(response.status_code, 200)
		self.assertEqual(self.stored_session_data(sid), session_data)
		self.assertEqual(frappe.get_doc("Note", note.name).seen_by[0].user, "test@example.com")
>>>>>>> 9c6c994 (fix(Note): keep the session when marking a note as seen)
