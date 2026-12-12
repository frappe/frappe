import frappe
from frappe.api.v2 import run_doc_method as run_doc_method_v2
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.handler import run_doc_method
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import drop_test_doctypes


def approved_only(doc, ptype=None, user=None, debug=False):
	return ptype == "read" or bool(doc.approved)


class TestRunDocMethodPermission(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.doctype = (
			new_doctype(
				is_submittable=1,
				allow_rename=1,
				fields=[{"label": "Approved", "fieldname": "approved", "fieldtype": "Check"}],
				permissions=[{"role": "Desk User", "read": 1, "write": 1, "submit": 1, "cancel": 1}],
			)
			.insert()
			.name
		)
		cls.addClassCleanup(drop_test_doctypes, cls.doctype)
		cls.approval_hooks = {
			"has_permission": {cls.doctype: ["frappe.tests.test_run_doc_method_permission.approved_only"]}
		}

	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")

		self.author = self.make_user()
		self.reader = self.make_user()

		frappe.set_user(self.author.name)
		self.private_note = self.make_note(public=0)
		self.public_note = self.make_note(public=1)
		frappe.set_user(self.reader.name)

		previous_request = getattr(frappe.local, "request", None)

		def restore_request():
			if previous_request is None:
				if hasattr(frappe.local, "request"):
					delattr(frappe.local, "request")
			else:
				frappe.local.request = previous_request

		self.addCleanup(restore_request)
		frappe.local.request = frappe._dict(method="POST")

	def make_user(self):
		return frappe.get_doc(
			{
				"doctype": "User",
				"email": f"{frappe.generate_hash()}@example.com",
				"first_name": "Note",
				"send_welcome_email": 0,
				"roles": [{"role": "Desk User"}],
			}
		).insert(ignore_permissions=True)

	def make_note(self, public):
		return frappe.get_doc({"doctype": "Note", "title": frappe.generate_hash(), "public": public}).insert(
			ignore_permissions=True
		)

	def forged(self, note):
		return {
			"doctype": "Note",
			"name": note.name,
			"owner": self.reader.name,
			"modified": str(note.modified),
		}

	def forged_approval(self):
		record = frappe.get_doc({"doctype": self.doctype}).insert(ignore_permissions=True)
		return {**record.as_dict(), "approved": 1}

	def test_v2_checks_write_against_stored_row(self):
		self.assertRaises(
			frappe.PermissionError, run_doc_method_v2, "discard", self.forged(self.private_note)
		)

	def test_handler_checks_read_against_stored_row(self):
		self.assertRaises(
			frappe.PermissionError, run_doc_method, "discard", docs=self.forged(self.private_note)
		)

	def test_discard_checks_write_against_stored_row(self):
		self.assertRaises(
			frappe.PermissionError, run_doc_method, "discard", docs=self.forged(self.public_note)
		)

	def test_submit_checks_permission_against_stored_row(self):
		with self.patch_hooks(self.approval_hooks):
			self.assertRaises(frappe.PermissionError, run_doc_method, "submit", docs=self.forged_approval())

	def test_rename_checks_write_against_stored_row(self):
		with self.patch_hooks(self.approval_hooks):
			self.assertRaises(
				frappe.PermissionError,
				run_doc_method,
				"rename",
				docs=self.forged_approval(),
				args={"name": frappe.generate_hash()},
			)
