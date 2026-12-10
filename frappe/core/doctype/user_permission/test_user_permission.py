# Copyright (c) 2021, Frappe Technologies and Contributors
# See LICENSE
import frappe
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.core.doctype.user_permission.user_permission import (
	add_user_permissions,
	clear_user_permissions,
	get_applicable_for_doctype_list,
	get_user_permission_list,
	get_user_permissions,
	remove_applicable,
)
from frappe.permissions import add_permission, has_user_permission, reset_perms, update_permission_property
from frappe.tests import IntegrationTestCase
from frappe.tests.test_helpers import setup_for_tests
from frappe.utils import get_user_by_email


class TestUserPermission(IntegrationTestCase):
	def setUp(self):
		test_emails = (
			"test_bulk_creation_update@example.com",
			"test_user_perm1@example.com",
			"nested_doc_user@example.com",
		)
		test_users = frappe.get_all("User", {"email": ("in", test_emails)}, pluck="name")
		frappe.db.delete("User Permission", {"user": ("in", test_users)})
		frappe.delete_doc_if_exists("DocType", "Person")
		frappe.db.sql_ddl("DROP TABLE IF EXISTS `tabPerson`")
		frappe.delete_doc_if_exists("DocType", "Doc A")
		frappe.db.sql_ddl("DROP TABLE IF EXISTS `tabDoc A`")
		setup_for_tests()

	def test_default_user_permission_validation(self):
		user = create_user("test_default_permission@example.com")
		param = get_params(user, "User", user.name, is_default=1)
		add_user_permissions(param)
		# create a duplicate entry with default
		perm_user = create_user("test_user_perm@example.com")
		param = get_params(user, "User", perm_user.name, is_default=1)
		self.assertRaises(frappe.ValidationError, add_user_permissions, param)

	def test_default_user_permission_corectness(self):
		user = create_user("test_default_corectness_permission_1@example.com")
		param = get_params(user, "User", user.name, is_default=1, hide_descendants=1)
		add_user_permissions(param)
		# create a duplicate entry with default
		perm_user = create_user("test_default_corectness2@example.com")
		test_blog = frappe.get_doc("Test Blog Post", "_Test Blog Post 1")
		param = get_params(perm_user, "Test Blog Post", test_blog.name, is_default=1, hide_descendants=1)
		add_user_permissions(param)
		frappe.db.delete("User Permission", filters={"for_value": test_blog.name})
		frappe.delete_doc("Test Blog Post", test_blog.name)

	def test_default_user_permission(self):
		frappe.set_user("Administrator")
		user = create_user("test_user_perm1@example.com", "Website Manager")
		for category in ["general", "public"]:
			if not frappe.db.exists("Test Blog Category", category):
				frappe.get_doc({"doctype": "Test Blog Category", "title": category}).insert()

		param = get_params(user, "Test Blog Category", "general", is_default=1)
		add_user_permissions(param)

		param = get_params(user, "Test Blog Category", "public")
		add_user_permissions(param)

		frappe.set_user("test_user_perm1@example.com")
		doc = frappe.new_doc("Test Blog Post")

		self.assertEqual(doc.blog_category, "general")
		frappe.set_user("Administrator")

	def test_apply_to_all(self):
		"""Create User permission for User having access to all applicable Doctypes"""
		user = create_user("test_bulk_creation_update@example.com")
		param = get_params(user, "User", user.name)
		is_created = add_user_permissions(param)
		self.assertEqual(is_created, 1)

	def test_bulk_delete_needs_delete_permission(self):
		user = create_user("test_bulk_creation_update@example.com")
		manager = create_user("test_user_perm1@example.com")
		add_user_permissions(get_params(user, "User", user.name))

		update_permission_property("User Permission", "System Manager", 0, "delete", 0)
		self.addCleanup(reset_perms, "User Permission")
		frappe.set_user(manager.name)
		self.addCleanup(frappe.set_user, "Administrator")

		self.assertRaises(frappe.PermissionError, clear_user_permissions, user.name, "User")
		self.assertTrue(frappe.db.exists("User Permission", {"user": user.name, "allow": "User"}))

		frappe.set_user("Administrator")
		reset_perms("User Permission")
		frappe.set_user(manager.name)
		self.assertEqual(clear_user_permissions(user.name, "User"), 1)
		self.assertFalse(frappe.db.exists("User Permission", {"user": user.name, "allow": "User"}))

	def test_get_user_permission_list(self):
		"""get_user_permission_list returns joined rows for `allow`, searched and paged."""
		user = create_user("test_user_perm1@example.com")
		add_user_permissions(get_params(user, "User", user.name))

		rows = get_user_permission_list("User", page_length=1000)
		row = next((r for r in rows if r.get("user") == user.name), None)
		self.assertIsNotNone(row, "created permission should be returned")
		self.assertEqual(row.get("for_value"), user.name)
		self.assertIn("full_name", row)
		self.assertTrue(row.get("apply_to_all_doctypes"))

		searched = get_user_permission_list("User", txt="test_user_perm1")
		self.assertTrue(all(r["user"] == user.name for r in searched))
		self.assertTrue(searched)

		self.assertEqual(len(get_user_permission_list("User", page_length=1)), 1)
		self.assertFalse(get_user_permission_list("User", txt="no-such-user-xyz"))

	def test_get_applicable_for_doctype_list(self):
		def applicable_for(start, page_len):
			return get_applicable_for_doctype_list(
				"DocType", "", "name", start, page_len, {"doctype": "User"}
			)

		with self.set_user("test@example.com"):
			applicable = applicable_for(0, 1000)
			self.assertEqual(len(applicable), len({doctype for (doctype,) in applicable}))
			self.assertEqual(applicable_for(5, 5), applicable[5:10])

	def test_for_apply_to_all_on_update_from_apply_all(self):
		user = create_user("test_bulk_creation_update@example.com")
		param = get_params(user, "User", user.name)

		# Initially create User Permission document with apply_to_all checked
		is_created = add_user_permissions(param)

		self.assertEqual(is_created, 1)
		is_created = add_user_permissions(param)

		# User Permission should not be changed
		self.assertEqual(is_created, 0)

	def test_for_applicable_on_update_from_apply_to_all(self):
		"""Update User Permission from all to some applicable Doctypes"""
		user = create_user("test_bulk_creation_update@example.com")
		param = get_params(user, "User", user.name, applicable=["Comment", "Contact"])

		# Initially create User Permission document with apply_to_all checked
		is_created = add_user_permissions(get_params(user, "User", user.name))

		self.assertEqual(is_created, 1)

		is_created = add_user_permissions(param)
		frappe.db.commit()

		removed_apply_to_all = frappe.db.exists("User Permission", get_exists_param(user))
		is_created_applicable_first = frappe.db.exists(
			"User Permission", get_exists_param(user, applicable="Comment")
		)
		is_created_applicable_second = frappe.db.exists(
			"User Permission", get_exists_param(user, applicable="Contact")
		)

		# Check that apply_to_all is removed
		self.assertIsNone(removed_apply_to_all)

		# Check that User Permissions for applicable is created
		self.assertIsNotNone(is_created_applicable_first)
		self.assertIsNotNone(is_created_applicable_second)
		self.assertEqual(is_created, 1)

	def test_for_apply_to_all_on_update_from_applicable(self):
		"""Update User Permission from some to all applicable Doctypes"""
		user = create_user("test_bulk_creation_update@example.com")
		param = get_params(user, "User", user.name)

		# create User permissions that with applicable
		is_created = add_user_permissions(
			get_params(user, "User", user.name, applicable=["Comment", "Contact"])
		)

		self.assertEqual(is_created, 1)

		is_created = add_user_permissions(param)
		is_created_apply_to_all = frappe.db.exists("User Permission", get_exists_param(user))
		removed_applicable_first = frappe.db.exists(
			"User Permission", get_exists_param(user, applicable="Comment")
		)
		removed_applicable_second = frappe.db.exists(
			"User Permission", get_exists_param(user, applicable="Contact")
		)

		# To check that a User permission with apply_to_all exists
		self.assertIsNotNone(is_created_apply_to_all)

		# Check that all User Permission with applicable is removed
		self.assertIsNone(removed_applicable_first)
		self.assertIsNone(removed_applicable_second)
		self.assertEqual(is_created, 1)

	def test_user_perm_for_nested_doctype(self):
		"""Test if descendants' visibility is controlled for a nested DocType."""
		user = create_user("nested_doc_user@example.com", "Blogger")
		create_person_tree_doctype()

		parent_record = frappe.get_doc({"doctype": "Person", "person_name": "Parent", "is_group": 1}).insert()

		child_record = frappe.get_doc(
			{
				"doctype": "Person",
				"person_name": "Child",
				"is_group": 0,
				"parent_person": parent_record.name,
			}
		).insert()

		add_user_permissions(get_params(user, "Person", parent_record.name))

		# check if adding perm on a group record, makes child record visible
		self.assertTrue(has_user_permission(frappe.get_doc("Person", parent_record.name), user.name))
		self.assertTrue(has_user_permission(frappe.get_doc("Person", child_record.name), user.name))

		#  give access of Parent DocType to Blogger role
		add_permission("Person", "Blogger")
		frappe.set_user(user.name)
		visible_names = frappe.get_list(
			doctype="Person",
			pluck="person_name",
		)

		user_permission = frappe.get_doc(
			"User Permission", {"allow": "Person", "for_value": parent_record.name}
		)
		user_permission.hide_descendants = 1
		user_permission.save(ignore_permissions=True)

		# check if adding perm on a group record with hide_descendants enabled,
		# hides child records
		self.assertTrue(has_user_permission(frappe.get_doc("Person", parent_record.name), user.name))
		self.assertFalse(has_user_permission(frappe.get_doc("Person", child_record.name), user.name))

		visible_names_after_hide_descendants = frappe.get_list(
			"Person",
			pluck="person_name",
		)
		self.assertEqual(visible_names, ["Child", "Parent"])
		self.assertEqual(visible_names_after_hide_descendants, ["Parent"])
		frappe.set_user("Administrator")

	def test_tree_change_refreshes_descendant_permissions(self):
		user = create_user("nested_doc_user@example.com", "Blogger")
		create_person_tree_doctype()
		parent = frappe.get_doc({"doctype": "Person", "person_name": "Parent", "is_group": 1}).insert()
		other = frappe.get_doc({"doctype": "Person", "person_name": "Other"}).insert()
		add_user_permissions(get_params(user, "Person", parent.name))
		add_permission("Person", "Blogger")

		def permitted():
			frappe.set_user(user.name)
			names = set(frappe.get_list("Person", pluck="name"))
			frappe.set_user("Administrator")
			return names

		self.assertEqual(permitted(), {parent.name})

		child = frappe.get_doc(
			{"doctype": "Person", "person_name": "Child", "parent_person": parent.name}
		).insert()
		self.assertEqual(permitted(), {parent.name, child.name})

		other.parent_person = parent.name
		other.save()

		self.assertEqual(permitted(), {parent.name, child.name, other.name})

	def test_user_perm_on_new_doc_with_field_default(self):
		"""Test User Perm impact on frappe.new_doc. with *field* default value"""
		frappe.set_user("Administrator")
		user = create_user("new_doc_test@example.com", "Blogger")

		# make a doctype "Doc A" with 'doctype' link field and default value ToDo
		if not frappe.db.exists("DocType", "Doc A"):
			doc = new_doctype(
				"Doc A",
				fields=[
					{
						"label": "DocType",
						"fieldname": "doc",
						"fieldtype": "Link",
						"options": "DocType",
						"default": "ToDo",
					}
				],
				unique=0,
			)
			doc.insert()

		# make User Perm on DocType 'ToDo' in Assignment Rule (unrelated doctype)
		add_user_permissions(get_params(user, "DocType", "ToDo", applicable=["Assignment Rule"]))
		frappe.set_user("new_doc_test@example.com")

		new_doc = frappe.new_doc("Doc A")

		# User perm is created on ToDo but for doctype Assignment Rule only
		# it should not have impact on Doc A
		self.assertEqual(new_doc.doc, "ToDo")

		frappe.set_user("Administrator")
		remove_applicable(["Assignment Rule"], user.name, "DocType", "ToDo")

	def test_user_perm_on_new_doc_with_user_default(self):
		"""Test User Perm impact on frappe.new_doc. with *user* default value"""
		from frappe.core.doctype.session_default_settings.session_default_settings import (
			clear_session_defaults,
			set_session_default_values,
		)

		frappe.set_user("Administrator")
		user = create_user("user_default_test@example.com", "Blogger")

		# make a doctype "Doc A" with 'doctype' link field
		if not frappe.db.exists("DocType", "Doc A"):
			doc = new_doctype(
				"Doc A",
				fields=[
					{
						"label": "DocType",
						"fieldname": "doc",
						"fieldtype": "Link",
						"options": "DocType",
					}
				],
				unique=0,
			)
			doc.insert()

		# create a 'DocType' session default field
		if not frappe.db.exists("Session Default", {"ref_doctype": "DocType"}):
			settings = frappe.get_single("Session Default Settings")
			settings.append("session_defaults", {"ref_doctype": "DocType"})
			settings.save()

		# make User Perm on DocType 'ToDo' in Assignment Rule (unrelated doctype)
		add_user_permissions(get_params(user, "DocType", "ToDo", applicable=["Assignment Rule"]))

		# User default Doctype value is ToDo via Session Defaults
		frappe.set_user("user_default_test@example.com")
		set_session_default_values({"doc": "ToDo"})

		new_doc = frappe.new_doc("Doc A")

		# User perm is created on ToDo but for doctype Assignment Rule only
		# it should not have impact on Doc A
		self.assertEqual(new_doc.doc, "ToDo")

		frappe.set_user("Administrator")
		clear_session_defaults()
		remove_applicable(["Assignment Rule"], user.name, "DocType", "ToDo")

	def test_user_permission_for_deleted_doctype(self):
		user = create_user("test_user_perm1@example.com")
		doctype = new_doctype().insert().name
		record = frappe.get_doc(doctype=doctype).insert()
		add_user_permissions(get_params(user, doctype, record.name))
		frappe.delete_doc("DocType", doctype)

		with self.set_user(user.name):
			self.assertIn(doctype, get_user_permissions())


def create_person_tree_doctype():
	if not frappe.db.exists("DocType", "Person"):
		doc = new_doctype(
			"Person",
			fields=[{"label": "Person Name", "fieldname": "person_name", "fieldtype": "Data"}],
			unique=0,
		)
		doc.is_tree = 1
		doc.insert()


def create_user(email, *roles):
	"""create user with role system manager"""
	if user := get_user_by_email(email):
		return frappe.get_doc("User", user)

	user = frappe.new_doc("User")
	user.email = email
	user.first_name = email.split("@", 1)[0]

	if not roles:
		roles = ("System Manager",)

	# this triggers doc.save, so explicit save is not needed
	user.add_roles(*roles)
	return user


def get_params(user, doctype, docname, is_default=0, hide_descendants=0, applicable=None):
	"""Return param to insert"""
	param = {
		"user": user.name,
		"doctype": doctype,
		"docname": docname,
		"is_default": is_default,
		"apply_to_all_doctypes": 1,
		"applicable_doctypes": [],
		"hide_descendants": hide_descendants,
	}
	if applicable:
		param.update({"apply_to_all_doctypes": 0})
		param.update({"applicable_doctypes": applicable})
	return param


def get_exists_param(user, applicable=None):
	"""param to check existing Document"""
	param = {
		"user": user.name,
		"allow": "User",
		"for_value": user.name,
	}
	if applicable:
		param.update({"applicable_for": applicable})
	else:
		param.update({"apply_to_all_doctypes": 1})
	return param
