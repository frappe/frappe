# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import json
from unittest import skipIf

import frappe
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.custom.doctype.custom_field.custom_field import (
	create_custom_field,
	create_custom_fields,
	delete_custom_fields,
	rename_fieldname,
)
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import delete_committed_docs, drop_test_doctypes
from frappe.utils.password import get_decrypted_password


class TestCustomField(IntegrationTestCase):
	def make_doctype(self, *fieldnames):
		fields = [
			{"fieldname": fieldname, "fieldtype": "Data", "label": fieldname} for fieldname in fieldnames
		]
		doctype = new_doctype(fields=fields).insert().name
		self.addCleanup(drop_test_doctypes, doctype)
		return doctype

	def test_create_custom_fields(self):
		doctype = self.make_doctype("phone")
		other_doctype = self.make_doctype("phone")
		create_custom_fields(
			{
				doctype: [
					{
						"fieldname": "_test_custom_field_1",
						"label": "_Test Custom Field 1",
						"fieldtype": "Data",
						"insert_after": "phone",
					},
				],
				(doctype, other_doctype): [
					{
						"fieldname": "_test_custom_field_2",
						"label": "_Test Custom Field 2",
						"fieldtype": "Data",
						"insert_after": "phone",
					},
				],
			}
		)

		self.assertTrue(frappe.db.exists("Custom Field", f"{doctype}-_test_custom_field_1"))
		self.assertTrue(frappe.db.exists("Custom Field", f"{doctype}-_test_custom_field_2"))
		self.assertTrue(frappe.db.exists("Custom Field", f"{other_doctype}-_test_custom_field_2"))

	def test_custom_field_sorting(self):
		doctype = self.make_doctype("status")
		custom_fields = {
			doctype: [
				{"fieldname": "a_test_field", "insert_after": "b_test_field"},
				{"fieldname": "b_test_field", "insert_after": "status"},
				{"fieldname": "c_test_field", "insert_after": "unknown_custom_field"},
				{"fieldname": "d_test_field", "insert_after": "status"},
			]
		}

		create_custom_fields(custom_fields, ignore_validate=True)

		fields = frappe.get_meta(doctype, cached=False).fields

		for i, field in enumerate(fields):
			if field.fieldname == "b_test_field":
				self.assertEqual(fields[i - 1].fieldname, "status")

			if field.fieldname == "d_test_field":
				self.assertEqual(fields[i - 1].fieldname, "a_test_field")

		self.assertEqual(fields[-1].fieldname, "c_test_field")

	def test_custom_section_and_column_breaks_ordering(self):
		doc = frappe.get_doc(
			{
				"doctype": "DocType",
				"name": "Test Custom Breaks Ordering",
				"custom": 1,
				"module": "Core",
				"fields": [
					{"fieldname": "section1", "fieldtype": "Section Break", "label": "Section 1"},
					{"fieldname": "field1", "fieldtype": "Data", "label": "Field 1"},
					{"fieldname": "field2", "fieldtype": "Data", "label": "Field 2"},
					{"fieldname": "section2", "fieldtype": "Section Break", "label": "Section 2"},
					{"fieldname": "column21", "fieldtype": "Column Break", "label": "Column 2.1"},
					{"fieldname": "field3", "fieldtype": "Data", "label": "Field 3"},
					{"fieldname": "column22", "fieldtype": "Column Break", "label": "Column 2.2"},
					{"fieldname": "field4", "fieldtype": "Data", "label": "Field 4"},
				],
			}
		)
		doc.insert()
		self.addCleanup(drop_test_doctypes, doc.name)

		# Add a custom Section Break after the first section
		custom_section = frappe.get_doc(
			{
				"doctype": "Custom Field",
				"dt": "Test Custom Breaks Ordering",
				"fieldname": "custom_section",
				"fieldtype": "Section Break",
				"insert_after": "section1",
				"label": "Custom Section",
			}
		)
		custom_section.insert()

		# Append a custom Column Break to the second section
		custom_column = frappe.get_doc(
			{
				"doctype": "Custom Field",
				"dt": "Test Custom Breaks Ordering",
				"fieldname": "custom_column_insert",
				"fieldtype": "Column Break",
				"insert_after": "column21",
				"label": "Custom Column Insert",
			}
		)
		custom_column.insert()

		# Add a custom Column Break within the second section
		custom_column = frappe.get_doc(
			{
				"doctype": "Custom Field",
				"dt": "Test Custom Breaks Ordering",
				"fieldname": "custom_column_end",
				"fieldtype": "Column Break",
				"insert_after": "section2",
				"label": "Custom Column End",
			}
		)
		custom_column.insert()

		# Get the updated DocType metadata to get the updated field order
		updated_meta = frappe.get_meta("Test Custom Breaks Ordering", cached=False)
		field_names = [field.fieldname for field in updated_meta.fields]

		# Assert the correct ordering of fields
		expected_order = [
			"section1",
			"field1",
			"field2",
			"custom_section",
			"section2",
			"column21",
			"field3",
			"custom_column_insert",
			"column22",
			"field4",
			"custom_column_end",
		]
		self.assertEqual(field_names, expected_order)

	def test_custom_tab_break_ordering(self):
		doc = frappe.get_doc(
			{
				"doctype": "DocType",
				"name": "Test Custom Tab Break Ordering",
				"custom": 1,
				"module": "Core",
				"fields": [
					{"fieldname": "tab1", "fieldtype": "Tab Break", "label": "Tab 1"},
					{"fieldname": "field1", "fieldtype": "Data", "label": "Field 1"},
					{"fieldname": "field2", "fieldtype": "Data", "label": "Field 2"},
					{"fieldname": "tab2", "fieldtype": "Tab Break", "label": "Tab 2"},
				],
			}
		)
		doc.insert()
		self.addCleanup(drop_test_doctypes, doc.name)

		# A custom Tab Break should be appended after the first tab instead of splitting it
		frappe.get_doc(
			{
				"doctype": "Custom Field",
				"dt": "Test Custom Tab Break Ordering",
				"fieldname": "custom_tab",
				"fieldtype": "Tab Break",
				"insert_after": "field1",
				"label": "Custom Tab",
			}
		).insert()

		updated_meta = frappe.get_meta("Test Custom Tab Break Ordering", cached=False)
		field_names = [field.fieldname for field in updated_meta.fields]

		self.assertEqual(field_names, ["tab1", "field1", "field2", "custom_tab", "tab2"])

	def test_custom_field_renaming(self):
		def gen_fieldname():
			return "test_" + frappe.generate_hash()

		doctype = self.make_doctype()
		field = create_custom_field(doctype, {"label": gen_fieldname()}, is_system_generated=False)
		old = field.fieldname
		new = gen_fieldname()
		data = frappe.generate_hash()
		doc = frappe.get_doc({"doctype": doctype, old: data}).insert()

		rename_fieldname(field.name, new)
		field.reload()
		self.assertEqual(field.fieldname, new)

		doc = frappe.get_doc(doctype, doc.name)  # doc.reload doesn't clear old fields.
		self.assertEqual(doc.get(new), data)
		self.assertFalse(doc.get(old))

		field.delete()

	def test_delete_custom_fields(self):
		doctype = self.make_doctype("status")
		fields = [
			{
				"fieldname": f"test_delete_{frappe.generate_hash(length=5)}",
				"fieldtype": "Data",
				"insert_after": "status",
			}
			for _ in range(4)
		]
		fieldnames = [f["fieldname"] for f in fields]

		create_custom_fields({doctype: fields})

		# create property setters for fields deleted via safe path (hooks should clean these up)
		for fieldname in fieldnames[:2]:
			make_property_setter(doctype, fieldname, "hidden", "1", "Check")

		def field_exists(fieldname):
			return frappe.db.exists("Custom Field", {"fieldname": fieldname, "dt": doctype})

		def property_setter_exists(fieldname):
			return frappe.db.exists("Property Setter", {"doc_type": doctype, "field_name": fieldname})

		for fieldname in fieldnames:
			self.assertTrue(field_exists(fieldname))
		for fieldname in fieldnames[:2]:
			self.assertTrue(property_setter_exists(fieldname))

		# 1
		delete_custom_fields({doctype: [fieldnames[0], fieldnames[0]]})
		self.assertFalse(field_exists(fieldnames[0]))
		self.assertFalse(property_setter_exists(fieldnames[0]))

		# 2
		delete_custom_fields({doctype: [{"fieldname": fieldnames[1]}]})
		self.assertFalse(field_exists(fieldnames[1]))
		self.assertFalse(property_setter_exists(fieldnames[1]))

		# 3
		delete_custom_fields({doctype: [fieldnames[2], fieldnames[2]]}, bypass_hooks=True)
		self.assertFalse(field_exists(fieldnames[2]))

		# 4
		delete_custom_fields({doctype: [{"fieldname": fieldnames[3]}]}, bypass_hooks=True)
		self.assertFalse(field_exists(fieldnames[3]))

	@skipIf(frappe.conf and frappe.conf.db_type != "postgres", "Only for Postgres")
	def test_fieldname_fits_postgres_identifier(self):
		self.addCleanup(frappe.db.rollback)
		field = frappe.get_doc(
			{"doctype": "Custom Field", "dt": "ToDo", "label": "é" * 40, "fieldtype": "Data"}
		)
		self.assertRaises(frappe.ValidationError, field.insert)

	def test_deleting_a_field_moves_the_fields_placed_after_it(self):
		self.enterContext(self.set_user("test@example.com"))
		for insert_after, *sibling_idx in (("status", 4, 3), ("status", 6, 4), (None, 6, 7)):
			doctype = self.make_doctype("status")
			anchor, *siblings = (
				create_custom_field(doctype, {"label": label, "insert_after": insert_after})
				for label in ("Anchor", "Sibling", "Other Sibling")
			)
			placed, placed_next = (
				create_custom_field(doctype, {"label": label, "insert_after": anchor.fieldname})
				for label in ("Placed", "Placed Next")
			)
			for field, idx in zip(
				(anchor, *siblings, placed, placed_next), (5, *sibling_idx, 0, 1), strict=True
			):
				frappe.db.set_value("Custom Field", field.name, "idx", idx)
			fieldnames = [df.fieldname for df in frappe.get_meta(doctype, cached=False).fields]

			anchor.delete()
			self.assertEqual(
				[df.fieldname for df in frappe.get_meta(doctype, cached=False).fields],
				[fieldname for fieldname in fieldnames if fieldname != anchor.fieldname],
			)

		placed.reload()
		placed.insert_after = placed.fieldname
		self.assertRaisesRegex(frappe.ValidationError, "Insert After cannot be set as", placed.save)

	def test_deleting_a_field_follows_the_saved_field_order(self):
		self.enterContext(self.set_user("test@example.com"))
		for order, insert_after in (
			(["anchor", "placed", "status"], None),
			(["status", "placed", "anchor"], "status"),
		):
			doctype = self.make_doctype("status")
			anchor = create_custom_field(
				doctype, {"fieldname": "anchor", "label": "Anchor", "insert_after": "status"}
			)
			placed = create_custom_field(
				doctype, {"fieldname": "placed", "label": "Placed", "insert_after": "anchor"}
			)
			make_property_setter(doctype, None, "field_order", json.dumps(order), "Data", for_doctype=True)

			anchor.delete()
			self.assertEqual(frappe.db.get_value("Custom Field", placed.name, "insert_after"), insert_after)

	def test_deleting_a_field_of_a_deleted_doctype(self):
		self.enterContext(self.set_user("test@example.com"))
		doctype = self.make_doctype("status")
		anchor = create_custom_field(
			doctype, {"fieldname": "anchor", "label": "Anchor", "insert_after": "status"}
		)
		placed = create_custom_field(
			doctype, {"fieldname": "placed", "label": "Placed", "insert_after": "anchor"}
		)
		frappe.delete_doc("DocType", doctype)

		anchor.delete()
		self.assertEqual(frappe.db.get_value("Custom Field", placed.name, "insert_after"), "status")

	def test_renaming_a_field_moves_its_rows_and_settings(self):
		self.enterContext(self.set_user("test@example.com"))
		doctype = self.make_doctype("status")
		field, table, secret, queries = (
			create_custom_field(doctype, df, is_system_generated=False)
			for df in (
				{"fieldname": "old", "label": "Ref"},
				{"fieldname": "old_table", "label": "Refs", "fieldtype": "Table", "options": "Dynamic Link"},
				{"fieldname": "old_secret", "label": "Secret", "fieldtype": "Password"},
				{
					"fieldname": "old_queries",
					"label": "Queries",
					"fieldtype": "Table",
					"options": "Recorder Query",
					"is_virtual": 1,
				},
			)
		)
		make_property_setter(
			doctype, None, "field_order", json.dumps(["old", "status", "new"]), "Data", for_doctype=True
		)
		layout = frappe.get_doc(
			{
				"doctype": "DocType Layout",
				"title": f"_Test Layout {doctype}",
				"document_type": doctype,
				"fields": [{"fieldname": "old"}],
			}
		).insert()
		self.addCleanup(delete_committed_docs, "DocType Layout", layout.name)
		doc = frappe.get_doc(
			{
				"doctype": doctype,
				"old_table": [{"link_doctype": "User", "link_name": "Administrator"}],
				"old_secret": "_Test Secret",
			}
		).insert(ignore_permissions=True)
		self.addCleanup(delete_committed_docs, doctype, doc.name)

		with self.assertRaisesRegex(frappe.ValidationError, "already exists"):
			rename_fieldname(table.name, "old_queries")

		rename_fieldname(field.name, "new")
		rename_fieldname(table.name, "new_table")
		rename_fieldname(secret.name, "new_secret")
		rename_fieldname(queries.name, "new_queries")

		order = frappe.db.get_value(
			"Property Setter", {"doc_type": doctype, "property": "field_order"}, "value"
		)
		self.assertEqual(json.loads(order), ["new", "status"])
		self.assertEqual(len(frappe.get_doc(doctype, doc.name).new_table), 1)
		self.assertEqual(get_decrypted_password(doctype, doc.name, "new_secret"), "_Test Secret")
		self.assertEqual(frappe.get_doc("DocType Layout", layout.name).fields[0].fieldname, "new")
