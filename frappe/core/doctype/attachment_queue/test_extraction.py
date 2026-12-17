# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import json
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.core.doctype.attachment_queue.attachment_queue import queued_file
from frappe.core.doctype.attachment_queue.extraction import (
	QUEUE_DOCTYPE,
	build_prompt,
	coerce,
	coerce_values,
	extracted_values,
	extraction_complete,
	field_schema,
	read_now,
	readable_error,
)
from frappe.core.doctype.attachment_queue.test_attachment_queue import minimal_pdf
from frappe.model import table_fields
from frappe.tests import IntegrationTestCase
from frappe.utils.file_manager import save_file

TARGET_DOCTYPE = "ToDo"
# a core DocType with child tables, since ToDo has none
TABLE_DOCTYPE = "Contact"


def set_target(test, **settings):
	"""Set `settings` on the target DocType for the length of `test`."""
	original = frappe.db.get_value("DocType", TARGET_DOCTYPE, list(settings), as_dict=True)
	frappe.db.set_value("DocType", TARGET_DOCTYPE, settings)
	frappe.clear_cache(doctype=TARGET_DOCTYPE)
	test.addCleanup(restore_target, original)


def restore_target(original):
	# A schema change inside a test commits, so putting this back has to commit too.
	# Rolling back first keeps that commit from carrying the test's own rows with it.
	frappe.db.rollback()
	frappe.db.set_value("DocType", TARGET_DOCTYPE, original)
	frappe.db.commit()  # nosemgrep
	frappe.clear_cache(doctype=TARGET_DOCTYPE)


def make_entry(**fields):
	return frappe.get_doc(
		{
			"doctype": QUEUE_DOCTYPE,
			"document_type": TARGET_DOCTYPE,
			"source_file": "/private/files/not-read.pdf",
			**fields,
		}
	).insert()


def make_user(first_name):
	return (
		frappe.get_doc(
			{"doctype": "User", "email": f"{uuid4().hex[:8]}@example.com", "first_name": first_name}
		)
		.insert()
		.name
	)


class TestFieldSchema(IntegrationTestCase):
	"""What the agent is told it may fill in."""

	def test_offers_the_fields_a_file_can_state_a_value_for(self):
		offered = {field["fieldname"]: field for field in field_schema(TARGET_DOCTYPE)}

		self.assertTrue(offered["description"]["required"])
		self.assertEqual(offered["priority"]["fieldtype"], "Select")
		self.assertEqual(offered["priority"]["options"], ["High", "Medium", "Low"])
		self.assertEqual(offered["allocated_to"]["links_to"], "User")

	def test_leaves_out_fields_no_file_can_fill(self):
		offered = {field["fieldname"] for field in field_schema(TARGET_DOCTYPE)}

		# a layout field holds no value, and these three are not the file's to state
		self.assertNotIn("description_section", offered)
		self.assertNotIn("assigned_by_full_name", offered)  # Read Only
		self.assertNotIn("assignment_rule", offered)  # read_only
		self.assertNotIn("color", offered)  # Color


class TestCoerceValues(IntegrationTestCase):
	"""The contract boundary: what the model sends, against what the DocType can hold."""

	def coerce(self, values):
		return coerce_values(TARGET_DOCTYPE, values)

	def test_keeps_a_value_each_field_can_hold(self):
		kept = self.coerce({"description": "Invoice 42", "priority": "High", "date": "2026-03-04"})

		self.assertEqual(kept, {"description": "Invoice 42", "priority": "High", "date": "2026-03-04"})

	def test_leaves_out_a_fieldname_the_doctype_does_not_have(self):
		self.assertEqual(self.coerce({"no_such_field": "x", "description": "kept"}), {"description": "kept"})

	def test_leaves_out_a_select_option_that_does_not_exist(self):
		self.assertEqual(self.coerce({"priority": "Extremely Urgent"}), {})

	def test_leaves_out_a_link_to_a_record_that_does_not_exist(self):
		self.assertEqual(self.coerce({"allocated_to": "nobody@example.com"}), {})

	def test_matches_a_link_by_the_title_the_file_states(self):
		"""A file names a record by what it is called, not by its ID."""
		title = f"Extraction {uuid4().hex[:8]}"
		user = make_user(title)

		self.assertEqual(self.coerce({"allocated_to": title}), {"allocated_to": user})

	def test_leaves_out_a_title_more_than_one_record_holds(self):
		title = f"Extraction {uuid4().hex[:8]}"
		make_user(title)
		make_user(title)

		self.assertEqual(self.coerce({"allocated_to": title}), {})

	def test_leaves_out_a_date_the_field_cannot_read(self):
		self.assertEqual(self.coerce({"date": "sometime next spring"}), {})

	def test_reads_a_date_the_model_wrote_in_the_users_format(self):
		for date_format, expected in (("dd-mm-yyyy", "2026-03-04"), ("mm-dd-yyyy", "2026-04-03")):
			with (
				self.subTest(date_format=date_format),
				patch(
					"frappe.core.doctype.attachment_queue.extraction.get_user_date_format",
					return_value=date_format,
				),
			):
				self.assertEqual(self.coerce({"date": "04-03-2026"})["date"], expected)

	def test_reads_a_date_that_starts_with_its_year_year_first(self):
		with patch(
			"frappe.core.doctype.attachment_queue.extraction.get_user_date_format",
			return_value="dd-mm-yyyy",
		):
			for value in ("2026/03/04", "2026-03-04T00:00:00"):
				with self.subTest(value=value):
					self.assertEqual(self.coerce({"date": value})["date"], "2026-03-04")

	def test_leaves_out_a_field_the_file_left_blank(self):
		self.assertEqual(self.coerce({"description": "   ", "priority": None}), {})

	def test_leaves_out_a_read_only_field_the_model_offered_anyway(self):
		self.assertEqual(self.coerce({"assignment_rule": "anything"}), {})


class TestChildTables(IntegrationTestCase):
	"""Rows of a child table, read against the child DocType's own fields."""

	def coerce(self, values):
		return coerce_values(TABLE_DOCTYPE, values)

	def test_offers_a_table_with_the_fields_of_its_rows(self):
		offered = {field["fieldname"]: field for field in field_schema(TABLE_DOCTYPE)}
		rows = {field["fieldname"]: field for field in offered["email_ids"]["rows"]}

		self.assertEqual(offered["email_ids"]["fieldtype"], "Table")
		self.assertTrue(rows["email_id"]["required"])
		self.assertEqual(rows["is_primary"]["fieldtype"], "Check")
		# rows are offered one level deep: a form does not edit tables inside them
		for table in offered.values():
			for field in table.get("rows", []):
				self.assertNotIn(field["fieldtype"], table_fields)

	def test_keeps_each_row_coerced_to_its_fields(self):
		kept = self.coerce(
			{
				"email_ids": [
					{"email_id": "billing@example.com", "is_primary": "Yes"},
					{"email_id": "sales@example.com"},
				]
			}
		)

		self.assertEqual(
			kept["email_ids"],
			[{"email_id": "billing@example.com", "is_primary": 1}, {"email_id": "sales@example.com"}],
		)

	def test_leaves_out_what_a_row_cannot_hold(self):
		kept = self.coerce(
			{
				"email_ids": [
					{"email_id": "billing@example.com", "no_such_field": "x"},
					{"is_primary": "probably"},
				]
			}
		)

		# the second row held nothing the child DocType could take, so it is not added
		self.assertEqual(kept["email_ids"], [{"email_id": "billing@example.com"}])

	def test_leaves_out_a_table_that_is_not_a_list_of_rows(self):
		kept = self.coerce({"email_ids": "billing@example.com", "first_name": "Jane"})

		self.assertEqual(kept, {"first_name": "Jane"})

	def test_leaves_out_a_row_that_is_not_keyed_by_fieldname(self):
		self.assertEqual(self.coerce({"email_ids": ["billing@example.com"]}), {})

	def test_leaves_out_a_table_the_file_left_empty(self):
		self.assertEqual(self.coerce({"email_ids": []}), {})


class TestCoerce(IntegrationTestCase):
	"""Fieldtypes ToDo has none of, against a field that is only its type here."""

	def coerce(self, fieldtype, value, **df):
		return coerce(frappe._dict(fieldtype=fieldtype, **df), value)

	def test_reads_an_amount_written_with_separators(self):
		self.assertEqual(self.coerce("Currency", "1,234.50"), 1234.50)
		self.assertEqual(self.coerce("Currency", 980), 980.0)
		self.assertEqual(self.coerce("Int", "42"), 42)

	def test_turns_away_an_amount_that_is_not_a_number(self):
		# read as zero, this would show on the form as an amount the file never stated
		self.assertIsNone(self.coerce("Currency", "see attached"))
		self.assertIsNone(self.coerce("Float", "N/A"))
		self.assertIsNone(self.coerce("Int", True))

	def test_reads_a_check_either_way_round(self):
		self.assertEqual(self.coerce("Check", "Yes"), 1)
		self.assertEqual(self.coerce("Check", "no"), 0)
		self.assertIsNone(self.coerce("Check", "probably"))

	def test_reads_a_datetime_and_a_time(self):
		self.assertEqual(self.coerce("Datetime", "2026-03-04 09:30:00"), "2026-03-04 09:30:00")
		self.assertEqual(self.coerce("Time", "09:30:00"), "09:30:00")
		self.assertIsNone(self.coerce("Datetime", "whenever"))


class TestReadableError(IntegrationTestCase):
	"""What the person filling in the document is shown when the file could not be read."""

	def test_pulls_the_service_message_out_of_the_wrappers(self):
		raw = (
			"ProviderError: anthropic invalid request error (HTTP 400): "
			"litellm.BadRequestError: AnthropicException - "
			'b\'{"type":"error","error":{"type":"invalid_request_error","message":'
			'"Your credit balance is too low to access the Anthropic API."},'
			'"request_id":"req_011Cgf"}\''
		)

		self.assertEqual(readable_error(raw), "Your credit balance is too low to access the Anthropic API.")

	def test_says_so_when_there_is_no_reason(self):
		for empty in (None, "", "   "):
			self.assertEqual(readable_error(empty), "Flow did not say why.")


def complete_todo(values):
	return {"doctype": TARGET_DOCTYPE, "description": values["text"], "status": "Open"}


class TestExtractionHook(IntegrationTestCase):
	"""An app that owns a DocType can say what to read off a file for it, and complete it."""

	SKILL = "frappe/print-formats"

	def hook(self):
		# the shape frappe.get_hooks gives a dict hook: each value listed, one entry per app
		return self.patch_hooks(
			{
				"flow_extraction": {
					TARGET_DOCTYPE: {
						"skill": [self.SKILL],
						"complete": [f"{__name__}.complete_todo"],
					}
				}
			}
		)

	def test_the_app_completes_the_document(self):
		with self.hook():
			self.assertEqual(
				extracted_values(TARGET_DOCTYPE, {"text": "Invoice 42"}),
				{"doctype": TARGET_DOCTYPE, "description": "Invoice 42", "status": "Open"},
			)

	def test_the_skill_replaces_the_field_list(self):
		with self.hook():
			prompt = build_prompt(frappe._dict(document_type=TARGET_DOCTYPE))

		self.assertIn(frappe.db.get_value("Flow Skill", self.SKILL, "instructions"), prompt)
		self.assertNotIn("Fields you may report", prompt)

	def test_a_doctype_no_app_hooks_keeps_what_its_fields_hold(self):
		self.assertEqual(
			extracted_values(TARGET_DOCTYPE, {"description": "Invoice 42", "no_such_field": "x"}),
			{"description": "Invoice 42"},
		)


class TestQueueOnUpload(IntegrationTestCase):
	"""An upload is read in the background when its DocType asks for it."""

	def setUp(self):
		set_target(self, enable_upload_first_workflow=1, enable_flow_extraction=1)
		# the worker is never reached: these tests are about which entries are offered to it
		self.enqueue = self.enterContext(patch("frappe.enqueue"))

	def test_an_uploaded_entry_keeps_its_file_for_the_worker(self):
		with self.set_user("test@example.com"):
			unique = uuid4().hex[:8]
			file_doc = save_file(f"{unique}.pdf", minimal_pdf(unique), None, None, is_private=1)
			entry = make_entry(source_file=file_doc.file_url)

			self.assertEqual(queued_file(entry), file_doc.name)
			self.enqueue.assert_called_once()

	def test_reads_nothing_when_the_doctype_does_not_ask_for_it(self):
		frappe.db.set_value("DocType", TARGET_DOCTYPE, "enable_flow_extraction", 0)
		frappe.clear_cache(doctype=TARGET_DOCTYPE)

		make_entry()
		self.enqueue.assert_not_called()


class TestReadNow(IntegrationTestCase):
	"""Reading a file the review opens, whatever happened to it before."""

	def setUp(self):
		set_target(self, enable_upload_first_workflow=1, enable_flow_extraction=0)
		# Extraction is off while the entry is uploaded, the same as an entry uploaded before
		# its DocType asked for extraction.
		self.entry = make_entry()
		frappe.db.set_value("DocType", TARGET_DOCTYPE, "enable_flow_extraction", 1)
		frappe.clear_cache(doctype=TARGET_DOCTYPE)
		self.enqueue = self.enterContext(patch("frappe.enqueue"))
		self.enterContext(self.set_user("test@example.com"))

	def test_reads_an_entry_that_was_never_offered_to_flow(self):
		self.assertEqual(read_now(self.entry.name), "Started")
		self.enqueue.assert_called_once()

	def test_reads_an_entry_whose_read_failed(self):
		self.entry.db_set("extraction_error", "no credit", update_modified=False)

		self.assertEqual(read_now(self.entry.name), "Started")
		self.entry.reload()

		self.assertIsNone(self.entry.extraction_error)
		self.enqueue.assert_called_once()

	def test_leaves_an_entry_that_is_already_read(self):
		self.entry.db_set("extracted_values", json.dumps({"description": "Invoice 42"}))

		self.assertEqual(read_now(self.entry.name), "Completed")
		self.enqueue.assert_not_called()

	def test_leaves_an_entry_that_is_being_read(self):
		with patch("frappe.core.doctype.attachment_queue.extraction.is_job_enqueued", return_value=True):
			self.assertEqual(read_now(self.entry.name), "Started")
		self.enqueue.assert_not_called()

	def test_reads_nothing_when_the_doctype_does_not_ask_for_it(self):
		frappe.db.set_value("DocType", TARGET_DOCTYPE, "enable_flow_extraction", 0)
		frappe.clear_cache(doctype=TARGET_DOCTYPE)

		self.assertEqual(read_now(self.entry.name), "")
		self.enqueue.assert_not_called()


class TestExtractionComplete(IntegrationTestCase):
	"""A finished run either leaves its values on the entry or says why it has none."""

	def setUp(self):
		set_target(self, enable_upload_first_workflow=1)

		# Extraction stays off, so inserting the entry does not queue a worker: these tests
		# are about what the run's outcome does to the entry, not about reading a file.
		self.entry = make_entry()

	def run_for(self, status, error=None):
		return frappe._dict(
			reference_doctype=QUEUE_DOCTYPE,
			reference_name=self.entry.name,
			status=status,
			error=error,
		)

	def test_a_run_that_reported_values_leaves_no_error(self):
		self.entry.db_set("extracted_values", json.dumps({"description": "Invoice 42"}))

		extraction_complete(self.run_for("Completed"))
		self.entry.reload()

		self.assertEqual(json.loads(self.entry.extracted_values), {"description": "Invoice 42"})
		self.assertIsNone(self.entry.extraction_error)

	def test_a_run_that_reported_nothing_fails_the_entry(self):
		extraction_complete(self.run_for("Completed"))
		self.entry.reload()

		self.assertIn("did not report", self.entry.extraction_error)

	def test_a_failed_run_carries_its_error_to_the_entry(self):
		self.entry.db_set("extracted_values", json.dumps({"description": "Invoice 42"}))

		extraction_complete(self.run_for("Failed", error="the model is unreachable"))
		self.entry.reload()

		self.assertEqual(self.entry.extraction_error, "the model is unreachable")
		self.assertIsNone(self.entry.extracted_values)

	def test_a_run_for_anything_else_is_not_an_extraction(self):
		extraction_complete(frappe._dict(reference_doctype="ToDo", reference_name="x", status="Completed"))
		self.entry.reload()

		self.assertIsNone(self.entry.extraction_error)
