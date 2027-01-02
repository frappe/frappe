# Copyright (c) 2019, Frappe Technologies and Contributors
# License: MIT. See LICENSE
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_field
from frappe.desk.doctype.list_view_settings.list_view_settings import update_quick_filters
from frappe.tests import IntegrationTestCase


class TestListViewSettings(IntegrationTestCase):
	def test_quick_filters_for_everyone(self):
		custom_field = create_custom_field(
			"ToDo",
			{"fieldname": "test_quick_filter", "label": "Test Quick Filter", "fieldtype": "Data"},
			is_system_generated=False,
		)
		self.addCleanup(custom_field.delete)

		def shown(fieldname):
			return frappe.get_meta("ToDo").get_field(fieldname).in_standard_filter

		def setters(fieldname):
			return frappe.get_all(
				"Property Setter",
				{"doc_type": "ToDo", "field_name": fieldname, "property": "in_standard_filter"},
				pluck="is_system_generated",
			)

		with self.set_user("test4@example.com"):
			self.assertRaises(frappe.PermissionError, update_quick_filters, "ToDo", ["color"], [])

		fields = ["color", "test_quick_filter"]
		update_quick_filters("ToDo", fields, [])
		self.assertEqual([shown(f) for f in fields], [1, 1])
		# only a setter that is not system generated goes in Export Customizations
		self.assertEqual([setters(f) for f in fields], [[0], []])

		update_quick_filters("ToDo", [], fields)
		self.assertEqual([shown(f) for f in fields], [0, 0])
		self.assertEqual([setters(f) for f in fields], [[], []])
