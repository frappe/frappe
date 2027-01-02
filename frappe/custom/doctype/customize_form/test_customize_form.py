# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import json

import frappe
from frappe.core.doctype.doctype.doctype import InvalidFieldNameError
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import (
	delete_audit_records,
	delete_committed_docs,
	drop_columns,
	drop_test_doctypes,
	make_test_records_for_doctype,
	recording_audit_records,
	recording_inserts,
)

EXTRA_TEST_RECORD_DEPENDENCIES = ["Custom Field", "Property Setter"]


class TestCustomizeForm(IntegrationTestCase):
	@classmethod
	def tearDownClass(cls):
		try:
			# deleting a custom field keeps its column
			drop_columns("Event", "custom_test_field", "custom_test_add_custom_field_via_customize_form")
		finally:
			super().tearDownClass()

	def insert_custom_field(self):
		frappe.delete_doc_if_exists("Custom Field", "Event-custom_test_field")
		self.field = frappe.get_doc(
			{
				"doctype": "Custom Field",
				"fieldname": "custom_test_field",
				"dt": "Event",
				"label": "Test Custom Field",
				"description": "A Custom Field for Testing",
				"fieldtype": "Select",
				"in_list_view": 1,
				"options": "\nCustom 1\nCustom 2\nCustom 3",
				"default": "Custom 3",
				"insert_after": frappe.get_meta("Event").fields[-1].fieldname,
			}
		).insert()

	def setUp(self):
		self.audit_records = self.enterContext(recording_audit_records())
		self.property_setters = self.enterContext(recording_inserts("Property Setter"))["Property Setter"]
		self.insert_custom_field()
		frappe.db.delete("Property Setter", dict(doc_type="Event"))
		frappe.db.commit()
		frappe.clear_cache(doctype="Event")

	def tearDown(self):
		frappe.delete_doc("Custom Field", self.field.name)
		# customizing runs DDL, which commits, so remove the audit rows the test wrote
		delete_audit_records(self.audit_records)
		frappe.db.delete("Currency", {"name": "Length Test"})
		frappe.db.commit()
		# and the property setters, with the column changes they made
		setters = list(self.property_setters)
		doctypes = set(frappe.get_all("Property Setter", {"name": ("in", setters or [""])}, pluck="doc_type"))
		delete_committed_docs("Property Setter", *setters)
		for doctype in doctypes:
			frappe.db.updatedb(doctype)
		frappe.clear_cache(doctype="Event")

	def get_customize_form(self, doctype=None):
		d = frappe.get_doc("Customize Form")
		if doctype:
			d.doc_type = doctype
		d.run_method("fetch_to_customize")
		return d

	def test_fetch_to_customize(self):
		d = self.get_customize_form()
		self.assertEqual(d.doc_type, None)
		self.assertEqual(len(d.get("fields")), 0)

		d = self.get_customize_form("Event")
		self.assertEqual(d.doc_type, "Event")
		self.assertEqual(len(d.get("fields")), 49)

		d = self.get_customize_form("Event")
		self.assertEqual(d.doc_type, "Event")

		self.assertEqual(len(d.get("fields")), len(frappe.get_doc("DocType", d.doc_type).fields) + 1)
		self.assertEqual(d.get("fields")[-1].fieldname, self.field.fieldname)
		self.assertEqual(d.get("fields", {"fieldname": "event_type"})[0].in_list_view, 1)

		return d

	def test_save_customization_property(self):
		d = self.get_customize_form("Event")
		self.assertEqual(
			frappe.db.get_value("Property Setter", {"doc_type": "Event", "property": "allow_copy"}, "value"),
			None,
		)

		d.allow_copy = 1
		d.run_method("save_customization")
		self.assertEqual(
			frappe.db.get_value("Property Setter", {"doc_type": "Event", "property": "allow_copy"}, "value"),
			"1",
		)

		d.allow_copy = 0
		d.run_method("save_customization")
		self.assertEqual(
			frappe.db.get_value("Property Setter", {"doc_type": "Event", "property": "allow_copy"}, "value"),
			None,
		)

	def test_save_customization_field_property(self):
		d = self.get_customize_form("Event")
		self.assertEqual(
			frappe.db.get_value(
				"Property Setter",
				{"doc_type": "Event", "property": "reqd", "field_name": "repeat_this_event"},
				"value",
			),
			None,
		)

		repeat_this_event_field = d.get("fields", {"fieldname": "repeat_this_event"})[0]
		repeat_this_event_field.reqd = 1
		d.run_method("save_customization")
		self.assertEqual(
			frappe.db.get_value(
				"Property Setter",
				{"doc_type": "Event", "property": "reqd", "field_name": "repeat_this_event"},
				"value",
			),
			"1",
		)

		repeat_this_event_field = d.get("fields", {"fieldname": "repeat_this_event"})[0]
		repeat_this_event_field.reqd = 0
		d.run_method("save_customization")
		self.assertEqual(
			frappe.db.get_value(
				"Property Setter",
				{"doc_type": "Event", "property": "reqd", "field_name": "repeat_this_event"},
				"value",
			),
			None,
		)

	def test_save_customization_custom_field_property(self):
		d = self.get_customize_form("Event")
		self.assertEqual(frappe.db.get_value("Custom Field", self.field.name, "reqd"), 0)

		custom_field = d.get("fields", {"fieldname": self.field.fieldname})[0]
		custom_field.reqd = 1
		custom_field.no_copy = 1
		d.run_method("save_customization")
		self.assertEqual(frappe.db.get_value("Custom Field", self.field.name, "reqd"), 1)
		self.assertEqual(frappe.db.get_value("Custom Field", self.field.name, "no_copy"), 1)

		custom_field = d.get("fields", {"is_custom_field": True})[0]
		custom_field.reqd = 0
		custom_field.no_copy = 0
		d.run_method("save_customization")
		self.assertEqual(frappe.db.get_value("Custom Field", self.field.name, "reqd"), 0)
		self.assertEqual(frappe.db.get_value("Custom Field", self.field.name, "no_copy"), 0)

	def test_save_customization_new_field(self):
		d = self.get_customize_form("Event")
		last_fieldname = d.fields[-1].fieldname
		d.append(
			"fields",
			{
				"label": "Test Add Custom Field Via Customize Form",
				"fieldtype": "Data",
				"is_custom_field": 1,
			},
		)
		d.run_method("save_customization")

		custom_field_name = "Event-custom_test_add_custom_field_via_customize_form"
		self.assertEqual(
			frappe.db.get_value("Custom Field", custom_field_name, "fieldtype"),
			"Data",
		)

		self.assertEqual(
			frappe.db.get_value("Custom Field", custom_field_name, "insert_after"),
			last_fieldname,
		)

		frappe.delete_doc("Custom Field", custom_field_name)
		self.assertEqual(frappe.db.get_value("Custom Field", custom_field_name), None)

	def test_save_customization_remove_field(self):
		d = self.get_customize_form("Event")
		custom_field = d.get("fields", {"fieldname": self.field.fieldname})[0]
		d.get("fields").remove(custom_field)
		d.run_method("save_customization")

		self.assertEqual(frappe.db.get_value("Custom Field", custom_field.name), None)

		make_test_records_for_doctype("Custom Field")

	def test_reset_to_defaults(self):
		d = frappe.get_doc("Customize Form")
		d.doc_type = "Event"
		d.run_method("reset_to_defaults")

		self.assertEqual(d.get("fields", {"fieldname": "repeat_this_event"})[0].in_list_view, 0)

		make_test_records_for_doctype("Property Setter")

	def test_set_allow_on_submit(self):
		d = self.get_customize_form("Event")
		d.get("fields", {"fieldname": "subject"})[0].allow_on_submit = 1
		d.get("fields", {"fieldname": "custom_test_field"})[0].allow_on_submit = 1
		d.run_method("save_customization")

		d = self.get_customize_form("Event")

		# don't allow for standard fields
		self.assertEqual(d.get("fields", {"fieldname": "subject"})[0].allow_on_submit or 0, 0)

		# allow for custom field
		self.assertEqual(d.get("fields", {"fieldname": "custom_test_field"})[0].allow_on_submit, 1)

	def test_title_field_pattern(self):
		d = self.get_customize_form("Web Form")

		df = d.get("fields", {"fieldname": "title"})[0]

		# invalid fieldname
		df.default = """{doc_type} - {introduction_test}"""
		self.assertRaises(InvalidFieldNameError, d.run_method, "save_customization")

		# space in formatter
		df.default = """{doc_type} - {introduction text}"""
		self.assertRaises(InvalidFieldNameError, d.run_method, "save_customization")

		# valid fieldname
		df.default = """{doc_type} - {introduction_text}"""
		d.run_method("save_customization")

		# valid fieldname with escaped curlies
		df.default = """{{ {doc_type} }} - {introduction_text}"""
		d.run_method("save_customization")

		# undo
		df.default = None
		d.run_method("save_customization")

	def test_core_doctype_customization(self):
		self.assertRaises(frappe.ValidationError, self.get_customize_form, "User")

	def test_save_customization_length_field_property(self):
		# Using Notification Log doctype as it doesn't have any other custom fields
		d = self.get_customize_form("Notification Log")

		new_document_length = 255
		document_name = d.get("fields", {"fieldname": "document_name"})[0]
		document_name.length = new_document_length
		d.run_method("save_customization")

		self.assertEqual(
			frappe.db.get_value(
				"Property Setter",
				{"doc_type": "Notification Log", "property": "length", "field_name": "document_name"},
				"value",
			),
			str(new_document_length),
		)

		if frappe.db.db_type == "sqlite":
			from frappe.database.schema import VARCHAR_CAST_PATTERN

			column_type = frappe.db.get_column_type("Notification Log", "document_name")
			length_match = VARCHAR_CAST_PATTERN.search(column_type or "")
			if length_match is None:
				self.fail(f"Expected a varchar length in {column_type!r}")
			length = int(length_match.group(1))
		else:
			length = frappe.db.sql(
				"""SELECT character_maximum_length
				FROM information_schema.columns
				WHERE table_name = 'tabNotification Log'
				AND column_name = 'document_name'"""
			)[0][0]

		self.assertEqual(length, new_document_length)

	def test_shorten_field_length(self):
		# 180 characters (360 bytes) fit the new length but not the fieldtype's default (140)
		self.insert_event_with_calendar_event_id("é" * 180)

		d = self.get_customize_form("Event")
		d.getone("fields", {"fieldname": "google_calendar_event_id"}).length = 200
		d.run_method("save_customization")

		self.assertEqual(self.get_calendar_event_id_length_setter(), "200")

	def test_shorten_field_length_below_stored_data(self):
		self.insert_event_with_calendar_event_id("x" * 180)

		d = self.get_customize_form("Event")
		d.getone("fields", {"fieldname": "google_calendar_event_id"}).length = 100

		with self.assertRaisesRegex(frappe.ValidationError, "too long"):
			d.run_method("save_customization")
		self.assertIsNone(self.get_calendar_event_id_length_setter())

	def get_calendar_event_id_length_setter(self):
		return frappe.db.get_value(
			"Property Setter",
			{"doc_type": "Event", "property": "length", "field_name": "google_calendar_event_id"},
			"value",
		)

	def insert_event_with_calendar_event_id(self, calendar_event_id):
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "Customize Form length test",
				"starts_on": frappe.utils.now_datetime(),
				"event_type": "Private",
				"google_calendar_event_id": calendar_event_id,
			}
		).insert()
		self.addCleanup(self.reset_event_columns)
		self.addCleanup(delete_committed_docs, "Event", event.name)

	def reset_event_columns(self):
		frappe.db.delete("Property Setter", dict(doc_type="Event"))
		frappe.clear_cache(doctype="Event")
		frappe.db.updatedb("Event")
		frappe.db.commit()  # nosemgrep

	def test_reduce_decimal_length_below_stored_value(self):
		self.insert_currency_with_fraction_value("123456789012345.5")

		for length in (21, 0):
			with self.subTest(length=length):
				with self.assertRaisesRegex(frappe.ValidationError, "cannot be reduced"):
					self.customize_fraction_value(length=length)
				self.assertEqual(self.get_fraction_value_length_setter(), "30")

	def test_reduce_decimal_length_when_values_fit(self):
		self.insert_currency_with_fraction_value("999999999999.5")
		self.customize_fraction_value(length=21)

		self.assertEqual(self.get_fraction_value_length_setter(), "21")
		self.assertEqual(
			frappe.db.get_value("Currency", "Length Test", "smallest_currency_fraction_value"), 999999999999.5
		)

	def test_fields_losing_decimals(self):
		self.insert_currency_with_fraction_value("0.125")
		for length, precision, expected in (
			(30, "2", ["Smallest Currency Fraction Value"]),
			(30, "3", []),
			(30, "", []),
			(0, "2", []),
		):
			with self.subTest(length=length, precision=precision):
				d = self.get_fraction_value_form(length=length, precision=precision)
				self.assertEqual(d.get_fields_losing_decimals(), expected)

	def test_precision_change_resizes_decimal_column(self):
		self.insert_currency_with_fraction_value("0.125")
		self.customize_fraction_value(precision="2")

		column_type = frappe.db.get_column_type("Currency", "smallest_currency_fraction_value")
		self.assertIn("(30,2)", column_type)

	def test_decimal_precision_of_virtual_doctype(self):
		d = self.get_customize_form("RQ Worker")
		d.getone("fields", {"fieldname": "utilization_percent"}).update({"length": 30, "precision": "2"})

		self.assertEqual(d.get_fields_losing_decimals(), [])
		d.validate_resized_decimal_fields()

	def test_reduce_custom_field_length_below_stored_value(self):
		field = self.insert_custom_currency_field("123456789012345.5")
		field.length = 0
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be reduced"):
			field.save()

		frappe.db.set_value("Currency", "Length Test", field.fieldname, "999999999999.5")
		field.reload()
		field.length = 21
		field.save()
		self.assertIn("(21,9)", frappe.db.get_column_type("Currency", field.fieldname))

	def test_reduce_custom_field_length_with_property_setters(self):
		field = self.insert_custom_currency_field("123456789012345.5")
		for prop, value, length, size in (("precision", "2", 21, "(21,2)"), ("length", "30", 0, "(30,2)")):
			with self.subTest(prop=prop):
				frappe.make_property_setter(
					{"doctype": "Currency", "fieldname": field.fieldname, "property": prop, "value": value}
				)
				field.reload()
				field.length = length
				field.save()
				self.assertIn(size, frappe.db.get_column_type("Currency", field.fieldname))

		frappe.db.delete("Property Setter", {"doc_type": "Currency", "property": "precision"})
		frappe.make_property_setter(
			{"doctype": "Currency", "fieldname": field.fieldname, "property": "length", "value": "21"}
		)
		field.reload()
		field.precision = "2"
		field.save()
		field.precision = ""
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be reduced"):
			field.save()

	def insert_custom_currency_field(self, value):
		if frappe.db.db_type == "sqlite":
			self.skipTest("SQLite does not enforce decimal length")

		field = frappe.get_doc(
			doctype="Custom Field", dt="Currency", label="Length Test", fieldtype="Currency", length=30
		).insert()
		self.addCleanup(drop_columns, "Currency", field.fieldname)
		self.addCleanup(field.delete)
		frappe.get_doc(doctype="Currency", currency_name="Length Test").insert()
		frappe.db.set_value("Currency", "Length Test", field.fieldname, value)
		return field

	def get_fraction_value_form(self, **properties):
		d = self.get_customize_form("Currency")
		d.getone("fields", {"fieldname": "smallest_currency_fraction_value"}).update(properties)
		return d

	def customize_fraction_value(self, **properties):
		self.get_fraction_value_form(**properties).run_method("save_customization")

	def get_fraction_value_length_setter(self):
		return frappe.db.get_value(
			"Property Setter",
			{
				"doc_type": "Currency",
				"property": "length",
				"field_name": "smallest_currency_fraction_value",
			},
			"value",
		)

	def insert_currency_with_fraction_value(self, value):
		if frappe.db.db_type == "sqlite":
			self.skipTest("SQLite does not enforce decimal length")

		self.customize_fraction_value(length=30)
		frappe.get_doc(doctype="Currency", currency_name="Length Test").insert()
		frappe.db.set_value("Currency", "Length Test", "smallest_currency_fraction_value", value)

	def test_custom_link(self):
		# runs after tearDown commits the removal of the links; deleting the DocTypes keeps their tables
		self.addCleanup(drop_test_doctypes, "Test Link for Event", "Test Link for Event 1")
		# create a dummy doctype linked to Event
		testdt_name = "Test Link for Event"
		new_doctype(testdt_name, fields=[dict(fieldtype="Link", fieldname="event", options="Event")]).insert()

		testdt_name1 = "Test Link for Event 1"
		new_doctype(
			testdt_name1, fields=[dict(fieldtype="Link", fieldname="event", options="Event")]
		).insert()

		# add a custom link
		d = self.get_customize_form("Event")

		d.append("links", dict(link_doctype=testdt_name, link_fieldname="event", group="Tests"))
		d.append("links", dict(link_doctype=testdt_name1, link_fieldname="event", group="Tests"))

		d.run_method("save_customization")

		frappe.clear_cache()
		event = frappe.get_meta("Event")

		# check links exist
		self.assertTrue([d.name for d in event.links if d.link_doctype == testdt_name])
		self.assertTrue([d.name for d in event.links if d.link_doctype == testdt_name1])

		# check order
		order = json.loads(event.links_order)
		self.assertListEqual(order, [d.name for d in event.links])

		# remove the link
		d = self.get_customize_form("Event")
		d.links = []
		d.run_method("save_customization")

		frappe.clear_cache()
		event = frappe.get_meta("Event")
		self.assertFalse([d.name for d in (event.links or []) if d.link_doctype == testdt_name])

	def test_custom_internal_links(self):
		# add a custom internal link
		frappe.clear_cache()
		d = self.get_customize_form("User Group")

		d.append(
			"links",
			dict(
				link_doctype="User Group Member",
				parent_doctype="User Group",
				link_fieldname="user",
				table_fieldname="user_group_members",
				group="Tests",
				custom=1,
			),
		)

		d.run_method("save_customization")

		frappe.clear_cache()
		user_group = frappe.get_meta("User Group")

		# check links exist
		self.assertTrue([d.name for d in user_group.links if d.link_doctype == "User Group Member"])
		self.assertTrue([d.name for d in user_group.links if d.parent_doctype == "User Group"])

		# remove the link
		d = self.get_customize_form("User Group")
		d.links = []
		d.run_method("save_customization")

		frappe.clear_cache()
		user_group = frappe.get_meta("Event")
		self.assertFalse([d.name for d in (user_group.links or []) if d.link_doctype == "User Group Member"])

	def test_custom_action(self):
		test_route = "/desk/List/DocType"

		# create a dummy action (route)
		d = self.get_customize_form("Event")
		d.append("actions", dict(label="Test Action", action_type="Route", action=test_route))
		d.run_method("save_customization")

		frappe.clear_cache()
		event = frappe.get_meta("Event")

		# check if added to meta
		action = [d for d in event.actions if d.label == "Test Action"]
		self.assertEqual(len(action), 1)
		self.assertEqual(action[0].action, test_route)

		# clear the action
		d = self.get_customize_form("Event")
		d.actions = []
		d.run_method("save_customization")

		frappe.clear_cache()
		event = frappe.get_meta("Event")

		action = [d for d in event.actions if d.label == "Test Action"]
		self.assertEqual(len(action), 0)

	def test_custom_label(self):
		d = self.get_customize_form("Event")

		# add label
		d.label = "Test Rename"
		d.run_method("save_customization")
		self.assertEqual(d.label, "Test Rename")

		# change label
		d.label = "Test Rename 2"
		d.run_method("save_customization")
		self.assertEqual(d.label, "Test Rename 2")

		# saving again to make sure existing label persists
		d.run_method("save_customization")
		self.assertEqual(d.label, "Test Rename 2")

		# clear label
		d.label = ""
		d.run_method("save_customization")
		self.assertEqual(d.label, "")

	def test_change_to_autoincrement_autoname(self):
		d = self.get_customize_form("Event")
		d.autoname = "autoincrement"

		with self.assertRaises(frappe.ValidationError):
			d.run_method("save_customization")

	def test_system_generated_fields(self):
		doctype = "Event"
		custom_field_name = "custom_test_field"

		custom_field = frappe.get_doc("Custom Field", {"dt": doctype, "fieldname": custom_field_name})
		custom_field.is_system_generated = 1
		custom_field.save()

		d = self.get_customize_form(doctype)
		custom_field = d.getone("fields", {"fieldname": custom_field_name})
		custom_field.description = "Test Description"
		d.run_method("save_customization")

		property_setter_filters = {
			"doc_type": doctype,
			"field_name": custom_field_name,
			"property": "description",
		}
		self.assertEqual(
			frappe.db.get_value("Property Setter", property_setter_filters, "value"), "Test Description"
		)

	def test_custom_field_order(self):
		# shuffle fields
		customize_form = self.get_customize_form(doctype="ToDo")
		customize_form.fields.insert(0, customize_form.fields.pop())
		customize_form.save_customization()

		field_order_property = json.loads(
			frappe.db.get_value("Property Setter", {"doc_type": "ToDo", "property": "field_order"}, "value")
		)

		self.assertEqual(field_order_property, [df.fieldname for df in frappe.get_meta("ToDo").fields])

	def test_field_order_saved_only_when_fields_are_moved(self):
		field_order_filters = {"doc_type": "Event", "property": "field_order"}

		try:
			d = self.get_customize_form("Event")
			d.getone("fields", {"fieldname": "subject"}).label = "Test Subject"
			d.append("fields", {"label": "Test HTML Field", "fieldtype": "HTML", "is_custom_field": 1})
			d.run_method("save_customization")
			self.assertFalse(frappe.db.exists("Property Setter", field_order_filters))

			d = self.get_customize_form("Event")
			custom_field = d.getone("fields", {"fieldname": self.field.fieldname})
			d.fields.remove(custom_field)
			d.fields.insert(2, custom_field)
			d.run_method("save_customization")
			self.assertTrue(frappe.db.exists("Property Setter", field_order_filters))
		finally:
			frappe.delete_doc_if_exists("Custom Field", "Event-custom_test_html_field")

	def test_field_order_kept_for_custom_section_break(self):
		section_break = frappe.get_doc(
			{
				"doctype": "Custom Field",
				"dt": "Event",
				"fieldname": "custom_test_section_break",
				"label": "Test Section Break",
				"fieldtype": "Section Break",
				"insert_after": "event_type",
			}
		).insert()

		try:
			field_order = [df.fieldname for df in frappe.get_meta("Event").fields]
			self.get_customize_form("Event").run_method("save_customization")
			self.assertEqual([df.fieldname for df in frappe.get_meta("Event").fields], field_order)
		finally:
			frappe.delete_doc("Custom Field", section_break.name)
