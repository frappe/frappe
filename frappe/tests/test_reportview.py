# Copyright (c) 2019, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import json

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.desk.reportview import _reorder_by_visible_names, export_query, extract_fieldnames, get
from frappe.tests import IntegrationTestCase
from frappe.utils import get_user_by_email


class TestReportview(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		previous_form_dict = frappe.local.form_dict
		self.addCleanup(setattr, frappe.local, "form_dict", previous_form_dict)

	def test_get_leaves_out_comments_field(self):
		with self.set_user("test@example.com"):
			todo = self.make_todo("Report view comments field")
			todo.add_comment("Comment", "First comment")
			frappe.local.form_dict = frappe._dict(
				doctype="ToDo",
				fields=["name", "_comments", "`tabToDo`.`_comments`"],
				filters={"name": todo.name},
				with_comment_count=1,
			)
			result = get()
			self.assertEqual(result["keys"], ["name", "_comment_count"])
			self.assertEqual(result["values"], [[todo.name, 1]])

			frappe.local.form_dict = frappe._dict(
				doctype="ToDo", fields=["name"], filters=[["ToDo", "_comments", "like", "%a%"]]
			)
			self.assertRaises(frappe.DataError, get)

	def test_csv(self):
		from csv import QUOTE_ALL, QUOTE_MINIMAL, QUOTE_NONE, QUOTE_NONNUMERIC, DictReader
		from io import StringIO

		frappe.local.form_dict = frappe._dict(
			doctype="DocType",
			file_format_type="CSV",
			fields=("name", "module", "issingle"),
			filters={"issingle": 1, "module": "Core"},
		)

		for delimiter in (",", ";", "\t", "|"):
			frappe.local.form_dict.csv_delimiter = delimiter
			for quoting in (QUOTE_ALL, QUOTE_MINIMAL, QUOTE_NONE, QUOTE_NONNUMERIC):
				frappe.local.form_dict.csv_quoting = quoting

				export_query()

				self.assertTrue(frappe.response["filename"].endswith(".csv"))
				self.assertEqual(frappe.response["type"], "binary")
				with StringIO(frappe.response["filecontent"].decode("utf-8")) as result:
					reader = DictReader(result, delimiter=delimiter, quoting=quoting)
					for row in reader:
						self.assertEqual(int(row["Is Single"]), 1)
						self.assertEqual(row["Module"], "Core")

	def test_reorder_by_visible_names(self):
		fields = ["`tabDocType`.`name`", "`tabDocType`.`module`"]
		ret = [
			("DocType", "Core"),
			("DocField", "Core"),
			("Report", "Core"),
		]
		# Reorder — server-order was DocType, DocField, Report; client shows Report first.
		reordered = _reorder_by_visible_names(ret, fields, "DocType", ["Report", "DocType"])
		self.assertEqual(reordered, [("Report", "Core"), ("DocType", "Core")])

		# When name column can't be located, fall back to ret unchanged.
		fields_without_name = ["`tabDocType`.`module`"]
		ret_no_name = [("Core",), ("Website",)]
		unchanged = _reorder_by_visible_names(ret_no_name, fields_without_name, "DocType", ["x"])
		self.assertEqual(unchanged, ret_no_name)

	def test_reorder_by_visible_names_keeps_duplicate_name_child_rows(self):
		fields = ["`tabDocType`.`name`", "`tabDocField`.`fieldname`"]
		ret = [
			("DocType", "module"),
			("DocType", "istable"),
			("DocField", "label"),
		]
		visible_names = ["DocType", "DocType", "DocField"]
		reordered = _reorder_by_visible_names(ret, fields, "DocType", visible_names)
		self.assertEqual(
			reordered,
			[("DocType", "module"), ("DocType", "istable"), ("DocField", "label")],
		)

	def test_export_query_preserves_visible_names_order(self):
		from csv import DictReader
		from io import StringIO

		# Pick three known DocTypes and request them in a non-alphabetical order.
		desired_order = ["Report", "DocType", "DocField"]
		frappe.local.form_dict = frappe._dict(
			doctype="DocType",
			file_format_type="CSV",
			fields=("`tabDocType`.`name`", "`tabDocType`.`module`"),
			filters={"name": ("in", desired_order)},
			order_by="`tabDocType`.`name` asc",  # would otherwise sort alphabetically
			visible_names=json.dumps(desired_order),
		)
		export_query()
		with StringIO(frappe.response["filecontent"].decode("utf-8")) as buf:
			rows = list(DictReader(buf))
		names_in_export = [row["ID"] for row in rows if row.get("ID") in desired_order]
		self.assertEqual(names_in_export, desired_order)

	def test_export_query_keeps_distinct_child_rows(self):
		from csv import reader
		from io import StringIO

		members = ["test_rv_a@example.com", "test_rv_b@example.com", "test_rv_c@example.com"]
		for email in members:
			create_user(email)
		exporter = create_user("test_rv_export@example.com")

		group = frappe.get_doc(
			{
				"doctype": "User Group",
				"name": "Report Export Child Rows",
				"user_group_members": [{"user": email} for email in members],
			}
		).insert()
		self.addCleanup(group.delete)

		with self.set_user(exporter.name):
			frappe.local.form_dict = frappe._dict(
				doctype="User Group",
				file_format_type="CSV",
				fields=["`tabUser Group`.`name`", "`tabUser Group Member`.`user`"],
				filters={"name": group.name},
				# client sends the parent name once per visible child row
				visible_names=json.dumps([group.name] * len(members)),
			)
			export_query()

		with StringIO(frappe.response["filecontent"].decode("utf-8")) as buf:
			rows = list(reader(buf))[1:]

		exported_members = [cell for row in rows for cell in row if cell in set(members)]
		self.assertEqual(sorted(exported_members), sorted(members))

	def test_export_query_keeps_child_table_filters(self):
		from csv import reader
		from io import StringIO

		members = [
			create_user(email).name
			for email in ("test_rv_a@example.com", "test_rv_b@example.com", "test_rv_c@example.com")
		]
		exporter = create_user("test_rv_export@example.com")

		group = frappe.get_doc(
			{
				"doctype": "User Group",
				"name": "Report Export Child Filter",
				"user_group_members": [{"user": user} for user in members],
			}
		).insert()
		self.addCleanup(group.delete)

		for restriction in (
			{"selected_items": json.dumps([group.name])},
			{"visible_names": json.dumps([group.name])},
		):
			with self.set_user(exporter.name):
				frappe.local.form_dict = frappe._dict(
					doctype="User Group",
					file_format_type="CSV",
					fields=["`tabUser Group`.`name`", "`tabUser Group Member`.`user`"],
					filters=[["User Group Member", "user", "=", members[1]]],
					**restriction,
				)
				export_query()

			with StringIO(frappe.response["filecontent"].decode("utf-8")) as buf:
				rows = list(reader(buf))[1:]

			exported_members = [cell for row in rows for cell in row if cell in set(members)]
			self.assertEqual(exported_members, [members[1]], restriction)

	def test_extract_fieldname(self):
		self.assertEqual(
			extract_fieldnames("count(distinct `tabPhoto`.name) as total_count")[0], "tabPhoto.name"
		)

		self.assertEqual(extract_fieldnames("owner")[0], "owner")
		self.assertEqual(extract_fieldnames("from")[0], "from")

		self.assertEqual(extract_fieldnames("module")[0], "module")

		self.assertEqual(extract_fieldnames("count(`tabPhoto`.name) as total_count")[0], "tabPhoto.name")

		self.assertEqual(extract_fieldnames("count(distinct `tabPhoto`.name)")[0], "tabPhoto.name")

		self.assertEqual(extract_fieldnames("count(`tabPhoto`.name)")[0], "tabPhoto.name")

		self.assertEqual(
			extract_fieldnames("count(distinct `tabJob Applicant`.name) as total_count")[0],
			"tabJob Applicant.name",
		)

		self.assertEqual(
			extract_fieldnames("(1 / nullif(locate('a', `tabAddress`.`name`), 0)) as `_relevance`")[0],
			"tabAddress.name",
		)

		self.assertEqual(
			extract_fieldnames("(1 / nullif(locate('(a)', `tabAddress`.`name`), 0)) as `_relevance`")[0],
			"tabAddress.name",
		)

		self.assertEqual(extract_fieldnames("EXTRACT(MONTH FROM date_column) AS month")[0], "date_column")

		self.assertEqual(extract_fieldnames("COUNT(*) AS count")[0], "*")

		self.assertEqual(
			extract_fieldnames("first_name + ' ' + last_name AS full_name"), ["first_name", "last_name"]
		)

		self.assertEqual(
			extract_fieldnames("CONCAT(first_name, ' ', last_name) AS full_name"),
			["first_name", "last_name"],
		)

		self.assertEqual(
			extract_fieldnames("CONCAT(id, '/', name, '/', age, '/', marks) AS student"),
			["id", "name", "age", "marks"],
		)

		self.assertEqual(extract_fieldnames("tablefield.fiedname")[0], "tablefield.fiedname")

		self.assertEqual(extract_fieldnames("`tabChild DocType`.`fiedname`")[0], "tabChild DocType.fiedname")

		self.assertEqual(extract_fieldnames("sum(1)"), [])

	def test_export_report_via_email(self):
		frappe.local.form_dict = frappe._dict(
			doctype="DocType",
			file_format_type="CSV",
			fields=("name", "module", "issingle"),
			filters={"issingle": 1, "module": "Core"},
			export_in_background=1,
		)

		frappe.db.delete("Email Queue")
		user_email = frappe.get_cached_value("User", frappe.session.user, "email")
		frappe.db.delete("Email Unsubscribe", {"email": user_email})
		export_query()
		email_queue = frappe.get_all("Email Queue")

		self.assertTrue(email_queue, "Email was not enqueued")

	def test_export_ignores_link_titles_argument(self):
		"""Regression: the report view exports with the same args it renders the table with."""
		previous_response = frappe.local.response
		self.addCleanup(setattr, frappe.local, "response", previous_response)
		frappe.local.response = frappe._dict()
		frappe.local.form_dict = frappe._dict(
			doctype="DocType",
			file_format_type="CSV",
			fields=("name", "module", "issingle"),
			filters={"issingle": 1, "module": "Core"},
			with_link_titles=1,
		)

		export_query()

		self.assertIn("filecontent", frappe.local.response)

	def test_get_sends_link_titles_when_requested(self):
		self.enable_link_titles("User")
		with self.set_user("test@example.com"):
			todo = self.make_todo("Report view link title task")
			response = self.get_todo_rows(todo.name, with_link_titles=1)

			full_name = frappe.db.get_value("User", "test@example.com", "full_name")
			self.assertEqual(frappe.local.response["_link_titles"]["User::test@example.com"], full_name)
			self.assertIn("test@example.com", response["values"][0])

	def test_get_skips_link_titles_unless_requested(self):
		self.enable_link_titles("User")
		with self.set_user("test@example.com"):
			todo = self.make_todo("Report view task without titles")
			self.get_todo_rows(todo.name)
			self.assertNotIn("_link_titles", frappe.local.response)

	def test_get_sends_link_titles_for_child_table_columns(self):
		"""`compress` drops the child table prefix, so keys pair back to the requested fields."""
		self.enable_link_titles("Role", title_field="role_name")

		self.get_rows(
			doctype="User",
			fields=["`tabUser`.`name`", "`tabHas Role`.`role`"],
			filters={"name": "Administrator"},
			with_link_titles=1,
		)

		self.assertEqual(frappe.local.response["_link_titles"]["Role::System Manager"], "System Manager")

	def test_get_sends_link_titles_for_aliased_child_table_columns(self):
		self.enable_link_titles("User")
		group = frappe.get_doc(
			{
				"doctype": "User Group",
				"name": "Report Link Titles",
				"user_group_members": [{"user": "test@example.com"}],
			}
		).insert()
		frappe.get_doc("User", "test@example.com").add_roles("System Manager")
		full_name = frappe.db.get_value("User", "test@example.com", "full_name")
		self.assertNotEqual(full_name, "test@example.com")

		with self.set_user("test@example.com"):
			result = self.get_rows(
				doctype="User Group",
				fields=[
					"`tabUser Group`.`name`",
					"`tabUser Group Member`.`user` as 'User Group Member:user'",
				],
				filters={"name": group.name},
				with_link_titles=1,
			)

			self.assertEqual(result["keys"], ["name", "User Group Member:user"])
			self.assertEqual(result["values"][0][1], "test@example.com")
			self.assertEqual(frappe.local.response["_link_titles"]["User::test@example.com"], full_name)

	def test_get_sends_link_titles_for_fields_that_ignore_user_permissions(self):
		self.enable_link_titles("User")
		viewer = get_user_by_email("test@example.com")
		assigner = get_user_by_email("test1@example.com")
		user_permission = frappe.get_doc(
			doctype="User Permission", user=viewer, allow="User", for_value=viewer
		).insert()
		self.addCleanup(user_permission.delete)

		with self.set_user(viewer):
			todo = frappe.get_doc(
				doctype="ToDo",
				description="Assigned by another user",
				allocated_to=viewer,
				assigned_by=assigner,
			).insert()
			self.get_rows(
				doctype="ToDo",
				fields=["name", "assigned_by"],
				filters={"name": todo.name},
				with_link_titles=1,
			)

		full_name = frappe.db.get_value("User", assigner, "full_name")
		self.assertEqual(frappe.local.response["_link_titles"][f"User::{assigner}"], full_name)

	def get_todo_rows(self, name, **extra_params):
		return self.get_rows(
			doctype="ToDo",
			fields=["name", "allocated_to"],
			filters={"name": name},
			**extra_params,
		)

	def get_rows(self, **form_params):
		previous_response = frappe.local.response
		self.addCleanup(setattr, frappe.local, "response", previous_response)
		frappe.local.response = frappe._dict()
		frappe.local.form_dict = frappe._dict(**form_params)
		return get()

	def enable_link_titles(self, doctype, title_field=None):
		self.set_doctype_property(doctype, "show_title_field_in_link", "1", "Check")
		if title_field:
			self.set_doctype_property(doctype, "title_field", title_field, "Data")

	def set_doctype_property(self, doctype, property, value, property_type):
		property_setter = frappe.get_doc(
			doctype="Property Setter",
			doc_type=doctype,
			doctype_or_field="DocType",
			property=property,
			property_type=property_type,
			value=value,
		).insert()
		self.addCleanup(property_setter.delete)

	def make_todo(self, description):
		return frappe.get_doc(
			doctype="ToDo",
			description=description,
			allocated_to=frappe.session.user,
			assigned_by=frappe.session.user,
		).insert()
