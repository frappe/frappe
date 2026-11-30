# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE
from io import BytesIO
from unittest.mock import patch

from pypdf import PdfWriter

import frappe
from frappe import _
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.tests import IntegrationTestCase
from frappe.utils import CallbackManager
from frappe.utils.print_format import _attach_submitted_pdf, attach_pdf
from frappe.www.printview import validate_print_permission

DOCTYPE = "Test Attach PDF on Submit"
USER = "test@example.com"
MAKE_NOTIFICATION_LOGS = "frappe.desk.doctype.notification_log.notification_log.make_notification_logs"


class TestAttachPDFOnSubmit(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		permissions = [{"role": "All", "read": 1, "write": 1, "create": 1, "submit": 1}]
		new_doctype(DOCTYPE, is_submittable=1, permissions=permissions).insert(ignore_if_duplicate=True)
		cls.print_format = cls.make_format("_Test Attach PDF on Submit")

	def setUp(self):
		self.enterContext(patch("frappe.get_print", return_value=self.make_pdf(1)))
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(USER)

	@staticmethod
	def make_pdf(pages):
		writer, pdf = PdfWriter(), BytesIO()
		for _page in range(pages):
			writer.add_blank_page(72, 72)
		writer.write(pdf)
		return pdf.getvalue()

	@staticmethod
	def make_format(name, **kwargs):
		return frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": name,
				"doc_type": DOCTYPE,
				"standard": "No",
				"custom_format": 1,
				"print_format_type": "Jinja",
				"html": "{{ doc.name }}",
				"attach_pdf_on_submit": 1,
				**kwargs,
			}
		).insert()

	def submit(self, **enqueue):
		"""Submit a document and return it with the enqueue mock its commit called."""
		doc = frappe.get_doc({"doctype": DOCTYPE, "some_fieldname": "_Test"}).insert()
		with (
			patch.object(frappe.local.db, "after_commit", CallbackManager()),
			patch("frappe.enqueue", **enqueue) as mock,
		):
			doc.submit()
			mock.reset_mock()
			frappe.db.run_after_transaction_callbacks(frappe.db.after_commit)
		return doc, [call.kwargs for call in mock.call_args_list if call.args[:1] == (_attach_submitted_pdf,)]

	@staticmethod
	def overload(method, *args, **kwargs):
		if method in (_attach_submitted_pdf, MAKE_NOTIFICATION_LOGS):
			frappe.throw(_("Queue Overloaded"), frappe.QueueOverloaded)

	def attach(self, doc, submitted_by=USER):
		_attach_submitted_pdf(doc.doctype, doc.name, self.print_format.name, submitted_by)

	def get_files(self, doc):
		return frappe.get_all(
			"File",
			filters={"attached_to_doctype": doc.doctype, "attached_to_name": doc.name},
			fields=["name", "is_private", "owner"],
		)

	def test_submit_queues_flagged_format(self):
		doc, jobs = self.submit()
		expected = {
			"queue": "long",
			"job_id": f"attach_pdf_on_submit::{DOCTYPE}::{doc.name}::{doc.creation}::{self.print_format.name}",
			"deduplicate": True,
			"doctype": DOCTYPE,
			"name": doc.name,
			"print_format": self.print_format.name,
			"submitted_by": USER,
		}
		self.assertEqual(jobs, [expected])

	def test_unflagged_format_is_not_queued(self):
		frappe.set_user("Administrator")
		print_format = frappe.get_doc("Print Format", self.print_format.name)
		print_format.update({"attach_pdf_on_submit": 0}).save()
		self.addCleanup(lambda: print_format.update({"attach_pdf_on_submit": 1}).save())
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(USER)
		self.assertEqual(self.submit()[1], [])

	def test_import_is_not_queued(self):
		with patch.dict(frappe.local.flags, {"in_import": True}):
			self.assertEqual(self.submit()[1], [])

	def test_attaches_private_file_as_submitter(self):
		doc, _jobs = self.submit()
		frappe.set_user("Administrator")
		self.attach(doc)
		files = self.get_files(doc)
		self.assertEqual([(f.is_private, f.owner) for f in files], [(1, USER)])
		self.assertEqual(frappe.session.user, "Administrator")

	def test_attaches_without_print_permission(self):
		def get_print(doctype, name, print_format, doc, as_pdf):
			validate_print_permission(doc)
			return self.make_pdf(1)

		doc, _jobs = self.submit()
		frappe.get_print.side_effect = get_print
		self.attach(doc, "Guest")
		self.assertEqual(len(self.get_files(doc)), 1)

	def test_draft_gets_no_file(self):
		doc = frappe.get_doc({"doctype": DOCTYPE, "some_fieldname": "_Test"}).insert()
		self.attach(doc)
		self.assertEqual(self.get_files(doc), [])

	def test_attach_pdf_keeps_the_submitted_file(self):
		doc, _jobs = self.submit()
		self.attach(doc)
		submitted = self.get_files(doc)[0].name
		content = frappe.get_doc("File", submitted).get_content()
		for pages in (1, 2):
			frappe.get_print.return_value = self.make_pdf(pages)
			attach_pdf(doc.doctype, doc.name, self.print_format.name)
		self.assertEqual(frappe.get_doc("File", submitted).get_content(), content)

	def test_failure_is_reported(self):
		doc, _jobs = self.submit()
		frappe.get_print.side_effect = frappe.ValidationError
		with (
			patch.object(frappe.local.db, "rollback"),
			patch("frappe.utils.print_format.enqueue_create_notification") as notify,
		):
			self.attach(doc)
		self.assertTrue(
			frappe.get_all("Error Log", {"reference_doctype": DOCTYPE, "reference_name": doc.name})
		)
		self.assertEqual(notify.call_args.args[0], [USER])

	def test_retryable_errors_are_left_to_the_job(self):
		doc, _jobs = self.submit()
		for error in (frappe.QueryDeadlockError, frappe.QueryTimeoutError, frappe.RetryBackgroundJobError):
			frappe.get_print.side_effect = error
			with self.subTest(error.__name__):
				self.assertRaises(error, self.attach, doc)

	def test_full_queue_does_not_reach_the_user(self):
		frappe.clear_messages()
		with patch("frappe.log_error"):
			doc, jobs = self.submit(side_effect=self.overload)
		self.assertEqual(len(jobs), 1)
		self.assertTrue(doc.docstatus.is_submitted())
		self.assertEqual(frappe.local.message_log, [])

	def test_full_queue_is_reported_to_the_submitter(self):
		with (
			patch("frappe.utils.print_format.enqueue_create_notification") as notify,
			patch("frappe.log_error") as log_error,
		):
			doc, _jobs = self.submit(side_effect=self.overload)
		log = log_error.call_args.kwargs
		self.assertEqual(
			(log["reference_doctype"], log["reference_name"], log["defer_insert"]), (DOCTYPE, doc.name, True)
		)
		self.assertEqual(notify.call_args.args[0], [USER])

	def test_map_is_cleared_after_commit(self):
		frappe.set_user("Administrator")
		key = frappe.cache_manager.get_doctype_map_key("Print Format", DOCTYPE)
		with patch.object(frappe.local.db, "after_commit", CallbackManager()):
			frappe.get_doc("Print Format", self.print_format.name).save()
			frappe.client_cache.set_value(key, [])
			frappe.db.after_commit.run()
		self.assertIsNone(frappe.client_cache.get_value(key))

	def test_refused_formats(self):
		frappe.set_user("Administrator")
		refused = {
			"raw": {"raw_printing": 1, "raw_commands": "{{ doc.name }}"},
			"js": {"print_format_type": "JS"},
			"roles": {"roles": [{"role": "System Manager"}]},
			"not submittable": {"doc_type": "ToDo"},
			"report": {
				"print_format_for": "Report",
				"report": "Permitted Documents For User",
				"doc_type": None,
			},
		}
		for case, values in refused.items():
			with (
				self.subTest(case),
				self.assertRaisesRegex(frappe.ValidationError, "Attach PDF on Submit"),
			):
				self.make_format("_Test Refused Format", **values)
