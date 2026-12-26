# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import json
import os
import shutil
import unittest
from unittest.mock import patch
from urllib.parse import parse_qsl

import frappe
from frappe.core.doctype.doctype.doctype import clear_permissions_cache
from frappe.core.doctype.user.test_user import test_user
from frappe.custom.doctype.custom_field.custom_field import create_custom_field
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.desk.form.linked_with import delete_all_linked_docs, get_linked_docs_to_delete
from frappe.desk.form.load import run_onload
from frappe.modules import get_doc_path, get_module_path
from frappe.modules.export_file import strip_default_fields
from frappe.modules.import_file import import_doc
from frappe.permissions import add_permission, add_user_permission, reset_perms
from frappe.tests import IntegrationTestCase
from frappe.tests.test_query_builder import db_type_is, run_only_if
from frappe.utils import add_to_date, cint, get_table_name, get_user_by_email, set_request
from frappe.website.doctype.web_form.web_form import (
	accept,
	check_preview,
	delete,
	delete_multiple,
	get_form_data,
	get_link_options,
	get_table_multiselect_fields,
	get_web_form_list,
	process_link_field,
)
from frappe.website.serve import get_response_content

EXTRA_TEST_RECORD_DEPENDENCIES = ["Web Form"]


class TestWebForm(IntegrationTestCase):
	def setUp(self):
		frappe.conf.disable_website_cache = True

	def tearDown(self):
		frappe.conf.disable_website_cache = False
		frappe.local.request = None
		frappe.set_user("Administrator")

	def make_temp_web_form(self, **kwargs):
		"""A throwaway Web Form on Event, so field tweaks don't leak into other tests."""
		fields = kwargs.pop("web_form_fields", None) or [
			{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
			{"fieldname": "description", "fieldtype": "Text", "label": "Description"},
		]
		web_form = frappe.get_doc(
			{
				"doctype": "Web Form",
				"title": "_Test Validation Web Form",
				"route": "test-validation-web-form",
				"doc_type": "Event",
				"module": "Website",
				"published": 1,
				"login_required": 1,
				"allow_multiple": 1,
				"web_form_fields": fields,
				**kwargs,
			}
		).insert(ignore_permissions=True)

		self.addCleanup(frappe.delete_doc, "Web Form", web_form.name, force=True, ignore_permissions=True)
		return web_form

	def test_empty_introduction_text_is_saved_as_empty(self):
		cases = {
			'<div class="ql-editor read-mode"><p><br></p></div>': "",
			"<p>&nbsp;&nbsp;</p>": "",
			"<h2><br></h2><ul><li><strong><em><u></u></em></strong></li></ul>": "",
			"<p>Fill this in</p>": "<p>Fill this in</p>",
			'<p><img src="/files/banner.png"></p>': '<p><img src="/files/banner.png"></p>',
			'<iframe class="ql-video" src="https://example.com/v"></iframe>': '<iframe class="ql-video" src="https://example.com/v"></iframe>',
		}
		web_form = self.make_temp_web_form()
		for text, expected in cases.items():
			web_form.introduction_text = text
			web_form.save(ignore_permissions=True)
			self.assertEqual(web_form.introduction_text, expected)

	def test_patch_clears_empty_introduction_text(self):
		from frappe.patches.v17_0.clear_empty_web_form_introduction_text import execute

		empty = self.make_temp_web_form(route="test-empty-intro")
		filled = self.make_temp_web_form(title="_Test Filled Intro Web Form", route="test-filled-intro")
		frappe.db.set_value("Web Form", empty.name, "introduction_text", "<h2>&nbsp;</h2>")
		video = self.make_temp_web_form(title="_Test Video Intro Web Form", route="test-video-intro")
		video_html = '<iframe class="ql-video" src="https://example.com/v"></iframe>'
		frappe.db.set_value("Web Form", filled.name, "introduction_text", "<p>Hi</p>")
		frappe.db.set_value("Web Form", video.name, "introduction_text", video_html)

		execute()

		self.assertEqual(frappe.db.get_value("Web Form", empty.name, "introduction_text"), "")
		self.assertEqual(frappe.db.get_value("Web Form", filled.name, "introduction_text"), "<p>Hi</p>")
		self.assertEqual(frappe.db.get_value("Web Form", video.name, "introduction_text"), video_html)

	def test_web_form_mandatory_is_enforced_on_server(self):
		"""A field mandatory only on the Web Form must not pass just because the
		browser was skipped."""
		frappe.set_user("Administrator")

		# `description` is optional on Event, mandatory only on this Web Form
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{"fieldname": "description", "fieldtype": "Text", "label": "Description", "reqd": 1},
			]
		)

		doc = {
			"doctype": "Event",
			"subject": "_Test Event Without Description",
			"starts_on": "2014-09-09",
		}

		self.assertRaises(frappe.ValidationError, accept, web_form=web_form.name, data=json.dumps(doc))
		self.assertFalse(frappe.db.exists("Event", {"subject": "_Test Event Without Description"}))

	def test_page_without_visible_fields_is_reported_not_blocked(self):
		"""The portal skips such a page, so warn the author but still save the form."""
		frappe.clear_messages()
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title"},
				{"fieldname": "details", "fieldtype": "Page Break", "label": "Details"},
				{"fieldname": "", "fieldtype": "Section Break"},
				{"fieldname": "description", "fieldtype": "Text", "label": "Description", "hidden": 1},
			]
		)
		self.assertTrue(web_form.name, "the empty page must not block the save")

		messages = frappe.get_message_log()
		self.assertEqual(len(messages), 1)
		# the label is what tells the author which page to fix, so pin that and not the sentence
		self.assertIn("Details", messages[0]["message"])
		self.assertEqual(messages[0]["title"], "Empty Page")

	def test_page_with_visible_fields_is_not_reported(self):
		"""Only an empty page is reported, or the warning becomes noise on every save."""
		frappe.clear_messages()
		self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title"},
				{"fieldname": "details", "fieldtype": "Page Break", "label": "Details"},
				{"fieldname": "description", "fieldtype": "Text", "label": "Description"},
			]
		)
		self.assertEqual(frappe.get_message_log(), [])

	def test_first_page_may_be_empty(self):
		"""The portal always shows the first page, so only later pages are checked."""
		frappe.clear_messages()
		self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "", "fieldtype": "Page Break", "label": "Details"},
				{"fieldname": "", "fieldtype": "Page Break", "label": "More"},
				{"fieldname": "description", "fieldtype": "Text", "label": "Description"},
			]
		)
		self.assertEqual(frappe.get_message_log(), [])

	def test_page_break_in_row_one_is_not_counted_as_a_page(self):
		"""It names page 1, so the unnamed empty page after it is still page 2."""
		frappe.clear_messages()
		self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "", "fieldtype": "Page Break", "label": "Details"},
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title"},
				{"fieldname": "", "fieldtype": "Page Break"},
			]
		)
		messages = frappe.get_message_log()
		self.assertEqual(len(messages), 1)
		self.assertIn("Page 2", messages[0]["message"])

	def test_web_form_data_field_options_are_enforced_on_server(self):
		"""Email/Phone/URL set on a Web Form Field is not on the DocType, so the
		document's own check never sees it."""
		frappe.set_user("Administrator")

		# Event.subject carries no data field options; the Web Form types it as an Email
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{
					"fieldname": "subject",
					"fieldtype": "Data",
					"label": "Title",
					"reqd": 1,
					"options": "Email",
				}
			]
		)

		doc = {
			"doctype": "Event",
			"subject": "definitely not an email",
			"starts_on": "2014-09-09",
		}

		self.assertRaises(
			frappe.InvalidEmailAddressError, accept, web_form=web_form.name, data=json.dumps(doc)
		)

		accept(
			web_form=web_form.name,
			data=json.dumps({**doc, "subject": "someone@example.com"}),
		)
		self.assertTrue(frappe.db.exists("Event", {"subject": "someone@example.com"}))

	def test_web_form_url_field_rejects_script_schemes(self):
		frappe.set_user("Administrator")

		# Event.subject carries no data field options; the Web Form types it as a URL
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1, "options": "URL"}
			]
		)
		doc = {"doctype": "Event", "subject": "javascript:alert(1)", "starts_on": "2014-09-09"}

		self.assertRaises(frappe.ValidationError, accept, web_form=web_form.name, data=json.dumps(doc))

		accept(web_form=web_form.name, data=json.dumps({**doc, "subject": "https://example.com/x"}))
		self.assertTrue(frappe.db.exists("Event", {"subject": "https://example.com/x"}))

	def test_web_form_phone_fieldtype_is_enforced_on_server(self):
		"""`Phone` as a Web Form fieldtype is invisible to Meta.get_phone_fields(), which
		only sees the DocType's own fields."""
		frappe.set_user("Administrator")

		# Event.location is a plain Data field; the Web Form types it as a phone number
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{"fieldname": "location", "fieldtype": "Phone", "label": "Phone"},
			]
		)

		doc = {
			"doctype": "Event",
			"subject": "_Test Event Bad Phone",
			"starts_on": "2014-09-09",
			"location": "definitely not a phone!!",
		}

		self.assertRaises(
			frappe.InvalidPhoneNumberError, accept, web_form=web_form.name, data=json.dumps(doc)
		)

		# same check a `Phone` field on the DocType would get: a country code is required
		self.assertRaises(
			frappe.InvalidPhoneNumberError,
			accept,
			web_form=web_form.name,
			data=json.dumps({**doc, "location": "9876543210"}),
		)

		accept(web_form=web_form.name, data=json.dumps({**doc, "location": "+91-9876543210"}))
		self.assertTrue(frappe.db.exists("Event", {"subject": "_Test Event Bad Phone"}))

	def test_guest_cannot_skip_web_form_validation(self):
		"""The reported case: an unauthenticated submission got a success page."""
		web_form = self.make_temp_web_form(
			login_required=0,
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{"fieldname": "description", "fieldtype": "Text", "label": "Description", "reqd": 1},
			],
		)

		frappe.set_user("Guest")

		doc = {
			"doctype": "Event",
			"subject": "_Test Guest Event Without Description",
			"starts_on": "2014-09-09",
		}

		self.assertRaises(frappe.ValidationError, accept, web_form=web_form.name, data=json.dumps(doc))
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("Event", {"subject": "_Test Guest Event Without Description"}))

	def test_allow_incomplete_still_skips_mandatory(self):
		frappe.set_user("Administrator")

		web_form = self.make_temp_web_form(
			allow_incomplete=1,
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{"fieldname": "description", "fieldtype": "Text", "label": "Description", "reqd": 1},
			],
		)

		accept(
			web_form=web_form.name,
			data=json.dumps(
				{"doctype": "Event", "subject": "_Test Incomplete Event", "starts_on": "2014-09-09"}
			),
		)
		self.assertTrue(frappe.db.exists("Event", {"subject": "_Test Incomplete Event"}))

	def test_mandatory_check_skips_fields_awaiting_upload(self):
		"""An attach field is emptied while its file is written, so it must not read
		as a missing mandatory value."""
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{"fieldname": "description", "fieldtype": "Text", "label": "Description", "reqd": 1},
			]
		)

		doc = frappe.new_doc("Event")
		doc.subject = "_Test Event Awaiting Upload"

		self.assertRaises(frappe.ValidationError, web_form.validate_mandatory, doc)
		# no exception once the field is declared as pending
		web_form.validate_mandatory(doc, uploaded_fields={"description"})

	def test_accept(self):
		frappe.set_user("Administrator")

		doc = {
			"doctype": "Event",
			"subject": "_Test Event Web Form",
			"description": "_Test Event Description",
			"starts_on": "2014-09-09",
		}

		accept(web_form="manage-events", data=json.dumps(doc))

		self.event_name = frappe.db.get_value("Event", {"subject": "_Test Event Web Form"})
		self.assertTrue(self.event_name)

	def test_guest_payload_survives_form_dict_sanitisation(self):
		"""A guest's arguments reach `form_dict` as JSON, and every string in it is
		sanitized before the method runs. A Text Editor value carries a quoted
		attribute, so sanitizing the serialized payload rewrote that quote as
		`&quot;` and `data` stopped parsing."""
		web_form = self.make_temp_web_form(
			login_required=0,
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{"fieldname": "description", "fieldtype": "Text Editor", "label": "Description"},
			],
		)
		subject = "_Test Event Sanitised Payload"
		description = '<div class="ql-editor read-mode"><p>Hi</p></div>'
		data = json.dumps(
			{
				"doctype": "Event",
				"subject": subject,
				"description": description,
				"starts_on": "2014-09-09",
			}
		)

		frappe.set_user("Guest")
		self.addCleanup(setattr, frappe.local, "form_dict", frappe._dict())
		frappe.local.form_dict = frappe._dict(web_form=web_form.name, data=data)

		frappe.is_whitelisted(accept)
		self.assertEqual(frappe.form_dict.data, data)

		event = accept(web_form=web_form.name, data=frappe.form_dict.data)
		self.addCleanup(frappe.delete_doc, "Event", event.name, force=True, ignore_permissions=True)
		self.assertIn("ql-editor", event.description)

		# markup in the same payload is still sanitized
		frappe.local.form_dict = frappe._dict(
			web_form=web_form.name,
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": subject,
					"description": "<script>alert(1)</script>",
					"starts_on": "2014-09-09",
				}
			),
		)
		frappe.is_whitelisted(accept)
		self.assertNotIn("<script>", frappe.form_dict.data)

	def test_accept_and_delete_multiple_accept_native_payloads(self):
		frappe.set_user("Administrator")

		# accept with a native dict instead of a JSON string (frappe.parse_json passthrough)
		accept(
			web_form="manage-events",
			data={
				"doctype": "Event",
				"subject": "_Test Event Web Form Native",
				"description": "_Test Event Description",
				"starts_on": "2014-09-09",
			},
		)
		event_name = frappe.db.get_value("Event", {"subject": "_Test Event Web Form Native"})
		self.assertTrue(event_name)

		web_form = frappe.get_doc("Web Form", "manage-events")
		web_form.allow_delete = 1
		web_form.save(ignore_permissions=True)

		# delete_multiple with a native list of docnames
		delete_multiple("manage-events", [event_name])
		self.assertFalse(frappe.db.exists("Event", event_name))

	def test_anonymous_form_attaches_users_private_file(self):
		web_form = self.make_temp_web_form(
			doc_type="Contact",
			login_required=0,
			anonymous=1,
			web_form_fields=[
				{"fieldname": "first_name", "fieldtype": "Data", "label": "First Name"},
				{"fieldname": "image", "fieldtype": "Attach Image", "label": "Image"},
			],
		)

		frappe.set_user("test@example.com")
		file = frappe.get_doc(
			doctype="File", file_name="restricted.png", content="restricted", is_private=1
		).insert(ignore_permissions=True)

		doc = accept(
			web_form=web_form.name,
			data={"doctype": "Contact", "first_name": "_Test Contact", "image": file.file_url},
		)

		file.reload()
		self.assertEqual(
			(file.attached_to_doctype, file.attached_to_name, file.attached_to_field, file.owner),
			("Contact", doc.name, "image", "Guest"),
		)

	def test_edit(self):
		self.test_accept()

		doc = {
			"doctype": "Event",
			"subject": "_Test Event Web Form",
			"description": "_Test Event Description 1",
			"starts_on": "2014-09-09",
			"name": self.event_name,
		}

		self.assertNotEqual(
			frappe.db.get_value("Event", self.event_name, "description"), doc.get("description")
		)

		accept("manage-events", json.dumps(doc))

		self.assertEqual(frappe.db.get_value("Event", self.event_name, "description"), doc.get("description"))

	def test_webform_render(self):
		set_request(method="GET", path="manage-events/new")
		content = get_response_content("manage-events/new")
		self.assertIn('<h1 class="ellipsis">New Manage Events</h1>', content)
		self.assertIn('data-doctype="Web Form"', content)
		self.assertIn('data-path="manage-events/new"', content)
		self.assertIn('source-type="Generator"', content)

	def test_unpublished_web_form_renders_only_as_preview_for_editors(self):
		from frappe.website.doctype.web_form.web_form import get_published_web_forms

		frappe.db.set_value("Web Form", "manage-events", "published", 0)
		get_published_web_forms.clear_cache()
		self.addCleanup(get_published_web_forms.clear_cache)
		self.addCleanup(frappe.db.set_value, "Web Form", "manage-events", "published", 1)
		page_marker = 'data-doctype="Web Form"'

		def render(query_string=""):
			frappe.local.form_dict = frappe._dict(parse_qsl(query_string))
			set_request(method="GET", path="manage-events/new", query_string=query_string)
			return get_response_content("manage-events/new")

		with test_user(roles=["Website Manager"]) as editor, self.set_user(editor.name):
			self.assertIn(page_marker, render("preview=1"))
			self.assertNotIn(page_marker, render())
			# the page must not load where in_preview() is off and Submit would save
			self.assertNotIn(page_marker, render("preview=0"))
			self.assertNotIn(page_marker, render("preview=true"))

		with test_user(roles=["Blogger"]) as visitor, self.set_user(visitor.name):
			self.assertNotIn(page_marker, render("preview=1"))

		with self.set_user("Guest"):
			self.assertNotIn(page_marker, render("preview=1"))

	def test_unpublished_web_form_saves_nothing_and_reads_only_for_editors(self):
		frappe.db.set_value("Web Form", "manage-events", "published", 0)
		self.addCleanup(frappe.db.set_value, "Web Form", "manage-events", "published", 1)
		frappe.clear_document_cache("Web Form", "manage-events")
		doc = {"doctype": "Event", "subject": "_Test Unpublished Submit", "starts_on": "2014-09-09"}
		event = frappe.get_doc({"doctype": "Event", "subject": "_Test Unpublished Delete"}).insert()

		def read_form():
			return get_form_data(doctype="Event", web_form_name="manage-events")

		with test_user(roles=["Blogger"]) as user, self.set_user(user.name):
			self.assertRaises(frappe.PermissionError, read_form)
			with self.assertRaises(frappe.PermissionError):
				accept(web_form="manage-events", data=json.dumps(doc))

		with test_user(roles=["Website Manager"]) as user, self.set_user(user.name):
			self.assertTrue(read_form())
			with self.assertRaises(frappe.PermissionError):
				accept(web_form="manage-events", data=json.dumps(doc))
			with self.assertRaises(frappe.PermissionError):
				delete("manage-events", event.name)
			with self.assertRaises(frappe.PermissionError):
				delete_multiple("manage-events", json.dumps([event.name]))

		self.assertFalse(frappe.db.exists("Event", {"subject": doc["subject"]}))
		self.assertTrue(frappe.db.exists("Event", event.name))

	def test_preview_submit_runs_checks_but_saves_nothing(self):
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{"fieldname": "starts_on", "fieldtype": "Datetime", "label": "Starts On"},
				{"fieldname": "ends_on", "fieldtype": "Datetime", "label": "Ends On"},
			]
		)
		doc = {"doctype": "Event", "subject": "_Test Preview Submit", "starts_on": "2014-09-09 10:00:00"}

		with test_user(roles=["Website Manager"]) as editor, self.set_user(editor.name):
			self.assertEqual(check_preview(web_form=web_form.name, data=json.dumps(doc)), {})
			self.assertFalse(frappe.db.exists("Event", {"subject": doc["subject"]}))

			# Event.validate rejects an end before the start
			with self.assertRaises(frappe.ValidationError):
				check_preview(
					web_form=web_form.name, data=json.dumps({**doc, "ends_on": "2014-09-08 10:00:00"})
				)

	def test_preview_checks_table_rows_and_edits(self):
		web_form = self.make_temp_web_form(
			allow_edit=1,
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{
					"fieldname": "event_participants",
					"fieldtype": "Table",
					"label": "Participants",
					"options": "Event Participants",
				},
			],
		)

		with test_user(roles=["Website Manager"]) as editor, self.set_user(editor.name):
			row = {"reference_doctype": "User", "reference_docname": editor.name}
			doc = {"doctype": "Event", "subject": "_Test Preview Rows", "event_participants": [row]}
			check_preview(web_form=web_form.name, data=json.dumps(doc))
			self.assertFalse(frappe.db.exists("Event", {"subject": doc["subject"]}))

			with self.assertRaises(frappe.ValidationError):
				bad_row = {**row, "attending": "Not An Option"}
				check_preview(
					web_form=web_form.name, data=json.dumps({**doc, "event_participants": [bad_row]})
				)

			event = frappe.get_doc({"doctype": "Event", "subject": "_Test Preview Edit"}).insert()
			edit = {"doctype": "Event", "name": event.name, "subject": "_Test Preview Edited"}
			check_preview(web_form=web_form.name, data=json.dumps(edit))
			self.assertEqual(frappe.db.get_value("Event", event.name, "subject"), "_Test Preview Edit")

	def test_preview_accepts_a_picked_file_sent_without_its_contents(self):
		web_form = self.make_temp_web_form(
			doc_type="Contact",
			web_form_fields=[
				{"fieldname": "first_name", "fieldtype": "Data", "label": "First Name", "reqd": 1},
				{"fieldname": "image", "fieldtype": "Attach Image", "label": "Image", "reqd": 1},
			],
		)
		# the preview page sends only this marker for a picked file
		doc = {
			"doctype": "Contact",
			"first_name": "_Test Preview File",
			"image": "a.png,data:image/png;base64,",
		}

		with test_user(roles=["Website Manager"]) as editor, self.set_user(editor.name):
			files = frappe.db.count("File")
			self.assertEqual(check_preview(web_form=web_form.name, data=json.dumps(doc)), {})
			self.assertFalse(frappe.db.exists("Contact", {"first_name": doc["first_name"]}))
			self.assertEqual(frappe.db.count("File"), files)

	def test_preview_check_needs_write_access_to_the_web_form(self):
		web_form = self.make_temp_web_form()
		doc = {"doctype": "Event", "subject": "_Test Preview Not Allowed"}

		with test_user(roles=["Blogger"]) as visitor, self.set_user(visitor.name):
			with self.assertRaises(frappe.PermissionError):
				check_preview(web_form=web_form.name, data=json.dumps(doc))

	def test_preview_keeps_the_preview_flag_in_redirects_and_links(self):
		def render():
			set_request(method="GET", path="manage-events/new", query_string="preview=1")
			frappe.local.form_dict = frappe._dict(preview=1)
			return get_response_content("manage-events/new")

		with test_user(roles=["Website Manager"]) as editor, self.set_user(editor.name):
			frappe.local.form_dict = frappe._dict(preview=1)
			frappe.local.path = "manage-events"
			with self.assertRaises(frappe.Redirect):
				frappe.get_doc("Web Form", "manage-events").get_context(frappe._dict())
			self.assertIn("preview=1", frappe.flags.redirect_location)

			content = render()
			self.assertIn('"in_preview": true', content)
			self.assertIn('"request_query": "?preview=1"', content)

		with test_user(roles=["Blogger"]) as visitor, self.set_user(visitor.name):
			self.assertIn('"in_preview": false', render())

	def test_preview_of_a_key_required_form_needs_no_key(self):
		self.set_web_form_settings(key_required=1, login_required=0)
		doc = {"doctype": "Event", "subject": "_Test Preview No Key", "starts_on": "2026-05-10"}
		page_marker = 'data-doctype="Web Form"'

		def render(query_string):
			frappe.local.form_dict = frappe._dict(parse_qsl(query_string))
			set_request(method="GET", path="manage-events/new", query_string=query_string)
			return get_response_content("manage-events/new")

		with test_user(roles=["Website Manager"]) as editor, self.set_user(editor.name):
			frappe.local.form_dict = frappe._dict(preview=1)
			with self.assertRaises(frappe.PermissionError):
				accept(web_form="manage-events", data=json.dumps(doc))
			self.assertEqual(check_preview(web_form="manage-events", data=json.dumps(doc)), {})
			self.assertIn(page_marker, render("preview=1"))
			self.assertNotIn(page_marker, render(""))

		with test_user(roles=["Blogger"]) as visitor, self.set_user(visitor.name):
			self.assertNotIn(page_marker, render("preview=1"))

	def test_preview_of_a_key_required_form_opens_a_new_response(self):
		self.set_web_form_settings(key_required=1, login_required=1, allow_multiple=0)

		with test_user(roles=["Website Manager"]) as editor, self.set_user(editor.name):
			frappe.get_doc(
				{"doctype": "Event", "subject": "_Test Own Response", "starts_on": "2026-05-10"}
			).insert()
			frappe.local.form_dict = frappe._dict(preview=1, is_new=1)
			frappe.local.path = "manage-events/new"
			frappe.get_doc("Web Form", "manage-events").get_context(frappe._dict())

	def test_webform_html_meta_is_added(self):
		set_request(method="GET", path="manage-events/new")
		content = self.normalize_html(get_response_content("manage-events/new"))

		self.assertIn(self.normalize_html('<meta name="title" content="Test Meta Form Title">'), content)
		self.assertIn(
			self.normalize_html('<meta property="og:title" content="Test Meta Form Title">'), content
		)
		self.assertIn(
			self.normalize_html('<meta property="og:description" content="Test Meta Form Description">'),
			content,
		)
		self.assertIn(
			self.normalize_html('<meta property="og:image" content="https://frappe.io/files/frappe.png">'),
			content,
		)

	def test_web_form_request_renders_prefilled_values_for_guest(self):
		self.set_web_form_settings(key_required=1, login_required=0)
		web_form_request = self.create_web_form_request(
			web_form_values={
				"subject": "_Test Request Prefill",
				"starts_on": "2026-05-10",
			},
			doc_values={"description": "_Test Hidden Request Value"},
		)

		frappe.set_user("Guest")
		frappe.local.form_dict = frappe._dict(web_form_request_key=web_form_request.key)
		set_request(
			method="GET",
			path="manage-events/new",
			query_string=f"web_form_request_key={web_form_request.key}",
		)
		content = get_response_content("manage-events/new")

		self.assertIn("_Test Request Prefill", content)
		self.assertIn(web_form_request.key, content)
		self.assertNotIn("_Test Hidden Request Value", content)

	def test_web_form_request_allows_guest_submission_once(self):
		self.set_web_form_settings(key_required=1, login_required=0, allow_edit=0, allow_multiple=0)
		web_form_request = self.create_web_form_request(
			doc_values={
				"event_type": "Public",
				"event_category": "Meeting",
			}
		)

		frappe.set_user("Guest")
		doc = {
			"doctype": "Event",
			"subject": "_Test Request Submission",
			"description": "_Test Visible Description",
			"starts_on": "2026-05-10",
		}

		event = accept(
			web_form="manage-events",
			data=json.dumps(doc),
			web_form_request_key=web_form_request.key,
		)

		self.assertEqual(event.event_type, "Public")
		self.assertEqual(event.event_category, "Meeting")
		self.assertEqual(event.description, "_Test Visible Description")

		web_form_request.reload()
		self.assertTrue(web_form_request.first_used_on)
		self.assertEqual([row.link_name for row in web_form_request.references], [event.name])

		with self.assertRaises(frappe.exceptions.LinkExpired):
			accept(
				web_form="manage-events",
				data=json.dumps(
					{
						"doctype": "Event",
						"subject": "_Test Request Submission Again",
						"starts_on": "2026-05-10",
					}
				),
				web_form_request_key=web_form_request.key,
			)

	def test_one_time_key_allows_list_page_after_submission(self):
		self.set_web_form_settings(
			key_required=1,
			login_required=0,
			allow_multiple=0,
			show_list=1,
		)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": "_Test One Time List",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)

		rows = get_web_form_list(
			web_form="manage-events",
			web_form_request_key=web_form_request.key,
		)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["subject"], "_Test One Time List")

		frappe.local.form_dict = frappe._dict(
			is_list=1,
			web_form_request_key=web_form_request.key,
		)
		set_request(
			method="GET",
			path="manage-events/list",
			query_string=f"web_form_request_key={web_form_request.key}",
		)
		content = get_response_content("manage-events/list")

		self.assertIn(web_form_request.key, content)

	def test_key_required_rejects_submission_without_key(self):
		self.set_web_form_settings(key_required=1, login_required=0)

		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			accept(
				web_form="manage-events",
				data=json.dumps(
					{
						"doctype": "Event",
						"subject": "_Test Request Missing Key",
						"starts_on": "2026-05-10",
					}
				),
			)

	def test_login_required_needs_key_and_login(self):
		self.set_web_form_settings(key_required=1, login_required=1)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})
		doc = {
			"doctype": "Event",
			"subject": "_Test Request With Login",
			"starts_on": "2026-05-10",
		}

		frappe.set_user("Guest")
		with self.assertRaises(frappe.ValidationError):
			accept(
				web_form="manage-events",
				data=json.dumps(doc),
				web_form_request_key=web_form_request.key,
			)

		frappe.set_user("Administrator")
		with self.assertRaises(frappe.PermissionError):
			accept(web_form="manage-events", data=json.dumps(doc))

		event = accept(
			web_form="manage-events",
			data=json.dumps(doc),
			web_form_request_key=web_form_request.key,
		)
		self.assertEqual(event.event_type, "Public")

	def test_web_form_request_can_edit_existing_response(self):
		self.set_web_form_settings(key_required=1, login_required=0, allow_edit=1, allow_multiple=0)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		event = accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": "_Test Request Editable",
					"description": "_Test Before Edit",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)

		event = accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"name": event.name,
					"subject": "_Test Request Editable",
					"description": "_Test After Edit",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)

		self.assertEqual(event.description, "_Test After Edit")

	def test_pre_seeded_reference_edit_consumes_one_time_key(self):
		self.set_web_form_settings(key_required=1, login_required=0, allow_edit=1, allow_multiple=0)
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Seeded Edit",
				"starts_on": "2026-05-10",
			}
		).insert(ignore_permissions=True)
		web_form_request = self.create_web_form_request(reference_docname=event.name)

		frappe.set_user("Guest")
		event = accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"name": event.name,
					"subject": "_Test Seeded Edit",
					"description": "_Test Edited Description",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)

		self.assertEqual(event.description, "_Test Edited Description")

		web_form_request.reload()
		self.assertTrue(web_form_request.first_used_on)
		self.assertEqual([row.link_name for row in web_form_request.references], [event.name])

		with self.assertRaises(frappe.exceptions.LinkExpired):
			accept(
				web_form="manage-events",
				data=json.dumps(
					{
						"doctype": "Event",
						"subject": "_Test Seeded Edit Again",
						"starts_on": "2026-05-10",
					}
				),
				web_form_request_key=web_form_request.key,
			)

	def test_web_form_request_rejects_edit_when_allow_edit_disabled(self):
		self.set_web_form_settings(key_required=1, login_required=0, allow_edit=0, allow_multiple=0)
		web_form_request = self.create_web_form_request()

		frappe.set_user("Guest")
		event = accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": "_Test Request No Edit",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)

		with self.assertRaises(frappe.ValidationError):
			accept(
				web_form="manage-events",
				data=json.dumps(
					{
						"doctype": "Event",
						"name": event.name,
						"subject": "_Test Request No Edit",
						"description": "_Test Edited",
						"starts_on": "2026-05-10",
					}
				),
				web_form_request_key=web_form_request.key,
			)

		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Seeded No Edit",
				"starts_on": "2026-05-10",
			}
		).insert(ignore_permissions=True)
		web_form_request = self.create_web_form_request(reference_docname=event.name)

		with self.assertRaises(frappe.ValidationError):
			accept(
				web_form="manage-events",
				data=json.dumps(
					{
						"doctype": "Event",
						"name": event.name,
						"subject": "_Test Seeded No Edit",
						"description": "_Test Edited",
						"starts_on": "2026-05-10",
					}
				),
				web_form_request_key=web_form_request.key,
			)

	def test_web_form_request_can_submit_multiple_responses(self):
		self.set_web_form_settings(key_required=1, login_required=0, allow_multiple=1)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		first_event = accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": "_Test Request Multiple 1",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)
		second_event = accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": "_Test Request Multiple 2",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)

		web_form_request.reload()
		self.assertNotEqual(first_event.name, second_event.name)
		self.assertTrue(web_form_request.first_used_on)
		self.assertEqual(
			sorted(row.link_name for row in web_form_request.references),
			sorted([first_event.name, second_event.name]),
		)

	def test_web_form_request_can_delete_existing_response(self):
		self.set_web_form_settings(
			key_required=1,
			login_required=0,
			allow_edit=1,
			allow_multiple=0,
			allow_delete=1,
		)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		event = accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": "_Test Request Delete",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)

		delete("manage-events", event.name, web_form_request_key=web_form_request.key)
		self.assertFalse(frappe.db.exists("Event", event.name))

	def test_public_form_ignores_invalid_request_key(self):
		self.set_web_form_settings(login_required=0, key_required=0)

		frappe.set_user("Guest")
		frappe.local.form_dict = frappe._dict(web_form_request_key="bad")
		set_request(
			method="GET",
			path="manage-events/new",
			query_string="web_form_request_key=bad",
		)
		content = get_response_content("manage-events/new")

		self.assertIn('<h1 class="ellipsis">New Manage Events</h1>', content)

	def test_public_form_ignores_valid_leaked_key_for_delete(self):
		self.set_web_form_settings(
			login_required=0,
			key_required=0,
			allow_delete=1,
			allow_edit=1,
			allow_multiple=0,
		)
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Leaked Key Delete Guard",
				"starts_on": "2026-05-10",
			}
		).insert(ignore_permissions=True)
		web_form_request = self.create_web_form_request(reference_docname=event.name)

		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			delete("manage-events", event.name, web_form_request_key=web_form_request.key)

		with self.assertRaises(frappe.PermissionError):
			accept(
				web_form="manage-events",
				data=json.dumps(
					{
						"doctype": "Event",
						"name": event.name,
						"subject": "_Test Leaked Key Edit Guard",
						"starts_on": "2026-05-10",
					}
				),
				web_form_request_key=web_form_request.key,
			)

		self.assertTrue(frappe.db.exists("Event", event.name))
		self.assertEqual(
			frappe.db.get_value("Event", event.name, "subject"),
			"_Test Leaked Key Delete Guard",
		)

	def test_guest_cannot_delete_on_public_form_without_key(self):
		self.set_web_form_settings(login_required=0, key_required=0, allow_delete=1)
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Guest Delete Guard",
				"starts_on": "2026-05-10",
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value("Event", event.name, "owner", "Guest")

		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			delete("manage-events", event.name)

	def test_owner_response_hides_values_above_users_permlevel(self):
		web_form = self.make_temp_web_form(
			doc_type="Note",
			allow_edit=1,
			web_form_fields=[{"fieldname": "title", "fieldtype": "Data", "label": "Title", "reqd": 1}],
		)
		property_setter = make_property_setter("Note", "notify_on_login", "permlevel", 3, "Int")
		self.addCleanup(frappe.delete_doc, "Property Setter", property_setter.name, force=True)
		self.addCleanup(frappe.clear_cache, doctype="Note")

		with test_user(roles=["Desk User"]) as user:
			note = frappe.get_doc(doctype="Note", title="_Test Note").insert(ignore_permissions=True)
			frappe.db.set_value("Note", note.name, {"owner": user.name, "notify_on_login": 1, "public": 1})
			self.addCleanup(frappe.delete_doc, "Note", note.name, force=True, ignore_permissions=True)
			self.assertEqual(
				frappe.db.get_value("Note", note.name, ["owner", "notify_on_login"]), (user.name, 1)
			)

			with self.set_user(user.name):
				frappe.local.path = f"{web_form.route}/{note.name}/edit"
				frappe.local.form_dict = frappe._dict(name=note.name, is_edit=1)
				context = frappe._dict()
				web_form.get_context(context)
				saved = accept(web_form.name, json.dumps({"name": note.name, "title": "_Test Note"}))
				form_data = get_form_data("Note", note.name, web_form.name)

			self.assertEqual(saved.title, "_Test Note")
			self.assertEqual(form_data.doc.title, "_Test Note")
			self.assertEqual(context.reference_doc["title"], "_Test Note")
			self.assertFalse(saved.get("notify_on_login"))
			self.assertFalse(form_data.doc.get("notify_on_login"))
			self.assertFalse(context.reference_doc.get("notify_on_login"))

	def test_guest_reference_doc_exposes_only_web_form_fields(self):
		"""Guest with a valid key viewing a bound document must only receive
		web-form field values in reference_doc, not the full document."""
		self.set_web_form_settings(
			key_required=1,
			login_required=0,
			allow_edit=1,
			allow_multiple=0,
		)
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Restricted Reference",
				"starts_on": "2026-05-10",
				"description": "_Test visible description",
				"event_type": "Private",
			}
		).insert(ignore_permissions=True)
		web_form_request = self.create_web_form_request(reference_docname=event.name)

		frappe.set_user("Guest")
		frappe.local.path = f"manage-events/{event.name}/edit"
		frappe.local.form_dict = frappe._dict(
			name=event.name,
			is_edit=1,
			web_form_request_key=web_form_request.key,
		)
		context = frappe._dict()
		frappe.get_doc("Web Form", "manage-events").get_context(context)

		reference_doc = context.reference_doc
		web_form = frappe.get_doc("Web Form", "manage-events")
		allowed_fields = {"name", "doctype", *(f.fieldname for f in web_form.web_form_fields)}

		self.assertEqual(set(reference_doc.keys()), allowed_fields)
		self.assertEqual(reference_doc["subject"], "_Test Restricted Reference")
		self.assertEqual(reference_doc["description"], "_Test visible description")
		self.assertNotIn("event_type", reference_doc)
		self.assertNotIn("owner", reference_doc)
		self.assertNotIn("creation", reference_doc)

	def test_logged_in_key_holder_reference_doc_exposes_only_web_form_fields(self):
		"""A logged-in key holder without document access is authorised by the key
		alone, so reference_doc must be scoped the same way as it is for a Guest."""
		self.set_web_form_settings(
			key_required=1,
			login_required=0,
			allow_edit=1,
			allow_multiple=0,
		)
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Restricted Reference For User",
				"starts_on": "2026-05-10",
				"description": "_Test visible description",
				"event_type": "Private",
			}
		).insert(ignore_permissions=True)
		web_form_request = self.create_web_form_request(reference_docname=event.name)

		frappe.set_user(self.create_website_user("_test_web_form_key_holder@example.com"))
		frappe.local.path = f"manage-events/{event.name}/edit"
		frappe.local.form_dict = frappe._dict(
			name=event.name,
			is_edit=1,
			web_form_request_key=web_form_request.key,
		)
		context = frappe._dict()
		frappe.get_doc("Web Form", "manage-events").get_context(context)

		reference_doc = context.reference_doc
		web_form = frappe.get_doc("Web Form", "manage-events")
		allowed_fields = {"name", "doctype", *(f.fieldname for f in web_form.web_form_fields)}

		self.assertEqual(set(reference_doc.keys()), allowed_fields)
		self.assertEqual(reference_doc["subject"], "_Test Restricted Reference For User")
		self.assertNotIn("event_type", reference_doc)
		self.assertNotIn("owner", reference_doc)

	def test_guest_with_valid_key_can_render_bound_document_page(self):
		"""A Guest holding a valid request key bound to a document must be able
		to render the view/edit page instead of being redirected to /new."""
		self.set_web_form_settings(
			key_required=1,
			login_required=0,
			allow_edit=1,
			allow_multiple=0,
		)
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Bound Render",
				"starts_on": "2026-05-10",
				"event_type": "Public",
			}
		).insert(ignore_permissions=True)
		web_form_request = self.create_web_form_request(reference_docname=event.name)

		self.addCleanup(lambda: setattr(frappe.local, "request", None))

		frappe.set_user("Guest")
		frappe.local.form_dict = frappe._dict(
			web_form_request_key=web_form_request.key,
			name=event.name,
		)
		set_request(
			method="GET",
			path=f"manage-events/{event.name}/edit",
			query_string=f"web_form_request_key={web_form_request.key}",
		)
		content = get_response_content(f"manage-events/{event.name}/edit")

		self.assertIn("_Test Bound Render", content)
		self.assertIn(web_form_request.key, content)

	def test_allow_multiple_request_supports_edit_and_delete_of_own_submissions(self):
		"""A key for an `allow_multiple` form authorises the holder to edit and
		delete every document submitted with it, even without login."""
		self.set_web_form_settings(
			key_required=1,
			login_required=0,
			allow_multiple=1,
			allow_edit=1,
			allow_delete=1,
		)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		first_event = accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": "_Test Multi Manage 1",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)
		second_event = accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": "_Test Multi Manage 2",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)

		accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"name": first_event.name,
					"subject": "_Test Multi Manage Edited",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)
		self.assertEqual(
			frappe.db.get_value("Event", first_event.name, "subject"),
			"_Test Multi Manage Edited",
		)

		delete(
			"manage-events",
			second_event.name,
			web_form_request_key=web_form_request.key,
		)
		self.assertFalse(frappe.db.exists("Event", second_event.name))
		self.assertTrue(frappe.db.exists("Event", first_event.name))

	def test_allow_multiple_request_rejects_docname_based_access(self):
		"""A key for an `allow_multiple` web form has no bound document, so it
		must not be usable to read, edit, or delete arbitrary records."""
		self.set_web_form_settings(
			key_required=1,
			login_required=0,
			allow_multiple=1,
			allow_edit=1,
			allow_delete=1,
		)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		existing_event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Existing Event",
				"starts_on": "2026-05-10",
				"event_type": "Private",
			}
		).insert(ignore_permissions=True)

		frappe.set_user("Guest")

		with self.assertRaises(frappe.PermissionError):
			accept(
				web_form="manage-events",
				data=json.dumps(
					{
						"doctype": "Event",
						"name": existing_event.name,
						"subject": "_Test Hijacked Subject",
						"starts_on": "2026-05-10",
					}
				),
				web_form_request_key=web_form_request.key,
			)

		with self.assertRaises(frappe.PermissionError):
			delete(
				"manage-events",
				existing_event.name,
				web_form_request_key=web_form_request.key,
			)

		self.assertEqual(
			frappe.db.get_value("Event", existing_event.name, "subject"),
			"_Test Existing Event",
		)
		self.assertTrue(frappe.db.exists("Event", existing_event.name))

	def test_web_form_request_expiry_is_enforced(self):
		self.set_web_form_settings(key_required=1, login_required=0)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})
		web_form_request.db_set("expires_on", add_to_date(None, minutes=-1))

		frappe.set_user("Guest")
		with self.assertRaises(frappe.exceptions.LinkExpired):
			accept(
				web_form="manage-events",
				data=json.dumps(
					{
						"doctype": "Event",
						"subject": "_Test Expired Request",
						"starts_on": "2026-05-10",
					}
				),
				web_form_request_key=web_form_request.key,
			)

	def test_get_web_form_list_returns_only_bound_documents(self):
		"""The list endpoint returns documents in the request's references and
		rejects documents that were not submitted with the key."""
		self.set_web_form_settings(
			key_required=1,
			login_required=0,
			allow_multiple=1,
			show_list=1,
		)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		first_event = accept(
			web_form="manage-events",
			data=json.dumps({"doctype": "Event", "subject": "_Test List Bound 1", "starts_on": "2026-05-10"}),
			web_form_request_key=web_form_request.key,
		)
		second_event = accept(
			web_form="manage-events",
			data=json.dumps({"doctype": "Event", "subject": "_Test List Bound 2", "starts_on": "2026-05-10"}),
			web_form_request_key=web_form_request.key,
		)

		frappe.set_user("Administrator")
		unrelated_event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test List Unrelated",
				"starts_on": "2026-05-10",
				"event_type": "Public",
			}
		).insert(ignore_permissions=True)

		frappe.set_user("Guest")
		rows = get_web_form_list(
			web_form="manage-events",
			web_form_request_key=web_form_request.key,
		)
		returned_names = {row["name"] for row in rows}
		self.assertEqual(returned_names, {first_event.name, second_event.name})
		self.assertNotIn(unrelated_event.name, returned_names)

	def test_get_web_form_list_rejects_invalid_key(self):
		self.set_web_form_settings(key_required=1, login_required=0, allow_multiple=1, show_list=1)

		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			get_web_form_list(web_form="manage-events", web_form_request_key="not-a-real-key")

	def test_get_web_form_list_requires_login_when_login_required(self):
		"""A valid key alone is not enough when the Web Form requires login;
		both conditions must be met."""
		self.set_web_form_settings(key_required=1, login_required=1, allow_multiple=1, show_list=1)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			get_web_form_list(web_form="manage-events", web_form_request_key=web_form_request.key)

	def test_get_web_form_list_rejects_when_show_list_disabled(self):
		self.set_web_form_settings(key_required=1, login_required=0, allow_multiple=1, show_list=0)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			get_web_form_list(web_form="manage-events", web_form_request_key=web_form_request.key)

	def test_get_web_form_list_rejects_expired_key(self):
		self.set_web_form_settings(key_required=1, login_required=0, allow_multiple=1, show_list=1)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})
		web_form_request.db_set("expires_on", add_to_date(None, minutes=-1))

		frappe.set_user("Guest")
		with self.assertRaises(frappe.exceptions.LinkExpired):
			get_web_form_list(web_form="manage-events", web_form_request_key=web_form_request.key)

	def test_get_web_form_list_returns_only_list_fields(self):
		from frappe.website.doctype.web_form.web_form import get_web_form_list_fields

		self.set_web_form_settings(
			key_required=1,
			login_required=0,
			allow_multiple=1,
			show_list=1,
		)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": "_Test List Fields",
					"starts_on": "2026-05-10",
					"description": "_Test secret description",
				}
			),
			web_form_request_key=web_form_request.key,
		)

		rows = get_web_form_list(
			web_form="manage-events",
			web_form_request_key=web_form_request.key,
		)
		allowed_fields = set(get_web_form_list_fields(frappe.get_doc("Web Form", "manage-events")))
		for row in rows:
			self.assertEqual(set(row.keys()), allowed_fields)
			self.assertNotIn("description", row)

	def test_child_table_fields_hide_name(self):
		"""The same dfs back the editable Table grid, where name is not user settable."""
		from frappe.website.doctype.web_form.web_form import get_in_list_view_fields

		fields = {df["fieldname"]: df for df in get_in_list_view_fields("Contact Phone")}
		self.assertTrue(fields["name"].get("hidden"))

	def test_guest_still_requires_login_without_web_form_request(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.ValidationError):
			accept(
				web_form="manage-events",
				data=json.dumps(
					{
						"doctype": "Event",
						"subject": "_Test Guest Without Request",
						"starts_on": "2026-05-10",
					}
				),
			)

	def test_web_form_redirect_preserves_request_key(self):
		self.set_web_form_settings(key_required=1, login_required=0, show_list=1)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		frappe.local.path = "manage-events"
		frappe.local.form_dict = frappe._dict(web_form_request_key=web_form_request.key)
		web_form = frappe.get_doc("Web Form", "manage-events")

		with self.assertRaises(frappe.Redirect):
			web_form.get_context(frappe._dict())

		self.assertIn(web_form_request.key, frappe.flags.redirect_location)

	def test_web_form_breadcrumb_preserves_request_key(self):
		self.set_web_form_settings(
			key_required=1,
			login_required=0,
			show_list=1,
			allow_multiple=1,
		)
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		frappe.local.path = "manage-events/new"
		frappe.local.form_dict = frappe._dict(
			is_new=1,
			web_form_request_key=web_form_request.key,
		)
		set_request(
			method="GET",
			path="manage-events/new",
			query_string=f"web_form_request_key={web_form_request.key}",
		)
		context = frappe._dict()
		frappe.get_doc("Web Form", "manage-events").get_context(context)

		self.assertEqual(len(context.parents), 1)
		self.assertIn(web_form_request.key, context.parents[0]["route"])

	def test_get_form_data_requires_web_form_request_key_for_link_fields(self):
		self.set_web_form_settings(key_required=1, login_required=0)
		self.add_web_form_link_field()
		web_form_request = self.create_web_form_request()

		frappe.set_user("Guest")

		self.assertRaises(
			frappe.PermissionError,
			get_form_data,
			doctype="Event",
			web_form_name="manage-events",
		)

		result = get_form_data(
			doctype="Event",
			web_form_name="manage-events",
			web_form_request_key=web_form_request.key,
		)
		link_field = next(f for f in result.web_form.web_form_fields if f.fieldname == "reference_doctype")
		self.assertEqual(link_field.fieldtype, "Autocomplete")
		self.assertTrue(link_field.options)

	def test_get_form_data_allows_used_one_time_key_without_docname(self):
		self.set_web_form_settings(key_required=1, login_required=0, allow_multiple=0)
		self.add_web_form_link_field()
		web_form_request = self.create_web_form_request(doc_values={"event_type": "Public"})

		frappe.set_user("Guest")
		accept(
			web_form="manage-events",
			data=json.dumps(
				{
					"doctype": "Event",
					"subject": "_Test One Time Get Form Data",
					"starts_on": "2026-05-10",
				}
			),
			web_form_request_key=web_form_request.key,
		)

		result = get_form_data(
			doctype="Event",
			web_form_name="manage-events",
			web_form_request_key=web_form_request.key,
		)
		link_field = next(f for f in result.web_form.web_form_fields if f.fieldname == "reference_doctype")
		self.assertEqual(link_field.fieldtype, "Autocomplete")

	def test_guest_key_web_form_rejects_unauthorized_link_field_on_save(self):
		self.set_web_form_settings(key_required=1, login_required=0)
		web_form = frappe.get_doc("Web Form", "manage-events")
		original_fields = [field.as_dict() for field in web_form.web_form_fields]

		def restore_fields():
			restore_form = frappe.get_doc("Web Form", "manage-events")
			restore_form.web_form_fields = []
			for field in original_fields:
				restore_form.append("web_form_fields", field)
			restore_form.save(ignore_permissions=True)
			frappe.clear_document_cache("Web Form", "manage-events")

		self.addCleanup(restore_fields)

		web_form.append(
			"web_form_fields",
			{
				"fieldname": "restricted_link",
				"fieldtype": "Link",
				"label": "Restricted Link",
				"options": "User",
			},
		)

		with self.assertRaises(frappe.ValidationError):
			web_form.save()

	def test_link_options_do_not_reload_web_form_per_field(self):
		self.add_web_form_link_field()

		def link_field():
			return frappe._dict(
				{"fieldname": "reference_doctype", "fieldtype": "Link", "options": "Salutation"}
			)

		process_link_field(link_field(), "manage-events")

		with self.assertQueryCount(6):
			for _ in range(5):
				process_link_field(link_field(), "manage-events")

	def test_link_field_options_respect_link_filters(self):
		for doctype in ("Event", "Event Participants"):
			property_setter = make_property_setter(
				doctype,
				"reference_doctype",
				"link_filters",
				json.dumps(
					[
						["DocType", "name", "in", ["Event", "ToDo"]],
						["DocType", "module", "=", "eval:doc.module"],
					]
				),
				"JSON",
			)
			self.addCleanup(frappe.delete_doc, "Property Setter", property_setter.name, force=True)

		web_form = self.make_temp_web_form(
			login_required=0,
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{
					"fieldname": "reference_doctype",
					"fieldtype": "Link",
					"label": "Reference Document Type",
					"options": "DocType",
				},
				{
					"fieldname": "event_participants",
					"fieldtype": "Table",
					"label": "Event Participants",
					"options": "Event Participants",
				},
			],
		)

		frappe.set_user(self.create_website_user("_test_web_form_link_filters@example.com"))
		result = get_form_data(doctype="Event", web_form_name=web_form.name)

		link_field = next(f for f in result.web_form.web_form_fields if f.fieldname == "reference_doctype")
		child_link_field = next(f for f in result.event_participants if f["fieldname"] == "reference_doctype")
		for options in (link_field.options, child_link_field["options"]):
			self.assertEqual(sorted(option["value"] for option in options), ["Event", "ToDo"])

	def test_table_field_allow_read_on_all_link_options(self):
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{
					"fieldname": "event_participants",
					"fieldtype": "Table",
					"label": "Event Participants",
					"options": "Event Participants",
				},
			],
		)
		user = self.create_website_user("_test_web_form_table_links@example.com")

		def child_link_options():
			frappe.set_user(user)
			result = get_form_data(doctype="Event", web_form_name=web_form.name)
			frappe.set_user("Administrator")

			child_link_field = next(
				f for f in result.event_participants if f["fieldname"] == "reference_doctype"
			)
			return [option["value"] for option in child_link_field["options"]]

		self.assertEqual(child_link_options(), [])

		web_form.web_form_fields[1].allow_read_on_all_link_options = 1
		web_form.save(ignore_permissions=True)
		self.assertIn("Event", child_link_options())

	def test_link_field_options_apply_user_permissions(self):
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{
					"fieldname": "event_participants",
					"fieldtype": "Table",
					"label": "Event Participants",
					"options": "Event Participants",
					"allow_read_on_all_link_options": 1,
				},
			],
		)
		user = self.create_user_allowed_only_todo_doctype()

		def child_link_options():
			frappe.set_user(user)
			result = get_form_data(doctype="Event", web_form_name=web_form.name)
			frappe.set_user("Administrator")

			child_link_field = next(
				f for f in result.event_participants if f["fieldname"] == "reference_doctype"
			)
			return [option["value"] for option in child_link_field["options"]]

		self.assertIn("Event", child_link_options())

		web_form.web_form_fields[1].apply_user_permissions = 1
		web_form.save(ignore_permissions=True)
		self.assertEqual(child_link_options(), ["ToDo"])

		property_setter = make_property_setter(
			"Event Participants", "reference_doctype", "ignore_user_permissions", 1, "Check"
		)
		self.addCleanup(frappe.delete_doc, "Property Setter", property_setter.name, force=True)
		self.assertIn("Event", child_link_options())

	def test_link_field_apply_user_permissions(self):
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{
					"fieldname": "reference_doctype",
					"fieldtype": "Link",
					"label": "Reference Document Type",
					"options": "DocType",
					"allow_read_on_all_link_options": 1,
					"apply_user_permissions": 1,
				},
			],
		)
		user = self.create_user_allowed_only_todo_doctype()

		frappe.set_user(user)
		result = get_form_data(doctype="Event", web_form_name=web_form.name)
		link_field = next(f for f in result.web_form.web_form_fields if f.fieldname == "reference_doctype")
		self.assertEqual([option["value"] for option in link_field.options], ["ToDo"])

		doc = {"doctype": "Event", "subject": "_Test User Permitted Link", "starts_on": "2014-09-09"}
		self.assertRaises(
			frappe.PermissionError,
			accept,
			web_form=web_form.name,
			data=json.dumps({**doc, "reference_doctype": "Event"}),
		)
		accept(web_form=web_form.name, data=json.dumps({**doc, "reference_doctype": "ToDo"}))
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists("Event", {"subject": doc["subject"], "reference_doctype": "ToDo"}))

	def test_table_multiselect_apply_user_permissions(self):
		web_form = self.make_temp_web_form(
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{
					"fieldname": "event_participants",
					"fieldtype": "Table",
					"label": "Event Participants",
					"options": "Event Participants",
				},
			],
		)
		frappe.set_user(self.create_user_allowed_only_todo_doctype())

		def multiselect_options(apply_user_permissions):
			(df,) = get_table_multiselect_fields(
				"Event Participants",
				web_form.name,
				allow_read_on_all=True,
				apply_user_permissions=apply_user_permissions,
			)
			return [option["value"] for option in df.link_options]

		self.assertIn("Event", multiselect_options(False))
		self.assertEqual(multiselect_options(True), ["ToDo"])
		frappe.set_user("Administrator")

	def create_user_allowed_only_todo_doctype(self):
		user = self.create_website_user("_test_web_form_user_permissions@example.com")
		add_user_permission("DocType", "ToDo", user, ignore_permissions=True)
		user_permission = frappe.db.get_value("User Permission", {"user": user, "allow": "DocType"})
		self.addCleanup(frappe.delete_doc, "User Permission", user_permission, force=True)
		return user

	def test_link_field_options_skip_link_filters_of_another_doctype(self):
		property_setter = make_property_setter(
			"Event",
			"reference_doctype",
			"link_filters",
			json.dumps([["DocType", "name", "in", ["Event", "ToDo"]]]),
			"JSON",
		)
		self.addCleanup(frappe.delete_doc, "Property Setter", property_setter.name, force=True)

		web_form = self.make_temp_web_form(
			login_required=0,
			web_form_fields=[
				{"fieldname": "subject", "fieldtype": "Data", "label": "Title", "reqd": 1},
				{
					"fieldname": "reference_doctype",
					"fieldtype": "Link",
					"label": "Reference Document Type",
					"options": "Module Def",
				},
			],
		)

		frappe.set_user(self.create_website_user("_test_web_form_link_filters@example.com"))
		result = get_form_data(doctype="Event", web_form_name=web_form.name)

		link_field = next(f for f in result.web_form.web_form_fields if f.fieldname == "reference_doctype")
		self.assertIn("Core", link_field.options.split("\n"))

	def test_get_link_options_blocked_for_unauthorized_link_on_guest_key_form(self):
		self.set_web_form_settings(key_required=1, login_required=0)

		frappe.get_doc(
			{
				"doctype": "Web Form Field",
				"parent": "manage-events",
				"parenttype": "Web Form",
				"parentfield": "web_form_fields",
				"fieldname": "restricted_link",
				"fieldtype": "Link",
				"label": "Restricted Link",
				"options": "User",
			}
		).insert(ignore_permissions=True)
		frappe.clear_document_cache("Web Form", "manage-events")

		def restore_fields():
			frappe.db.delete(
				"Web Form Field",
				{
					"parent": "manage-events",
					"parenttype": "Web Form",
					"fieldname": "restricted_link",
				},
			)
			frappe.clear_document_cache("Web Form", "manage-events")

		self.addCleanup(restore_fields)

		web_form_request = self.create_web_form_request()
		frappe.set_user("Guest")

		with self.assertRaises(frappe.PermissionError):
			get_link_options(
				"manage-events",
				"User",
				web_form_request_key=web_form_request.key,
			)

	def add_web_form_link_field(self):
		link_doctype = "Salutation"
		add_permission(link_doctype, "Guest", ptype="read")
		clear_permissions_cache(link_doctype)
		self.addCleanup(lambda: (reset_perms(link_doctype), clear_permissions_cache(link_doctype)))

		web_form = frappe.get_doc("Web Form", "manage-events")
		original_fields = [field.as_dict() for field in web_form.web_form_fields]

		def restore_fields():
			restore_form = frappe.get_doc("Web Form", "manage-events")
			restore_form.web_form_fields = []
			for field in original_fields:
				restore_form.append("web_form_fields", field)
			restore_form.save(ignore_permissions=True)
			frappe.clear_document_cache("Web Form", "manage-events")

		self.addCleanup(restore_fields)

		web_form.append(
			"web_form_fields",
			{
				"fieldname": "reference_doctype",
				"fieldtype": "Link",
				"label": "Reference Document Type",
				"options": link_doctype,
			},
		)
		web_form.save(ignore_permissions=True)
		frappe.clear_document_cache("Web Form", "manage-events")

	def create_website_user(self, email):
		if user := get_user_by_email(email):
			return user

		return (
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "Web Form Key Holder",
					"user_type": "Website User",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def create_web_form_request(
		self, web_form_values=None, doc_values=None, expires_on=None, reference_docname=None
	):
		references = []
		if reference_docname:
			doctype = frappe.db.get_value("Web Form", "manage-events", "doc_type")
			references = [{"link_doctype": doctype, "link_name": reference_docname}]

		return frappe.get_doc(
			{
				"doctype": "Web Form Request",
				"web_form": "manage-events",
				"references": references,
				"expires_on": expires_on,
				"web_form_values": json.dumps(web_form_values or {}),
				"doc_values": json.dumps(doc_values or {}),
			}
		).insert(ignore_permissions=True)

	def set_web_form_settings(self, **settings):
		current_settings = frappe.db.get_value("Web Form", "manage-events", list(settings), as_dict=True)

		def restore_settings():
			frappe.db.set_value("Web Form", "manage-events", current_settings, update_modified=False)
			frappe.clear_document_cache("Web Form", "manage-events")

		self.addCleanup(restore_settings)
		frappe.db.set_value("Web Form", "manage-events", settings, update_modified=False)
		frappe.clear_document_cache("Web Form", "manage-events")


def make_field(label, fieldtype="Data", **kwargs):
	return {"label": label, "fieldtype": fieldtype, **kwargs}


def named_field(label, fieldtype="Data", **kwargs):
	return make_field(label, fieldtype, fieldname=frappe.scrub(label), **kwargs)


class TestWebFormNewDocType(IntegrationTestCase):
	def setUp(self):
		# the cleanups commit, so the user delete must commit too
		user = self.enterContext(test_user(roles=["System Manager", "Website Manager"], commit=True))
		self.enterContext(self.set_user(user.name))

	def new_web_form(self, title, fields=None, **kwargs):
		web_form = frappe.get_doc(
			{
				"doctype": "Web Form",
				"title": title,
				"module": "Website",
				"web_form_fields": fields or [named_field("First Name", reqd=1)],
				**kwargs,
			}
		)
		self.addCleanup(lambda: self.delete_web_form_and_doctype(web_form.name, f"webform-{web_form.name}"))
		web_form.insert()
		# a passed DocType is not ours to delete
		if web_form.created_new_doctype and not kwargs.get("doc_type"):
			self.addCleanup(self.delete_web_form_and_doctype, web_form.name, web_form.doc_type)
		return web_form

	def add_field(self, web_form, label):
		web_form.append("web_form_fields", named_field(label))
		web_form.save()

	def add_desk_row(self, doctype, row):
		doctype = frappe.get_doc("DocType", doctype)
		doctype.append("fields", row)
		doctype.save()

	def get_docfield(self, web_form, fieldname):
		return frappe.get_meta(web_form.doc_type).get_field(fieldname)

	def delete_web_form_and_doctype(self, web_form_name, doctype_name):
		frappe.delete_doc("Web Form", web_form_name, ignore_permissions=True, force=True)
		if frappe.db.exists("DocType", doctype_name):
			frappe.delete_doc("DocType", doctype_name, ignore_permissions=True, force=True)
		if frappe.db.table_exists(doctype_name, cached=False):
			frappe.db.sql_ddl(f"drop table `tab{doctype_name}`")
		# creating the table committed the DocType, so a rollback would bring it back
		frappe.db.commit()  # nosemgrep

	def test_create_new_doctype_creates_doctype_from_fields(self):
		frappe.clear_messages()
		web_form = self.new_web_form("Test Web Form Generated DocType")
		doctype_name = "webform-test-web-form-generated-doctype"

		self.assertEqual((web_form.doc_type, web_form.created_new_doctype), (doctype_name, 1))
		meta = frappe.get_meta(doctype_name)
		self.assertEqual(
			(meta.custom, meta.module, meta.autoname, meta.naming_rule), (1, "Website", "hash", "Random")
		)
		messages = [m.get("message") for m in frappe.get_message_log()]
		self.assertNotIn(frappe._("Warning: Naming is not set"), messages)

		field = meta.get_field("first_name")
		self.assertEqual((field.label, field.fieldtype, field.reqd), ("First Name", "Data", 0))

		web_form = self.new_web_form("Test Web Form No Module", module=None)
		self.assertEqual(frappe.db.get_value("DocType", web_form.doc_type, "module"), "Custom")
		self.assertEqual(web_form.module, "Custom")

	def test_create_new_doctype_suffixes_already_existing_doctype_name(self):
		title = "Test Web Form Existing DocType Name"
		web_form = self.new_web_form(title)
		frappe.get_doc({"doctype": web_form.doc_type, "first_name": "Jane"}).insert()
		frappe.delete_doc("Web Form", web_form.name)

		self.assertTrue(frappe.db.exists("DocType", web_form.doc_type))
		self.assertEqual(self.new_web_form(title).doc_type, f"{web_form.doc_type}-1")

	def test_new_doctype_needs_doctype_create_permission(self):
		with test_user(email="_test_web_form_website_manager@example.com", roles=["Website Manager"]) as user:
			self.assertFalse(frappe.has_permission("DocType", "create", user=user.name))
			with self.set_user(user.name):
				with self.assertRaisesRegex(frappe.PermissionError, "Select an existing DocType"):
					self.new_web_form("Test Web Form No DocType Permission")

		self.assertFalse(frappe.db.exists("DocType", "webform-test-web-form-no-doctype-permission"))

	def test_invalid_web_form_does_not_leave_doctype_behind(self):
		self.new_web_form("Test Web Form Taken Route", route="test-web-form-taken-route")

		frappe.db.savepoint("route_clash")
		with self.assertRaises(frappe.UniqueValidationError):
			self.new_web_form("Test Web Form Route Clash", route="test-web-form-taken-route")
		frappe.db.rollback(save_point="route_clash")

		self.assertFalse(frappe.db.exists("DocType", "webform-test-web-form-route-clash"))

	def test_field_change_needs_doctype_write_permission(self):
		web_form = self.new_web_form("Test WF Fields Need DocType Write")

		with test_user(roles=["Website Manager"]) as user:
			with self.set_user(user.name):
				web_form = frappe.get_doc("Web Form", web_form.name)
				web_form.introduction_text = "Still editable"
				web_form.save()

				web_form.append("web_form_fields", named_field("Last Name"))
				with self.assertRaisesRegex(frappe.PermissionError, "Only a user who can edit DocType"):
					web_form.save()

		self.assertFalse(self.get_docfield(web_form, "last_name"))

	def test_sync_fields_to_doctype_updates_properties(self):
		web_form = self.new_web_form("Test Web Form Sync Properties")
		for values in (
			{"label": "Given Name", "fieldtype": "Small Text"},
			{"reqd": 0, "default": "Ada", "description": "As on your ID"},
		):
			web_form.web_form_fields[0].update(values)
			web_form.save()
			field = self.get_docfield(web_form, "first_name")
			self.assertEqual({key: field.get(key) for key in values}, values)

	def test_sync_fields_to_doctype_follows_web_form_order(self):
		web_form = self.new_web_form(
			"Test Web Form Sync Order",
			fields=[
				named_field("First Name"),
				make_field("More", "Page Break"),
				named_field("Last Name"),
			],
		)

		web_form.web_form_fields.reverse()
		web_form.save()

		fields = frappe.get_meta(web_form.doc_type).fields
		self.assertEqual([df.fieldtype for df in fields], ["Data", "Tab Break", "Data"])
		self.assertEqual([fields[0].fieldname, fields[2].fieldname], ["last_name", "first_name"])

	def new_web_form_with_desk_section(self, title):
		"""DocType: first_name, Internal (Desk), notes (Desk), More (form), last_name, Extra (Desk), extra (Desk)."""
		web_form = self.new_web_form(
			title,
			fields=[
				named_field("First Name"),
				make_field("More", "Section Break"),
				named_field("Last Name"),
			],
		)
		doctype = frappe.get_doc("DocType", web_form.doc_type)
		for row in (
			named_field("Internal", "Section Break"),
			named_field("Notes", "Small Text"),
			{"fieldname": "extra_section", "label": "Extra", "fieldtype": "Section Break"},
			{"fieldname": "extra", "label": "Extra Field", "fieldtype": "Data"},
		):
			doctype.append("fields", row)
		fields = doctype.fields
		doctype.fields = [fields[0], *fields[3:5], *fields[1:3], *fields[5:]]
		for idx, df in enumerate(doctype.fields, 1):
			df.idx = idx
		doctype.save()
		return frappe.get_doc("Web Form", web_form.name)

	def get_labels(self, doctype):
		return [df.label for df in frappe.get_doc("DocType", doctype).fields]

	def test_sync_fields_to_doctype_keeps_breaks_added_from_desk(self):
		web_form = self.new_web_form_with_desk_section("Test Web Form Desk Breaks")
		layout = ["First Name", "Internal", "Notes", "More", "Last Name", "Extra", "Extra Field"]
		self.assertEqual(self.get_labels(web_form.doc_type), layout)

		web_form.save()
		self.assertEqual(self.get_labels(web_form.doc_type), layout)

		# the form's own break follows the form, and a new field stays out of the Desk section
		web_form.web_form_fields[1].label = "Details"
		self.add_field(web_form, "City")
		layout[3] = "Details"
		layout.insert(5, "City")
		self.assertEqual(self.get_labels(web_form.doc_type), layout)

		# a removed break goes, a removed field stays
		web_form.web_form_fields = [web_form.web_form_fields[0], web_form.web_form_fields[3]]
		web_form.save()
		self.assertEqual(
			self.get_labels(web_form.doc_type),
			["First Name", "Internal", "Notes", "Last Name", "City", "Extra", "Extra Field"],
		)

	def test_sync_fields_to_doctype_keeps_own_break_relabelled_from_desk(self):
		web_form = self.new_web_form_with_desk_section("Test Web Form Relabelled Break")
		layout = self.get_labels(web_form.doc_type)
		doctype = frappe.get_doc("DocType", web_form.doc_type)
		doctype.fields[3].label = layout[3] = "Renamed"
		doctype.save()

		# a changed layout, so the fields are merged
		self.add_field(web_form, "City")
		layout.insert(5, "City")
		self.assertEqual(self.get_labels(web_form.doc_type), layout)

	def test_sync_fields_to_doctype_does_not_duplicate_breaks_from_get_fields(self):
		for fieldname in ("internal", ""):
			with self.subTest(fieldname=fieldname):
				web_form = self.new_web_form_with_desk_section(f"Test Web Form Get Fields {fieldname}")
				layout = self.get_labels(web_form.doc_type)
				rows = list(web_form.web_form_fields)
				section = web_form.append(
					"web_form_fields",
					{"fieldname": fieldname, "label": "Internal", "fieldtype": "Section Break"},
				)
				notes = web_form.append("web_form_fields", named_field("Notes", "Small Text"))
				web_form.web_form_fields = [rows[0], section, notes, *rows[1:]]
				for idx, row in enumerate(web_form.web_form_fields, 1):
					row.idx = idx
				web_form.save()
				self.assertEqual(self.get_labels(web_form.doc_type), layout)

				# the builder clears a break's fieldname
				section.fieldname = ""
				web_form.save()
				self.assertEqual(self.get_labels(web_form.doc_type), layout)

				# the form owns the section now
				web_form.web_form_fields.remove(section)
				web_form.save()
				layout.remove("Internal")
				self.assertEqual(self.get_labels(web_form.doc_type), layout)

	def test_sync_fields_to_doctype_keeps_desk_break_that_looks_like_its_own(self):
		web_form = self.new_web_form_with_desk_section("Test Web Form Twin Break")
		doctype = frappe.get_doc("DocType", web_form.doc_type)
		doctype.fields[1].label = "More"
		doctype.save()
		layout = self.get_labels(web_form.doc_type)
		self.assertEqual(layout[1:4], ["More", "Notes", "More"])

		web_form.save()
		self.assertEqual(self.get_labels(web_form.doc_type), layout)

	def test_field_editor_permission_not_needed_after_desk_edit(self):
		web_form = self.new_web_form_with_desk_section("Test Web Form Desk Edit Permission")
		doctype = frappe.get_doc("DocType", web_form.doc_type)
		doctype.fields[0].label = "Given Name"
		doctype.save()

		with test_user(roles=["Website Manager"]) as user:
			with self.set_user(user.name):
				web_form = frappe.get_doc("Web Form", web_form.name)
				web_form.success_title = "Thanks"
				web_form.save()

		self.assertEqual(self.get_docfield(web_form, "first_name").label, "Given Name")

	def test_sync_fields_to_doctype_copies_only_what_the_save_changed(self):
		web_form = self.new_web_form(
			"Test Web Form Sync Changed Only", fields=[named_field("First Name"), named_field("Last Name")]
		)
		doctype = frappe.get_doc("DocType", web_form.doc_type)
		doctype.fields[0].update({"label": "Given Name", "reqd": 1})
		doctype.fields[1].label = "Surname"
		doctype.fields.reverse()
		for idx, df in enumerate(doctype.fields, 1):
			df.idx = idx
		doctype.save()

		web_form.reload()
		web_form.web_form_fields[0].description = "As on your ID"
		web_form.save()

		last_name, first_name = frappe.get_meta(web_form.doc_type).fields
		self.assertEqual(last_name.label, "Surname")
		self.assertEqual(
			(first_name.label, first_name.reqd, first_name.description), ("Given Name", 1, "As on your ID")
		)

	def test_mandatory_is_kept_on_each_web_form(self):
		web_form = self.new_web_form(
			"Test Web Form Mandatory Per Form",
			fields=[named_field("First Name"), named_field("Phone", reqd=1)],
		)
		self.assertEqual(self.get_docfield(web_form, "phone").reqd, 0)

		other = self.new_web_form(
			"Test Web Form Mandatory Other", fields=[named_field("Phone", reqd=1)], doc_type=web_form.doc_type
		)
		frappe.db.set_value("DocField", {"parent": web_form.doc_type, "fieldname": "phone"}, "reqd", 1)
		frappe.clear_cache(doctype=web_form.doc_type)
		web_form.web_form_fields.pop()
		web_form.save()
		self.assertEqual(self.get_docfield(web_form, "phone").reqd, 0)
		with self.assertRaisesRegex(frappe.ValidationError, "Mandatory Information missing"):
			other.validate_submission(frappe.new_doc(web_form.doc_type))

	def test_optional_row_clears_mandatory_set_from_desk(self):
		web_form = self.new_web_form("Test Web Form Optional Row")
		self.add_desk_row(web_form.doc_type, named_field("Approver", reqd=1))

		web_form.reload()
		# brought in with Get Fields, then unticked before the save
		web_form.append("web_form_fields", named_field("Approver"))
		web_form.save()
		self.assertEqual(self.get_docfield(web_form, "approver").reqd, 0)

	def test_field_deleted_from_desk_comes_back_on_save(self):
		web_form = self.new_web_form(
			"Test Web Form Desk Deleted Field", fields=[named_field("First Name"), named_field("Phone")]
		)
		doctype = frappe.get_doc("DocType", web_form.doc_type)
		doctype.fields = [df for df in doctype.fields if df.fieldname != "phone"]
		doctype.save()

		web_form = frappe.get_doc("Web Form", web_form.name)
		with self.assertRaisesRegex(frappe.ValidationError, "Following fields are missing"):
			web_form.validate_submission(frappe.new_doc(web_form.doc_type))

		with test_user(roles=["Website Manager"]) as user, self.set_user(user.name):
			web_form = frappe.get_doc("Web Form", web_form.name)
			web_form.introduction_text = "Saved again"
			web_form.save()
		self.assertTrue(self.get_docfield(web_form, "phone"))
		web_form.validate_submission(frappe.new_doc(web_form.doc_type))

	def test_table_field_deleted_from_desk_blocks_submission(self):
		web_form = self.new_web_form(
			"Test Web Form Desk Deleted Table",
			fields=[named_field("First Name"), named_field("Roles", "Table", options="Has Role")],
		)
		doctype = frappe.get_doc("DocType", web_form.doc_type)
		doctype.fields = [df for df in doctype.fields if df.fieldname != "roles"]
		doctype.save()

		web_form = frappe.get_doc("Web Form", web_form.name)
		with self.assertRaisesRegex(frappe.ValidationError, "Following fields are missing"):
			web_form.validate_submission(frappe.new_doc(web_form.doc_type))

	@unittest.skipIf(
		frappe.conf.db_type == "sqlite",
		"SQLite keeps varchar and text columns as one type, so a Data to Long Text change leaves the column as it was.",
	)
	def test_field_deleted_from_desk_is_not_restored_over_a_column_of_another_type(self):
		web_form = self.new_web_form(
			"Test Web Form Desk Retyped Field", fields=[named_field("First Name"), named_field("Notes")]
		)
		doctype = frappe.get_doc("DocType", web_form.doc_type)
		doctype.fields[1].fieldtype = "Long Text"
		doctype.save()
		frappe.get_doc({"doctype": web_form.doc_type, "notes": "x" * 500}).insert()
		doctype.reload()
		doctype.fields = [df for df in doctype.fields if df.fieldname != "notes"]
		doctype.save()

		web_form = frappe.get_doc("Web Form", web_form.name)
		web_form.introduction_text = "Saved again"
		with self.assertRaisesRegex(frappe.ValidationError, "still has another type"):
			web_form.save()

	def test_empty_column_is_not_restored_with_another_type(self):
		web_form = self.new_web_form(
			"Test Web Form Desk Empty Column", fields=[named_field("First Name"), named_field("Code")]
		)
		frappe.get_doc({"doctype": web_form.doc_type, "first_name": "Faris"}).insert()
		doctype = frappe.get_doc("DocType", web_form.doc_type)
		doctype.fields = [df for df in doctype.fields if df.fieldname != "code"]
		doctype.save()

		web_form = frappe.get_doc("Web Form", web_form.name)
		web_form.web_form_fields[1].fieldtype = "Int"
		with self.assertRaisesRegex(frappe.ValidationError, "still has another type"):
			web_form.save()

	def test_fixture_insert_keeps_created_doctype(self):
		source = self.new_web_form("Test Web Form Fixture Source")
		frappe.get_doc({"doctype": source.doc_type, "first_name": "Faris"}).insert()
		fixture = frappe.copy_doc(source)
		fixture.title = "Test Web Form Fixture Copy"
		fixture.route = "test-web-form-fixture-copy"
		fixture.created_new_doctype = 1
		self.addCleanup(
			lambda: frappe.delete_doc("Web Form", fixture.name, force=True, ignore_permissions=True)
		)
		with patch.dict(frappe.flags, {"in_import": True}):
			fixture.insert()

		self.assertEqual((fixture.doc_type, fixture.created_new_doctype), (source.doc_type, 1))

	def test_fixture_insert_keeps_fieldname_retyped_from_desk(self):
		source = self.new_web_form("Test Web Form Fixture Retyped", fields=[named_field("Notes")])
		doctype = frappe.get_doc("DocType", source.doc_type)
		doctype.fields[0].fieldtype = "Small Text"
		doctype.save()
		frappe.delete_doc("Web Form", source.name, force=True)

		fixture = frappe.copy_doc(source)
		fixture.created_new_doctype = 1
		with patch.dict(frappe.flags, {"in_import": True}):
			fixture.insert()

		self.assertEqual(fixture.web_form_fields[0].fieldname, "notes")

	def test_restored_web_form_keeps_its_created_doctype(self):
		from frappe.core.doctype.deleted_document.deleted_document import restore

		web_form = self.new_web_form("Test Web Form Restored")
		frappe.delete_doc("Web Form", web_form.name)
		restore(frappe.db.get_value("Deleted Document", {"deleted_name": web_form.name}), alert=False)

		self.assertEqual(frappe.db.get_value("Web Form", web_form.name, "created_new_doctype"), 1)

	@unittest.skipIf(
		frappe.conf.db_type == "sqlite",
		"SQLite keeps varchar and text columns as one type, so a Data to Long Text change leaves the column as it was.",
	)
	def test_recreate_refuses_a_column_changed_from_desk(self):
		web_form = self.new_web_form("Test Web Form Recreate Retyped", fields=[named_field("Notes")])
		doctype = frappe.get_doc("DocType", web_form.doc_type)
		doctype.fields[0].fieldtype = "Long Text"
		doctype.save()
		frappe.get_doc({"doctype": web_form.doc_type, "notes": "x" * 500}).insert()
		frappe.delete_doc("DocType", web_form.doc_type, force=True)

		web_form = frappe.get_doc("Web Form", web_form.name)
		with self.assertRaisesRegex(frappe.ValidationError, "has another type"):
			web_form.recreate_doctype()
		self.assertFalse(frappe.db.exists("DocType", web_form.doc_type))

	def test_new_field_named_like_a_field_kept_on_the_doctype(self):
		for deleted_in_desk in (False, True):
			with self.subTest(deleted_in_desk=deleted_in_desk):
				web_form = self.new_web_form(
					f"Test Web Form Kept Field Name {cint(deleted_in_desk)}",
					fields=[named_field("First Name"), named_field("Phone")],
				)
				web_form.web_form_fields.pop()
				web_form.save()
				if deleted_in_desk:
					# the column and its data stay
					doctype = frappe.get_doc("DocType", web_form.doc_type)
					doctype.fields = [df for df in doctype.fields if df.fieldname != "phone"]
					doctype.save()
					web_form = frappe.get_doc("Web Form", web_form.name)

				frappe.clear_messages()
				web_form.append("web_form_fields", make_field("Phone", "Int" if deleted_in_desk else "Data"))
				web_form.save()

				self.assertEqual(web_form.web_form_fields[-1].fieldname, "phone_2")
				messages = [m.get("message") for m in frappe.get_message_log()]
				self.assertEqual(any("Get Fields" in m for m in messages), not deleted_in_desk)

	def test_sync_fields_to_doctype_keeps_desk_break_with_web_form_prefix(self):
		web_form = self.new_web_form(
			"Test Web Form Prefixed Desk Break", fields=[named_field("First Name"), named_field("Last Name")]
		)
		self.add_desk_row(
			web_form.doc_type,
			{"fieldname": "web_form_break_desk", "label": "Desk", "fieldtype": "Section Break"},
		)
		web_form.reload()
		web_form.web_form_fields.reverse()
		for idx, row in enumerate(web_form.web_form_fields, 1):
			row.idx = idx
		web_form.save()

		self.assertTrue(frappe.get_meta(web_form.doc_type).has_field("web_form_break_desk"))

	def test_default_must_fit_its_column(self):
		rejected = (
			("Int", "1.5"),
			("Float", "1e3"),
			("Check", "2"),
			("Duration", "abc"),
			("Rating", "5"),
			("Date", "2026-13-45"),
			("Datetime", "abc"),
			("Time", "abc"),
			("JSON", "{"),
			("Int", "99999999999"),
			("Currency", "1" * 13),
			("Date", "2026-W03-4"),
			("Time", "10:30:00+05:30"),
		)
		for fieldtype, default in rejected:
			with (
				self.subTest(fieldtype=fieldtype, default=default),
				self.assertRaises(frappe.ValidationError),
			):
				self.new_web_form(
					f"Test Web Form Default {fieldtype} {default}",
					fields=[make_field("Amount", fieldtype, default=default)],
				)

		accepted = (("Float", "-2.5"), ("Rating", "0.6"), ("Date", "Today"), ("JSON", '{"a": 1}'))
		web_form = self.new_web_form(
			"Test Web Form Valid Defaults",
			fields=[make_field(f"Value {i}", t, default=v) for i, (t, v) in enumerate(accepted)],
		)
		frappe.get_doc({"doctype": web_form.doc_type}).insert(ignore_permissions=True)

	def test_settings_save_while_created_doctype_is_deleted(self):
		web_form = self.new_web_form("Test Web Form Deleted DocType Settings", published=1)
		doctype = web_form.doc_type
		frappe.delete_doc("DocType", doctype, force=True)

		with test_user(roles=["Website Manager"]) as user, self.set_user(user.name):
			web_form = frappe.get_doc("Web Form", web_form.name)
			web_form.published = 0
			web_form.save()
			saved = frappe.db.get_value("Web Form", web_form.name, ["published", "doc_type"])
			self.assertEqual(saved, (0, doctype))

			web_form.web_form_fields[0].label = "Given Name"
			web_form.save()

		web_form.recreate_doctype()
		self.assertEqual(self.get_docfield(web_form, "first_name").label, "Given Name")

	def test_new_doctype_skips_the_name_of_a_deleted_one_still_used_by_a_form(self):
		prefix = "Test Web Form Name Clash ".ljust(52, "x")
		first = self.new_web_form(f"{prefix} One")
		frappe.delete_doc("DocType", first.doc_type, force=True)

		second = self.new_web_form(f"{prefix} Two")
		self.assertNotEqual(second.doc_type, first.doc_type)

	def test_deleted_doctype_still_blocks_a_web_form_that_did_not_create_it(self):
		from frappe.core.doctype.doctype.test_doctype import new_doctype

		doctype = new_doctype(fields=[named_field("First Name")]).insert()
		self.addCleanup(self.delete_web_form_and_doctype, "", doctype.name)
		web_form = self.new_web_form(
			"Test Web Form Deleted Linked DocType", doc_type=doctype.name, fields=[named_field("First Name")]
		)
		frappe.delete_doc("DocType", doctype.name, force=True)

		web_form = frappe.get_doc("Web Form", web_form.name)
		web_form.published = 0
		with self.assertRaises(frappe.LinkValidationError):
			web_form.save()

	def test_sync_fields_to_doctype_leaves_custom_fields_alone(self):
		web_form = self.new_web_form("Test Web Form Custom Field")
		create_custom_field(
			web_form.doc_type, {"label": "Region", "fieldname": "region", "fieldtype": "Data"}
		)

		self.add_field(web_form, "Region")
		fieldnames = [df.fieldname for df in frappe.get_meta(web_form.doc_type).fields]
		self.assertEqual(fieldnames.count("region"), 1)

	def test_fieldnames_of_the_created_doctype(self):
		web_form = self.new_web_form("Test Web Form Desk Fieldnames")
		self.add_desk_row(web_form.doc_type, make_field("Second Phone", fieldname="2nd_phone"))
		self.add_desk_row(
			web_form.doc_type, make_field("Status", "Select", fieldname="status", options="New", reqd=1)
		)
		self.add_desk_row(web_form.doc_type, named_field("Notes", "Small Text"))

		web_form.reload()
		# brought in with Get Fields
		web_form.append("web_form_fields", make_field("Second Phone", fieldname="2nd_phone"))
		# a new field with a Desk field's label
		web_form.append("web_form_fields", make_field("Status"))
		# a typed Desk fieldname is reused only with its type
		web_form.append("web_form_fields", make_field("Score", "Int", fieldname="notes"))
		web_form.append("web_form_fields", make_field("Remarks", "Small Text", fieldname="notes"))
		web_form.save()

		self.assertEqual(
			[d.fieldname for d in web_form.web_form_fields],
			["first_name", "2nd_phone", "status_2", "notes_2", "notes"],
		)
		status = self.get_docfield(web_form, "status")
		self.assertEqual((status.fieldtype, status.reqd), ("Select", 1))
		self.assertEqual(self.get_docfield(web_form, "status_2").label, "Status")
		notes = self.get_docfield(web_form, "notes")
		self.assertEqual((notes.fieldtype, notes.label), ("Small Text", "Remarks"))

	def test_invalid_field_does_not_roll_back_the_callers_work(self):
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Caller's work"}).insert()
		frappe.db.savepoint("caller")
		with self.assertRaisesRegex(frappe.ValidationError, "valid DocType"):
			self.new_web_form(
				"Test Web Form Caller Work", fields=[named_field("Bad", "Link", options="No Such DocType")]
			)
		# runs before the commit in delete_web_form_and_doctype
		self.addCleanup(frappe.delete_doc, "ToDo", todo.name, force=True)

		frappe.db.rollback(save_point="caller")
		self.assertTrue(frappe.db.exists("ToDo", todo.name))
		self.assertFalse(frappe.db.exists("DocType", "webform-test-web-form-caller-work"))

	def test_delete_all_removes_created_doctype_with_its_web_form_and_report(self):
		for with_record in (False, True):
			with self.subTest(with_record=with_record):
				web_form = self.new_web_form(f"Test Web Form Delete All {cint(with_record)}")
				doctype = web_form.doc_type
				if with_record:
					frappe.get_doc({"doctype": doctype, "first_name": "Faris"}).insert()
				report = frappe.get_doc(
					{
						"doctype": "Report",
						"report_name": f"{doctype} Report",
						"ref_doctype": doctype,
						"report_type": "Report Builder",
						"is_standard": "No",
					}
				).insert()

				docs = get_linked_docs_to_delete("DocType", doctype)["docs"]
				expected = {("Web Form", web_form.name), ("Report", report.name)}
				self.assertLessEqual(expected, {(d["doctype"], d["name"]) for d in docs})

				delete_all_linked_docs(docs, "DocType", doctype)
				for deleted in (*expected, ("DocType", doctype)):
					self.assertFalse(frappe.db.exists(*deleted))

	def test_sync_fields_to_doctype_rejects_incompatible_fieldtype(self):
		web_form = self.new_web_form("Test Web Form Sync Incompatible")
		record = frappe.get_doc({"doctype": web_form.doc_type, "first_name": "Faris"}).insert()
		column_type = frappe.db.get_column_type(web_form.doc_type, "first_name")

		web_form.web_form_fields[0].fieldtype = "Int"
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be changed from Data to Int"):
			web_form.save()

		self.assertEqual(frappe.db.get_value("DocField", {"parent": web_form.doc_type}, "fieldtype"), "Data")
		self.assertEqual(frappe.db.get_column_type(web_form.doc_type, "first_name"), column_type)

		# an empty table takes any change
		record.delete()
		web_form.reload()
		web_form.web_form_fields[0].fieldtype = "Int"
		web_form.save()
		self.assertEqual(self.get_docfield(web_form, "first_name").fieldtype, "Int")

	def test_sync_fields_to_doctype_changes_table_to_table_multiselect_with_records(self):
		web_form = self.new_web_form(
			"Test Web Form Sync Table MultiSelect",
			fields=[
				named_field("First Name"),
				named_field("Roles", "Table", options="Has Role"),
			],
		)
		record = frappe.get_doc(
			{"doctype": web_form.doc_type, "first_name": "Faris", "roles": [{"role": "Desk User"}]}
		).insert()
		self.addCleanup(record.delete)

		for fieldtype in ("Table MultiSelect", "Table"):
			web_form.reload()
			web_form.web_form_fields[1].fieldtype = fieldtype
			web_form.save()

			self.assertEqual(self.get_docfield(web_form, "roles").fieldtype, fieldtype)
			record.reload()
			self.assertEqual([d.role for d in record.roles], ["Desk User"])

	def test_new_doctype_names_fields_added_without_fieldname(self):
		web_form = self.new_web_form(
			"Test Web Form Builder DocType",
			fields=[
				make_field("Full Name"),
				make_field("Full Name"),
				make_field("Owner"),
				{"fieldtype": "Section Break"},
				{"fieldtype": "Int"},
				make_field("More", "Page Break"),
				make_field("Notes?", "Small Text"),
			],
		)

		rows = web_form.web_form_fields
		fieldnames = [d.fieldname for d in rows]
		section, page = (f"web_form_break_{rows[i].name}".lower() for i in (3, 5))
		self.assertEqual(fieldnames, ["full_name", "full_name_2", "owner_2", section, "int", page, "notes"])

		meta = frappe.get_meta(web_form.doc_type)
		for fieldname in fieldnames:
			self.assertTrue(meta.has_field(fieldname), fieldname)
		self.assertEqual([df.label for df in meta.get("fields", {"fieldtype": "Tab Break"})], ["More"])
		self.assertEqual((web_form.web_form_fields[4].label, meta.get_field("int").label), ("Int", "Int"))

	def test_fieldnames_are_made_valid_for_the_doctype(self):
		long_label = "A" * 70
		max_length = frappe.db.MAX_COLUMN_LENGTH - 1
		cases = {
			"Reserved And Long": [
				(make_field("Meta"), "meta_2"),
				(make_field("Save"), "save_2"),
				(make_field("Autoname"), "autoname_2"),
				(make_field(long_label), "a" * max_length),
				(make_field(long_label), "a" * (max_length - 2) + "_2"),
			],
			"Typed": [
				(make_field("Upper", fieldname="UPPER"), "upper"),
				(make_field("A B", fieldname="a.b"), "a_b"),
				(make_field("Mine", fieldname="My Field"), "my_field"),
				(make_field("???", "Int"), "int"),
				(make_field("Café"), "cafe"),
			],
			"Digit First": [
				(make_field("1st Choice"), "field_1st_choice"),
				(make_field("2"), "field_2"),
				(make_field("Three", fieldname="3"), "field_3"),
				(make_field("9" * 70), "field_" + "9" * (max_length - len("field_"))),
			],
		}
		for title, rows in cases.items():
			with self.subTest(title):
				fields = [field for field, _ in rows]
				expected = [fieldname for _, fieldname in rows]
				web_form = self.new_web_form(f"Test Web Form Fieldnames {title}", fields=fields)
				self.assertEqual([d.fieldname for d in web_form.web_form_fields], expected)
				docfields = frappe.get_meta(web_form.doc_type).fields
				self.assertEqual([df.fieldname for df in docfields], expected)

	def test_new_doctype_names_differ_for_long_titles_with_same_start(self):
		first = self.new_web_form("Test Web Form " + "Long Title " * 6 + "One")
		second = self.new_web_form("Test Web Form " + "Long Title " * 6 + "Two")

		self.assertTrue(frappe.db.exists("DocType", first.doc_type))
		self.assertTrue(f"webform-{first.name}".startswith(first.doc_type))
		self.assertEqual(second.doc_type, f"{first.doc_type}-1")
		self.assertLessEqual(len(second.doc_type), frappe.db.MAX_COLUMN_LENGTH - len("tab"))

	def test_existing_doctype_does_not_name_fields(self):
		web_form = self.new_web_form(
			"Test Web Form Unnamed Field", fields=[make_field("Made Up")], doc_type="Event"
		)

		self.assertFalse(web_form.web_form_fields[0].fieldname)

	def test_sync_fields_to_doctype_does_not_apply_to_manually_selected_doctype(self):
		from frappe.core.doctype.doctype.test_doctype import new_doctype

		custom_doctype = new_doctype(
			"Test Web Form Manual DocType",
			fields=[named_field("Existing Field")],
		).insert()
		self.addCleanup(self.delete_web_form_and_doctype, "", custom_doctype.name)

		with self.assertRaises(frappe.ValidationError):
			self.new_web_form(
				"Test Web Form Manual DocType Selection",
				fields=[named_field("Existing Field"), named_field("Not On DocType")],
				doc_type=custom_doctype.name,
			)

		self.assertFalse(frappe.get_meta(custom_doctype.name).has_field("not_on_doctype"))

	def test_created_new_doctype_is_set_only_by_the_server(self):
		web_form = self.new_web_form(
			"Test Web Form Preset Created Flag",
			fields=[named_field("Title")],
			doc_type="Note",
			created_new_doctype=1,
		)
		self.assertEqual(web_form.created_new_doctype, 0)

		with self.assertRaises(frappe.LinkValidationError):
			self.new_web_form(
				"Test Web Form Fake Owner", doc_type="webform-does-not-exist", created_new_doctype=1
			)

		owner = self.new_web_form("Test Web Form Flag Owner")
		other = self.new_web_form("Test Web Form Flag Other", doc_type=owner.doc_type)

		with test_user(roles=["System Manager", "Website Manager"]) as user, self.set_user(user.name):
			other = frappe.get_doc("Web Form", other.name)
			other.created_new_doctype = 1
			other.web_form_fields[0].label = "Overwritten"
			other.save()

			owner = frappe.get_doc("Web Form", owner.name)
			owner.created_new_doctype = 0
			owner.save()

			doctype = frappe.get_doc("DocType", owner.doc_type)
			self.assertEqual(other.created_new_doctype, 0)
			self.assertEqual(owner.created_new_doctype, 1)
			self.assertEqual(doctype.fields[0].label, "First Name")

			owner.doc_type = "Note"
			with self.assertRaisesRegex(frappe.ValidationError, "DocType cannot be changed"):
				owner.save()

	def test_row_and_desk_default_are_checked_when_the_form_changes_the_type(self):
		for row_default, desk_default in (("2026-01-05", "TBD"), ("TBD", "2026-01-05")):
			with self.subTest(row_default=row_default):
				web_form = self.new_web_form(
					f"Test Web Form Default {row_default}",
					fields=[named_field("Qty", "Int"), named_field("Starts", default=row_default)],
				)
				doctype = frappe.get_doc("DocType", web_form.doc_type)
				doctype.fields[0].default = "1.0"
				doctype.fields[1].default = desk_default
				doctype.save()

				web_form.reload()
				web_form.introduction_text = "Unrelated change"
				web_form.save()

				web_form.web_form_fields[1].fieldtype = "Date"
				with self.assertRaisesRegex(frappe.ValidationError, "not a valid Date value"):
					web_form.save()

	def test_new_row_above_saved_row_does_not_take_its_fieldname(self):
		web_form = self.new_web_form("Test Web Form Row Above Saved")
		row = web_form.append("web_form_fields", named_field("First Name"))
		web_form.web_form_fields.reverse()
		for idx, d in enumerate(web_form.web_form_fields, 1):
			d.idx = idx
		web_form.save()

		self.assertEqual([d.fieldname for d in web_form.web_form_fields], ["first_name_2", "first_name"])
		self.assertEqual(row.fieldname, "first_name_2")

	def test_saved_fieldname_cannot_be_changed(self):
		web_form = self.new_web_form("Test Web Form Rename Fieldname")
		web_form.web_form_fields[0].fieldname = "given_name"

		with self.assertRaisesRegex(frappe.ValidationError, "cannot be changed"):
			web_form.save()

		web_form.reload()
		web_form.append("web_form_fields", {"fieldname": "given_name", "label": "Given", "fieldtype": "Data"})
		web_form.save()
		self.assertTrue(self.get_docfield(web_form, "given_name"))

	def test_selected_doctype_cannot_be_cleared(self):
		web_form = self.new_web_form(
			"Test Web Form Clear DocType", fields=[named_field("Title")], doc_type="Note"
		)
		web_form.doc_type = ""

		with self.assertRaisesRegex(frappe.MandatoryError, "Select a DocType"):
			web_form.save()

	@run_only_if(db_type_is.MARIADB)
	def test_failed_doctype_creation_leaves_nothing_behind(self):
		too_many = [{"label": f"Field {i}", "fieldtype": "Data"} for i in range(200)]
		title = "Test Web Form Row Size Too Large"
		with self.assertRaisesRegex(frappe.db.OperationalError, "Row size too large"):
			self.new_web_form(title, fields=too_many)

		self.assertFalse(frappe.db.exists("Web Form", {"title": title}))
		self.assertFalse(frappe.db.exists("DocType", "webform-test-web-form-row-size-too-large"))
		self.assertFalse(frappe.db.table_exists("webform-test-web-form-row-size-too-large", cached=False))

		# on update the Web Form stays, without a DocType
		web_form = self.new_web_form(
			"Test WF Update Failure", fields=[named_field("Details", "Section Break")]
		)
		web_form.reload()
		web_form.extend("web_form_fields", too_many)
		with self.assertRaisesRegex(frappe.db.OperationalError, "Row size too large"):
			web_form.save()

		self.assertTrue(frappe.db.exists("Web Form", web_form.name))
		self.assertFalse(frappe.db.get_value("Web Form", web_form.name, "doc_type"))
		self.assertFalse(frappe.db.exists("DocType", "webform-test-wf-update-failure"))

	def test_doctype_is_created_on_first_save_with_a_field(self):
		web_form = self.new_web_form(
			"Test WF Deferred",
			fields=[named_field("Details", "Section Break")],
		)
		doctype_name = "webform-test-wf-deferred"

		self.assertFalse(web_form.doc_type)
		self.assertFalse(frappe.db.exists("DocType", doctype_name))

		web_form.published = 1
		with self.assertRaisesRegex(frappe.ValidationError, "Add a field"):
			web_form.save()

		web_form.reload()
		web_form.append("web_form_fields", make_field("First Name"))
		web_form.save()

		self.assertEqual(web_form.doc_type, doctype_name)
		self.assertEqual(frappe.db.get_value("Web Form", web_form.name, "created_new_doctype"), 1)
		self.assertTrue(frappe.get_meta(doctype_name).has_field("first_name"))

	def test_fieldtype_change_checks_values_against_the_new_length(self):
		web_form = self.new_web_form(
			"Test Web Form Shrink Fieldtype",
			fields=[named_field("Notes", "Small Text")],
		)
		frappe.get_doc({"doctype": web_form.doc_type, "notes": "x" * 500}).insert()
		web_form.web_form_fields[0].fieldtype = "Data"

		with self.assertRaisesRegex(frappe.ValidationError, "too long"):
			web_form.save()
		self.assertEqual(self.get_docfield(web_form, "notes").fieldtype, "Small Text")

		web_form.reload()
		web_form.web_form_fields[0].update({"fieldtype": "Data", "max_length": 600})
		web_form.save()
		self.assertEqual(self.get_docfield(web_form, "notes").length, 600)

	def test_max_length_and_precision_reach_the_doctype(self):
		web_form = self.new_web_form(
			"Test Web Form Length Precision",
			fields=[named_field("Code", max_length=200), named_field("Rate", "Float", precision="2")],
		)
		self.assertEqual(self.get_docfield(web_form, "code").length, 200)
		self.assertEqual(self.get_docfield(web_form, "rate").precision, "2")

		web_form.web_form_fields[0].max_length = 300
		web_form.save()

		self.assertEqual(self.get_docfield(web_form, "code").length, 300)
		columns = frappe.db.get_table_columns_description(get_table_name(web_form.doc_type))
		self.assertEqual(next(c.type for c in columns if c.name == "code"), "varchar(300)")

	def test_reimported_form_keeps_its_breaks_on_the_doctype(self):
		web_form = self.new_web_form(
			"Test Web Form Reimport Breaks",
			fields=[named_field("First Name"), make_field("More", "Section Break"), named_field("Last Name")],
		)
		old_names = {row.name for row in web_form.web_form_fields}
		exported = web_form.as_dict(convert_dates_to_str=True)
		import_doc(strip_default_fields(web_form, exported))

		web_form = frappe.get_doc("Web Form", web_form.name)
		self.assertTrue(frappe.db.exists("DocType", web_form.doc_type))
		self.assertFalse(old_names & {row.name for row in web_form.web_form_fields})
		first_name, more, last_name = web_form.web_form_fields
		web_form.web_form_fields = [first_name, last_name, more]
		for idx, row in enumerate(web_form.web_form_fields, 1):
			row.idx = idx
		web_form.save()

		self.assertEqual(self.get_labels(web_form.doc_type), ["First Name", "Last Name", "More"])

	def test_break_changed_to_field_and_back_gets_new_fieldnames(self):
		web_form = self.new_web_form(
			"Test Web Form Break Retyped",
			fields=[named_field("First Name"), make_field("More", "Section Break"), named_field("Last Name")],
		)
		frappe.get_doc({"doctype": web_form.doc_type, "first_name": "Jane"}).insert()
		row = web_form.web_form_fields[1]
		row.fieldtype, row.label = "Data", "Phone"
		web_form.save()
		self.assertEqual(row.fieldname, "phone")

		frappe.db.set_value(web_form.doc_type, {"first_name": "Jane"}, "phone", "123")
		row.fieldtype = "Column Break"
		web_form.save()
		self.assertTrue(row.fieldname.startswith("web_form_break_"))
		self.assertEqual(self.get_docfield(web_form, "phone").fieldtype, "Data")

	def test_imported_form_with_deleted_doctype_saves_other_changes(self):
		web_form = self.new_web_form(
			"Test Web Form Imported Deleted",
			fields=[named_field("First Name"), make_field("More", "Section Break")],
		)
		import_doc(strip_default_fields(web_form, web_form.as_dict(convert_dates_to_str=True)))
		frappe.delete_doc("DocType", web_form.doc_type, force=True)

		web_form = frappe.get_doc("Web Form", web_form.name)
		web_form.web_form_fields[1].fieldname = ""
		web_form.introduction_text = "Changed"
		web_form.save()

	def test_recreate_builds_doctype_from_saved_fields(self):
		web_form = self.new_web_form("Test Web Form Recreate Saved")
		frappe.delete_doc("DocType", web_form.doc_type, force=True)

		web_form = frappe.get_doc("Web Form", web_form.name)
		web_form.append("web_form_fields", named_field("Unsaved"))
		web_form.recreate_doctype()

		self.assertFalse(frappe.get_meta(web_form.doc_type).has_field("unsaved"))

	def test_non_ascii_title_creates_doctype(self):
		web_form = self.new_web_form("Test WF Café Signup")
		self.assertEqual(web_form.doc_type, "webform-test-wf-cafe-signup")
		self.assertTrue(frappe.db.exists("DocType", web_form.doc_type))

		web_form = self.new_web_form("日本語フォーム")
		self.assertRegex(web_form.doc_type, r"^webform-[0-9a-f]{10}$")
		self.assertTrue(frappe.db.exists("DocType", web_form.doc_type))

	def test_standard_web_form_needs_module(self):
		for module in (None, "Custom"):
			with self.assertRaisesRegex(frappe.MandatoryError, "Select the module"):
				self.new_web_form("Test WF Standard", module=module, is_standard=1)

		self.assertFalse(frappe.db.exists("DocType", "webform-test-wf-standard"))

		web_form = self.new_web_form("Test WF Standard Custom Module", module="Custom")
		web_form.reload()
		web_form.is_standard = 1
		with self.assertRaisesRegex(frappe.MandatoryError, "Select the module"):
			web_form.save()
		self.assertEqual(frappe.db.get_value("DocType", web_form.doc_type, "custom"), 1)

		# in developer mode a standard form exports into the app
		web_forms_path = os.path.join(get_module_path("Desk"), "web_form")
		created_web_forms_path = not os.path.exists(web_forms_path)
		self.addCleanup(
			shutil.rmtree,
			web_forms_path
			if created_web_forms_path
			else os.path.join(web_forms_path, "test_wf_standard_with_doctype"),
			ignore_errors=True,
		)
		web_form = self.new_web_form(
			"Test WF Standard With DocType",
			fields=[named_field("Title")],
			doc_type="Note",
			module=None,
			is_standard=1,
		)
		self.assertEqual(web_form.module, "Desk")

	def enable_developer_mode(self, web_form_name):
		previous = frappe.local.conf.developer_mode
		frappe.local.conf.developer_mode = 1
		self.addCleanup(lambda: frappe.local.conf.update(developer_mode=previous))

		module_path = get_module_path("Website")
		for path in (
			("web_form", frappe.scrub(web_form_name)),
			("doctype", frappe.scrub(f"webform-{web_form_name}")),
		):
			self.addCleanup(shutil.rmtree, os.path.join(module_path, *path), ignore_errors=True)

	def assert_doctype_exported(self, web_form):
		self.assertEqual(
			frappe.db.get_value("DocType", web_form.doc_type, ["custom", "module"]), (0, "Website")
		)
		path = get_doc_path("Website", "DocType", web_form.doc_type)
		self.assertTrue(os.path.exists(os.path.join(path, frappe.scrub(web_form.doc_type) + ".json")))

		path = get_doc_path("Website", "Web Form", web_form.name)
		with open(os.path.join(path, frappe.scrub(web_form.name) + ".json")) as f:
			self.assertEqual(json.load(f)["doc_type"], web_form.doc_type)

	def test_standard_web_form_exports_created_doctype(self):
		self.enable_developer_mode("test-wf-standard-export")
		web_form = self.new_web_form("Test WF Standard Export", is_standard=1)
		web_form.reload()

		self.assert_doctype_exported(web_form)

		self.add_field(web_form, "Last Name")
		self.assertTrue(self.get_docfield(web_form, "last_name"))

	def test_ticking_is_standard_exports_created_doctype(self):
		self.enable_developer_mode("test-wf-standard-later")
		web_form = self.new_web_form("Test WF Standard Later")
		self.assertEqual(frappe.db.get_value("DocType", web_form.doc_type, "custom"), 1)

		web_form.reload()
		web_form.is_standard = 1
		web_form.save()

		self.assert_doctype_exported(web_form)

	def test_standard_web_form_needs_an_app_module(self):
		module = frappe.get_doc(
			{
				"doctype": "Module Def",
				"module_name": "Test WF Appless Module",
				"custom": 1,
				"app_name": "frappe",
			}
		).insert()
		self.addCleanup(frappe.delete_doc, "Module Def", module.name, force=True)

		with self.assertRaisesRegex(frappe.ValidationError, "belongs to an app"):
			self.new_web_form("Test WF Appless Module Form", module=module.name, is_standard=1)

		self.assertFalse(frappe.db.exists("DocType", "webform-test-wf-appless-module-form"))

	def test_deleted_created_doctype_can_be_recreated(self):
		web_form = self.new_web_form("Test Web Form Recreate Deleted DocType")
		doctype_name = web_form.doc_type
		record = frappe.get_doc({"doctype": doctype_name, "first_name": "Ada"}).insert()
		frappe.delete_doc("DocType", doctype_name, force=True)
		frappe.db.commit()  # nosemgrep

		web_form = frappe.get_doc("Web Form", web_form.name)
		run_onload(web_form)
		self.assertTrue(web_form.get_onload().get("created_doctype_deleted"))

		with test_user(roles=["Website Manager"]) as user, self.set_user(user.name):
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc("Web Form", web_form.name).recreate_doctype()
		self.assertFalse(frappe.db.exists("DocType", doctype_name))

		web_form.recreate_doctype()
		self.assertEqual(frappe.db.get_value("Web Form", web_form.name, "doc_type"), doctype_name)
		self.assertTrue(frappe.get_meta(doctype_name).has_field("first_name"))
		self.assertEqual(frappe.db.get_value(doctype_name, record.name, "first_name"), "Ada")

		web_form.reload()
		run_onload(web_form)
		self.assertFalse(web_form.get_onload().get("created_doctype_deleted"))
