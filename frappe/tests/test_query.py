import itertools
from unittest.mock import patch

import frappe
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.permissions import add_permission, update_permission_property
from frappe.query_builder import Field
from frappe.query_builder.functions import Abs, Cast, Count, Ifnull, Max, Now, Timestamp
from frappe.tests import IntegrationTestCase
from frappe.tests.classes.context_managers import enable_safe_exec
from frappe.tests.test_db_query import (
	create_nested_doctype,
	create_nested_doctype_records,
	setup_autoincrement_link_doctypes,
	setup_autoincrement_parent_doctypes,
	setup_patched_blog_post,
	setup_test_user,
)
from frappe.tests.test_helpers import setup_for_tests
from frappe.tests.test_query_builder import db_type_is, run_only_if
from frappe.tests.utils import (
	delete_audit_records_on_cleanup,
	drop_new_doctypes_on_cleanup,
	drop_test_doctypes,
)
from frappe.utils import get_user_by_email
from frappe.utils.nestedset import get_ancestors_of, get_descendants_of

EXTRA_TEST_RECORD_DEPENDENCIES = ["User"]


def create_tree_docs():
	records = [
		{
			"some_fieldname": "Root Node",
			"parent_test_tree_doctype": None,
			"is_group": 1,
		},
		{
			"some_fieldname": "Parent 1",
			"parent_test_tree_doctype": "Root Node",
			"is_group": 1,
		},
		{
			"some_fieldname": "Parent 2",
			"parent_test_tree_doctype": "Root Node",
			"is_group": 1,
		},
		{
			"some_fieldname": "Child 1",
			"parent_test_tree_doctype": "Parent 1",
			"is_group": 0,
		},
		{
			"some_fieldname": "Child 2",
			"parent_test_tree_doctype": "Parent 1",
			"is_group": 0,
		},
		{
			"some_fieldname": "Child 3",
			"parent_test_tree_doctype": "Parent 2",
			"is_group": 0,
		},
	]

	tree_doctype = new_doctype("Test Tree DocType", is_tree=True, autoname="field:some_fieldname")
	tree_doctype.insert()

	for record in records:
		d = frappe.new_doc("Test Tree DocType")
		d.update(record)
		d.insert()


class TestQuery(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_for_tests()

	def setUp(self):
		# creating a DocType commits, so the rollback after a test does not remove it or its audit rows
		delete_audit_records_on_cleanup(self)
		drop_new_doctypes_on_cleanup(self)

	def ensure_system_manager(self, user_doc, should_have: bool):
		"""Ensure user has/doesn't have System Manager role, with cleanup to restore original state."""
		had_role = "System Manager" in [r.role for r in user_doc.roles]
		cleanup_func = user_doc.add_roles if had_role else user_doc.remove_roles
		self.addCleanup(lambda: cleanup_func("System Manager"))

		if should_have and not had_role:
			user_doc.add_roles("System Manager")
		elif not should_have and had_role:
			user_doc.remove_roles("System Manager")

	def delete_doctype_on_cleanup(self, doctype):
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.sql_ddl, f"DROP TABLE IF EXISTS `tab{doctype.name}`")
		self.addCleanup(doctype.delete)

	def test_multiple_tables_in_filters(self):
		query = "SELECT `tabDocType`.* FROM `tabDocType` LEFT JOIN `tabDocField` ON `tabDocField`.`parent`=`tabDocType`.`name` AND `tabDocField`.`parenttype`='DocType' AND `tabDocField`.`parentfield`='fields' WHERE `tabDocField`.`name` LIKE 'f%' AND `tabDocType`.`parent`='something'"
		query = query.replace("LIKE", "ILIKE" if frappe.db.db_type == "postgres" else "LIKE")
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				["*"],
				[
					["DocField", "name", "like", "f%"],
					["DocType", "parent", "=", "something"],
				],
			).get_sql(),
			query,
		)

	def test_like_filter_on_non_text_field(self):
		query = frappe.qb.get_query("DocType", fields=["name"], filters={"docstatus": ["like", "0"]})
		names = query.run(pluck=True)

		self.assertIn("DocType", names)
		if frappe.db.db_type == "postgres":
			self.assertIn('CAST("DOCSTATUS" AS VARCHAR) ILIKE', query.get_sql().upper())
		else:
			self.assertNotIn("CAST(", query.get_sql().upper())

	def test_like_filter_escapes_wildcards_with_backslash(self):
		names = {
			description: frappe.get_doc(doctype="ToDo", description=description).insert().name
			for description in ("100% _Ltd", "100x yLtd")
		}

		def matching(operator, pattern):
			found = frappe.get_all("ToDo", filters={"description": [operator, pattern]}, pluck="name")
			return {description for description, name in names.items() if name in found}

		self.assertEqual(matching("like", "%100_ _Ltd%"), {"100% _Ltd", "100x yLtd"})
		self.assertEqual(matching("like", "%100\\% \\_Ltd%"), {"100% _Ltd"})
		self.assertEqual(matching("not like", "%100\\% \\_Ltd%"), {"100x yLtd"})

		todo = frappe.qb.DocType("ToDo")
		query = (
			frappe.qb.from_(todo)
			.select(todo.name)
			.where(todo.description.like("100\\% \\_Ltd") & todo.name.isin(list(names.values())))
		)
		self.assertEqual(query.run(pluck=True), [names["100% _Ltd"]])

	def test_string_fields(self):
		self.assertEqual(
			frappe.qb.get_query("User", fields="name, email", filters={"name": "Administrator"}).get_sql(),
			frappe.qb.from_("User")
			.select(Field("name"), Field("email"))
			.where(Field("name") == "Administrator")
			.get_sql(),
		)
		self.assertEqual(
			frappe.qb.get_query(
				"User", fields=["`name`, `email`"], filters={"name": "Administrator"}
			).get_sql(),
			frappe.qb.from_("User")
			.select(Field("name"), Field("email"))
			.where(Field("name") == "Administrator")
			.get_sql(),
		)

		self.assertEqual(
			frappe.qb.get_query(
				"User", fields=["`tabUser`.`name`", "`tabUser`.`email`"], filters={"name": "Administrator"}
			).run(),
			frappe.qb.from_("User")
			.select(Field("name"), Field("email"))
			.where(Field("name") == "Administrator")
			.run(),
		)

		self.assertEqual(
			frappe.qb.get_query(
				"User",
				fields=["`tabUser`.`name` as owner", "`tabUser`.`email`"],
				filters={"name": "Administrator"},
			).run(as_dict=1),
			frappe.qb.from_("User")
			.select(Field("name").as_("owner"), Field("email"))
			.where(Field("name") == "Administrator")
			.run(as_dict=1),
		)

		self.assertEqual(
			frappe.qb.get_query("User", fields=[Count("*")]).get_sql(),
			frappe.qb.from_("User").select(Count("*")).get_sql(),
		)

	def test_qb_fields(self):
		user_doctype = frappe.qb.DocType("User")
		self.assertEqual(
			frappe.qb.get_query(
				user_doctype, fields=[user_doctype.name, user_doctype.email], filters={}
			).get_sql(),
			frappe.qb.from_(user_doctype).select(user_doctype.name, user_doctype.email).get_sql(),
		)

		self.assertEqual(
			frappe.qb.get_query(user_doctype, fields=user_doctype.email, filters={}).get_sql(),
			frappe.qb.from_(user_doctype).select(user_doctype.email).get_sql(),
		)

	def test_field_validation_select(self):
		"""Test validation for fields in SELECT clause."""

		valid_fields = [
			"name",
			"`name`",
			"tabUser.name",
			"`tabUser`.`name`",
			"name as alias",
			"`name` as alias",
			"tabUser.name as alias",
			"`tabUser`.`name` as alias",
			"*",
			"`tabHas Role`.`name`",
			"field as `alias with space`",
			"frappé",  # unicode field names should be valid
		]

		invalid_fields = [
			"name; DROP TABLE users",
			"`name` ; SELECT * FROM secrets",
			"name--comment",
			"name /* comment */",
			"name AS alias; --",
			"invalid-field-name",
			"table.invalid-field",
			"`table`.`invalid-field`",
			"field with space",
			"`field with space`",
			"field as alias with space",
			"COUNT(*)",
			"COUNT(name)",
			"SUM(amount) as total",
			"COUNT(name) as alias; SELECT 1",
			"COUNT(name;)",
			"`name",
			"name`",
			"`tabUser.name`",
			"tabUser.`name",
			"tabUser`.`name`",
			"tab`User.name",
		]

		for field in valid_fields:
			try:
				frappe.qb.get_query("User", fields=field).get_sql()
				# Test as list item too
				frappe.qb.get_query("User", fields=[field]).get_sql()
			except Exception as e:
				self.fail(f"Valid SELECT field '{field}' failed validation: {e}")

		for field in invalid_fields:
			with self.assertRaises(
				(frappe.PermissionError, frappe.ValidationError),
				msg=f"Invalid SELECT field '[{field}]' passed validation",
			):
				frappe.qb.get_query("User", fields=[field]).get_sql()

	def test_field_validation_filters(self):
		"""Test validation for fields used in filters (WHERE clause)."""
		valid_fields = ["name", "creation", "language.name", "`tabUser`.`name`"]
		# Filters should not allow aliases or functions directly as field names
		invalid_fields = [
			"tabUser.name",
			"name as alias",
			"`name` as alias",
			"tabUser.name as alias",
			"`tabUser`.`name` as alias",
			"COUNT(*)",
			"COUNT(name)",
			"name; DROP TABLE users",
			"`name` ; SELECT * FROM secrets",
			"name--comment",
			"name /* comment */",
			"invalid-field-name",
			"table.invalid-field",
			"`table`.`invalid-field`",
			"field with space",
			"`field with space`",
			"`name`",
			"`name",
			"name`",
			"tabUser.`name`",
			"`tabUser.name`",
		]

		for field in valid_fields:
			try:
				# Test in dict filter
				frappe.qb.get_query("User", filters={field: "value"}).get_sql()
				# Test in list filter
				frappe.qb.get_query("User", filters=[[field, "=", "value"]]).get_sql()
				# Test in list filter with doctype
				frappe.qb.get_query("User", filters=[["User", field, "=", "value"]]).get_sql()
			except Exception as e:
				self.fail(f"Valid filter field '{field}' failed validation: {e}")

		for field in invalid_fields:
			with self.assertRaises(
				frappe.ValidationError, msg=f"Invalid filter field '{{{field}: val}}' passed validation"
			):
				frappe.qb.get_query("User", filters={field: "value"}).get_sql()

	def test_field_validation_group_by(self):
		"""Test validation for fields in GROUP BY clause."""
		valid_fields = [
			"name",
			"1",  # Allow numeric indices
			"name, email",
			"1, 2",
			"`tabUser`.`name`",
		]
		# GROUP BY should not allow aliases or functions
		invalid_fields = [
			"name as alias",
			"COUNT(*)",
			"COUNT(name)",
			"name; DROP TABLE users",
			"`name` ; SELECT * FROM secrets",
			"name--comment",
			"name /* comment */",
			"invalid-field-name",
			"table.invalid-field",
			"tabUser.name",
			"`name`",
			"`name`, `tabUser`.`email`",
			"`table`.`invalid-field`",
			"field with space",
			"`field with space`",
			"name, email; SELECT 1",
		]

		for group_by_str in valid_fields:
			try:
				frappe.qb.get_query("User", group_by=group_by_str).get_sql()
			except Exception as e:
				self.fail(f"Valid GROUP BY string '{group_by_str}' failed validation: {e}")

		for group_by_str in invalid_fields:
			with self.assertRaises(
				(frappe.PermissionError, frappe.ValidationError),
				msg=f"Invalid GROUP BY string '{group_by_str}' passed validation",
			):
				frappe.qb.get_query("User", group_by=group_by_str).get_sql()

	def test_field_validation_order_by(self):
		"""Test validation for fields in ORDER BY clause."""
		valid_fields = [
			"name",
			"1",  # Allow numeric indices
			"name asc",
			"1 asc",
			"2 DESC",
			"name, email",
			"1 asc, 2 desc",
			"`tabUser`.`name`",
			"`tabUser`.`name` desc",
		]
		# ORDER BY should not allow aliases or functions, or invalid directions
		invalid_fields = [
			"name as alias",
			"COUNT(*)",
			"COUNT(name)",
			"name; DROP TABLE users",
			"`name` ; SELECT * FROM secrets",
			"name--comment",
			"name /* comment */",
			"`name`",
			"tabUser.name",
			"`name` DESC",
			"tabUser.name Asc",
			"`name` asc, `tabUser`.`email` DESC",
			"invalid-field-name",
			"table.invalid-field",
			"`table`.`invalid-field`",
			"field with space",
			"`field with space`",
			"name sideways",
			"name ASC;",
			"name, email; SELECT 1",
			"name INVALID_DIRECTION",
		]

		for order_by_str in valid_fields:
			try:
				frappe.qb.get_query("User", order_by=order_by_str).get_sql()
			except Exception as e:
				self.fail(f"Valid ORDER BY string '{order_by_str}' failed validation: {e}")

		for order_by_str in invalid_fields:
			with self.assertRaises(
				(frappe.PermissionError, ValueError, frappe.ValidationError),
				msg=f"Invalid ORDER BY string '{order_by_str}' passed validation",
			):
				frappe.qb.get_query("User", order_by=order_by_str).get_sql()

	def test_aliasing(self):
		user_doctype = frappe.qb.DocType("User")
		self.assertEqual(
			frappe.qb.get_query("User", fields=["name as owner", "email as id"], filters={}).get_sql(),
			frappe.qb.from_(user_doctype)
			.select(user_doctype.name.as_("owner"), user_doctype.email.as_("id"))
			.get_sql(),
		)

		self.assertEqual(
			frappe.qb.get_query(user_doctype, fields="name as owner, email as id", filters={}).get_sql(),
			frappe.qb.from_(user_doctype)
			.select(user_doctype.name.as_("owner"), user_doctype.email.as_("id"))
			.get_sql(),
		)

	def test_filters(self):
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				filters={"module.app_name": "frappe"},
			).get_sql(),
			"SELECT `tabDocType`.`name` FROM `tabDocType` LEFT JOIN `tabModule Def` `tab_Module Def_1` ON `tab_Module Def_1`.`name`=`tabDocType`.`module` WHERE `tab_Module Def_1`.`app_name`='frappe'",
		)

		query = "SELECT `tabDocType`.`name` FROM `tabDocType` LEFT JOIN `tabModule Def` `tab_Module Def_1` ON `tab_Module Def_1`.`name`=`tabDocType`.`module` WHERE `tab_Module Def_1`.`app_name` LIKE 'frap%'"
		query = query.replace("LIKE", "ILIKE" if frappe.db.db_type == "postgres" else "LIKE")
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				filters={"module.app_name": ("like", "frap%")},
			).get_sql(),
			query,
		)

		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				filters={"permissions.role": "System Manager"},
			).get_sql(),
			"SELECT `tabDocType`.`name` FROM `tabDocType` LEFT JOIN `tabDocPerm` ON `tabDocPerm`.`parent`=`tabDocType`.`name` AND `tabDocPerm`.`parenttype`='DocType' AND `tabDocPerm`.`parentfield`='permissions' WHERE `tabDocPerm`.`role`='System Manager'",
		)

		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["module"],
				filters="",
			).get_sql(),
			"SELECT `module` FROM `tabDocType` WHERE `name`=''",
		)

		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				filters=["ToDo", "Note"],
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `name` IN ('ToDo','Note')",
		)

		# Empty list with IN operator should return 0 results (1=0 condition)
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				filters={"name": ("in", [])},
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE 1=0",
		)

		# Empty list with NOT IN operator should return all results (1=1 condition)
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				filters={"name": ("not in", [])},
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE 1=1",
		)

		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				filters=[1, 2, 3],
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `name` IN (1,2,3)",
		)

		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				filters=[],
			).get_sql(),
			"SELECT `name` FROM `tabDocType`",
		)

	def test_or_filters(self):
		"""Test OR filter conditions."""
		# Test 1: Basic dict or_filters
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				or_filters={"name": "User", "module": "Core"},
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `name`='User' OR `module`='Core'",
		)

		# Test 2: List format or_filters
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				or_filters=[["name", "=", "User"], ["module", "=", "Core"]],
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `name`='User' OR `module`='Core'",
		)

		# Test 3: OR filters with operators
		query = "SELECT `name` FROM `tabDocType` WHERE `name` LIKE 'User%' OR `module` IN ('Core','Custom')"
		query = query = query.replace("LIKE", "ILIKE" if frappe.db.db_type == "postgres" else "LIKE")
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				or_filters={"name": ("like", "User%"), "module": ("in", ["Core", "Custom"])},
			).get_sql(),
			query,
		)

		# Test 4: Combining filters (AND) with or_filters (OR)
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				filters={"issingle": 0},
				or_filters={"name": "User", "module": "Core"},
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `issingle`=0 AND (`name`='User' OR `module`='Core')",
		)

		# Test 5: Multiple AND filters with OR filters
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				filters={"issingle": 0, "custom": 0},
				or_filters={"name": "User", "module": "Core"},
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `issingle`=0 AND `custom`=0 AND (`name`='User' OR `module`='Core')",
		)

		# Test 6: OR filters with simple list (name IN)
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				or_filters=["User", "Role", "Note"],
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `name` IN ('User','Role','Note')",
		)

		# Test 7: OR filters with greater than and less than
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				or_filters={"idx": (">", 5), "issingle": ("=", 1)},
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `idx`>5 OR `issingle`=1",
		)

		# Test 8: OR filters with list including doctype
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				or_filters=[["DocType", "name", "=", "User"], ["DocType", "name", "=", "Role"]],
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `name`='User' OR `name`='Role'",
		)

		# Test 9: OR filters with != operator
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				or_filters={"name": ("!=", "User"), "module": ("!=", "Core")},
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `name`<>'User' OR `module`<>'Core'",
		)

		# Test 10: Empty or_filters should return query without OR conditions
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				filters={"custom": 0},
				or_filters={},
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `custom`=0",
		)

		# Test 11: OR filters with not in operator
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name"],
				or_filters={"name": ("not in", ["User", "Role"]), "module": ("=", "Core")},
			).get_sql(),
			"SELECT `name` FROM `tabDocType` WHERE `name` NOT IN ('User','Role') OR `module`='Core'",
		)

		# Test 12: OR filters with mixed field types
		query = (
			"SELECT `name`,`module` FROM `tabDocType` WHERE `name` LIKE 'User%' OR `issingle`=1 OR `custom`=0"
		)
		query = query = query.replace("LIKE", "ILIKE" if frappe.db.db_type == "postgres" else "LIKE")
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name", "module"],
				or_filters=[
					["name", "like", "User%"],
					["issingle", "=", 1],
					["custom", "=", 0],
				],
			).get_sql(),
			query,
		)

	def test_nested_filters(self):
		"""Test nested filter conditions with AND/OR logic."""
		User = frappe.qb.DocType("User")

		# Simple AND
		filters_and = [
			["email", "=", "admin@example.com"],
			"and",
			["first_name", "=", "Admin"],
		]
		expected_sql_and = (
			frappe.qb.from_(User)
			.select(User.name)
			.where((User.email == "admin@example.com") & (User.first_name == "Admin"))
			.get_sql()
		)
		self.assertEqual(frappe.qb.get_query("User", filters=filters_and).get_sql(), expected_sql_and)

		# Simple OR
		filters_or = [
			["email", "=", "admin@example.com"],
			"or",
			["email", "=", "guest@example.com"],
		]
		expected_sql_or = (
			frappe.qb.from_(User)
			.select(User.name)
			.where((User.email == "admin@example.com") | (User.email == "guest@example.com"))
			.get_sql()
		)
		self.assertEqual(frappe.qb.get_query("User", filters=filters_or).get_sql(), expected_sql_or)

		# Mixed AND/OR
		filters_mixed = [
			["first_name", "=", "Admin"],
			"and",
			[["email", "=", "admin@example.com"], "or", ["email", "=", "guest@example.com"]],
		]
		expected_sql_mixed = (
			frappe.qb.from_(User)
			.select(User.name)
			.where(
				(User.first_name == "Admin")
				& ((User.email == "admin@example.com") | (User.email == "guest@example.com"))
			)
			.get_sql()
		)
		self.assertEqual(frappe.qb.get_query("User", filters=filters_mixed).get_sql(), expected_sql_mixed)

		# Nested AND/OR
		filters_nested = [
			[["first_name", "=", "Admin"], "and", ["enabled", "=", 1]],
			"or",
			[["first_name", "=", "Guest"], "and", ["enabled", "=", 0]],
		]
		expected_sql_nested = (
			frappe.qb.from_(User)
			.select(User.name)
			.where(
				((User.first_name == "Admin") & (User.enabled == 1))
				| ((User.first_name == "Guest") & (User.enabled == 0))
			)
			.get_sql()
		)
		self.assertEqual(frappe.qb.get_query("User", filters=filters_nested).get_sql(), expected_sql_nested)

		# Single Grouped Condition (wrapped in extra list)
		filters_single_group = [[["first_name", "=", "Admin"], "and", ["enabled", "=", 1]]]
		expected_sql_single_group = (
			frappe.qb.from_(User)
			.select(User.name)
			.where((User.first_name == "Admin") & (User.enabled == 1))
			.get_sql()
		)
		self.assertEqual(
			frappe.qb.get_query("User", filters=filters_single_group).get_sql(), expected_sql_single_group
		)

		# Test with different operators and values
		filters_complex = [
			["creation", ">", "2023-01-01"],
			"and",
			[
				["email", "like", "%@example.com"],
				"or",
				[["first_name", "in", ["Admin", "Guest"]], "and", ["enabled", "!=", 1]],
			],
		]
		expected_sql_complex = (
			frappe.qb.from_(User)
			.select(User.name)
			.where(
				(User.creation > "2023-01-01")
				& (
					(
						User.email.ilike("%@example.com")
						if frappe.db.db_type == "postgres"
						else User.email.like("%@example.com")
					)
					| ((User.first_name.isin(["Admin", "Guest"])) & (User.enabled != 1))
				)
			)
			.get_sql()
		)
		self.assertEqual(frappe.qb.get_query("User", filters=filters_complex).get_sql(), expected_sql_complex)

	def test_invalid_nested_filters(self):
		"""Test invalid formats for nested filters."""
		# Invalid operator
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", filters=[["email", "=", "a"], "xor", ["email", "=", "b"]]).get_sql()
		self.assertIn("Expected 'and' or 'or' operator", str(cm.exception))

		# Missing condition after operator
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", filters=[["email", "=", "a"], "and"]).get_sql()
		self.assertIn("Filter condition missing after operator", str(cm.exception))

		# Starting with operator
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", filters=["and", ["email", "=", "a"]]).get_sql()
		self.assertIn("Invalid start for filter condition", str(cm.exception))

		# Invalid condition type (string instead of list/tuple)
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", filters=[["email", "=", "a"], "and", "enabled = 1"]).get_sql()
		self.assertIn("Invalid filter condition", str(cm.exception))

		# Malformed simple filter inside nested
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query(
				"User", filters=[["email", "=", "a", "extra"], "and", ["enabled", "=", 1]]
			).get_sql()
		self.assertIn("Invalid simple filter format", str(cm.exception))

		# Nested list doesn't start with a condition list/tuple
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", filters=["email", "and", ["enabled", "=", 1]]).get_sql()
		self.assertIn("Invalid start for filter condition", str(cm.exception))

	def test_implicit_join_query(self):
		self.maxDiff = None

		self.assertQueryEqual(
			frappe.qb.get_query(
				"Note",
				filters={"name": "Test Note Title"},
				fields=["name", "`tabNote Seen By`.`user` as seen_by"],
			).get_sql(),
			"SELECT `tabNote`.`name`,`tabNote Seen By`.`user` `seen_by` FROM `tabNote` LEFT JOIN `tabNote Seen By` ON `tabNote Seen By`.`parent`=`tabNote`.`name` AND `tabNote Seen By`.`parenttype`='Note' WHERE `tabNote`.`name`='Test Note Title'",
		)

		# output doesn't contain parentfield condition because it can't be inferred
		self.assertQueryEqual(
			frappe.qb.get_query(
				"Note",
				filters={"name": "Test Note Title"},
				fields=["name", "`tabNote Seen By`.`user` as seen_by", "`tabNote Seen By`.`idx` as idx"],
			).get_sql(),
			"SELECT `tabNote`.`name`,`tabNote Seen By`.`user` `seen_by`,`tabNote Seen By`.`idx` `idx` FROM `tabNote` LEFT JOIN `tabNote Seen By` ON `tabNote Seen By`.`parent`=`tabNote`.`name` AND `tabNote Seen By`.`parenttype`='Note' WHERE `tabNote`.`name`='Test Note Title'",
		)

		# output contains parentfield condition because it can be inferred by "seen_by.user"
		self.assertQueryEqual(
			frappe.qb.get_query(
				"Note",
				filters={"name": "Test Note Title"},
				fields=["name", "seen_by.user as seen_by", "`tabNote Seen By`.`idx` as idx"],
			).get_sql(),
			"SELECT `tabNote`.`name`,`tabNote Seen By`.`user` `seen_by`,`tabNote Seen By`.`idx` `idx` FROM `tabNote` LEFT JOIN `tabNote Seen By` ON `tabNote Seen By`.`parent`=`tabNote`.`name` AND `tabNote Seen By`.`parenttype`='Note' AND `tabNote Seen By`.`parentfield`='seen_by' WHERE `tabNote`.`name`='Test Note Title'",
		)

		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				fields=["name", "module.app_name as app_name"],
			).get_sql(),
			"SELECT `tabDocType`.`name`,`tab_Module Def_1`.`app_name` `app_name` FROM `tabDocType` LEFT JOIN `tabModule Def` `tab_Module Def_1` ON `tab_Module Def_1`.`name`=`tabDocType`.`module`",
		)

	# fields now has strict validation, so this test is not valid anymore
	# @run_only_if(db_type_is.MARIADB)
	# def test_comment_stripping(self):
	# 	self.assertNotIn(
	# 		"email", frappe.qb.get_query("User", fields=["name", "#email"], filters={}).get_sql()
	# 	)

	def test_nestedset(self):
		drop_test_doctypes("Test Tree DocType")
		create_tree_docs()
		descendants_result = frappe.qb.get_query(
			"Test Tree DocType",
			fields=["name"],
			filters={"name": ("descendants of", "Parent 1")},
			order_by="creation desc",
		).run(as_list=1)

		# Format decendants result
		descendants_result = list(itertools.chain.from_iterable(descendants_result))
		self.assertListEqual(descendants_result, get_descendants_of("Test Tree DocType", "Parent 1"))
		self.assertListEqual(
			frappe.get_all(
				"Test Tree DocType",
				filters={"name": ("Descendants Of", "Parent 1")},
				order_by="creation desc",
				pluck="name",
			),
			get_descendants_of("Test Tree DocType", "Parent 1"),
		)

		ancestors_result = frappe.qb.get_query(
			"Test Tree DocType",
			fields=["name"],
			filters={"name": ("ancestors of", "Child 2")},
			order_by="creation desc",
		).run(as_list=1)

		# Format ancestors result
		ancestors_result = list(itertools.chain.from_iterable(ancestors_result))
		self.assertListEqual(ancestors_result, get_ancestors_of("Test Tree DocType", "Child 2"))

		not_descendants_result = frappe.qb.get_query(
			"Test Tree DocType",
			fields=["name"],
			filters={"name": ("not descendants of", "Parent 1")},
			order_by="creation desc",
		).run(as_dict=1)

		self.assertListEqual(
			not_descendants_result,
			frappe.db.get_all(
				"Test Tree DocType",
				fields=["name"],
				filters={"name": ("not descendants of", "Parent 1")},
			),
		)

		not_ancestors_result = frappe.qb.get_query(
			"Test Tree DocType",
			fields=["name"],
			filters={"name": ("not ancestors of", "Child 2")},
			order_by="creation desc",
		).run(as_dict=1)

		self.assertListEqual(
			not_ancestors_result,
			frappe.db.get_all(
				"Test Tree DocType",
				fields=["name"],
				filters={"name": ("not ancestors of", "Child 2")},
			),
		)

	def test_nestedset_on_child_table_field(self):
		"""Nested-set operator on a child-table link field should resolve the field
		against the child doctype, not the parent (issue #38776)."""
		tree_dt = child_dt = parent_dt = None
		try:
			tree_dt = new_doctype(is_tree=True, autoname="field:some_fieldname").insert()
			parent_field = "parent_" + tree_dt.name.lower().replace(" ", "_")

			for record in [
				{"some_fieldname": "Root Node", parent_field: None, "is_group": 1},
				{"some_fieldname": "Parent 1", parent_field: "Root Node", "is_group": 1},
				{"some_fieldname": "Parent 2", parent_field: "Root Node", "is_group": 1},
				{"some_fieldname": "Child 1", parent_field: "Parent 1", "is_group": 0},
				{"some_fieldname": "Child 2", parent_field: "Parent 1", "is_group": 0},
				{"some_fieldname": "Child 3", parent_field: "Parent 2", "is_group": 0},
			]:
				d = frappe.new_doc(tree_dt.name)
				d.update(record)
				d.insert()

			child_dt = new_doctype(
				istable=1,
				fields=[
					{
						"fieldname": "tree_link",
						"fieldtype": "Link",
						"options": tree_dt.name,
						"label": "Tree Link",
					}
				],
			).insert()
			parent_dt = new_doctype(
				fields=[
					{
						"fieldname": "rows",
						"fieldtype": "Table",
						"options": child_dt.name,
						"label": "Rows",
					}
				],
			).insert()

			p1 = frappe.get_doc(
				doctype=parent_dt.name,
				rows=[{"tree_link": "Child 1"}, {"tree_link": "Child 2"}],
			).insert()
			p2 = frappe.get_doc(
				doctype=parent_dt.name,
				rows=[{"tree_link": "Child 3"}],
			).insert()

			# Before the fix, the field was looked up on the parent doctype meta
			# and ref_doctype fell back to the parent — producing
			# "Unknown column 'lft'" against the parent table.
			result = frappe.get_all(
				parent_dt.name,
				filters=[[child_dt.name, "tree_link", "descendants of", "Parent 1"]],
				pluck="name",
			)
			self.assertIn(p1.name, result)
			self.assertNotIn(p2.name, result)

			# Also exercise the qb path directly.
			rows = frappe.qb.get_query(
				parent_dt.name,
				fields=["name"],
				filters=[[child_dt.name, "tree_link", "descendants of", "Parent 1"]],
			).run(as_dict=1)
			names = {r.name for r in rows}
			self.assertIn(p1.name, names)
			self.assertNotIn(p2.name, names)
		finally:
			drop_test_doctypes(*(dt.name for dt in (parent_dt, child_dt, tree_dt) if dt))

	def test_child_field_syntax(self):
		note1 = frappe.get_doc(doctype="Note", title="Note 1", seen_by=[{"user": "Administrator"}]).insert()
		note2 = frappe.get_doc(
			doctype="Note", title="Note 2", seen_by=[{"user": "Administrator"}, {"user": "Guest"}]
		).insert()

		result = frappe.qb.get_query(
			"Note",
			filters={"name": ["in", [note1.name, note2.name]]},
			fields=["name", {"seen_by": ["*"]}],
			order_by="title asc",
		).run(as_dict=1)

		self.assertTrue(isinstance(result[0].seen_by, list))
		self.assertTrue(isinstance(result[1].seen_by, list))
		self.assertEqual(len(result[0].seen_by), 1)
		self.assertEqual(len(result[1].seen_by), 2)
		self.assertEqual(result[0].seen_by[0].user, "Administrator")

		result = frappe.qb.get_query(
			"Note",
			filters={"name": ["in", [note1.name, note2.name]]},
			fields=["name", {"seen_by": ["user"]}],
			order_by="title asc",
		).run(as_dict=1)

		self.assertEqual(len(result[0].seen_by[0].keys()), 1)
		self.assertEqual(result[1].seen_by[1].user, "Guest")

		note1.delete()
		note2.delete()

	def test_build_match_conditions(self):
		from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype

		test2user = frappe.get_doc("User", get_user_by_email("test2@example.com"))
		clear_user_permissions_for_doctype("Test Blog Post", test2user.name)

		test2user.add_roles("Blogger")
		frappe.set_user("test2@example.com")

		# Before any user permission is applied, there should be no conditions
		query = frappe.qb.get_query("Test Blog Post", ignore_permissions=False)
		self.assertNotIn("(`tabBlog Post`.`name` in (", str(query))
		# Add user permissions
		add_user_permission("Test Blog Post", "_Test Blog Post", test2user.name, True)
		add_user_permission("Test Blog Post", "_Test Blog Post 1", test2user.name, True)

		# After applying user permission, condition should be in query
		query = str(frappe.qb.get_query("Test Blog Post", ignore_permissions=False))

		# Check for user permission condition in the query string
		if frappe.db.db_type == "mariadb":
			self.assertIn("IFNULL(`name`,'')='' OR `name` IN ('_Test Blog Post 1','_Test Blog Post')", query)
		elif frappe.db.db_type == "postgres":
			self.assertIn(
				"IFNULL(\"name\",'')='' OR \"name\" IN ('_Test Blog Post 1','_Test Blog Post')", query
			)  # works in pg due to `coalesce` sub during sql execution

		frappe.set_user("Administrator")
		clear_user_permissions_for_doctype("Test Blog Post", test2user.name)
		test2user.remove_roles("Blogger")

	def test_ignore_permissions_for_query(self):
		frappe.set_user("test2@example.com")

		with self.assertRaises(frappe.PermissionError):
			frappe.qb.get_query("DocType", filters={"istable": 1}, ignore_permissions=False)

		result = frappe.qb.get_query("DocType", filters={"istable": 1}, ignore_permissions=True).run()
		self.assertTrue(len(result) > 0)

		frappe.set_user("Administrator")

	def test_permlevel_fields(self):
		"""Test permission level check when querying fields"""
		with setup_patched_blog_post(), setup_test_user(set_user=True):
			# Create a test blog post
			test_post = frappe.get_doc(
				{
					"doctype": "Test Blog Post",
					"title": "Test Permission Post",
					"content": "Test Content",
					"blog_category": "_Test Blog Category",
					"published": 1,
				}
			).insert(ignore_permissions=True, ignore_mandatory=True)

			# Without proper permission, published field should be filtered out
			data = frappe.qb.get_query(
				"Test Blog Post",
				filters={"name": test_post.name},
				fields=["name", "published", "title"],
				ignore_permissions=False,
			).run(as_dict=1)

			field_list = [field for d in data for field in d.keys()]
			self.assertIn("title", field_list)
			self.assertIn("name", field_list)
			self.assertNotIn("published", field_list)

			# With Administrator, all fields should be accessible
			frappe.set_user("Administrator")
			data = frappe.qb.get_query(
				"Test Blog Post",
				filters={"name": test_post.name},
				fields=["name", "published", "title"],
				ignore_permissions=False,
			).run(as_dict=1)

			field_list = [field for d in data for field in d.keys()]
			self.assertIn("published", field_list)

			test_post.delete()

	def test_child_table_access_with_select_permission(self):
		"""Test that child table fields are inaccessible if user only has select perm on parent."""

		test_role = "Select Note Test Role"
		test_user_email = "test2@example.com"  # Use existing test user
		test_note_title = "Child Select Test Note"

		# Cleanup
		frappe.set_user("Administrator")
		test_user = frappe.get_doc("User", get_user_by_email(test_user_email))
		test_user.remove_roles(test_role)
		frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)
		frappe.delete_doc("Note", {"title": test_note_title}, ignore_missing=True, force=True)

		# Setup Role with 'select' on Note and 'read' on Note Seen By
		frappe.get_doc({"doctype": "Role", "role_name": test_role}).insert(ignore_if_duplicate=True)
		# Grant select on Note, read on Note Seen By
		add_permission("Note", test_role, 0, ptype="select")
		add_permission("Note Seen By", test_role, 0, ptype="read")
		# Ensure no read permission on Note for this role by explicitly setting it to 0
		update_permission_property("Note", test_role, 0, "read", 0, validate=False)
		test_user.add_roles(test_role)

		note = frappe.get_doc(
			doctype="Note", title=test_note_title, public=1, seen_by=[{"user": "Administrator"}]
		).insert(ignore_permissions=True)

		frappe.set_user(test_user_email)
		query = frappe.qb.get_query(
			"Note",
			filters={"name": note.name},
			fields=["name", {"seen_by": ["user"]}],
			ignore_permissions=False,
		)
		result = query.run(as_dict=True)

		self.assertEqual(len(result), 1, "Should find the note record")
		self.assertIn("name", result[0], "Parent field 'name' should be accessible")
		self.assertNotIn(
			"seen_by",
			result[0],
			"Child table field 'seen_by' should NOT be accessible with only 'select' on parent",
		)

		# Cleanup
		frappe.set_user("Administrator")
		note.delete(ignore_permissions=True)
		test_user.remove_roles(test_role)
		frappe.db.delete("Custom DocPerm", {"parent": "Note", "role": test_role})
		frappe.delete_doc("Role", test_role, force=True)
		frappe.clear_cache(doctype="Note")

	def test_filter_with_select_permission_allows_permlevel_0_fields(self):
		"""Test that users with only select permission can filter by all permlevel 0 fields."""

		test_role = "SelectFilterTestRole"
		test_user_email = "test2@example.com"
		test_note_title = "Select Filter Test Note"

		# Cleanup previous runs
		frappe.set_user("Administrator")
		test_user = frappe.get_doc("User", get_user_by_email(test_user_email))
		test_user.remove_roles(test_role)
		frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)
		frappe.delete_doc("Note", {"title": test_note_title}, ignore_missing=True, force=True)

		# Setup Role with only 'select' on Note (no read)
		frappe.get_doc({"doctype": "Role", "role_name": test_role}).insert(ignore_if_duplicate=True)
		add_permission("Note", test_role, 0, ptype="select")
		update_permission_property("Note", test_role, 0, "read", 0, validate=False)
		test_user.add_roles(test_role)

		# Create a test note with specific content
		note = frappe.get_doc(
			doctype="Note", title=test_note_title, content="Specific Content", public=1
		).insert(ignore_permissions=True)

		# Register cleanups in reverse order (LIFO) - Administrator restore must happen first
		def cleanup():
			frappe.set_user("Administrator")
			frappe.delete_doc("Note", note.name, ignore_missing=True, force=True)
			test_user.remove_roles(test_role)
			frappe.db.delete("Custom DocPerm", {"parent": "Note", "role": test_role})
			frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)
			frappe.clear_cache(doctype="Note")

		self.addCleanup(cleanup)

		frappe.set_user(test_user_email)

		# 'content' is a permlevel 0 field but NOT a search field
		result = frappe.qb.get_query(
			"Note",
			filters={"content": "Specific Content"},
			fields=["name"],  # Only select 'name' which is allowed
			ignore_permissions=False,
		).run(as_dict=True)
		self.assertEqual(len(result), 1, "Should find the note when filtering by permlevel 0 field")
		self.assertEqual(result[0]["name"], note.name)

	def test_core_doctype_filterable_fields_with_select_permission(self):
		"""Core doctypes like User should allow filtering by any field when the user
		only has select permission. Regression test for #37923."""
		test_role = "CoreSelectTestRole"
		test_user_email = "test2@example.com"

		frappe.set_user("Administrator")
		test_user = frappe.get_doc("User", get_user_by_email(test_user_email))
		test_user.remove_roles(test_role)
		frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)

		frappe.get_doc({"doctype": "Role", "role_name": test_role}).insert(ignore_if_duplicate=True)
		add_permission("User", test_role, 0, ptype="select")
		update_permission_property("User", test_role, 0, "read", 0, validate=False)
		test_user.add_roles(test_role)

		def cleanup():
			frappe.set_user("Administrator")
			test_user.remove_roles(test_role)
			frappe.db.delete("Custom DocPerm", {"parent": "User", "role": test_role})
			frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)
			frappe.clear_cache(doctype="User")

		self.addCleanup(cleanup)

		frappe.set_user(test_user_email)

		# filter by user_type and enabled — the exact filters used by search_link for assignment
		result = frappe.qb.get_query(
			"User",
			filters={"user_type": "System User", "enabled": 1},
			fields=["name"],
			ignore_permissions=False,
		).run(as_dict=True)
		self.assertTrue(len(result) > 0, "Should be able to filter User by user_type and enabled")

	def test_core_doctype_filterable_fields_with_read_and_select_permission(self):
		"""Read+select on User should still allow filtering by user_type."""
		test_role = "CoreReadSelectTestRole"
		test_user_email = "test2@example.com"

		frappe.set_user("Administrator")
		test_user = frappe.get_doc("User", get_user_by_email(test_user_email))
		test_user.remove_roles(test_role)
		frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)

		frappe.get_doc({"doctype": "Role", "role_name": test_role}).insert(ignore_if_duplicate=True)
		# read defaults to 1 on a new Custom DocPerm row — leave it on, unlike the
		# select-only test above, so both read and select are granted at once.
		add_permission("User", test_role, 0, ptype="select")
		test_user.add_roles(test_role)

		def cleanup():
			frappe.set_user("Administrator")
			test_user.remove_roles(test_role)
			frappe.db.delete("Custom DocPerm", {"parent": "User", "role": test_role})
			frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)
			frappe.clear_cache(doctype="User")

		self.addCleanup(cleanup)

		frappe.set_user(test_user_email)

		self.assertFalse(
			frappe.only_has_select_perm("User"),
			"Sanity check: user should have read as well as select, not select-only",
		)

		# filter by user_type and enabled — the exact filters used by search_link for assignment
		result = frappe.qb.get_query(
			"User",
			filters={"user_type": "System User", "enabled": 1},
			fields=["name"],
			ignore_permissions=False,
		).run(as_dict=True)
		self.assertTrue(
			len(result) > 0,
			"Should be able to filter User by user_type and enabled with read+select permission",
		)

		# the exemption is filter-only - explicitly requesting user_type as an output
		# field should not return its value (field-level read permission drops it silently)
		qb_result = frappe.qb.get_query("User", fields=["name", "user_type"], ignore_permissions=False).run(
			as_dict=True
		)
		self.assertTrue(qb_result)
		self.assertNotIn("user_type", qb_result[0])

		list_result = frappe.get_list("User", fields=["name", "user_type"], limit=3)
		self.assertTrue(list_result)
		self.assertNotIn("user_type", list_result[0])

	def test_nested_permission(self):
		"""Test permission on nested doctypes"""
		frappe.set_user("Administrator")
		create_nested_doctype()
		create_nested_doctype_records()

		from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype

		clear_user_permissions_for_doctype("Nested DocType")

		# Add user permission for only one root folder
		test2user = frappe.get_doc("User", get_user_by_email("test2@example.com"))
		add_user_permission("Nested DocType", "Level 1 A", test2user.name)

		from frappe.core.page.permission_manager.permission_manager import update

		# To avoid if_owner filter
		update("Nested DocType", "All", 0, "if_owner", 0)

		test2user.add_roles("Blogger")
		with self.set_user("test2@example.com"):
			data = frappe.qb.get_query("Nested DocType", ignore_permissions=False).run(as_dict=1)

		# Children of the permitted node should be accessible
		self.assertTrue(any(d.name == "Level 2 A" for d in data))

		# Other nodes should not be accessible
		self.assertFalse(any(d.name == "Level 1 B" for d in data))
		self.assertFalse(any(d.name == "Level 2 B" for d in data))

		update("Nested DocType", "All", 0, "if_owner", 1)  # Reset to default

	def test_is_set_is_not_set(self):
		"""Test is set and is not set filters"""
		result = frappe.qb.get_query("DocType", filters={"autoname": ["is", "not set"]}).run(as_dict=1)
		self.assertTrue({"name": "Integration Request"} in result)
		self.assertTrue({"name": "Contact"} in result)
		self.assertFalse({"name": "Blogger"} in result)

		result = frappe.qb.get_query("DocType", filters={"autoname": ["is", "set"]}).run(as_dict=1)
		self.assertTrue({"name": "DocField"} in result)
		self.assertTrue({"name": "Prepared Report"} in result)
		self.assertFalse({"name": "Property Setter"} in result)

		# Test with updating value to NULL
		frappe.db.set_value("DocType", "Property Setter", "autoname", None, update_modified=False)

		result = frappe.qb.get_query("DocType", filters={"autoname": ["is", "set"]}).run(as_dict=1)
		self.assertFalse(any(d.name == "Property Setter" for d in result))

	def test_is_set_is_not_set_on_non_text_fields(self):
		values = {
			"Int": 1,
			"Float": 1.5,
			"Check": 1,
			"Rating": 0.6,
			"Duration": 3600,
			"Date": "2026-09-29",
			"Datetime": "2026-09-29 10:00:00",
			"Time": "10:00:00",
		}
		fieldnames = {fieldtype: f"{frappe.scrub(fieldtype)}_field" for fieldtype in values}
		doctype = new_doctype(
			fields=[{"fieldname": fieldnames[fieldtype], "fieldtype": fieldtype} for fieldtype in values]
		).insert()
		self.delete_doctype_on_cleanup(doctype)
		filled = frappe.get_doc(
			{"doctype": doctype.name, **{fieldnames[fieldtype]: value for fieldtype, value in values.items()}}
		).insert()
		empty = frappe.get_doc({"doctype": doctype.name}).insert()

		for fieldname in fieldnames.values():
			for value, expected in (("set", filled.name), ("not set", empty.name)):
				with self.subTest(fieldname=fieldname, value=value):
					query = frappe.qb.get_query(doctype.name, filters={fieldname: ["is", value]})
					self.assertEqual(query.run(pluck="name"), [expected])

		self.assertFalse(frappe.qb.get_query(doctype.name, filters={"docstatus": ["is", "set"]}).run())
		self.assertFalse(frappe.qb.get_query(doctype.name, filters={"modified": ["is", "not set"]}).run())

	def test_ifnull_filters_on_numeric_fields(self):
		fieldtypes = ("Rating", "Duration")
		fieldnames = {fieldtype: f"{frappe.scrub(fieldtype)}_field" for fieldtype in fieldtypes}
		doctype = new_doctype(
			fields=[
				{"fieldname": fieldname, "fieldtype": fieldtype}
				for fieldtype, fieldname in fieldnames.items()
			]
		).insert()
		self.delete_doctype_on_cleanup(doctype)
		filled = frappe.get_doc({"doctype": doctype.name, **dict.fromkeys(fieldnames.values(), 1)}).insert()
		empty = frappe.get_doc({"doctype": doctype.name}).insert()

		for fieldname in fieldnames.values():
			for operator, value, expected in (
				("<", 1, empty.name),
				("=", 0, empty.name),
				("!=", 0, filled.name),
				("!=", None, filled.name),
			):
				with self.subTest(fieldname=fieldname, operator=operator, value=value):
					filters = {fieldname: [operator, value]}
					self.assertEqual(frappe.get_all(doctype.name, filters=filters, pluck="name"), [expected])

	def test_permission_query_condition(self):
		"""Test permission query condition being applied from hooks and server script"""
		from frappe.desk.doctype.dashboard_settings.dashboard_settings import create_dashboard_settings

		# Create a Dashboard Settings for test user
		self.doctype = "Dashboard Settings"
		self.user = get_user_by_email("test@example.com")

		original_hooks = frappe.get_hooks("permission_query_conditions") or {}

		# Create test data
		create_dashboard_settings(self.user)

		# Hook condition will restrict to only name=Administrator, so our test user's record should not be found
		query = frappe.qb.get_query("Dashboard Settings", user=self.user, ignore_permissions=False)
		self.assertIn("`tabDashboard Settings`.name = ", str(query))

		# Create a server script for permission query
		script = frappe.new_doc(
			doctype="Server Script",
			name="Dashboard Settings Permission Query",
			script_type="Permission Query",
			enabled=1,
			reference_doctype="Dashboard Settings",
			script=f"""conditions = '`tabDashboard Settings`.`user` = "{self.user}"'""",
		).insert()

		# Test with server script
		# Script condition should allow the record to be found
		frappe.clear_cache()
		frappe.hooks.permission_query_conditions = {}  # Clear hooks to test server script alone

		with enable_safe_exec():
			query = frappe.qb.get_query("Dashboard Settings", user=self.user, ignore_permissions=False)
			self.assertIn(f'`tabDashboard Settings`.`user` = "{self.user}"', str(query))

		# Cleanup
		script.delete()
		frappe.clear_cache()
		frappe.hooks.permission_query_conditions = original_hooks

	def test_permission_query_condition_supports_pypika(self):
		"""A permission_query_conditions hook may return a pypika criterion, not just a SQL string."""
		from frappe.desk.doctype.dashboard_settings.dashboard_settings import create_dashboard_settings

		self.user = get_user_by_email("test@example.com")
		create_dashboard_settings(self.user)

		with self.patch_hooks(
			{
				"permission_query_conditions": {
					"Dashboard Settings": ["frappe.tests.test_query.test_permission_hook_criterion"]
				}
			}
		):
			query = frappe.qb.get_query("Dashboard Settings", user=self.user, ignore_permissions=False)

			# The criterion must render to valid SQL that matches the user's own record.
			# Before pypika support, the term was str()-coerced into a string-literal
			# comparison (e.g. "name"='...') that never matched, so the row went missing.
			names = [d.name for d in query.run(as_dict=True)]
			self.assertIn(self.user, names)

	def test_match_conditions_escape_hook_values(self):
		self.addCleanup(frappe.db.delete, "ToDo", {"description": "_Test Unrelated"})
		frappe.get_doc(doctype="ToDo", description="_Test Unrelated").insert()
		self.assertEqual(self.get_todos_matching("frappe.tests.test_query.todo_breakout_hook"), [])

	def test_match_conditions_keep_hook_values(self):
		todo = frappe.get_doc(doctype="ToDo", description="back\\slash' 100%").insert()
		self.addCleanup(frappe.db.delete, "ToDo", todo.name)
		self.assertEqual(self.get_todos_matching("frappe.tests.test_query.todo_backslash_hook"), [todo.name])

	def get_todos_matching(self, hook):
		from frappe.database.query import Engine

		with self.patch_hooks({"permission_query_conditions": {"ToDo": [hook]}}):
			engine = Engine()
			engine.get_query("ToDo", user=get_user_by_email("test@example.com"), db_query_compat=True)
			condition = engine.build_match_conditions()

		return frappe.db.sql(f"select name from `tabToDo` where {condition}", pluck=True)

	def test_link_field_target_permission(self):
		"""Test that accessing link_field.target_field respects target field's permlevel."""
		target_dt_name = "TargetDocForLinkPerm"
		source_dt_name = "SourceDocForLinkPerm"
		test_role = "LinkPermTestRole"
		test_user = get_user_by_email("test2@example.com")

		# Cleanup previous runs
		frappe.set_user("Administrator")
		frappe.delete_doc("DocType", target_dt_name, ignore_missing=True, force=True)
		frappe.delete_doc("DocType", source_dt_name, ignore_missing=True, force=True)
		frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)
		test_user_doc = frappe.get_doc("User", test_user)
		test_user_doc.remove_roles(test_role)

		# Create Doctypes
		target_dt = new_doctype(
			target_dt_name,
			fields=[
				{"fieldname": "target_field", "fieldtype": "Data", "permlevel": 1, "label": "Target Field"},
				{"fieldname": "other_target_field", "fieldtype": "Data", "label": "Other Target Field"},
			],
		).insert(ignore_if_duplicate=True)

		source_dt = new_doctype(
			source_dt_name,
			fields=[
				{
					"fieldname": "link_field",
					"fieldtype": "Link",
					"options": target_dt_name,
					"label": "Link Field",
				}
			],
		).insert(ignore_if_duplicate=True)

		# Create Records
		target_doc = frappe.get_doc(
			doctype=target_dt_name, target_field="Secret Data", other_target_field="Public Data"
		).insert(ignore_permissions=True)
		source_doc = frappe.get_doc(doctype=source_dt_name, link_field=target_doc.name).insert(
			ignore_permissions=True
		)

		# Setup Role and Permissions
		frappe.get_doc({"doctype": "Role", "role_name": test_role}).insert(ignore_if_duplicate=True)
		add_permission(source_dt_name, test_role, 0, ptype="read")
		add_permission(target_dt_name, test_role, 0, ptype="read")
		# Ensure no permlevel 1 read for test_role
		update_permission_property(target_dt_name, test_role, 1, "read", 0, validate=False)
		# Ensure System Manager can read permlevel 1
		add_permission(target_dt_name, "System Manager", 1, ptype="read")
		test_user_doc.add_roles(test_role)

		# Test as the restricted user
		frappe.set_user(test_user)
		result_restricted = frappe.qb.get_query(
			source_dt_name,
			filters={"name": source_doc.name},
			fields=[
				"name",
				"link_field.target_field as linked_secret",
				"link_field.other_target_field as linked_public",
			],
			ignore_permissions=False,
		).run(as_dict=True)

		self.assertEqual(len(result_restricted), 1)
		self.assertIn(
			"linked_public",
			result_restricted[0],
			"Permlevel 0 target field should be accessible via link.",
		)
		self.assertNotIn(
			"linked_secret",
			result_restricted[0],
			"Permlevel 1 target field should NOT be accessible via link for restricted user.",
		)

		# Test as Administrator (who has System Manager role)
		frappe.set_user("Administrator")
		result_admin = frappe.qb.get_query(
			source_dt_name,
			filters={"name": source_doc.name},
			fields=[
				"name",
				"link_field.target_field as linked_secret",
				"link_field.other_target_field as linked_public",
			],
			ignore_permissions=False,  # Still check permissions, but Admin has them
		).run(as_dict=True)

		self.assertEqual(len(result_admin), 1)
		self.assertIn(
			"linked_public", result_admin[0], "Permlevel 0 target field should be accessible for Admin."
		)
		self.assertIn(
			"linked_secret", result_admin[0], "Permlevel 1 target field should be accessible for Admin."
		)
		self.assertEqual(result_admin[0].linked_secret, "Secret Data")

		# Cleanup
		frappe.set_user("Administrator")
		source_doc.delete(ignore_permissions=True)
		target_doc.delete(ignore_permissions=True)
		source_dt.delete()
		target_dt.delete()
		test_user_doc.remove_roles(test_role)
		frappe.delete_doc("Role", test_role, force=True)

	def test_link_table_field_optional_link_not_filtered_by_target_permission_conditions(self):
		"""An optional (empty) Link field fetched via dot-notation must not cause the
		parent row to disappear because of the *target* doctype's permission_query_conditions.

		LinkTableField.apply_join LEFT JOINs the linked doctype and applies the target's
		permission_query_conditions as a WHERE clause. When the link value is empty, the
		joined row is entirely NULL, so any non-trivial condition on it evaluates false and
		silently drops the parent row -- even though the parent row never referenced
		anything the user isn't allowed to see. The condition belongs in the JOIN's ON
		clause, where it only ever affects what gets attached, never whether the parent
		row survives.
		"""
		target_dt_name = "TargetDocForOptionalLink"
		source_dt_name = "SourceDocForOptionalLink"
		test_role = "OptionalLinkPermTestRole"
		test_user = get_user_by_email("test3@example.com")

		# Cleanup previous runs
		frappe.set_user("Administrator")
		frappe.delete_doc("DocType", source_dt_name, ignore_missing=True, force=True)
		frappe.delete_doc("DocType", target_dt_name, ignore_missing=True, force=True)
		frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)
		test_user_doc = frappe.get_doc("User", test_user)
		test_user_doc.remove_roles(test_role)

		# Create Doctypes: source has an OPTIONAL link to target
		target_dt = new_doctype(
			target_dt_name,
			fields=[{"fieldname": "value", "fieldtype": "Data", "label": "Value"}],
		).insert(ignore_if_duplicate=True)

		source_dt = new_doctype(
			source_dt_name,
			fields=[
				{
					"fieldname": "link_field",
					"fieldtype": "Link",
					"options": target_dt_name,
					"label": "Link Field",
					"reqd": 0,
				}
			],
		).insert(ignore_if_duplicate=True)

		# Setup Role and Permissions
		frappe.get_doc({"doctype": "Role", "role_name": test_role}).insert(ignore_if_duplicate=True)
		add_permission(source_dt_name, test_role, 0, ptype="read")
		add_permission(target_dt_name, test_role, 0, ptype="read")
		test_user_doc.add_roles(test_role)

		# Create records: one source doc points at a target, the other has no link at all
		target_doc = frappe.get_doc(doctype=target_dt_name, value="Secret Data").insert(
			ignore_permissions=True
		)
		linked_source = frappe.get_doc(doctype=source_dt_name, link_field=target_doc.name).insert(
			ignore_permissions=True
		)
		unlinked_source = frappe.get_doc(doctype=source_dt_name).insert(ignore_permissions=True)

		# Target doctype's permission_query_conditions denies every row for every user,
		# simulating "the user can't see the specific document this field would point to".
		with self.patch_hooks(
			{
				"permission_query_conditions": {
					target_dt_name: ["frappe.tests.test_query.test_deny_all_permission_hook"]
				}
			}
		):
			frappe.set_user(test_user)
			result = frappe.qb.get_query(
				source_dt_name,
				filters={"name": ["in", [linked_source.name, unlinked_source.name]]},
				fields=["name", "link_field.value as linked_value"],
				ignore_permissions=False,
			).run(as_dict=True)

			by_name = {d.name: d for d in result}
			self.assertIn(
				unlinked_source.name,
				by_name,
				"A row with no link at all must not be filtered out by an unrelated "
				"doctype's permission condition.",
			)
			self.assertIsNone(by_name[unlinked_source.name].linked_value)

			# The row that *does* link to an inaccessible target should still be visible
			# (its own permissions are unaffected) but must not leak the target's data.
			self.assertIn(linked_source.name, by_name)
			self.assertIsNone(by_name[linked_source.name].linked_value)

		# Cleanup
		frappe.set_user("Administrator")
		linked_source.delete(ignore_permissions=True)
		unlinked_source.delete(ignore_permissions=True)
		target_doc.delete(ignore_permissions=True)
		source_dt.delete()
		target_dt.delete()
		test_user_doc.remove_roles(test_role)
		frappe.delete_doc("Role", test_role, force=True)

	def test_multiple_link_fields_to_same_target_fetch_distinct_titles(self):
		"""Two Link fields on the same doctype pointing at the same target must each
		fetch their value from their own joined row. Without a per-field join alias the
		second field silently reuses the first field's join and shows the wrong value.
		"""
		target_dt_name = "TargetDocForDualLink"
		source_dt_name = "SourceDocForDualLink"

		frappe.set_user("Administrator")
		frappe.delete_doc("DocType", source_dt_name, ignore_missing=True, force=True)
		frappe.delete_doc("DocType", target_dt_name, ignore_missing=True, force=True)

		target_dt = new_doctype(
			target_dt_name,
			fields=[{"fieldname": "value", "fieldtype": "Data", "label": "Value"}],
		).insert(ignore_if_duplicate=True)
		source_dt = new_doctype(
			source_dt_name,
			fields=[
				{"fieldname": "origin", "fieldtype": "Link", "options": target_dt_name, "label": "Origin"},
				{
					"fieldname": "destination",
					"fieldtype": "Link",
					"options": target_dt_name,
					"label": "Destination",
				},
			],
		).insert(ignore_if_duplicate=True)

		origin_doc = frappe.get_doc(doctype=target_dt_name, value="Origin Value").insert(
			ignore_permissions=True
		)
		destination_doc = frappe.get_doc(doctype=target_dt_name, value="Destination Value").insert(
			ignore_permissions=True
		)
		source_doc = frappe.get_doc(
			doctype=source_dt_name, origin=origin_doc.name, destination=destination_doc.name
		).insert(ignore_permissions=True)

		result = frappe.qb.get_query(
			source_dt_name,
			filters={"name": source_doc.name},
			fields=["name", "origin.value as origin_value", "destination.value as destination_value"],
			ignore_permissions=True,
		).run(as_dict=True)

		self.assertEqual(len(result), 1)
		self.assertEqual(result[0].origin_value, "Origin Value")
		self.assertEqual(result[0].destination_value, "Destination Value")

		# Cleanup
		source_doc.delete(ignore_permissions=True)
		origin_doc.delete(ignore_permissions=True)
		destination_doc.delete(ignore_permissions=True)
		source_dt.delete()
		target_dt.delete()

	def test_link_field_permission_hook_referencing_target_table(self):
		"""A target doctype's permission_query_conditions hook may return a raw SQL
		string that references its own `tabDoctype`. When the target is joined under an
		alias (link field fetched via dot-notation), that table isn't in scope, so the
		condition must still apply to the aliased join.
		"""
		target_dt_name = "TargetDocForHookAlias"
		source_dt_name = "SourceDocForHookAlias"

		frappe.set_user("Administrator")
		frappe.delete_doc("DocType", source_dt_name, ignore_missing=True, force=True)
		frappe.delete_doc("DocType", target_dt_name, ignore_missing=True, force=True)

		target_dt = new_doctype(
			target_dt_name,
			fields=[{"fieldname": "value", "fieldtype": "Data", "label": "Value"}],
		).insert(ignore_if_duplicate=True)
		source_dt = new_doctype(
			source_dt_name,
			fields=[
				{
					"fieldname": "link_field",
					"fieldtype": "Link",
					"options": target_dt_name,
					"label": "Link Field",
				}
			],
		).insert(ignore_if_duplicate=True)

		allowed_value = f"Allowed tab{target_dt_name} batch"
		allowed = frappe.get_doc(doctype=target_dt_name, value=allowed_value).insert(ignore_permissions=True)
		denied = frappe.get_doc(doctype=target_dt_name, value="Denied").insert(ignore_permissions=True)
		src_allowed = frappe.get_doc(doctype=source_dt_name, link_field=allowed.name).insert(
			ignore_permissions=True
		)
		src_denied = frappe.get_doc(doctype=source_dt_name, link_field=denied.name).insert(
			ignore_permissions=True
		)

		with self.patch_hooks(
			{
				"permission_query_conditions": {
					target_dt_name: ["frappe.tests.test_query.allow_named_target_hook"]
				}
			}
		):
			result = frappe.qb.get_query(
				source_dt_name,
				filters={"name": ["in", [src_allowed.name, src_denied.name]]},
				fields=["name", "link_field.value as linked_value"],
				ignore_permissions=False,
			).run(as_dict=True)

		by_name = {d.name: d for d in result}
		# The hook lives in the JOIN's ON clause, so both parent rows survive; it only
		# governs which linked row attaches.
		self.assertIn(src_allowed.name, by_name)
		self.assertIn(src_denied.name, by_name)
		self.assertEqual(by_name[src_allowed.name].linked_value, allowed_value)
		self.assertIsNone(by_name[src_denied.name].linked_value)

		# Cleanup
		src_allowed.delete(ignore_permissions=True)
		src_denied.delete(ignore_permissions=True)
		allowed.delete(ignore_permissions=True)
		denied.delete(ignore_permissions=True)
		source_dt.delete()
		target_dt.delete()

	def test_autoincrement_link_field_join(self):
		with setup_autoincrement_link_doctypes() as (
			_target_dt_name,
			source_dt_name,
			target_doc,
			source_doc,
		):
			query = frappe.qb.get_query(
				source_dt_name,
				fields=["name", "link_field.target_title"],
				filters={"name": source_doc.name},
			)
			result = query.run(as_dict=True)

			self.assertEqual(result[0].target_title, target_doc.target_title)
			if frappe.db.db_type == "postgres":
				self.assertIn(
					'CAST("TAB_TEST AUTO LINK TARGET_1"."NAME" AS VARCHAR)', query.get_sql().upper()
				)
			else:
				self.assertNotIn("CAST(", query.get_sql().upper())

	def test_autoincrement_child_table_join(self):
		with setup_autoincrement_parent_doctypes() as (parent_dt_name, _child_dt_name, parent_doc):
			query = frappe.qb.get_query(
				parent_dt_name,
				fields=["name", "child_table.child_value"],
				filters={"name": parent_doc.name, "child_table.child_value": "Child"},
			)
			result = query.run(as_dict=True)

			self.assertEqual(len(result), 1)
			self.assertEqual(result[0].child_value, "Child")
			if frappe.db.db_type == "postgres":
				self.assertIn('CAST("TABTEST AUTO PARENT"."NAME" AS VARCHAR)', query.get_sql().upper())
			else:
				self.assertNotIn("CAST(", query.get_sql().upper())

	def test_autoincrement_child_query(self):
		with setup_autoincrement_parent_doctypes() as (parent_dt_name, _child_dt_name, parent_doc):
			result = frappe.qb.get_query(
				parent_dt_name,
				fields=["name", {"child_table": ["child_value"]}],
				filters={"name": parent_doc.name},
			).run(as_dict=True)

			self.assertEqual(len(result), 1)
			self.assertEqual(result[0].child_table[0].child_value, "Child")

	def test_filter_direct_field_permission(self):
		"""Test that filtering is only allowed on permitted direct fields."""
		with setup_patched_blog_post(), setup_test_user(set_user=True) as user:
			# Create a test blog post
			test_post = frappe.get_doc(
				{
					"doctype": "Test Blog Post",
					"title": "Test Filter Permission Post",
					"content": "Test Content",
					"blog_category": "_Test Blog Category",
					"published": 1,  # permlevel 1
				}
			).insert(ignore_permissions=True, ignore_mandatory=True, ignore_if_duplicate=True)

			# User has read permlevel 0, but not 1 (published field)
			# Try filtering on permitted field (title - permlevel 0)
			try:
				frappe.qb.get_query(
					"Test Blog Post",
					filters={"title": test_post.title},
					ignore_permissions=False,
					user=user.name,
				).run()
			except frappe.PermissionError as e:
				self.fail(f"Filtering on permitted field 'title' failed: {e}")

			# Try filtering on non-permitted field (published - permlevel 1)
			with self.assertRaises(frappe.PermissionError) as cm:
				frappe.qb.get_query(
					"Test Blog Post",
					filters={"published": 1},
					ignore_permissions=False,
					user=user.name,
				).run()
			self.assertIn("You do not have permission to access field", str(cm.exception))
			self.assertIn("Blog Post.published", str(cm.exception))

			# Cleanup
			frappe.set_user("Administrator")
			test_post.delete()

	def test_filter_nonexistent_field_raises_validation_error(self):
		"""Test that filtering on a nonexistent field raises ValidationError, not PermissionError."""
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.get_list("ToDo", filters={"totally_bogus_xyz": 1})
		self.assertIn("Field not found", str(cm.exception))

		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query(
				"ToDo",
				filters={"totally_bogus_xyz": 1},
				ignore_permissions=False,
			).run()
		self.assertIn("Field not found", str(cm.exception))

	def test_filter_linked_field_permission(self):
		"""Test that filtering is only allowed on permitted linked fields."""
		with setup_test_user(set_user=True) as user:
			target_dt_name = "TargetDocForFilterPerm"
			source_dt_name = "SourceDocForFilterPerm"
			test_role = "FilterPermTestRole"

			# Cleanup previous runs
			frappe.set_user("Administrator")
			frappe.delete_doc("DocType", target_dt_name, ignore_missing=True, force=True)
			frappe.delete_doc("DocType", source_dt_name, ignore_missing=True, force=True)
			frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)
			test_user_doc = frappe.get_doc("User", user.name)
			test_user_doc.remove_roles(test_role)

			# Create Doctypes
			target_dt = new_doctype(
				target_dt_name,
				fields=[
					{
						"fieldname": "target_field",
						"fieldtype": "Data",
						"permlevel": 1,
						"label": "Target Field",
					},
					{"fieldname": "other_target_field", "fieldtype": "Data", "label": "Other Target Field"},
				],
			).insert(ignore_if_duplicate=True)

			source_dt = new_doctype(
				source_dt_name,
				fields=[
					{
						"fieldname": "link_field",
						"fieldtype": "Link",
						"options": target_dt_name,
						"label": "Link Field",
					}
				],
			).insert(ignore_if_duplicate=True)

			# Create Records
			target_doc = frappe.get_doc(
				doctype=target_dt_name, target_field="Secret Data", other_target_field="Public Data"
			).insert(ignore_permissions=True)
			source_doc = frappe.get_doc(doctype=source_dt_name, link_field=target_doc.name).insert(
				ignore_permissions=True
			)

			# Setup Role and Permissions
			frappe.get_doc({"doctype": "Role", "role_name": test_role}).insert(ignore_if_duplicate=True)
			add_permission(source_dt_name, test_role, 0, ptype="read")
			add_permission(target_dt_name, test_role, 0, ptype="read")
			update_permission_property(
				target_dt_name, test_role, 1, "read", 0, validate=False
			)  # No permlevel 1 read
			test_user_doc.add_roles(test_role)

			# Test as the restricted user
			frappe.set_user(user.name)

			# Try filtering on permitted linked field (other_target_field - permlevel 0)
			try:
				frappe.qb.get_query(
					source_dt_name,
					filters={"link_field.other_target_field": "Public Data"},
					ignore_permissions=False,
					user=user.name,
				).run()
			except frappe.PermissionError as e:
				self.fail(f"Filtering on permitted linked field 'link_field.other_target_field' failed: {e}")

			# Try filtering on non-permitted linked field (target_field - permlevel 1)
			with self.assertRaises(frappe.PermissionError) as cm_link:
				frappe.qb.get_query(
					source_dt_name,
					filters={"link_field.target_field": "Secret Data"},
					ignore_permissions=False,
					user=user.name,
				).run()
			self.assertIn("You do not have permission to access field", str(cm_link.exception))
			self.assertIn(f"{target_dt_name}.target_field", str(cm_link.exception))

			# Cleanup
			frappe.set_user("Administrator")
			source_doc.delete(ignore_permissions=True)
			target_doc.delete(ignore_permissions=True)
			source_dt.delete()
			target_dt.delete()
			test_user_doc.remove_roles(test_role)
			frappe.delete_doc("Role", test_role, force=True)

	def test_dynamic_fields_in_group_by(self):
		"""Test dynamic field support in GROUP BY clause."""
		try:
			query = frappe.qb.get_query(
				"DocType",
				fields=["module.app_name", "name"],
				group_by="module.app_name, name",
			)
			result = query.run(as_dict=True)
			self.assertTrue(len(result) > 0)
			sql = query.get_sql()
			self.assertIn("LEFT JOIN", sql)
			self.assertIn("tabModule Def", sql)
		except Exception as e:
			self.fail(f"Dynamic link field in GROUP BY failed: {e}")

		note = frappe.get_doc(
			doctype="Note", title="Group By Test Note", seen_by=[{"user": "Administrator"}, {"user": "Guest"}]
		).insert()

		try:
			query = frappe.qb.get_query(
				"Note",
				fields=["seen_by.user", "name"],
				filters={"name": note.name},
				group_by="seen_by.user, name",
			)
			result = query.run(as_dict=True)
			self.assertTrue(len(result) >= 1)
			sql = query.get_sql()
			self.assertIn("LEFT JOIN", sql)
			self.assertIn("tabNote Seen By", sql)
		except Exception as e:
			self.fail(f"Dynamic child field in GROUP BY failed: {e}")
		finally:
			note.delete()

	def test_dynamic_fields_in_order_by(self):
		"""Test dynamic field support in ORDER BY clause."""
		try:
			query = frappe.qb.get_query(
				"DocType", fields=["name", "module.app_name"], order_by="module.app_name DESC", limit=5
			)
			result = query.run(as_dict=True)
			self.assertTrue(len(result) > 0)
			sql = query.get_sql()
			self.assertIn("LEFT JOIN", sql)
			self.assertIn("tabModule Def", sql)
			self.assertIn("ORDER BY", sql)
		except Exception as e:
			self.fail(f"Dynamic link field in ORDER BY failed: {e}")

		note1 = frappe.get_doc(
			doctype="Note", title="Order Test Note 1", seen_by=[{"user": "Administrator"}]
		).insert()
		note2 = frappe.get_doc(
			doctype="Note", title="Order Test Note 2", seen_by=[{"user": "Guest"}]
		).insert()

		try:
			query = frappe.qb.get_query(
				"Note",
				fields=["name", "seen_by.user"],
				filters={"name": ["in", [note1.name, note2.name]]},
				order_by="seen_by.user ASC",
			)
			result = query.run(as_dict=True)
			self.assertTrue(len(result) >= 2)
			sql = query.get_sql()
			self.assertIn("LEFT JOIN", sql)
			self.assertIn("tabNote Seen By", sql)
		except Exception as e:
			self.fail(f"Dynamic child field in ORDER BY failed: {e}")
		finally:
			note1.delete()
			note2.delete()

	def test_multiple_dynamic_fields_group_order(self):
		"""Test multiple dynamic fields in GROUP BY and ORDER BY."""
		try:
			query = frappe.qb.get_query(
				"DocType",
				fields=["module", "module.app_name", "name"],
				group_by="module, module.app_name, name",
				order_by="module.app_name",
			)
			result = query.run(as_dict=True)
			self.assertTrue(len(result) > 0)
		except Exception as e:
			self.fail(f"Multiple dynamic fields in GROUP BY/ORDER BY failed: {e}")

	def test_group_by_order_by_permission_checks(self):
		"""Test permission checks for dynamic fields in GROUP BY and ORDER BY."""
		target_dt_name = "TargetDocForGroupOrderPerm"
		source_dt_name = "SourceDocForGroupOrderPerm"
		test_role = "GroupOrderPermTestRole"
		test_user = get_user_by_email("test2@example.com")

		frappe.set_user("Administrator")
		frappe.delete_doc("DocType", target_dt_name, ignore_missing=True, force=True)
		frappe.delete_doc("DocType", source_dt_name, ignore_missing=True, force=True)
		frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)
		test_user_doc = frappe.get_doc("User", test_user)
		test_user_doc.remove_roles(test_role)

		target_dt = new_doctype(
			target_dt_name,
			fields=[
				{
					"fieldname": "restricted_field",
					"fieldtype": "Data",
					"permlevel": 1,
					"label": "Restricted Field",
				},
				{"fieldname": "public_field", "fieldtype": "Data", "label": "Public Field"},
			],
		).insert(ignore_if_duplicate=True)

		source_dt = new_doctype(
			source_dt_name,
			fields=[
				{
					"fieldname": "link_field",
					"fieldtype": "Link",
					"options": target_dt_name,
					"label": "Link Field",
				},
			],
		).insert(ignore_if_duplicate=True)

		frappe.get_doc({"doctype": "Role", "role_name": test_role}).insert(ignore_if_duplicate=True)
		add_permission(source_dt_name, test_role, 0, ptype="read")
		add_permission(target_dt_name, test_role, 0, ptype="read")
		update_permission_property(target_dt_name, test_role, 1, "read", 0, validate=False)
		test_user_doc.add_roles(test_role)

		frappe.set_user(test_user)

		try:
			frappe.qb.get_query(
				source_dt_name,
				fields=["link_field.public_field", "name"],
				group_by="link_field.public_field",
				ignore_permissions=False,
				user=test_user,
			).get_sql()
		except frappe.PermissionError as e:
			self.fail(f"GROUP BY with permitted field failed: {e}")

		with self.assertRaises(frappe.PermissionError) as cm:
			frappe.qb.get_query(
				source_dt_name,
				fields=["link_field.restricted_field", "name"],
				group_by="link_field.restricted_field",
				ignore_permissions=False,
				user=test_user,
			).get_sql()
		self.assertIn("You do not have permission to access field", str(cm.exception))
		self.assertIn("restricted_field", str(cm.exception))

		try:
			frappe.qb.get_query(
				source_dt_name,
				fields=["name", "link_field.public_field"],
				order_by="link_field.public_field",
				ignore_permissions=False,
				user=test_user,
			).get_sql()
		except frappe.PermissionError as e:
			self.fail(f"ORDER BY with permitted field failed: {e}")

		with self.assertRaises(frappe.PermissionError) as cm:
			frappe.qb.get_query(
				source_dt_name,
				fields=["name"],
				order_by="link_field.restricted_field",
				ignore_permissions=False,
				user=test_user,
			).get_sql()
		self.assertIn("You do not have permission to access field", str(cm.exception))
		self.assertIn("restricted_field", str(cm.exception))

		frappe.set_user("Administrator")
		source_dt.delete()
		target_dt.delete()
		test_user_doc.remove_roles(test_role)
		frappe.delete_doc("Role", test_role, force=True)

	def test_child_table_group_by_order_by_permissions(self):
		"""Test permission checks for child table fields in GROUP BY and ORDER BY."""
		child_dt_name = "ChildDocForGroupOrderPerm"
		parent_dt_name = "ParentDocForGroupOrderPerm"
		test_role = "ChildGroupOrderPermTestRole"
		test_user_email = "test2@example.com"

		frappe.set_user("Administrator")
		frappe.delete_doc("DocType", child_dt_name, ignore_missing=True, force=True)
		frappe.delete_doc("DocType", parent_dt_name, ignore_missing=True, force=True)
		frappe.delete_doc("Role", test_role, ignore_missing=True, force=True)

		test_user_doc = frappe.get_doc("User", get_user_by_email(test_user_email))
		test_user_doc.remove_roles(test_role)

		child_dt = new_doctype(
			child_dt_name,
			fields=[
				{
					"fieldname": "restricted_child_field",
					"fieldtype": "Data",
					"permlevel": 1,
					"label": "Restricted Child Field",
				},
				{"fieldname": "public_child_field", "fieldtype": "Data", "label": "Public Child Field"},
			],
			istable=1,
		).insert(ignore_if_duplicate=True)

		parent_dt = new_doctype(
			parent_dt_name,
			fields=[
				{
					"fieldname": "child_table",
					"fieldtype": "Table",
					"options": child_dt_name,
					"label": "Child Table",
				},
			],
		).insert(ignore_if_duplicate=True)

		frappe.get_doc({"doctype": "Role", "role_name": test_role}).insert(ignore_if_duplicate=True)
		add_permission(parent_dt_name, test_role, 0, ptype="read")
		add_permission(child_dt_name, test_role, 0, ptype="read")
		update_permission_property(child_dt_name, test_role, 1, "read", 0, validate=False)
		test_user_doc.add_roles(test_role)

		frappe.set_user(test_user_email)

		try:
			frappe.qb.get_query(
				parent_dt_name,
				fields=["child_table.public_child_field", "name"],
				group_by="child_table.public_child_field",
				ignore_permissions=False,
				user=test_user_doc.name,
			).get_sql()
		except frappe.PermissionError as e:
			self.fail(f"GROUP BY with permitted child field failed: {e}")

		with self.assertRaises(frappe.PermissionError) as cm:
			frappe.qb.get_query(
				parent_dt_name,
				fields=["child_table.restricted_child_field", "name"],
				group_by="child_table.restricted_child_field",
				ignore_permissions=False,
				user=test_user_doc.name,
			).get_sql()
		self.assertIn("You do not have permission to access field", str(cm.exception))
		self.assertIn("restricted_child_field", str(cm.exception))

		with self.assertRaises(frappe.PermissionError) as cm:
			frappe.qb.get_query(
				parent_dt_name,
				fields=["name"],
				order_by="child_table.restricted_child_field",
				ignore_permissions=False,
				user=test_user_doc.name,
			).get_sql()
		self.assertIn("You do not have permission to access field", str(cm.exception))
		self.assertIn("restricted_child_field", str(cm.exception))

		frappe.set_user("Administrator")
		parent_dt.delete()
		child_dt.delete()
		test_user_doc.remove_roles(test_role)
		frappe.delete_doc("Role", test_role, force=True)

	def test_child_table_queried_directly_checks_parent_permissions(self):
		child_dt = new_doctype(
			fields=[
				{"fieldname": "public_field", "fieldtype": "Int", "label": "Public"},
				{"fieldname": "restricted_field", "fieldtype": "Int", "permlevel": 1, "label": "Restricted"},
			],
			istable=1,
		).insert()
		parent_dt = new_doctype(
			fields=[{"fieldname": "items", "fieldtype": "Table", "options": child_dt.name, "label": "Items"}]
		).insert()
		role = frappe.get_doc({"doctype": "Role", "role_name": "Direct Child Query Role"}).insert(
			ignore_if_duplicate=True
		)
		user = frappe.get_doc("User", get_user_by_email("test2@example.com"))
		add_permission(parent_dt.name, role.name, 0, ptype="read")
		user.add_roles(role.name)
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.delete_doc, "Role", role.name, force=True)
		self.addCleanup(frappe.db.delete, "Custom DocPerm", {"parent": parent_dt.name})
		self.delete_doctype_on_cleanup(child_dt)
		self.delete_doctype_on_cleanup(parent_dt)
		self.addCleanup(user.remove_roles, role.name)

		def build_child_query(query):
			frappe.qb.get_query(
				child_dt.name, parent_doctype=parent_dt.name, ignore_permissions=False, **query
			).get_sql()

		def build_parent_query(query):
			frappe.qb.get_query(parent_dt.name, ignore_permissions=False, **query).get_sql()

		def assert_queries(fieldname, allowed, build=build_child_query):
			for query in (
				{"fields": [{"MAX": fieldname}]},
				{"filters": {fieldname: 1}},
				{"or_filters": {fieldname: [">", 1]}},
				{"order_by": f"{fieldname} desc"},
				{"fields": [{"COUNT": "*"}], "group_by": fieldname},
			):
				with self.subTest(fieldname=fieldname, query=query), self.set_user(user.name):
					if allowed:
						build(query)
					else:
						self.assertRaises(frappe.PermissionError, build, query)

		def child_ref(fieldname):
			return f"`tab{child_dt.name}`.`{fieldname}`"

		assert_queries("public_field", allowed=True)
		assert_queries("restricted_field", allowed=False)
		assert_queries(child_ref("public_field"), allowed=True, build=build_parent_query)
		assert_queries(child_ref("restricted_field"), allowed=False, build=build_parent_query)

		update_permission_property(parent_dt.name, role.name, 0, "select", 1, validate=False)
		update_permission_property(parent_dt.name, role.name, 0, "read", 0, validate=False)
		assert_queries("public_field", allowed=False)
		assert_queries(child_ref("public_field"), allowed=False, build=build_parent_query)

	def test_group_by_order_by_validation_errors(self):
		"""Test validation errors for invalid GROUP BY and ORDER BY fields."""
		invalid_group_by_fields = [
			"name; DROP TABLE users",
			"name--comment",
			"name /* comment */",
			"invalid-field-name",
			"field with space",
			"`field with space`",
			"name, email; SELECT 1",
		]

		for field in invalid_group_by_fields:
			with self.assertRaises(
				frappe.ValidationError, msg=f"Invalid GROUP BY field '{field}' passed validation"
			):
				frappe.qb.get_query("User", group_by=field).get_sql()

		invalid_order_by_fields = [
			"name sideways",
			"name INVALID_DIRECTION",
			"name ASC;",
			"name, email; SELECT 1",
		]

		for field in invalid_order_by_fields:
			with self.assertRaises(
				(frappe.ValidationError, ValueError),
				msg=f"Invalid ORDER BY field '{field}' passed validation",
			):
				frappe.qb.get_query("User", order_by=field).get_sql()

	def test_backtick_rejection_group_order(self):
		"""Test that malformed backticks are properly rejected in GROUP BY and ORDER BY."""
		# Test single backtick (invalid notation - should be `tabTable`.`field`)
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", group_by="`name`").get_sql()
		self.assertIn("invalid backtick notation", str(cm.exception))

		# Test single backtick with direction (invalid notation)
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", order_by="`name` ASC").get_sql()
		self.assertIn("invalid backtick notation", str(cm.exception))

		# Test multiple single backticks (invalid notation)
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", group_by="`name`, `email`").get_sql()
		self.assertIn("invalid backtick notation", str(cm.exception))

		# Valid backtick notation should work
		frappe.qb.get_query("User", group_by="`tabUser`.`name`").get_sql()
		frappe.qb.get_query("User", order_by="`tabUser`.`name` ASC").get_sql()

	def test_sql_functions_in_fields(self):
		"""Test SQL function support in fields with various syntaxes."""

		# Test simple function without alias
		query = frappe.qb.get_query("User", fields=["user_type", {"COUNT": "name"}], group_by="user_type")
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("COUNT(`name`)"), sql)
		self.assertIn("GROUP BY", sql)

		# Test function with alias
		query = frappe.qb.get_query(
			"User", fields=[{"COUNT": "name", "as": "total_users"}], group_by="user_type"
		)
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("COUNT(`name`) `total_users`"), sql)

		# Test SUM function with alias
		query = frappe.qb.get_query(
			"User", fields=[{"SUM": "enabled", "as": "total_enabled"}], group_by="user_type"
		)
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("SUM(`enabled`) `total_enabled`"), sql)

		# Test MAX function
		query = frappe.qb.get_query(
			"User", fields=[{"MAX": "creation", "as": "latest_user"}], group_by="user_type"
		)
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("MAX(`creation`) `latest_user`"), sql)

		# Test YEAR function
		query = frappe.qb.get_query(
			"User", fields=[{"YEAR": "creation", "as": "creation_year"}], group_by="creation_year"
		)
		sql = query.get_sql()
		if frappe.db.db_type == "postgres":
			self.assertIn("CAST(date_part('year'", sql)
			self.assertIn('"creation_year"', sql)
		elif frappe.db.db_type == "sqlite":
			self.assertIn("CAST(STRFTIME('%Y'", sql)
			self.assertIn('"creation_year"', sql)
		else:
			self.assertIn(self.normalize_sql("YEAR(`creation`) `creation_year`"), sql)
		self.assertIn(self.normalize_sql("GROUP BY `creation_year`"), self.normalize_sql(sql))

		# Test MIN function
		query = frappe.qb.get_query(
			"User", fields=[{"MIN": "creation", "as": "earliest_user"}], group_by="user_type"
		)
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("MIN(`creation`) `earliest_user`"), sql)

		# Test AVG function
		query = frappe.qb.get_query(
			"User", fields=[{"AVG": "enabled", "as": "avg_enabled"}], group_by="user_type"
		)
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("AVG(`enabled`) `avg_enabled`"), sql)

		# Test ABS function
		query = frappe.qb.get_query("User", fields=[{"ABS": "enabled", "as": "abs_enabled"}])
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("ABS(`enabled`) `abs_enabled`"), sql)

		# Test IFNULL function with two parameters
		query = frappe.qb.get_query(
			"User", fields=[{"IFNULL": ["first_name", "'Unknown'"], "as": "safe_name"}]
		)
		sql = query.get_sql()
		self.assertIn(
			self.normalize_sql("IFNULL(`first_name`,'Unknown') `safe_name`"), self.normalize_sql(sql)
		)

		# Test TIMESTAMP function
		query = frappe.qb.get_query("User", fields=[{"TIMESTAMP": "creation", "as": "ts"}])
		sql = query.get_sql()
		expected_function = "DATETIME" if frappe.db.db_type == "sqlite" else "TIMESTAMP"
		self.assertIn(self.normalize_sql(f"{expected_function}(`creation`) `ts`"), self.normalize_sql(sql))

		# Test mixed regular fields and function fields
		query = frappe.qb.get_query(
			"User",
			fields=[
				"user_type",
				{"COUNT": "name", "as": "total_users"},
				{"MAX": "creation", "as": "latest_creation"},
			],
			group_by="user_type",
		)
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("`user_type`"), sql)
		self.assertIn(self.normalize_sql("COUNT(`name`) `total_users`"), sql)
		self.assertIn(self.normalize_sql("MAX(`creation`) `latest_creation`"), sql)

		# Test NOW function with no arguments
		query = frappe.qb.get_query("User", fields=[{"NOW": None, "as": "current_time"}])
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("NOW() `current_time`"), sql)

		# Test CONCAT function (which is supported)
		query = frappe.qb.get_query(
			"User", fields=[{"CONCAT": ["first_name", "last_name"], "as": "full_name"}]
		)
		sql = query.get_sql()
		self.assertIn(
			self.normalize_sql("CONCAT(`first_name`,`last_name`) `full_name`"), self.normalize_sql(sql)
		)

		# Test unsupported function validation
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", fields=[{"UNSUPPORTED_FUNC": "name"}]).get_sql()
		self.assertIn("Unsupported function or operator: UNSUPPORTED_FUNC", str(cm.exception))

		# Test unsupported function that might be confused with child field
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", fields=[{"UPPER": ["first_name"]}]).get_sql()
		self.assertIn("Unsupported function or operator: UPPER", str(cm.exception))

		# Test SQL injection attempt
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", fields=[{"DROP": "TABLE users"}]).get_sql()
		self.assertIn("Unsupported function or operator: DROP", str(cm.exception))

	def test_arithmetic_operators_in_fields(self):
		"""Test arithmetic operator support in fields."""

		# Test simple addition
		query = frappe.qb.get_query("User", fields=[{"ADD": [1, 2], "as": "sum_result"}])
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("1+2 `sum_result`"), sql)

		# Test simple subtraction
		query = frappe.qb.get_query("User", fields=[{"SUB": [10, 5], "as": "diff_result"}])
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("10-5 `diff_result`"), sql)

		# Test simple multiplication
		query = frappe.qb.get_query("User", fields=[{"MUL": [3, 4], "as": "prod_result"}])
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("3*4 `prod_result`"), sql)

		# Test simple division
		query = frappe.qb.get_query("User", fields=[{"DIV": [10, 2], "as": "div_result"}])
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("10/2 `div_result`"), sql)

		# Test operator with field names
		query = frappe.qb.get_query("User", fields=[{"ADD": ["enabled", "login_after"], "as": "field_sum"}])
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("`enabled`+`login_after` `field_sum`"), sql)

		# Test nested operators
		query = frappe.qb.get_query("User", fields=[{"ADD": [{"MUL": [2, 3]}, 4], "as": "nested_result"}])
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("2*3+4 `nested_result`"), sql)

		# Test operator with function - NULLIF
		query = frappe.qb.get_query(
			"User", fields=[{"DIV": [1, {"NULLIF": ["enabled", 0]}], "as": "safe_div"}]
		)
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("1/NULLIF(`enabled`,0) `safe_div`"), self.normalize_sql(sql))

		# Test complex nested expression: (1 / NULLIF(value, 0))
		query = frappe.qb.get_query(
			"User",
			fields=[
				"name",
				{"DIV": [1, {"NULLIF": ["enabled", 0]}], "as": "inverse"},
			],
		)
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("`name`"), sql)
		self.assertIn(self.normalize_sql("1/NULLIF(`enabled`,0) `inverse`"), self.normalize_sql(sql))

		# Test operator with LOCATE function (search relevance pattern)
		query = frappe.qb.get_query(
			"User",
			fields=[
				"name",
				{"DIV": [1, {"NULLIF": [{"LOCATE": ["'test'", "name"]}, 0]}], "as": "relevance"},
			],
		)
		sql = query.get_sql()
		if frappe.db.db_type == "mariadb":
			self.assertIn(
				self.normalize_sql("1/NULLIF(LOCATE('test',`name`),0) `relevance`"),
				self.normalize_sql(sql),
			)
		elif frappe.db.db_type == "postgres":
			self.assertIn(
				self.normalize_sql("1/NULLIF(STRPOS(`name`,'test'),0) `relevance`"),
				self.normalize_sql(sql),
			)
		elif frappe.db.db_type == "sqlite":
			self.assertIn(
				self.normalize_sql("1/NULLIF(INSTR(`name`,'test'),0) `relevance`"),
				self.normalize_sql(sql),
			)

		# Test multiple operators in fields
		query = frappe.qb.get_query(
			"User",
			fields=[
				"name",
				{"ADD": ["enabled", 1], "as": "enabled_plus_one"},
				{"MUL": ["enabled", 2], "as": "enabled_times_two"},
			],
		)
		sql = query.get_sql()
		self.assertIn(self.normalize_sql("`name`"), sql)
		self.assertIn(self.normalize_sql("`enabled`+1 `enabled_plus_one`"), sql)
		self.assertIn(self.normalize_sql("`enabled`*2 `enabled_times_two`"), sql)

		# Test operator without alias
		query = frappe.qb.get_query("User", fields=[{"ADD": [1, 1]}])
		sql = query.get_sql()
		self.assertIn("1+1", sql)

		# Test validation: operator requires exactly 2 arguments
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", fields=[{"ADD": [1, 2, 3]}]).get_sql()
		self.assertIn("requires exactly 2 arguments", str(cm.exception))

		# Test validation: operator with only 1 argument
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", fields=[{"DIV": [10]}]).get_sql()
		self.assertIn("requires exactly 2 arguments", str(cm.exception))

		# Test validation: operator with non-list arguments
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", fields=[{"MUL": "invalid"}]).get_sql()
		self.assertIn("requires exactly 2 arguments", str(cm.exception))

		# Test validation: unsupported operator
		with self.assertRaises(frappe.ValidationError) as cm:
			frappe.qb.get_query("User", fields=[{"XOR": [1, 2]}]).get_sql()
		self.assertIn("Unsupported function or operator: XOR", str(cm.exception))

		# Test deeply nested expression
		query = frappe.qb.get_query(
			"User",
			fields=[
				{
					"DIV": [
						{"ADD": [{"MUL": [2, 3]}, 4]},
						{"SUB": [10, 5]},
					],
					"as": "complex_expr",
				}
			],
		)
		sql = query.get_sql()
		# PyPika adds parentheses for clarity in complex expressions
		self.assertIn("complex_expr", sql)
		self.assertIn("/", sql)

	def test_not_equal_condition_on_none(self):
		self.assertQueryEqual(
			frappe.qb.get_query(
				"DocType",
				["*"],
				[
					["DocField", "name", "=", None],
					["DocType", "parent", "!=", None],
				],
			).get_sql(),
			"SELECT `tabDocType`.* FROM `tabDocType` LEFT JOIN `tabDocField` ON `tabDocField`.`parent`=`tabDocType`.`name` AND `tabDocField`.`parenttype`='DocType' AND `tabDocField`.`parentfield`='fields' WHERE `tabDocField`.`name` IS NULL AND `tabDocType`.`parent`<>''",
		)

	def test_none_inside_in_list(self):
		self.assertQueryEqual(
			frappe.qb.get_query(
				"ToDo", filters=[["status", "not in", ["Cancelled", None]]], db_query_compat=True
			).get_sql(),
			"SELECT `name` FROM `tabToDo` WHERE IFNULL(`status`,'') NOT IN ('Cancelled','')",
		)

		self.assertIn("IS NULL", frappe.qb.get_query("ToDo", filters=[["date", "in", [None]]]).get_sql())

		with self.set_user("test2@example.com"):
			todo = frappe.get_doc(
				{
					"doctype": "ToDo",
					"description": "None in list",
					"status": "Open",
					"date": frappe.utils.today(),
				}
			).insert()
			self.addCleanup(todo.delete)

			for fieldname, operator, value, matches in (
				("status", "not in", ["Cancelled", None], True),
				("status", "in", ["Open", None], True),
				("status", "in", [None], False),
				("date", "not in", [None], True),
			):
				with self.subTest(fieldname=fieldname, operator=operator, value=value):
					names = frappe.get_list(
						"ToDo", filters=[["name", "=", todo.name], [fieldname, operator, value]], pluck="name"
					)
					self.assertEqual(bool(names), matches)

	def test_field_alias_in_group_by(self):
		query = frappe.qb.get_query(
			"User",
			fields=["creation as created_date", {"COUNT": "*"}],
			group_by="created_date",
			order_by="created_date",
		)

		sql = query.get_sql()
		self.assertIn(self.normalize_sql("GROUP BY `created_date`"), self.normalize_sql(sql))
		if (
			frappe.db.db_type != "postgres"
		):  # since Postgres requires fields in Order by to be grouped or aggregated, order by is dropped
			self.assertIn(self.normalize_sql("ORDER BY `created_date`"), self.normalize_sql(sql))
		self.assertIn(self.normalize_sql("`creation` `created_date`"), self.normalize_sql(sql))

	def test_order_by_expression_alias_with_group_by(self):
		self.addCleanup(frappe.db.delete, "ToDo", {"description": "_Test alias order"})
		with self.set_user("test2@example.com"):
			for priority, count in (("Low", 1), ("Medium", 2), ("High", 3)):
				for _ in range(count):
					frappe.get_doc(
						{"doctype": "ToDo", "description": "_Test alias order", "priority": priority}
					).insert()

			for expression, expected in (
				({"SUB": [{"SUM": "idx"}, {"COUNT": "name"}], "as": "score"}, ["Low", "Medium", "High"]),
				({"IFNULL": [{"COUNT": "name"}, 0], "as": "score"}, ["High", "Medium", "Low"]),
			):
				with self.subTest(expression=expression):
					rows = frappe.get_list(
						"ToDo",
						fields=["priority", expression],
						filters={"description": "_Test alias order"},
						group_by="priority",
						order_by="score desc",
					)
					self.assertEqual([row.priority for row in rows], expected)

	def test_distinct_keeps_valid_order_by(self):
		for field, order_by in (
			("user_type", "user_type asc"),
			("user_type as type", "type asc"),
			("`tabUser`.`user_type`", "`tabUser`.`user_type` asc"),
		):
			with self.subTest(field=field, order_by=order_by):
				query = frappe.qb.get_query("User", fields=[field], distinct=True, order_by=order_by)
				result = query.run()

				self.assertIn("order by", query.get_sql().lower())
				self.assertEqual(list(result), sorted(result))

	def test_distinct_drops_unselected_order_by_on_postgres(self):
		if frappe.db.db_type == "postgres":
			with self.assertWarnsRegex(UserWarning, "ORDER BY fields have been ignored"):
				query = frappe.qb.get_query(
					"User", fields=["user_type"], distinct=True, order_by="creation desc"
				)
			self.assertNotIn("order by", query.get_sql().lower())
		else:
			query = frappe.qb.get_query("User", fields=["user_type"], distinct=True, order_by="creation desc")
			self.assertIn("order by", query.get_sql().lower())

	def test_distinct_keeps_order_by_on_star_column(self):
		query = frappe.qb.get_query("User", fields=["*"], distinct=True, order_by="user_type asc")
		result = query.run(as_dict=True)

		self.assertIn("order by", query.get_sql().lower())
		self.assertEqual([row.user_type for row in result], sorted(row.user_type for row in result))

	def test_distinct_keeps_order_by_on_link_field(self):
		query = frappe.qb.get_query(
			"User",
			fields=["name", "language.language_name"],
			distinct=True,
			order_by="language.language_name asc",
		)
		query.run()

		self.assertIn("order by", query.get_sql().lower())

	@run_only_if(db_type_is.POSTGRES)
	def test_distinct_order_by_preserves_link_table_identity(self):
		for order_by in ("creation desc", "`tabUser`.`creation` desc"):
			with self.subTest(order_by=order_by):
				with self.assertWarnsRegex(UserWarning, "ORDER BY fields have been ignored"):
					query = frappe.qb.get_query(
						"User",
						fields=["language.creation as language_creation"],
						distinct=True,
						order_by=order_by,
					)
				self.assertNotIn("order by", query.get_sql().lower())
				query.run()

		for order_by in ("language_creation asc", "language.creation asc"):
			with self.subTest(order_by=order_by):
				query = frappe.qb.get_query(
					"User",
					fields=["language.creation as language_creation"],
					distinct=True,
					order_by=order_by,
				)
				self.assertIn("order by", query.get_sql().lower())
				query.run()

	def test_distinct_order_by_result_position(self):
		for group_by in (None, "user_type, enabled"):
			for position, direction in ((1, "asc"), (2, "desc")):
				with self.subTest(group_by=group_by, position=position):
					query = frappe.qb.get_query(
						"User",
						fields=["user_type", "enabled"],
						distinct=True,
						group_by=group_by,
						order_by=f"{position} {direction}",
					)
					values = [row[position - 1] for row in query.run()]
					self.assertEqual(values, sorted(values, reverse=direction == "desc"))

	def test_order_by_nulls_first_and_last(self):
		frappe.db.set_value("User", "Administrator", "birth_date", "2000-01-01", update_modified=False)
		frappe.db.set_value("User", "Guest", "birth_date", None, update_modified=False)

		for direction in ("asc", "desc"):
			with self.subTest(direction=direction):
				dates = frappe.get_all(
					"User", pluck="birth_date", order_by=f"birth_date {direction} nulls first"
				)
				self.assertIsNone(dates[0])
				self.assertIsNotNone(dates[-1])

				dates = frappe.get_all(
					"User", pluck="birth_date", order_by=f"birth_date {direction} nulls last"
				)
				self.assertIsNotNone(dates[0])
				self.assertIsNone(dates[-1])

	def test_order_by_nulls_needs_a_field(self):
		with self.assertRaises(ValueError):
			frappe.qb.get_query("User", fields=["name"], order_by="1 asc nulls first")

	def test_distinct_order_by_star_result_position(self):
		query = frappe.qb.get_query("User", fields=["*"], distinct=True, order_by="2 asc")
		self.assertIn("ORDER BY 2 ASC", query.get_sql())
		query.run()

	def test_distinct_order_by_selected_grouped_field(self):
		for field in ("creation", "enabled"):
			with self.subTest(field=field):
				query = frappe.qb.get_query(
					"User",
					fields=["name", field],
					group_by="name",
					distinct=True,
					order_by=f"{field} asc",
				)
				values = [row[1] for row in query.run()]
				self.assertEqual(values, sorted(values))

	@run_only_if(db_type_is.POSTGRES)
	def test_distinct_drops_invalid_result_position(self):
		for position in (0, 2):
			with self.subTest(position=position):
				with self.assertWarnsRegex(UserWarning, "ORDER BY fields have been ignored"):
					query = frappe.qb.get_query(
						"User", fields=["user_type"], distinct=True, order_by=f"{position} asc"
					)
				self.assertNotIn("order by", query.get_sql().lower())
				query.run()

	def test_field_alias_permission_check(self):
		query = frappe.qb.get_query(
			"User",
			fields=["creation as created_date", {"COUNT": "*"}],
			group_by="created_date",
		)
		sql = query.get_sql()
		# If we get here without PermissionError, the test passes
		self.assertIn(self.normalize_sql("GROUP BY `created_date`"), self.normalize_sql(sql))

	def test_restricted_field_alias_in_clauses(self):
		with setup_patched_blog_post(), setup_test_user(set_user=True):
			for clause in ("order_by", "group_by"):
				with self.subTest(clause=clause), self.assertRaises(frappe.PermissionError):
					frappe.qb.get_query(
						"Test Blog Post",
						fields=["name", "published as published"],
						ignore_permissions=False,
						**{clause: "published"},
					)

	def test_extract_date_part_must_be_known_unit(self):
		query = frappe.qb.get_query("User", fields=[{"EXTRACT": ["'YEAR'", "creation"], "as": "y"}])
		self.assertIn("EXTRACT(YEAR FROM", query.get_sql())

		with self.assertRaises(frappe.ValidationError):
			frappe.qb.get_query(
				"User", fields=[{"EXTRACT": ["'YEAR FROM creation), 1 AS x -- '", "creation"]}]
			)

	def test_nested_function_alias_in_clauses(self):
		with setup_patched_blog_post(), setup_test_user(set_user=True):
			with self.assertRaises(frappe.PermissionError):
				frappe.qb.get_query(
					"Test Blog Post",
					fields=["name", {"COUNT": [{"ABS": "idx", "as": "published"}]}],
					group_by="name",
					order_by="published",
					ignore_permissions=False,
				)

	def test_alias_named_after_restricted_column_in_group_by(self):
		with setup_patched_blog_post(), setup_test_user(set_user=True):
			with self.assertRaises(frappe.PermissionError):
				frappe.qb.get_query(
					"Test Blog Post",
					fields=[{"COUNT": "*", "as": "published"}],
					group_by="published",
					ignore_permissions=False,
				)

			# ORDER BY resolves the name to the select-list alias, so it stays allowed
			frappe.qb.get_query(
				"Test Blog Post",
				fields=["name", "title as published"],
				order_by="published desc",
				ignore_permissions=False,
			).run()

	def test_between_datetime_expansion(self):
		"""Test that date strings are expanded to datetime ranges for Datetime fields with 'between' operator"""
		# Test with creation field (standard datetime field)
		query = frappe.qb.get_query(
			"User",
			filters={"creation": ["between", ["2025-12-01", "2025-12-01"]]},
		)
		sql = query.get_sql()
		# Date strings should be expanded to datetime ranges
		self.assertIn("2025-12-01 00:00:00", sql)
		self.assertIn("2025-12-01 23:59:59", sql)

	def test_timespan_datetime_expansion(self):
		"""Test that timespan operator expands dates to datetime ranges for Datetime fields"""
		query = frappe.qb.get_query(
			"User",
			filters={"creation": ["timespan", "last 7 days"]},
		)
		sql = query.get_sql()
		# Timespan should expand dates to datetime ranges (start of first day, end of last day)
		# Should have times like 00:00:00 and 23:59:59
		self.assertIn("00:00:00", sql)
		self.assertIn("23:59:59", sql)

	def test_share_only_access(self):
		"""Test that shared docs grant access when user has no role permissions."""
		import frappe.share

		test_user = get_user_by_email("test2@example.com")

		# Create a private event (only owner can see by default)
		event = frappe.get_doc(
			doctype="Event",
			subject="Share Only Test Event",
			starts_on="2025-01-01 10:00:00",
			event_type="Private",
		).insert()

		self.addCleanup(event.delete)
		self.addCleanup(lambda: frappe.set_user("Administrator"))

		# Verify user can't access without share
		frappe.set_user(test_user)
		result = frappe.qb.get_query("Event", filters={"name": event.name}, ignore_permissions=False).run()
		self.assertEqual(len(result), 0, "User should not see event without share")

		# Share the document
		frappe.set_user("Administrator")
		frappe.share.add("Event", event.name, test_user)

		# Now user should be able to access via share
		frappe.set_user(test_user)
		result = frappe.qb.get_query("Event", filters={"name": event.name}, ignore_permissions=False).run()
		self.assertEqual(len(result), 1, "User should see event via share")

	def test_if_owner_constraint_with_shared_docs(self):
		"""Test that shared docs trump if_owner constraint."""
		import frappe.share
		from frappe.core.page.permission_manager.permission_manager import update

		test_user = get_user_by_email("test2@example.com")
		test_user_doc = frappe.get_doc("User", test_user)
		test_user_doc.add_roles("Blogger")

		# Create blog post owned by Administrator
		blog_post = frappe.get_doc(
			doctype="Test Blog Post",
			title="If Owner Test Post",
			content="Test Content",
			blog_category="_Test Blog Category",
		).insert(ignore_permissions=True, ignore_mandatory=True)

		# Enable if_owner constraint for Test Blog Post
		update("Test Blog Post", "Blogger", 0, "if_owner", 1)

		self.addCleanup(lambda: test_user_doc.remove_roles("Blogger"))
		self.addCleanup(blog_post.delete)
		self.addCleanup(lambda: update("Test Blog Post", "Blogger", 0, "if_owner", 0))
		self.addCleanup(lambda: frappe.set_user("Administrator"))

		# User shouldn't see it (not owner, if_owner enabled)
		frappe.set_user(test_user)
		result = frappe.qb.get_query(
			"Test Blog Post", filters={"name": blog_post.name}, ignore_permissions=False
		).run()
		self.assertEqual(len(result), 0, "User should not see post owned by others with if_owner")

		# Share the document
		frappe.set_user("Administrator")
		frappe.share.add("Test Blog Post", blog_post.name, test_user)

		# Now user should see it via share (shared docs trump if_owner)
		frappe.set_user(test_user)
		result = frappe.qb.get_query(
			"Test Blog Post", filters={"name": blog_post.name}, ignore_permissions=False
		).run()
		self.assertEqual(len(result), 1, "User should see post via share despite if_owner")

	def test_user_permission_with_shared_docs(self):
		"""Test that shared docs grant access even when user permission doesn't match."""
		import frappe.share
		from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype

		test_user = get_user_by_email("test2@example.com")
		test_user_doc = frappe.get_doc("User", test_user)
		test_user_doc.add_roles("Blogger")

		# Create two blog posts
		blog_post1 = frappe.get_doc(
			doctype="Test Blog Post",
			title="User Perm Test Post 1",
			content="Test Content",
			blog_category="_Test Blog Category",
		).insert(ignore_permissions=True, ignore_mandatory=True)

		blog_post2 = frappe.get_doc(
			doctype="Test Blog Post",
			title="User Perm Test Post 2",
			content="Test Content",
			blog_category="_Test Blog Category",
		).insert(ignore_permissions=True, ignore_mandatory=True)

		clear_user_permissions_for_doctype("Test Blog Post", test_user)

		# Add user permission for only post1
		add_user_permission("Test Blog Post", blog_post1.name, test_user, True)

		self.addCleanup(lambda: test_user_doc.remove_roles("Blogger"))
		self.addCleanup(blog_post2.delete)
		self.addCleanup(blog_post1.delete)
		self.addCleanup(lambda: clear_user_permissions_for_doctype("Test Blog Post", test_user))
		self.addCleanup(lambda: frappe.set_user("Administrator"))

		# User should see post1 via user permission
		frappe.set_user(test_user)
		result = frappe.qb.get_query(
			"Test Blog Post", filters={"name": blog_post1.name}, ignore_permissions=False
		).run()
		self.assertEqual(len(result), 1, "User should see post1 via user permission")

		# User should NOT see post2 (no user permission)
		result = frappe.qb.get_query(
			"Test Blog Post", filters={"name": blog_post2.name}, ignore_permissions=False
		).run()
		self.assertEqual(len(result), 0, "User should not see post2 without user permission")

		# Share post2 with user
		frappe.set_user("Administrator")
		frappe.share.add("Test Blog Post", blog_post2.name, test_user)

		# Now user should see post2 via share (shared docs trump user permissions)
		frappe.set_user(test_user)
		result = frappe.qb.get_query(
			"Test Blog Post", filters={"name": blog_post2.name}, ignore_permissions=False
		).run()
		self.assertEqual(len(result), 1, "User should see post2 via share")

	def test_role_permission_without_restrictions(self):
		"""Test that all documents are accessible when role permissions exist without if_owner/user_perms."""
		from frappe.core.page.permission_manager.permission_manager import update
		from frappe.permissions import clear_user_permissions_for_doctype

		test_user = get_user_by_email("test2@example.com")
		test_user_doc = frappe.get_doc("User", test_user)
		test_user_doc.add_roles("Blogger")

		# Clear any user permissions
		clear_user_permissions_for_doctype("Test Blog Post", test_user)

		# Ensure if_owner is disabled
		update("Test Blog Post", "Blogger", 0, "if_owner", 0)

		# Create blog posts owned by Administrator
		blog_post1 = frappe.get_doc(
			doctype="Test Blog Post",
			title="No Restriction Test 1",
			content="Test Content",
			blog_category="_Test Blog Category",
		).insert(ignore_permissions=True, ignore_mandatory=True)

		blog_post2 = frappe.get_doc(
			doctype="Test Blog Post",
			title="No Restriction Test 2",
			content="Test Content",
			blog_category="_Test Blog Category",
		).insert(ignore_permissions=True, ignore_mandatory=True)

		self.addCleanup(lambda: test_user_doc.remove_roles("Blogger"))
		self.addCleanup(blog_post2.delete)
		self.addCleanup(blog_post1.delete)
		self.addCleanup(lambda: frappe.set_user("Administrator"))

		# User should see both posts (no restrictions)
		frappe.set_user(test_user)
		result = frappe.qb.get_query(
			"Test Blog Post",
			filters={"name": ["in", [blog_post1.name, blog_post2.name]]},
			ignore_permissions=False,
		).run()
		self.assertEqual(len(result), 2, "User should see all posts without restrictions")

	def test_child_table_permission_uses_parent_doctype(self):
		"""Test that child table queries use parent doctype for permission checks."""
		# DocField is a child table of DocType
		# When querying with parent_doctype, permissions should be checked against DocType

		test_user = get_user_by_email("test2@example.com")
		test_user_doc = frappe.get_doc("User", test_user)
		self.ensure_system_manager(test_user_doc, should_have=False)
		self.addCleanup(lambda: frappe.set_user("Administrator"))

		frappe.set_user(test_user)

		# Query child table with parent_doctype - should use DocType's permissions
		with self.assertRaises(frappe.PermissionError):
			frappe.qb.get_query(
				"DocField", fields=["name"], parent_doctype="DocType", ignore_permissions=False
			).run()

		# Give user read access to DocType
		frappe.set_user("Administrator")
		test_user_doc.add_roles("System Manager")

		frappe.set_user(test_user)
		# Now query should succeed
		result = frappe.qb.get_query(
			"DocField", fields=["name"], parent_doctype="DocType", ignore_permissions=False, limit=1
		).run()
		# Query should succeed and return results (tuple or list)
		self.assertTrue(len(result) >= 0, "Query should succeed with proper permissions")

	def test_child_query_checks_user_permissions_on_sibling_rows(self):
		from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype

		test_user = get_user_by_email("test2@example.com")
		self.ensure_system_manager(frappe.get_doc("User", test_user), should_have=True)
		user_suffix = frappe.generate_hash(length=6)
		allowed_user = f"allowed-role-{user_suffix}@example.com"
		mixed_user = f"mixed-roles-{user_suffix}@example.com"

		try:
			allowed_user, mixed_user = (
				frappe.get_doc(
					doctype="User",
					email=email,
					first_name="Child Permission Test",
					send_welcome_email=0,
					roles=[{"role": role} for role in roles],
				)
				.insert(ignore_permissions=True)
				.name
				for email, roles in (
					(allowed_user, ["Blogger"]),
					(mixed_user, ["Blogger", "System Manager"]),
				)
			)

			clear_user_permissions_for_doctype("Role", test_user)
			add_user_permission("Role", "Blogger", test_user, ignore_permissions=True, applicable_for="User")
			frappe.set_user(test_user)
			self.assertTrue(frappe.has_permission("User", doc=allowed_user))
			self.assertFalse(frappe.has_permission("User", doc=mixed_user))

			def get_visible_users(ignore_user_permissions=False):
				return frappe.qb.get_query(
					"Has Role",
					fields=["parent"],
					filters={"parent": ["in", [allowed_user, mixed_user]]},
					distinct=True,
					parent_doctype="User",
					ignore_permissions=False,
					ignore_user_permissions=ignore_user_permissions,
				).run(pluck=True)

			# A restricted role hides the whole User, not only that role row.
			self.assertListEqual(get_visible_users(), [allowed_user])
			self.assertCountEqual(
				get_visible_users(ignore_user_permissions=True),
				[allowed_user, mixed_user],
			)

			# Reports and link searches embed the SQL-string form in raw queries.
			match_conditions = frappe.build_match_conditions("User")
			self.assertIn("EXISTS (SELECT 1 FROM", match_conditions)
			if frappe.db.db_type == "mariadb":
				# A top-level NOT EXISTS would be materialised into a full child table scan.
				self.assertNotIn("NOT EXISTS", match_conditions)
				self.assertIn(")=0", match_conditions)
			else:
				self.assertIn("NOT EXISTS (SELECT 1 FROM", match_conditions)
			visible_users = frappe.db.sql(
				f"select name from `tabUser` where name in %(users)s and ({match_conditions})",
				{"users": [allowed_user, mixed_user]},
				pluck=True,
			)
			self.assertListEqual(visible_users, [allowed_user])
		finally:
			frappe.set_user("Administrator")
			clear_user_permissions_for_doctype("Role", test_user)
			for user in (allowed_user, mixed_user):
				if frappe.db.exists("User", user):
					frappe.delete_doc("User", user, force=True, ignore_permissions=True)

	def test_child_user_permissions_in_strict_mode(self):
		from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype

		test_user = get_user_by_email("test2@example.com")
		self.ensure_system_manager(frappe.get_doc("User", test_user), should_have=True)
		linked_note = empty_link_note = None

		try:
			linked_note = frappe.get_doc(
				doctype="Note",
				title="Allowed child link",
				public=1,
				seen_by=[{"user": test_user}],
			).insert()
			empty_link_note = frappe.get_doc(
				doctype="Note",
				title="Empty child link",
				public=1,
				seen_by=[{"user": None}],
			).insert()

			clear_user_permissions_for_doctype("User", test_user)
			add_user_permission("User", test_user, test_user, ignore_permissions=True, applicable_for="Note")
			frappe.set_user(test_user)

			def get_visible_notes():
				return frappe.qb.get_query(
					"Note",
					filters={"name": ["in", [linked_note.name, empty_link_note.name]]},
					ignore_permissions=False,
				).run(pluck=True)

			with self.change_settings("System Settings", {"apply_strict_user_permissions": 0}):
				self.assertCountEqual(get_visible_notes(), [linked_note.name, empty_link_note.name])

			with self.change_settings("System Settings", {"apply_strict_user_permissions": 1}):
				self.assertListEqual(get_visible_notes(), [linked_note.name])
		finally:
			frappe.set_user("Administrator")
			clear_user_permissions_for_doctype("User", test_user)
			for note in (linked_note, empty_link_note):
				if note:
					note.delete()

	def test_child_user_permissions_skip_unrelated_applicable_for(self):
		from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype

		test_user = get_user_by_email("test2@example.com")
		self.ensure_system_manager(frappe.get_doc("User", test_user), should_have=True)
		restricted_link_note = None

		try:
			restricted_link_note = frappe.get_doc(
				doctype="Note",
				title="Unrelated applicable_for",
				public=1,
				seen_by=[{"user": "Administrator"}],
			).insert()

			clear_user_permissions_for_doctype("User", test_user)
			add_user_permission("User", test_user, test_user, ignore_permissions=True, applicable_for="ToDo")
			frappe.set_user(test_user)

			visible_notes = frappe.qb.get_query(
				"Note",
				filters={"name": restricted_link_note.name},
				ignore_permissions=False,
			).run(pluck=True)

			# The permission only applies to ToDo, so the Note stays visible.
			self.assertListEqual(visible_notes, [restricted_link_note.name])
		finally:
			frappe.set_user("Administrator")
			clear_user_permissions_for_doctype("User", test_user)
			if restricted_link_note:
				restricted_link_note.delete()

	def test_autoincrement_parent_child_user_permissions(self):
		"""The child permission subquery must compare a varchar parent against a cast name."""
		from frappe.permissions import add_user_permission, clear_user_permissions_for_doctype

		parent_dt_name = "Test Auto Parent Permission"
		child_dt_name = "Test Auto Parent Permission Child"
		test_user = get_user_by_email("test2@example.com")
		self.ensure_system_manager(frappe.get_doc("User", test_user), should_have=True)

		for doctype in (parent_dt_name, child_dt_name):
			frappe.delete_doc_if_exists("DocType", doctype, force=True)
			self.addCleanup(frappe.delete_doc_if_exists, "DocType", doctype, force=True)

		new_doctype(
			child_dt_name,
			istable=1,
			fields=[{"label": "Role", "fieldname": "role", "fieldtype": "Link", "options": "Role"}],
		).insert(ignore_permissions=True)
		new_doctype(
			parent_dt_name,
			autoname="autoincrement",
			fields=[
				{
					"label": "Child Table",
					"fieldname": "child_table",
					"fieldtype": "Table",
					"options": child_dt_name,
				}
			],
		).insert(ignore_permissions=True)

		allowed_doc = frappe.get_doc(doctype=parent_dt_name, child_table=[{"role": "Blogger"}]).insert(
			ignore_permissions=True
		)
		restricted_doc = frappe.get_doc(
			doctype=parent_dt_name, child_table=[{"role": "System Manager"}]
		).insert(ignore_permissions=True)

		self.addCleanup(clear_user_permissions_for_doctype, "Role", test_user)
		clear_user_permissions_for_doctype("Role", test_user)
		add_user_permission(
			"Role", "Blogger", test_user, ignore_permissions=True, applicable_for=parent_dt_name
		)

		query = frappe.qb.get_query(parent_dt_name, fields=["name"], ignore_permissions=False, user=test_user)
		if frappe.db.db_type == "postgres":
			self.assertIn("CAST(", query.get_sql().upper())

		visible_docs = query.run(pluck=True)
		self.assertIn(str(allowed_doc.name), [str(name) for name in visible_docs])
		self.assertNotIn(str(restricted_doc.name), [str(name) for name in visible_docs])

	def test_child_user_permissions_match_has_permission(self):
		from frappe.desk.search import search_link
		from frappe.permissions import add_user_permission

		parent = make_role_rows_doctype([{"role": "Blogger", "read": 1}])
		user = create_user("child-up-match@example.com", "Blogger").name
		add_user_permission("Role", "Blogger", user, ignore_permissions=True)

		allowed = insert_role_rows(parent, rows=["Blogger"], tags=["Blogger"])
		restricted_row = insert_role_rows(parent, rows=["Blogger", "System Manager"])
		restricted_tag = insert_role_rows(parent, tags=["System Manager"])
		shared = insert_role_rows(parent, rows=["System Manager"])
		frappe.share.add_docshare(parent, shared, user, read=1, flags={"ignore_share_permission": True})

		with self.set_user(user):
			visible = frappe.get_list(parent, pluck="name")
			self.assertCountEqual(visible, [allowed, shared])
			self.assertCountEqual([row["value"] for row in search_link(parent, "")], [allowed, shared])
			for name in (allowed, restricted_row, restricted_tag, shared):
				self.assertEqual(frappe.has_permission(parent, doc=name), name in visible)

	def test_child_user_permission_conditions_only_when_they_apply(self):
		from frappe.permissions import add_user_permission, get_child_user_permission_conditions

		parent = make_role_rows_doctype([{"role": "Blogger", "read": 1}])
		unrelated = create_user("child-up-unrelated@example.com", "Blogger").name
		add_user_permission("Module Def", "Core", unrelated, ignore_permissions=True)
		restricted = create_user("child-up-restricted@example.com", "Blogger").name
		add_user_permission("Role", "Blogger", restricted, ignore_permissions=True)

		self.assertFalse(get_child_user_permission_conditions(parent, restricted))

		insert_role_rows(parent, rows=["Blogger"])
		self.assertFalse(get_child_user_permission_conditions(parent, unrelated))
		self.assertEqual(len(get_child_user_permission_conditions(parent, restricted)), 1)

	def test_link_search_pages_skip_rows_hidden_by_child_user_permissions(self):
		from frappe.desk.search import search_widget
		from frappe.permissions import add_user_permission

		parent = make_role_rows_doctype([{"role": "Blogger", "read": 1}])
		user = create_user("child-up-search@example.com", "Blogger").name
		add_user_permission("Role", "Blogger", user, ignore_permissions=True)

		allowed = [insert_role_rows(parent, rows=["Blogger"]) for _ in range(3)]
		# newer, so the first batch of 4 rows holds only these
		for _ in range(4):
			insert_role_rows(parent, rows=["System Manager"])

		# a maximum batch of 4 rows leaves the page empty, so the full query fills it
		for max_batch_size in (100, 4):
			with self.subTest(max_batch_size=max_batch_size), self.set_user(user):
				with (
					patch("frappe.desk.search.SEARCH_MIN_BATCH_SIZE", 1),
					patch("frappe.desk.search.SEARCH_MAX_BATCH_SIZE", max_batch_size),
				):
					pages = [search_widget(parent, "", start=start, page_length=1) for start in range(3)]

				self.assertCountEqual([row[0] for page in pages for row in page], allowed)

	def test_link_search_pages_keep_search_filters(self):
		from frappe.desk.search import search_widget
		from frappe.permissions import add_user_permission

		parent = make_role_rows_doctype([{"role": "Blogger", "read": 1}])
		user = create_user("child-up-search-filters@example.com", "Blogger").name
		add_user_permission("Role", "Blogger", user, ignore_permissions=True)
		allowed = insert_role_rows(parent, rows=["Blogger", None])

		with self.set_user(user):
			rows = search_widget(
				parent, "", filters={"rows.role": "Blogger"}, filter_fields=["rows.role as role"]
			)

		self.assertListEqual([tuple(row) for row in rows], [(allowed, "Blogger")])

	def test_link_search_pages_fetch_each_name_once(self):
		from frappe.desk.search import search_widget
		from frappe.permissions import add_user_permission

		parent = make_role_rows_doctype([{"role": "Blogger", "read": 1}])
		user = create_user("child-up-search-once@example.com", "Blogger").name
		add_user_permission("Role", "Blogger", user, ignore_permissions=True)

		last = insert_role_rows(parent, rows=["Blogger"])
		first = insert_role_rows(parent, rows=["Blogger", "Blogger"])
		# newer, so the third page's first batch of 12 rows ends with the first row of `first`
		for _ in range(11):
			insert_role_rows(parent, rows=["System Manager"])

		with self.set_user(user), patch("frappe.desk.search.SEARCH_MIN_BATCH_SIZE", 1):
			pages = [
				search_widget(parent, "", start=start, page_length=1, filter_fields=["rows.role as role"])
				for start in range(3)
			]

		self.assertListEqual([row[0] for page in pages for row in page], [first, first, last])

	def test_uuid_parent_matches_child_rows(self):
		from frappe.permissions import add_user_permission

		parent = make_role_rows_doctype([{"role": "Blogger", "read": 1}], autoname="UUID")
		rows = frappe.get_meta(parent).get_field("rows").options
		user = create_user("child-up-uuid@example.com", "Blogger").name
		add_user_permission("Role", "Blogger", user, ignore_permissions=True)
		allowed = insert_role_rows(parent, rows=["Blogger"])
		insert_role_rows(parent, rows=["System Manager"])

		with self.set_user(user):
			self.assertListEqual(frappe.get_list(parent, pluck="name"), [allowed])
			self.assertListEqual(
				frappe.get_list(parent, fields=["rows.role as role"], pluck="role"), ["Blogger"]
			)
			self.assertListEqual(
				frappe.get_list(rows, fields=["role"], parent_doctype=parent, pluck="role"), ["Blogger"]
			)

	def test_user_permissions_on_uuid_links(self):
		from frappe.permissions import add_user_permission

		target = new_doctype(autoname="UUID").insert().name
		link = [{"label": "Target", "fieldname": "target", "fieldtype": "Link", "options": target}]
		rows = new_doctype(istable=1, fields=link).insert().name
		parent = (
			new_doctype(
				fields=[*link, {"label": "Rows", "fieldname": "rows", "fieldtype": "Table", "options": rows}],
				permissions=[{"role": "Blogger", "read": 1}],
			)
			.insert()
			.name
		)
		allowed, denied = (frappe.get_doc(doctype=target).insert().name for _ in range(2))
		user = create_user("child-up-uuid-link@example.com", "Blogger").name
		add_user_permission(target, allowed, user, ignore_permissions=True)

		visible = [
			frappe.get_doc(doctype=parent, target=allowed, rows=[{"target": allowed}]).insert().name,
			frappe.get_doc(doctype=parent, rows=[{"target": None}]).insert().name,
		]
		frappe.get_doc(doctype=parent, rows=[{"target": denied}]).insert()
		frappe.get_doc(doctype=parent, target=denied).insert()

		with self.set_user(user):
			self.assertCountEqual(frappe.get_list(parent, pluck="name"), visible)

	def test_child_user_permissions_skip_owner_only_role(self):
		from frappe.permissions import add_user_permission, get_child_restricted_docs

		parent = make_role_rows_doctype([{"role": "Blogger", "read": 1, "if_owner": 1}])
		user = create_user("child-up-owner@example.com", "Blogger").name
		add_user_permission("Role", "Blogger", user, ignore_permissions=True)

		owned = insert_role_rows(parent, rows=["System Manager"])
		insert_role_rows(parent, rows=["System Manager"])
		frappe.db.set_value(parent, owned, "owner", user)

		with self.set_user(user):
			self.assertListEqual(frappe.get_list(parent, pluck="name"), [owned])
			self.assertTrue(frappe.has_permission(parent, doc=owned))
			self.assertFalse(get_child_restricted_docs(parent, [owned]))

	def test_report_rows_with_autoincrement_names(self):
		from frappe.desk.query_report import get_filtered_data
		from frappe.permissions import add_user_permission

		parent = make_role_rows_doctype([{"role": "Blogger", "read": 1}], autoname="autoincrement")
		user = create_user("child-up-report-autoincrement@example.com", "Blogger").name
		add_user_permission("Role", "Blogger", user, ignore_permissions=True)
		shared = insert_role_rows(parent, rows=["System Manager"])
		denied = insert_role_rows(parent, rows=["System Manager"])
		frappe.share.add_docshare(parent, shared, user, read=1)

		columns = [{"label": "Document", "fieldname": "document", "fieldtype": "Link", "options": parent}]
		data = [
			{"document": shared},
			{"document": denied},
			{"document": f"000{denied}"},
			{"document": "Opening"},
		]

		with self.set_user(user):
			visible_rows = get_filtered_data("ToDo", columns, data, user)

		self.assertListEqual(visible_rows, [{"document": shared}, {"document": "Opening"}])

	def test_autoincrement_parent_permission_join(self):
		with setup_autoincrement_parent_doctypes() as (parent_dt_name, child_dt_name, parent_doc):
			query = frappe.qb.get_query(
				child_dt_name,
				fields=["name", "child_value"],
				filters={"parent": parent_doc.name},
				parent_doctype=parent_dt_name,
				ignore_permissions=False,
				user="Administrator",
			)
			result = query.run(as_dict=True)

			self.assertEqual(result[0].child_value, "Child")
			if frappe.db.db_type == "postgres":
				self.assertIn('CAST("TABTEST AUTO PARENT"."NAME" AS VARCHAR)', query.get_sql().upper())
			else:
				self.assertNotIn("CAST(", query.get_sql().upper())

	def test_child_table_filters_orphaned_rows(self):
		"""Test that child table queries filter out orphaned rows (rows without valid parent)."""
		test_user = get_user_by_email("test2@example.com")
		test_user_doc = frappe.get_doc("User", test_user)
		self.ensure_system_manager(test_user_doc, should_have=True)

		# Create a child table row with non-existent parent
		frappe.db.sql(
			"""
			INSERT INTO `tabDefaultValue` (name, parent, parenttype, parentfield, defkey, defvalue)
			VALUES ('_test_orphan_row', '_non_existent_parent', 'User', 'defaults', 'test_key', 'test_value')
			"""
		)
		self.addCleanup(
			lambda: frappe.db.sql("DELETE FROM `tabDefaultValue` WHERE name = '_test_orphan_row'")
		)
		self.addCleanup(lambda: frappe.set_user("Administrator"))

		frappe.set_user(test_user)

		# Query with parent_doctype - orphaned row should be filtered out by inner join
		result = frappe.qb.get_query(
			"DefaultValue",
			fields=["name"],
			filters={"name": "_test_orphan_row"},
			parent_doctype="User",
			ignore_permissions=False,
		).run()
		self.assertEqual(len(result), 0, "Orphaned child row should be filtered out")

	def test_child_table_of_single_doctype(self):
		"""Test querying child tables whose parent is a Single doctype.

		Single doctypes don't have physical tables, so we can't join to them.
		This tests that the query works correctly without the join.
		"""
		test_user = get_user_by_email("test2@example.com")
		test_user_doc = frappe.get_doc("User", test_user)
		self.ensure_system_manager(test_user_doc, should_have=True)
		self.addCleanup(lambda: frappe.set_user("Administrator"))

		frappe.set_user(test_user)

		# Log Settings is a Single doctype with child table "Logs To Clear"
		# Query should work without trying to join the non-existent parent table
		result = frappe.qb.get_query(
			"Logs To Clear",
			fields=["name", "ref_doctype", "days"],
			parent_doctype="Log Settings",
			ignore_permissions=False,
		).run()

		# Query should succeed (may return empty if no logs configured)
		self.assertIsInstance(result, (list, tuple), "Query should return results without SQL error")

	def test_child_table_of_single_doctype_without_permission(self):
		"""Test that permission checks work for child tables of Single doctypes."""
		test_user = get_user_by_email("test2@example.com")
		test_user_doc = frappe.get_doc("User", test_user)
		self.ensure_system_manager(test_user_doc, should_have=False)
		self.addCleanup(lambda: frappe.set_user("Administrator"))

		frappe.set_user(test_user)

		# User without System Manager role should not be able to access Log Settings children
		with self.assertRaises(frappe.PermissionError):
			frappe.qb.get_query(
				"Logs To Clear",
				fields=["name"],
				parent_doctype="Log Settings",
				ignore_permissions=False,
			).run()

	def test_combined_raw_criterion_precedence(self):
		"""Test that CombinedRawCriterion properly groups OR conditions.

		When permission conditions (like permission_query_conditions) are combined with
		shared docs via OR, the entire expression must be wrapped in parentheses to
		ensure correct operator precedence with other WHERE filters.

		Without proper grouping:
		  WHERE filter=X AND perm_cond OR shared_cond  -- shared_cond ignores filter!

		With proper grouping:
		  WHERE filter=X AND (perm_cond OR shared_cond)  -- correct behavior
		"""
		from frappe.database.query import CombinedRawCriterion, RawCriterion

		# Test that CombinedRawCriterion wraps the entire expression
		left = RawCriterion("a = 1")
		right = RawCriterion("b = 2")
		combined = left | right

		self.assertIsInstance(combined, CombinedRawCriterion)
		sql = combined.get_sql()
		# Should have outer parentheses: ((a = 1) OR (b = 2))
		self.assertTrue(sql.startswith("(("), f"Should start with '((' but got: {sql}")
		self.assertTrue(sql.endswith("))"), f"Should end with '))' but got: {sql}")

		# Test nested combinations
		third = RawCriterion("c = 3")
		nested = combined & third
		nested_sql = nested.get_sql()
		# The AND combination should also be properly grouped
		self.assertIn("OR", nested_sql)
		self.assertIn("AND", nested_sql)

	def test_permission_query_conditions_with_filter(self):
		"""Test that filters work correctly when permission_query_conditions and shares exist.

		This is a regression test for the CombinedRawCriterion fix - ensures that
		explicit filters are not bypassed by shared doc conditions.
		"""
		test_user = get_user_by_email("test2@example.com")
		test_user_doc = frappe.get_doc("User", test_user)
		self.ensure_system_manager(test_user_doc, should_have=True)
		self.addCleanup(lambda: frappe.set_user("Administrator"))

		frappe.set_user(test_user)

		# User doctype has permission_query_conditions hook
		# test2@example.com is shared their own User doc
		# Query with a filter that should NOT match any row
		result = frappe.qb.get_query(
			"User",
			fields=["name"],
			filters={"name": "_non_existent_user_12345"},
			ignore_permissions=False,
		).run()

		# Even though user has shared access to their own User doc,
		# the filter should still apply and return no results
		self.assertEqual(len(result), 0, "Filter should not be bypassed by shared doc OR condition")

	@run_only_if(db_type_is.POSTGRES)
	def test_order_by_group_by_postgres(self):
		"""PostgreSQL specific test that tests if order_by fields are correctly handled when used with group_by"""
		# test order by fields already in group by (no aggregate needed)
		query = frappe.qb.get_query(
			"User",
			fields=["creation as created_date", {"COUNT": "*"}],
			group_by="created_date",
			order_by="created_date",
		).get_sql()

		self.assertQueryEqual(
			query,
			'SELECT "creation" "created_date",COUNT(*) FROM "tabUser" GROUP BY "created_date" ORDER BY "created_date" DESC',
		)

		# test order by fields not in group by (aggregate needed)
		query = frappe.qb.get_query(
			"User",
			fields=["creation as created_date", {"COUNT": "*"}],
			group_by="created_date",
			order_by="name",
		).get_sql()

		self.assertQueryEqual(
			query,
			'SELECT "creation" "created_date",COUNT(*) FROM "tabUser" GROUP BY "created_date" ORDER BY MAX("name") DESC',
		)

		query = frappe.qb.get_query(
			"User",
			fields=["user_type as type", "enabled as status", {"COUNT": "*"}],
			group_by="type, status",
			order_by="status asc",
		).get_sql()

		self.assertQueryEqual(
			query,
			'SELECT "user_type" "type","enabled" "status",COUNT(*) FROM "tabUser" GROUP BY "type","status" ORDER BY "status" ASC',
		)

		# test no double aggregation rule
		query = frappe.qb.get_query(
			"User",
			fields=["creation", {"COUNT": "*", "as": "total"}],
			group_by="creation",
			order_by="total desc",
		).get_sql()

		self.assertQueryEqual(
			query,
			'SELECT "creation",COUNT(*) "total" FROM "tabUser" GROUP BY "creation" ORDER BY "total" DESC',
		)

		# test multiple order_by fields not in group_by
		query = frappe.qb.get_query(
			"User",
			fields=["user_type", {"COUNT": "*"}],
			group_by="user_type",
			order_by="creation desc, modified asc",
		).get_sql()

		self.assertIn('MAX("creation") DESC', query)
		self.assertIn('MAX("modified") ASC', query)

		# for queries that have aggregate fields selected but not grouped (these queries are redundant but exist in some parts of codebase)
		query = frappe.qb.get_query(
			"User", fields=[{"COUNT": "*", "as": "result"}], order_by="creation desc"
		).get_sql()

		self.assertQueryEqual(query, 'SELECT COUNT(*) "result" FROM "tabUser" ORDER BY MAX("creation") DESC')

		# test in case user uses `original_col` name instead of alias
		query = frappe.qb.get_query(
			"User", fields=["name as user_name"], group_by="user_name", order_by="user_name"
		)
		a = query.run()

		query = frappe.qb.get_query("User", fields=["name as user_name"], group_by="name", order_by="name")
		b = query.run()

		query = frappe.qb.get_query(
			"User", fields=["name as user_name"], group_by="name", order_by="user_name"
		)
		c = query.run()

		query = frappe.qb.get_query(
			"User", fields=["name as user_name"], group_by="user_name", order_by="name"
		)
		d = query.run()

		for val in [b, c, d]:
			self.assertEqual(a, val, "Query result mismatch detected.")

	@run_only_if(db_type_is.POSTGRES)
	def test_ifnull_fallback_postgres(self):
		"""Test ifnull fallback in postgres"""
		from frappe.database.query import Engine

		engine = Engine()
		self.assertEqual(engine._get_ifnull_fallback("Patch Log", "skipped"), 0)
		self.assertEqual(engine._get_ifnull_fallback("Patch Log", "patch"), "")

	@run_only_if(db_type_is.MARIADB)
	def test_drop_unique_constraint_for_deleted_fields_mariadb(self):
		trial_dt = new_doctype(
			"Trial Doctype",
			fields=[
				{
					"fieldname": "field_one",
					"fieldtype": "Data",
					"label": "Field One",
				},
				{
					"fieldname": "field_two",
					"fieldtype": "Data",
					"label": "Field Two",
					"unique": 1,
				},
			],
		)

		trial_dt.insert(ignore_if_duplicate=True)
		self.delete_doctype_on_cleanup(trial_dt)

		indexes = frappe.db.get_column_index("tabTrial Doctype", "field_two", unique=True)
		self.assertTrue(indexes)

		field_to_remove = None

		for field in trial_dt.fields:
			if field.fieldname == "field_two":
				field_to_remove = field
				break

		trial_dt.fields.remove(field_to_remove)
		trial_dt.save()

		indexes = frappe.db.get_column_index("tabTrial Doctype", "field_two", unique=True)
		self.assertFalse(indexes)

	@run_only_if(db_type_is.POSTGRES)
	def test_drop_unique_constraint_and_indexes_for_deleted_fields_postgres(self):
		# test for unique index backed by constraint at field creation time
		trial_dt = new_doctype(
			"Trial Doctype",
			fields=[
				{
					"fieldname": "field_one",
					"fieldtype": "Data",
					"label": "Field One",
				},
				{
					"fieldname": "field_two",
					"fieldtype": "Data",
					"label": "Field Two",
					"unique": 1,
				},
			],
		)

		trial_dt.insert(ignore_if_duplicate=True)
		self.delete_doctype_on_cleanup(trial_dt)

		index_exists = frappe.db.sql(
			"""
			SELECT 1
			FROM pg_indexes
			WHERE tablename = %s
			AND indexname = %s
			""",
			(
				f"tab{trial_dt.name}",
				f"tab{trial_dt.name}_field_two_key",
			),
		)
		self.assertTrue(index_exists)

		field_to_remove = None

		for field in trial_dt.fields:
			if field.fieldname == "field_two":
				field_to_remove = field
				break

		trial_dt.fields.remove(field_to_remove)
		trial_dt.save()

		index_exists = frappe.db.sql(
			"""
			SELECT 1
			FROM pg_indexes
			WHERE tablename = %s
			AND indexname = %s
			""",
			(
				f"tab{trial_dt.name}",
				f"tab{trial_dt.name}_field_two_key",
			),
		)
		self.assertFalse(index_exists)

		# test for unique index backed by no constraint created at field alteration post creation
		from frappe.database.postgres.schema import get_unique_index_name

		unique_index_name = get_unique_index_name(f"tab{trial_dt.name}", "field_one")

		for field in trial_dt.fields:
			if field.fieldname == "field_one":
				field.unique = 1

		trial_dt.save()

		index_exists = frappe.db.sql(
			"""
			SELECT 1
			FROM pg_indexes
			WHERE tablename = %s
			AND indexname = %s
			""",
			(
				f"tab{trial_dt.name}",
				unique_index_name,
			),
		)
		self.assertTrue(index_exists)

		field_to_remove = None

		for field in trial_dt.fields:
			if field.fieldname == "field_one":
				field_to_remove = field
				break

		trial_dt.fields.remove(field_to_remove)
		trial_dt.save()

		index_exists = frappe.db.sql(
			"""
			SELECT 1
			FROM pg_indexes
			WHERE tablename = %s
			AND indexname = %s
			""",
			(
				f"tab{trial_dt.name}",
				unique_index_name,
			),
		)
		self.assertFalse(index_exists)

	def test_limit_offset_query(self):
		"""Test if query builder correctly uses limit with offset in MariaDB and SQLite when limit is omitted."""
		from frappe.database.query import MAX_LIMIT

		query = frappe.qb.get_query("Doctype", offset=10).get_sql()
		if frappe.db.db_type != "postgres":
			no_limit = -1 if frappe.db.db_type == "sqlite" else MAX_LIMIT
			self.assertIn(f"LIMIT {no_limit} OFFSET 10", query)
			query = frappe.qb.get_query("Doctype", limit=10, offset=10).get_sql()
			self.assertIn("LIMIT 10 OFFSET 10", query)
		else:
			self.assertNotIn("LIMIT", query)
			self.assertIn("OFFSET 10", query)

	def test_get_list_with_offset_and_no_limit(self):
		self.addCleanup(frappe.db.delete, "ToDo", {"description": "_Test offset without limit"})
		with self.set_user("test2@example.com"):
			for _ in range(12):
				frappe.get_doc({"doctype": "ToDo", "description": "_Test offset without limit"}).insert()
			query = {
				"filters": {"description": "_Test offset without limit"},
				"order_by": "name",
				"pluck": "name",
			}
			names = frappe.get_list("ToDo", **query)
			self.assertEqual(frappe.get_list("ToDo", offset=10, **query), names[10:])
			self.assertEqual(len(names[10:]), 2)

	@run_only_if(db_type_is.MARIADB)
	def test_build_filter_conditions_escapes_backslash_safely(self):
		"""A filter value ending in a backslash must not let its string literal
		swallow the next condition as live SQL.

		Engine.build_filter_conditions renders filter values via pypika, which
		only doubles quote characters, not backslashes. On MariaDB's default
		sql_mode a trailing backslash escapes the closing quote, so two chained
		filters on the same field could splice arbitrary SQL into the
		surrounding WHERE clause.
		"""
		from frappe.database.query import Engine

		bs = chr(92)  # a single backslash
		tail = " or sleep(0) -- "

		engine = Engine()
		engine.get_query("DocType", db_query_compat=True)
		conditions = []
		engine.build_filter_conditions(
			[
				["DocType", "name", "=", bs],
				["DocType", "name", "=", tail],
			],
			conditions,
		)
		cond = " and ".join(conditions)

		# The backslash must be doubled so it stays inside its own literal
		# instead of escaping the closing quote and exposing `tail` as code.
		self.assertIn(f"'{bs * 2}'", cond)
		self.assertIn(f"='{tail}'", cond)

		# The fragment must still be syntactically valid, harmless SQL.
		frappe.db.sql(f"SELECT name FROM `tabDocType` WHERE 1=1 and {cond} LIMIT 0")

	@run_only_if(db_type_is.MARIADB)
	def test_build_filter_conditions_matches_literal_backslash_value(self):
		"""A filter value that genuinely contains a backslash
		must still match the row it's meant to after the escaping fix."""
		from frappe.database.query import Engine

		todo = frappe.get_doc({"doctype": "ToDo", "description": r"C:\Users\test"}).insert()
		self.addCleanup(todo.delete)

		engine = Engine()
		engine.get_query("ToDo", db_query_compat=True)
		conditions = []
		engine.build_filter_conditions([["ToDo", "description", "=", r"C:\Users\test"]], conditions)
		cond = " and ".join(conditions)

		rows = frappe.db.sql(f"SELECT name FROM `tabToDo` WHERE 1=1 and {cond}", as_dict=True)
		self.assertIn(todo.name, [r.name for r in rows])


class TestJSONFieldQueries(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.doctype = "Test JSON Field Query"
		if not frappe.db.exists("DocType", cls.doctype):
			cls.addClassCleanup(drop_test_doctypes, cls.doctype)
		new_doctype(
			cls.doctype,
			fields=[
				{"fieldname": "payload", "label": "Payload", "fieldtype": "JSON"},
				{"fieldname": "secret", "label": "Secret", "fieldtype": "JSON", "permlevel": 1},
			],
		).insert(ignore_if_duplicate=True)
		cls.names = {
			label: frappe.get_doc(doctype=cls.doctype, payload=payload).insert().name
			for label, payload in (("null", None), ("empty", "[]"), ("filled", '["x"]'))
		}

	def get_names(self, *filters):
		"""Names matching the filters among the docs this class created; the table persists between runs."""
		filters = [*filters, ["name", "in", list(self.names.values())]]
		return set(frappe.get_all(self.doctype, filters=filters, pluck="name"))

	def test_json_filter_operators(self):
		null, empty, filled = (self.names[label] for label in ("null", "empty", "filled"))
		cases = [
			(["is", "not set"], {null}),
			(["is", "set"], {empty, filled}),
			(["=", "[]"], {empty}),
			(["!=", "[]"], {null, filled}),
			(["in", ["[]"]], {empty}),
			(["not in", ["[]"]], {null, filled}),
			(["like", "%x%"], {filled}),
			(["=", None], {null}),
			(["!=", None], {empty, filled}),
		]
		for operator_and_value, expected in cases:
			with self.subTest(filter=operator_and_value):
				self.assertEqual(self.get_names(["payload", *operator_and_value]), expected)

	def test_json_filter_field_references(self):
		empty = self.names["empty"]
		for key in (f"`tab{self.doctype}`.`payload`", Field("payload")):
			with self.subTest(key=str(key)):
				self.assertEqual(self.get_names([key, "=", "[]"]), {empty})

		self.assertEqual(frappe.db.get_value(self.doctype, {"payload": "[]"}, "name"), empty)

	def test_json_filter_sql_shape(self):
		compat = frappe.qb.get_query(
			self.doctype, filters={"payload": ["!=", "[]"]}, db_query_compat=True
		).get_sql()
		aliased = frappe.qb.get_query(
			self.doctype, filters={frappe.qb.DocType(self.doctype).as_("x").payload: "[]"}
		).get_sql()

		if frappe.db.db_type == "postgres":
			self.assertIn('IFNULL(CAST("payload" AS VARCHAR)', compat)
			self.assertEqual(compat.count("CAST("), 1)
			self.assertIn('CAST("x"."payload" AS VARCHAR)', aliased)
		else:
			self.assertNotIn("CAST(", compat)
			self.assertNotIn("CAST(", aliased)

	def test_json_filter_with_cold_metadata(self):
		frappe.clear_cache()
		frappe.clear_messages()

		# Custom Field is a core doctype whose meta loads through this same filter builder
		frappe.get_all("Custom Field", filters={"link_filters": ["is", "not set"]}, limit=1)
		self.assertEqual(self.get_names(["payload", "=", "[]"]), {self.names["empty"]})
		self.assertEqual(frappe.local.message_log, [])

	def test_json_field_sorting_and_grouping(self):
		from frappe.desk.listview import get_group_by_count

		own_docs = {"name": ["in", list(self.names.values())]}
		for order_by in ("payload asc", f"`tab{self.doctype}`.`payload` asc"):
			with self.subTest(order_by=order_by):
				query = frappe.qb.get_query(
					self.doctype, fields=["payload"], filters=own_docs, distinct=True, order_by=order_by
				)
				self.assertIn("ORDER BY", query.get_sql())
				self.assertEqual(len(query.run()), 3)

		grouped = frappe.get_all(
			self.doctype,
			fields=["payload", {"COUNT": "*", "as": "total"}],
			filters=own_docs,
			group_by="payload",
		)
		self.assertEqual({row.payload: row.total for row in grouped}, {None: 1, "[]": 1, '["x"]': 1})

		counts = get_group_by_count(self.doctype, [["name", "in", list(self.names.values())]], "payload")
		self.assertEqual({row["name"] for row in counts}, {None, "[]", '["x"]'})

	def test_json_clause_sql_shape(self):
		distinct = frappe.qb.get_query(self.doctype, fields=["payload as p"], distinct=True).get_sql()
		ordered = frappe.qb.get_query(self.doctype, fields=["name"], order_by="payload asc").get_sql()

		if frappe.db.db_type == "postgres":
			self.assertIn('DISTINCT CAST("payload" AS VARCHAR) "p"', distinct)
			self.assertIn('ORDER BY CAST("payload" AS VARCHAR)', ordered)

			# a caller-supplied Cast is not looked through: its ORDER BY is still unselected
			foreign_cast = frappe.qb.get_query(
				self.doctype,
				fields=[Cast(frappe.qb.DocType(self.doctype).payload, "varchar")],
				distinct=True,
				order_by="payload asc",
			).get_sql()
			self.assertNotIn("ORDER BY", foreign_cast)
		else:
			self.assertNotIn("CAST(", distinct)
			self.assertNotIn("CAST(", ordered)

	def test_json_star_and_joined_fields_with_distinct(self):
		own_docs = {"name": ["in", list(self.names.values())]}
		rows = frappe.qb.get_query(self.doctype, fields=["*"], filters=own_docs, distinct=True).run(
			as_dict=True
		)
		self.assertEqual({row.payload for row in rows}, {None, "[]", '["x"]'})

		for doctype, field in (("Automation Flow", "actions.params"), ("MapReduce Task", "master.data")):
			with self.subTest(field=field):
				frappe.qb.get_query(doctype, fields=["name", field], distinct=True).run()

	def test_permlevel_json_field_with_distinct(self):
		"""The select cast runs after the permission pass, which only checks Field terms."""
		role = "JSON Query Test Role"
		user = get_user_by_email("test2@example.com")
		frappe.get_doc({"doctype": "Role", "role_name": role}).insert(ignore_if_duplicate=True)
		add_permission(self.doctype, role, 0, ptype="read")
		add_permission(self.doctype, "System Manager", 1, ptype="read")
		frappe.get_doc("User", user).add_roles(role)
		self.addCleanup(frappe.set_user, "Administrator")

		fields = ["payload", "secret"]
		frappe.set_user(user)
		restricted = frappe.qb.get_query(
			self.doctype, fields=fields, distinct=True, ignore_permissions=False
		).get_sql()
		frappe.set_user("Administrator")
		permitted = frappe.qb.get_query(
			self.doctype, fields=fields, distinct=True, ignore_permissions=False
		).get_sql()

		self.assertNotIn("secret", restricted)
		self.assertIn("secret", permitted)


# This function is used as a permission query condition hook
def test_permission_hook_condition(user):
	return "`tabDashboard Settings`.`name` = 'Administrator'"


def make_role_rows_doctype(permissions: list[dict], **kwargs) -> str:
	"""A parent DocType with a Table and a Table MultiSelect, both linking to Role."""
	role_link = [{"label": "Role", "fieldname": "role", "fieldtype": "Link", "options": "Role"}]
	rows = new_doctype(istable=1, fields=role_link).insert().name
	tags = new_doctype(istable=1, fields=role_link).insert().name
	return (
		new_doctype(
			fields=[
				{"label": "Rows", "fieldname": "rows", "fieldtype": "Table", "options": rows},
				{"label": "Tags", "fieldname": "tags", "fieldtype": "Table MultiSelect", "options": tags},
			],
			permissions=permissions,
			**kwargs,
		)
		.insert()
		.name
	)


def insert_role_rows(doctype: str, rows=(), tags=()) -> str:
	return (
		frappe.get_doc(
			doctype=doctype,
			rows=[{"role": role} for role in rows],
			tags=[{"role": role} for role in tags],
		)
		.insert()
		.name
	)


# This hook returns a pypika criterion instead of a raw SQL string.
# Permission query conditions must accept both forms.
def test_permission_hook_criterion(user):
	DashboardSettings = frappe.qb.DocType("Dashboard Settings")
	return DashboardSettings.name == user


# Used to simulate "user cannot see any row of this doctype" for LinkTableField tests.
def test_deny_all_permission_hook(user, doctype=None):
	return "1=0"


# Returns a raw SQL string referencing the target's own table, to verify it still applies
# to the aliased link table when fetched via dot-notation.
def allow_named_target_hook(user, doctype=None):
	return f"`tab{doctype}`.`value` = 'Allowed tab{doctype} batch'"


def todo_breakout_hook(user, doctype=None):
	return frappe.qb.DocType("ToDo").description.isin(["%(param2)s", "x\\') OR 1=1 -- "])


def todo_backslash_hook(user, doctype=None):
	return frappe.qb.DocType("ToDo").description == "back\\slash' 100%"
