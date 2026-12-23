# Copyright (c) 2026, Frappe Technologies and Contributors
# See license.txt
import json
from io import BytesIO
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter

import frappe
from frappe import _
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.desk.form.load import get_attachments, get_docinfo
from frappe.model.document import Document
from frappe.printing.doctype.stored_print.stored_print import (
	get_stored_files,
	get_stored_print,
	print_stored_pdf,
	printing_document,
	store,
)
from frappe.tests import IntegrationTestCase
from frappe.utils import CallbackManager
from frappe.utils.print_format import _download_multi_pdf, attach_pdf, download_pdf
from frappe.utils.print_format_generator import download_pdf as download_builder_pdf
from frappe.www.printview import run_before_print, validate_print_permission

DOCTYPE = "Test Stored Print"
USER = "test@example.com"
MAKE_NOTIFICATION_LOGS = "frappe.desk.doctype.notification_log.notification_log.make_notification_logs"


class TestStoredPrint(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists("DocType", DOCTYPE):
			new_doctype(
				DOCTYPE,
				is_submittable=1,
				allow_rename=1,
				fields=[
					{"fieldname": "some_fieldname", "fieldtype": "Data", "allow_on_submit": 1},
					{"fieldname": "letter_head", "fieldtype": "Link", "options": "Letter Head"},
					{"fieldname": "rows", "fieldtype": "Table", "options": "Has Role", "allow_on_submit": 1},
				],
				permissions=[{"role": "All", "read": 1, "write": 1, "create": 1, "submit": 1, "cancel": 1}],
			).insert()
		cls.print_format = cls.make_format("_Test Stored Print")
		for letter_head in ("_Test Stored Print", "_Test Stored Print Default", "_Test Stored Print Other"):
			frappe.get_doc(
				{"doctype": "Letter Head", "letter_head_name": letter_head, "source": "HTML"}
			).insert()

	def setUp(self):
		self.rendered = self.enterContext(patch("frappe.get_print", return_value=self.make_pdf(1)))
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(USER)
		self.user = frappe.session.user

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
				"save_pdf_on_submit": 1,
				**kwargs,
			}
		).insert()

	def edit_format(self, **values):
		frappe.get_doc("Print Format", self.print_format.name).update(values).save()

	def submit(self, **enqueue):
		"""Submit a document; return it with the store jobs its commit queued."""
		doc = frappe.get_doc({"doctype": DOCTYPE, "some_fieldname": "_Test"}).insert()
		return doc, self.get_jobs(doc.submit, **enqueue)

	def get_jobs(self, action, **enqueue):
		with (
			patch.object(frappe.local.db, "after_commit", CallbackManager()),
			patch("frappe.enqueue", **enqueue) as mock,
		):
			action()
			mock.reset_mock()
			frappe.db.run_after_transaction_callbacks(frappe.db.after_commit)
		return [call.kwargs for call in mock.call_args_list if call.args[:1] == (store,)]

	@staticmethod
	def overload(method, *args, **kwargs):
		if method in (store, MAKE_NOTIFICATION_LOGS):
			frappe.throw(_("Queue Overloaded"), frappe.QueueOverloaded)

	def store(self, doc, submitted_by=None, stored_print=None):
		store(
			stored_print or self.get_stored_print(doc).name, doc.doctype, doc.name, submitted_by or self.user
		)

	def submit_and_store(self, **values):
		doc = frappe.get_doc({"doctype": DOCTYPE, "some_fieldname": "_Test", **values}).insert()
		doc.submit()
		self.store(doc)
		self.rendered.reset_mock()
		self.rendered.return_value = self.make_pdf(2)
		return doc

	def get_files(self, doc):
		return frappe.get_all(
			"File",
			filters={"attached_to_doctype": doc.doctype, "attached_to_name": doc.name},
			fields=["name", "is_private", "owner"],
		)

	def get_stored_print(self, doc, print_format=None):
		return get_stored_print(doc.doctype, doc.name, print_format or self.print_format.name)

	def print(self, doc, **kwargs):
		return print_stored_pdf(doc.doctype, doc.name, self.print_format.name, **kwargs)

	def test_submit_queues_flagged_format(self):
		doc, jobs = self.submit()
		expected = {
			"queue": "long",
			"stored_print": self.get_stored_print(doc).name,
			"doctype": DOCTYPE,
			"name": doc.name,
			"submitted_by": self.user,
		}
		self.assertEqual(jobs, [expected])

	def test_changes_in_one_transaction_queue_one_job(self):
		doc = frappe.get_doc({"doctype": DOCTYPE, "some_fieldname": "_Test"}).insert()

		def submit_and_change():
			doc.submit()
			doc.update({"some_fieldname": "Changed"}).save()

		jobs = self.get_jobs(submit_and_change)
		self.assertEqual([job["stored_print"] for job in jobs], [self.get_stored_print(doc).name])

	def test_unflagged_format_is_not_queued(self):
		self.edit_format(save_pdf_on_submit=0)
		self.addCleanup(self.edit_format, save_pdf_on_submit=1)
		self.assertEqual(self.submit()[1], [])

	def test_import_is_not_stored(self):
		with patch.dict(frappe.local.flags, {"in_import": True}):
			doc, _jobs = self.submit()
		self.assertIsNone(self.get_stored_print(doc))

	def test_user_default_is_not_the_stored_file(self):
		file = frappe.get_doc(
			{"doctype": "File", "file_name": "_Test Stored Print.txt", "content": "x"}
		).insert()
		frappe.defaults.set_user_default("file", file.name)
		self.addCleanup(frappe.defaults.clear_user_default, "file", self.user)
		doc, _jobs = self.submit()
		self.assertFalse(self.get_stored_print(doc).file)

	def test_stores_private_file_as_submitter(self):
		doc, _jobs = self.submit()
		frappe.set_user("Administrator")
		self.store(doc)
		files = self.get_files(doc)
		self.assertEqual([(f.is_private, f.owner) for f in files], [(1, self.user)])
		self.assertEqual(frappe.session.user, "Administrator")

	def test_stores_without_print_permission(self):
		def get_print(doctype, name, print_format, doc, as_pdf):
			validate_print_permission(doc)
			return self.make_pdf(1)

		doc, _jobs = self.submit()
		self.rendered.side_effect = get_print
		self.store(doc, "Guest")
		self.assertEqual(len(self.get_files(doc)), 1)

	def test_document_cancelled_before_the_job_is_not_stored(self):
		doc, _jobs = self.submit()
		doc.cancel()
		self.store(doc)
		self.assertEqual(self.get_files(doc), [])

	def test_second_job_stores_nothing(self):
		doc = self.submit_and_store()
		self.store(doc)
		self.rendered.assert_not_called()

	def test_reused_name_is_not_stored(self):
		doc, _jobs = self.submit()
		frappe.db.set_value(DOCTYPE, doc.name, "creation", frappe.utils.add_days(doc.creation, 1))
		self.store(doc)
		self.assertEqual(self.get_files(doc), [])

	def test_format_disabled_before_the_job_is_not_stored(self):
		doc, _jobs = self.submit()
		self.edit_format(disabled=1)
		self.addCleanup(self.edit_format, disabled=0)
		with patch.object(frappe.local.db, "rollback"):
			self.store(doc)
		self.assertEqual(self.get_files(doc), [])

	def test_document_changed_while_printing_is_not_stored(self):
		def get_print(*args, **kwargs):
			frappe.flags.printed_documents = ()
			frappe.get_doc(DOCTYPE, doc.name).update({"some_fieldname": "Changed"}).save()
			return self.make_pdf(1)

		doc, _jobs = self.submit()
		self.rendered.side_effect = get_print
		self.store(doc)
		self.assertEqual(self.get_files(doc), [])

	def test_document_cancelled_while_printing_is_not_stored(self):
		def get_print(*args, **kwargs):
			frappe.db.set_value(DOCTYPE, doc.name, "docstatus", 2)
			return self.make_pdf(1)

		doc, _jobs = self.submit()
		self.rendered.side_effect = get_print
		self.store(doc)
		self.assertEqual(self.get_files(doc), [])

	def test_job_of_an_earlier_version_stores_nothing(self):
		doc, jobs = self.submit()
		doc.some_fieldname = "Changed"
		doc.save()
		self.store(doc, stored_print=jobs[0]["stored_print"])
		self.assertEqual(self.get_files(doc), [])

	def test_print_hook_may_save_the_document(self):
		def get_print(doctype, name, print_format, doc, as_pdf):
			doc.some_fieldname = "Printed"
			doc.save()
			return self.make_pdf(1)

		doc, _jobs = self.submit()
		self.rendered.side_effect = get_print
		self.store(doc)
		self.assertTrue(self.print(doc))

	def test_failure_is_reported(self):
		doc, _jobs = self.submit()
		self.rendered.side_effect = frappe.ValidationError
		with (
			patch.object(frappe.local.db, "rollback"),
			patch("frappe.printing.doctype.stored_print.stored_print.enqueue_create_notification") as notify,
		):
			self.store(doc)
		self.assertTrue(
			frappe.get_all("Error Log", {"reference_doctype": DOCTYPE, "reference_name": doc.name})
		)
		self.assertEqual(notify.call_args.args[0], [self.user])

	def test_retryable_errors_are_left_to_the_job(self):
		doc, _jobs = self.submit()
		for error in (frappe.QueryDeadlockError, frappe.QueryTimeoutError, frappe.RetryBackgroundJobError):
			self.rendered.side_effect = error
			with self.subTest(error.__name__):
				self.assertRaises(error, self.store, doc)

	def test_full_queue_does_not_reach_the_user(self):
		frappe.clear_messages()
		with patch("frappe.log_error"):
			doc, jobs = self.submit(side_effect=self.overload)
		self.assertEqual(len(jobs), 1)
		self.assertTrue(doc.docstatus.is_submitted())
		self.assertEqual(frappe.local.message_log, [])

	def test_full_queue_is_reported_to_the_submitter(self):
		with (
			patch("frappe.printing.doctype.stored_print.stored_print.enqueue_create_notification") as notify,
			patch("frappe.log_error") as log_error,
		):
			doc, _jobs = self.submit(side_effect=self.overload)
		log = log_error.call_args.kwargs
		self.assertEqual(
			(log["reference_doctype"], log["reference_name"], log["defer_insert"]), (DOCTYPE, doc.name, True)
		)
		self.assertEqual(notify.call_args.args[0], [self.user])

	def test_refused_formats(self):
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
			with self.subTest(case), self.assertRaisesRegex(frappe.ValidationError, "Save PDF on Submit"):
				self.make_format("_Test Refused Format", **values)

	def test_prints_use_the_stored_pdf(self):
		doc = self.submit_and_store()
		stored_pdf = self.print(doc)
		name, print_format = doc.name, self.print_format.name
		self.assertEqual(
			frappe.attach_print(DOCTYPE, name, print_format=print_format)["fcontent"], stored_pdf
		)
		download_pdf(DOCTYPE, name, print_format)
		self.assertEqual(frappe.local.response.filecontent, stored_pdf)
		_download_multi_pdf(DOCTYPE, json.dumps([name]), print_format)
		self.rendered.assert_not_called()

	def test_builder_download_uses_the_stored_pdf(self):
		frappe.set_user("Administrator")
		print_format = self.make_format(
			"_Test Stored Print Builder", custom_format=0, html="", format_data="{}"
		)
		self.addCleanup(print_format.delete)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(USER)
		doc, _jobs = self.submit()
		self.store(doc, stored_print=self.get_stored_print(doc, print_format.name).name)
		download_builder_pdf(DOCTYPE, doc.name, print_format.name)
		self.assertEqual(
			frappe.local.response.filecontent, print_stored_pdf(DOCTYPE, doc.name, print_format.name)
		)

	def test_stored_pdf_is_the_attached_file(self):
		doc = self.submit_and_store()
		file = frappe.get_doc("File", self.get_stored_print(doc).file)
		self.assertEqual(self.print(doc), file.get_content(encodings=[]))

	def test_unstored_document_renders(self):
		doc, _jobs = self.submit()
		self.assertIsNone(self.print(doc))

	def test_print_options_render(self):
		doc = self.submit_and_store()
		options = {
			"style": "Modern",
			"settings": {"pdf_page_size": "A5"},
			"letterhead": "_Test Stored Print Other",
			"pdf_generator": "PlutoPrint" if self.print_format.pdf_generator == "chrome" else "chrome",
			"page_settings": {"pdf_page_size": "A9"},
		}
		for option, value in options.items():
			with self.subTest(option):
				self.assertIsNone(self.print(doc, **{option: value}))

	def test_another_language_renders(self):
		doc = self.submit_and_store()
		with patch.object(frappe.local, "lang", "de"):
			self.assertIsNone(self.print(doc))

	def test_callers_own_document_renders(self):
		doc = self.submit_and_store()
		download_pdf(DOCTYPE, doc.name, self.print_format.name, doc=doc)
		self.rendered.assert_called_once()

	def test_new_default_letter_head_prints_the_stored_pdf(self):
		doc = self.submit_and_store(letter_head="_Test Stored Print")
		default = "_Test Stored Print Default"
		for name in frappe.get_all("Letter Head", {"is_default": 1}, pluck="name"):
			frappe.db.set_value("Letter Head", name, "is_default", 0)
			self.addCleanup(frappe.db.set_value, "Letter Head", name, "is_default", 1)
		frappe.db.set_value("Letter Head", default, "is_default", 1)
		self.addCleanup(frappe.db.set_value, "Letter Head", default, "is_default", 0)
		frappe.db.set_value("Letter Head", "_Test Stored Print", "disabled", 1)
		self.addCleanup(frappe.db.set_value, "Letter Head", "_Test Stored Print", "disabled", 0)
		self.assertTrue(self.print(doc, letterhead=default))

	def test_stored_letter_head_prints_the_stored_pdf(self):
		doc = self.submit_and_store(letter_head="_Test Stored Print Other")
		frappe.db.set_value(DOCTYPE, doc.name, "letter_head", "_Test Stored Print")
		self.assertTrue(self.print(doc, letterhead="_Test Stored Print Other"))

	def test_lost_default_letter_head_does_not_print_without_one(self):
		doc = self.submit_and_store(letter_head="_Test Stored Print")
		self.assertIsNone(self.print(doc, no_letterhead=1))

	def test_print_settings_without_letter_head(self):
		doc = self.submit_and_store(letter_head="_Test Stored Print")
		with self.change_settings("Print Settings", with_letterhead=0):
			self.assertIsNone(self.print(doc))

	def test_empty_settings_print_the_stored_pdf(self):
		doc = self.submit_and_store()
		self.assertTrue(self.print(doc, settings=""))

	def test_default_page_of_bulk_print_prints_the_stored_pdf(self):
		doc = self.submit_and_store()
		size = frappe.db.get_single_value("Print Settings", "pdf_page_size")
		self.assertTrue(self.print(doc, page_settings={"pdf_page_size": size}))

	def test_classic_builder_paper_size_is_not_reused_for_another_page_size(self):
		classic = self.make_format(
			"_Test Stored Print Classic A5",
			custom_format=0,
			format_data=json.dumps([{"fieldname": "some_fieldname"}]),
			paper_size="A5",
		)
		with self.change_settings("Print Settings", pdf_page_size="A4"):
			doc = self.submit_and_store()
			self.store(doc, stored_print=self.get_stored_print(doc, classic.name).name)
			self.assertIsNone(
				print_stored_pdf(doc.doctype, doc.name, classic.name, page_settings={"pdf_page_size": "A4"})
			)
			self.assertTrue(
				print_stored_pdf(doc.doctype, doc.name, classic.name, page_settings={"pdf_page_size": "A5"})
			)

	def test_password_encrypts_the_stored_pdf(self):
		doc = self.submit_and_store()
		self.assertTrue(PdfReader(BytesIO(self.print(doc, password="secret"))).is_encrypted)

	def test_reader_of_the_document_only_gets_the_file(self):
		doc = self.submit_and_store()
		with (
			patch("frappe.printing.doctype.stored_print.stored_print.validate_print_permission"),
			self.set_user("Guest"),
		):
			self.assertIsNone(self.print(doc))

	def test_file_that_is_not_downloadable_renders(self):
		doc = self.submit_and_store()
		with patch("frappe.core.doctype.file.file.File.is_downloadable", return_value=False):
			self.assertIsNone(self.print(doc))

	def test_guest_renders(self):
		doc = self.submit_and_store()
		with (
			patch("frappe.printing.doctype.stored_print.stored_print.validate_print_permission"),
			patch("frappe.core.doctype.file.file.File.is_downloadable", return_value=True),
			self.set_user("Guest"),
		):
			self.assertIsNone(self.print(doc))

	def test_user_without_print_permission_is_refused(self):
		doc = self.submit_and_store()
		with self.set_user("Guest"):
			self.assertRaises(frappe.PermissionError, self.print, doc)

	def test_system_manager_cannot_write_stored_prints(self):
		doc = self.submit_and_store()
		stored_print = frappe.get_doc("Stored Print", self.get_stored_print(doc).name)
		self.assertRaises(frappe.PermissionError, stored_print.save)
		self.assertRaises(frappe.PermissionError, frappe.copy_doc(stored_print).insert)

	def test_stored_print_is_not_deleted_on_its_own(self):
		doc = self.submit_and_store()
		with self.assertRaisesRegex(frappe.ValidationError, "belongs to its document"):
			frappe.delete_doc("Stored Print", self.get_stored_print(doc).name, ignore_permissions=True)

	def test_changed_file_renders(self):
		doc = self.submit_and_store()
		file = frappe.get_doc("File", self.get_stored_print(doc).file)
		file.save_file(content=self.make_pdf(3), overwrite=True)
		file.save()
		self.assertIsNone(self.print(doc))

	def test_moved_file_renders(self):
		doc, other = self.submit_and_store(), self.submit()[0]
		file = frappe.get_doc("File", self.get_stored_print(doc).file)
		file.update({"attached_to_name": other.name}).save()
		self.assertIsNone(self.print(doc))

	def test_deleted_file_renders(self):
		doc = self.submit_and_store()
		frappe.delete_doc("File", self.get_stored_print(doc).file)
		self.assertIsNone(self.print(doc))

	def test_missing_file_content_renders(self):
		doc = self.submit_and_store()
		with patch("frappe.core.doctype.file.file.File.get_content", side_effect=FileNotFoundError):
			self.assertIsNone(self.print(doc))

	def test_attach_pdf_keeps_the_stored_file(self):
		doc = self.submit_and_store()
		content = self.print(doc)
		for pages in (1, 2):
			self.rendered.return_value = self.make_pdf(pages)
			attach_pdf(doc.doctype, doc.name, self.print_format.name)
		self.assertEqual(self.print(doc), content)

	def test_stored_pdf_takes_no_attachment_slot(self):
		with patch.object(frappe.get_meta(DOCTYPE), "max_attachments", 1):
			doc = self.submit_and_store()
			attach_pdf(doc.doctype, doc.name, self.print_format.name)
			doc.update({"some_fieldname": "Changed"}).save()
			self.store(doc)
		self.assertTrue(self.get_stored_print(doc).file)

	def test_form_knows_the_stored_pdf(self):
		doc = self.submit_and_store()
		with patch.object(frappe.get_meta(DOCTYPE), "max_attachments", 1):
			get_docinfo(doc)
		self.assertTrue(frappe.response["docinfo"].attachments[0].is_stored_print)

	def test_attachments_leave_out_the_stored_pdf(self):
		doc = self.submit_and_store()
		attach_pdf(doc.doctype, doc.name, self.print_format.name)
		self.assertEqual(
			{file.name for file in get_attachments(doc.doctype, doc.name)},
			{file.name for file in self.get_files(doc)} - {self.get_stored_print(doc).file},
		)

	def test_amendment_gets_no_stored_pdf(self):
		doc = self.submit_and_store()
		doc.cancel()
		amendment = frappe.copy_doc(doc).update({"docstatus": 0, "amended_from": doc.name}).insert()
		self.assertFalse(self.get_files(amendment))

	def test_update_after_submit_stores_again(self):
		doc = self.submit_and_store()
		doc.some_fieldname = "Changed"
		jobs = self.get_jobs(doc.save)
		self.assertIsNone(self.print(doc))
		self.assertEqual(len(jobs), 1)

	def test_row_saved_on_its_own_stores_again(self):
		doc = self.submit_and_store(rows=[{"role": "System Manager"}])
		row = doc.rows[0]
		row.flags.ignore_validate_update_after_submit = True
		for change in ({"role": "All"}, {"idx": 2}):
			stored_print = self.get_stored_print(doc).name
			with self.subTest(change):
				row.update(change).save()
				self.assertNotEqual(self.get_stored_print(doc).name, stored_print)

	def test_update_without_a_change_keeps_the_stored_pdf(self):
		doc = self.submit_and_store()
		doc.save()
		self.assertTrue(self.print(doc))

	def test_update_drops_the_stored_pdf_of_a_disabled_format(self):
		doc = self.submit_and_store()
		self.edit_format(disabled=1)
		self.addCleanup(self.edit_format, disabled=0)
		doc.some_fieldname = "Changed"
		self.assertEqual(self.get_jobs(doc.save), [])
		self.assertFalse(self.get_stored_print(doc).file)

	def test_update_in_import_drops_the_stored_pdf(self):
		doc = self.submit_and_store()
		doc.some_fieldname = "Changed"
		with patch.dict(frappe.local.flags, {"in_import": True}):
			self.assertEqual(self.get_jobs(doc.save), [])
		self.assertFalse(self.get_stored_print(doc).file)

	def test_reordered_rows_store_again(self):
		doc = self.submit_and_store(rows=[{"role": "System Manager"}, {"role": "All"}])
		stored_print = self.get_stored_print(doc).name
		doc.rows[0].idx, doc.rows[1].idx = 2, 1
		doc.save()
		self.assertNotEqual(self.get_stored_print(doc).name, stored_print)

	def test_cancelled_document_keeps_its_file_and_renders(self):
		doc = self.submit_and_store()
		doc.cancel()
		self.assertIsNone(self.print(doc))
		self.assertTrue(frappe.db.exists("File", self.get_stored_print(doc).file))

	def test_renamed_document_renders(self):
		doc = self.submit_and_store()
		new_name = frappe.rename_doc(DOCTYPE, doc.name, f"{doc.name}-1", force=True)
		self.assertIsNone(print_stored_pdf(DOCTYPE, new_name, self.print_format.name))

	def test_document_renamed_back_renders(self):
		doc = self.submit_and_store()
		new_name = frappe.rename_doc(DOCTYPE, doc.name, f"{doc.name}-1", force=True)
		frappe.rename_doc(DOCTYPE, new_name, doc.name, force=True)
		self.assertIsNone(self.print(doc))

	def test_renamed_document_keeps_its_stored_files(self):
		doc = self.submit_and_store()
		file = self.get_stored_print(doc).file
		new_name = frappe.rename_doc(DOCTYPE, doc.name, f"{doc.name}-1", force=True)
		self.assertEqual(get_stored_files(DOCTYPE, new_name), [file])

	def test_unticked_format_keeps_its_stored_files(self):
		doc = self.submit_and_store()
		file = self.get_stored_print(doc).file
		self.edit_format(save_pdf_on_submit=0)
		self.addCleanup(self.edit_format, save_pdf_on_submit=1)
		self.assertEqual(get_stored_files(DOCTYPE, doc.name), [file])

	def test_merged_format_ends_its_stored_prints(self):
		print_format = self.make_format("_Test Stored Print Merged")
		doc, _jobs = self.submit()
		stored_print = self.get_stored_print(doc, print_format.name).name
		frappe.rename_doc("Print Format", print_format.name, self.print_format.name, force=True, merge=True)
		self.assertFalse(frappe.db.get_value("Stored Print", stored_print, "print_format"))

	def test_format_of_another_doctype_ends_its_stored_prints(self):
		doc = self.submit_and_store()
		self.edit_format(doc_type="ToDo", disabled=1)
		self.addCleanup(self.edit_format, doc_type=DOCTYPE, disabled=0)
		self.assertIsNone(self.get_stored_print(doc))

	def test_reused_name_renders(self):
		doc = self.submit_and_store()
		frappe.db.set_value(DOCTYPE, doc.name, "creation", frappe.utils.add_days(doc.creation, 1))
		self.assertIsNone(self.print(doc))

	def test_deleted_document_drops_its_stored_print(self):
		doc = self.submit_and_store()
		doc.cancel()
		frappe.delete_doc(DOCTYPE, doc.name, ignore_permissions=True)
		self.assertIsNone(self.get_stored_print(doc))

	def test_hooks_of_a_reprint_know_the_printed_document(self):
		doc = self.submit_and_store()
		printed = []

		def hook(**kwargs):
			printed.append(frappe.flags.printed_documents)

		with self.patch_hooks({"on_print_pdf": [hook]}):
			self.print(doc)
		self.assertEqual(printed, [((DOCTYPE, doc.name),)])

	def test_before_print_may_refuse_the_stored_pdf(self):
		doc = self.submit_and_store()
		with patch.object(Document, "before_print", create=True, side_effect=frappe.ValidationError):
			self.assertRaises(frappe.ValidationError, self.print, doc)

	def test_before_print_may_save_the_document(self):
		def save(print_settings):
			frappe.get_doc(DOCTYPE, doc.name).update({"some_fieldname": "Printed"}).save()

		doc = self.submit_and_store()
		with patch.object(Document, "before_print", create=True, side_effect=save):
			run_before_print(doc, frappe._dict())
		self.assertTrue(self.get_stored_print(doc).file)

	def test_print_hook_may_change_another_document(self):
		doc, other = self.submit_and_store(), self.submit_and_store()
		with printing_document(DOCTYPE, doc.name):
			other.update({"some_fieldname": "Changed"}).save()
		self.assertFalse(self.get_stored_print(other).file)

	def test_hooks_of_a_nested_print_may_change_the_document(self):
		doc, other = self.submit_and_store(), self.submit_and_store()
		with printing_document(DOCTYPE, doc.name), printing_document(DOCTYPE, other.name):
			doc.update({"some_fieldname": "Changed"}).save()
		self.assertTrue(self.get_stored_print(doc).file)

	def test_clock_moved_back_keeps_the_newest_stored_print(self):
		doc = self.submit_and_store()
		stored_print = self.get_stored_print(doc).name
		frappe.db.set_value("Stored Print", stored_print, "creation", frappe.utils.add_days(doc.creation, 1))
		doc.update({"some_fieldname": "Changed"}).save()
		self.assertNotEqual(self.get_stored_print(doc).name, stored_print)

	def test_reimported_unticked_format_ends_its_stored_prints(self):
		doc = self.submit_and_store()
		frappe.delete_doc("Print Format", self.print_format.name, for_reload=True)
		self.make_format(self.print_format.name, save_pdf_on_submit=0)
		self.addCleanup(self.edit_format, save_pdf_on_submit=1)
		self.assertIsNone(self.get_stored_print(doc))

	def test_unticked_format_ends_its_stored_prints(self):
		doc = self.submit_and_store()
		self.edit_format(save_pdf_on_submit=0)
		self.edit_format(save_pdf_on_submit=1)
		self.assertIsNone(self.get_stored_print(doc))

	def test_ticked_again_format_ends_its_stored_prints(self):
		doc = self.submit_and_store()
		frappe.db.set_value("Print Format", self.print_format.name, "save_pdf_on_submit", 0)
		self.edit_format(save_pdf_on_submit=1)
		self.assertIsNone(self.get_stored_print(doc))

	def test_deleted_format_ends_its_stored_prints(self):
		print_format = self.make_format("_Test Stored Print Deleted")
		doc, _jobs = self.submit()
		self.store(doc, stored_print=self.get_stored_print(doc, print_format.name).name)
		print_format.delete()
		self.assertIsNone(self.get_stored_print(doc, print_format.name))

	def test_full_page_print_button_opens_stored_pdf(self):
		from frappe.www.printview import get_context

		doc = self.submit_and_store()
		params = frappe._dict(doctype=DOCTYPE, name=doc.name, format=self.print_format.name)
		with patch.object(frappe.local, "form_dict", params):
			context = get_context({})
		self.assertTrue(context["print_from_pdf"])
		self.assertFalse(context["open_pdf"])

		params.trigger_print = 1
		with patch.object(frappe.local, "form_dict", params):
			context = get_context({})
		self.assertTrue(context["print_from_pdf"])
		self.assertTrue(context["open_pdf"])
