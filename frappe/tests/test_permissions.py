# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
"""Use blog post test to test user permissions logic"""

import frappe
import frappe.defaults
import frappe.model.meta
import frappe.permissions
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.core.page.permission_manager.permission_manager import (
	add,
	get_roles_and_doctypes,
	remove,
	reset,
	update,
)
from frappe.custom.doctype.property_setter.property_setter import (
	delete_property_setter,
	make_property_setter,
)
from frappe.desk.form.load import getdoc
from frappe.installer import _delete_doctypes
from frappe.permissions import (
	ALL_USER_ROLE,
	AUTOMATIC_ROLES,
	GUEST_ROLE,
	SYSTEM_USER_ROLE,
	add_permission,
	add_user_permission,
	clear_user_permissions_for_doctype,
	get_doc_permissions,
	get_doctypes_with_read,
	remove_user_permission,
	update_permission_property,
)
from frappe.tests import IntegrationTestCase
from frappe.tests.test_helpers import setup_for_tests
from frappe.tests.utils import (
	delete_audit_records,
	delete_audit_records_on_cleanup,
	delete_committed_docs,
	drop_new_doctypes_on_cleanup,
	drop_test_doctypes,
	make_test_records_for_doctype,
	recording_audit_records,
)
from frappe.utils import get_user_by_email
from frappe.utils.data import now_datetime
from frappe.utils.user import UserPermissions

EXTRA_TEST_RECORD_DEPENDENCIES = ["User", "Contact", "Salutation"]


class TestPermissions(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_for_tests()
		frappe.clear_cache(doctype="Test Blog Post")
		cls.test1_user = get_user_by_email("test1@example.com")
		cls.test2_user = get_user_by_email("test2@example.com")
		cls.test3_user = get_user_by_email("test3@example.com")

		original_roles = {}
		with recording_audit_records() as audit_records:
			for user_name, roles in (
				(cls.test1_user, ("Website Manager", "System Manager")),
				(cls.test2_user, ("Blogger",)),
				(cls.test3_user, ("Sales User",)),
				(get_user_by_email("testperm@example.com"), ("Website Manager",)),
			):
				user = frappe.get_doc("User", user_name)
				original_roles[user.name] = [r.role for r in user.roles]
				user.add_roles(*roles)
		# the rollback after each test would remove uncommitted roles, and tests that create a DocType
		# commit them anyway, so commit them here and put back the roles the users had at the end
		frappe.db.commit()  # nosemgrep
		cls.addClassCleanup(cls.restore_roles, original_roles, audit_records)

	@staticmethod
	def restore_roles(original_roles: dict[str, list[str]], audit_records) -> None:
		frappe.db.rollback()
		frappe.set_user("Administrator")
		with recording_audit_records() as restore_records:
			for user_name, roles in original_roles.items():
				user = frappe.get_doc("User", user_name)
				user.set("roles", [])
				user.append_roles(*roles)
				user.save(ignore_permissions=True)
		delete_audit_records(audit_records)
		delete_audit_records(restore_records)
		frappe.db.commit()  # nosemgrep

	def setUp(self):
		delete_audit_records_on_cleanup(self)
		drop_new_doctypes_on_cleanup(self)
		frappe.clear_cache(doctype="Test Blog Post")

		reset("Test Blogger")
		reset("Test Blog Post")

		frappe.db.delete("User Permission")

		frappe.set_user("test1@example.com")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.set_value("Test Blogger", "_Test Blogger 1", "user", None)

		clear_user_permissions_for_doctype("Test Blog Category")
		clear_user_permissions_for_doctype("Test Blog Post")
		clear_user_permissions_for_doctype("Test Blogger")

	@staticmethod
	def set_strict_user_permissions(ignore):
		ss = frappe.get_doc("System Settings")
		ss.apply_strict_user_permissions = ignore
		ss.flags.ignore_mandatory = 1
		ss.save()

	def test_basic_permission(self):
		post = frappe.get_doc("Test Blog Post", "_Test Blog Post")
		self.assertTrue(post.has_permission("read"))

	def test_select_permission(self):
		# grant only select perm to blog post
		add_permission("Test Blog Post", "Sales User", 0)
		update_permission_property("Test Blog Post", "Sales User", 0, "select", 1)
		update_permission_property("Test Blog Post", "Sales User", 0, "read", 0)
		update_permission_property("Test Blog Post", "Sales User", 0, "write", 0)

		frappe.clear_cache(doctype="Test Blog Post")
		frappe.set_user("test3@example.com")

		# validate select perm
		post = frappe.get_doc("Test Blog Post", "_Test Blog Post")
		self.assertTrue(post.has_permission("select"))

		# validate does not have read and write perm
		self.assertFalse(post.has_permission("read"))
		self.assertRaises(frappe.PermissionError, post.save)

		permitted_record = frappe.get_list("Test Blog Post", fields="*", limit=1)[0]
		full_record = frappe.get_all("Test Blog Post", fields="*", limit=1)[0]
		self.assertNotEqual(permitted_record, full_record)
		self.assertSequenceSubset(post.meta.default_fields + post.meta.get_search_fields(), permitted_record)

	def test_owner_only_export_stays_in_can_export(self):
		role_name = "Test Export Boot Role"
		user_email = "test_export_boot@example.com"
		owner_only_dt = "Test Owner Only Export Boot"
		shared_dt = "Test Shared Export Boot"

		def delete_user():
			if user := get_user_by_email(user_email):
				frappe.delete_doc("User", user, force=True)

		frappe.set_user("Administrator")
		delete_user()
		for name in (owner_only_dt, shared_dt):
			frappe.delete_doc("DocType", name, ignore_missing=True, force=True)
		frappe.delete_doc("Role", role_name, ignore_missing=True, force=True)

		def boot_perms(user):
			frappe.clear_cache(user=user)
			frappe.set_user(user)
			perms = UserPermissions()
			perms.build_permissions()
			frappe.set_user("Administrator")
			return perms

		frappe.get_doc(doctype="Role", role_name=role_name, desk_access=1).insert()
		# creating the DocTypes runs DDL, which also commits the role
		self.addCleanup(delete_committed_docs, "Role", role_name)
		self.addCleanup(drop_test_doctypes, owner_only_dt, shared_dt)
		for name, if_owner in ((owner_only_dt, 1), (shared_dt, 0)):
			new_doctype(
				name,
				fields=[{"fieldname": "title", "fieldtype": "Data", "label": "Title"}],
				permissions=[{"role": role_name, "read": 1, "export": 1, "if_owner": if_owner}],
			).insert()

		user = frappe.get_doc(
			doctype="User", email=user_email, first_name="Export Boot", send_welcome_email=0
		).insert()
		user.add_roles(role_name)

		perms = boot_perms(user.name)
		self.assertIn(owner_only_dt, perms.can_export)
		self.assertIn(shared_dt, perms.can_export)

	def test_owner_only_import_allows_import(self):
		role_name = "Test Owner Only Import Role"
		doctype = "Test Owner Only Import"

		frappe.set_user("Administrator")
		frappe.get_doc(doctype="Role", role_name=role_name, desk_access=1).insert()
		# creating the DocType runs DDL, which also commits the role
		self.addCleanup(delete_committed_docs, "Role", role_name)
		self.addCleanup(drop_test_doctypes, doctype)
		new_doctype(
			doctype,
			fields=[{"fieldname": "title", "fieldtype": "Data", "label": "Title"}],
			allow_import=1,
			permissions=[{"role": role_name, "read": 1, "write": 1, "create": 1, "import": 1, "if_owner": 1}],
		).insert()
		other = frappe.get_doc(doctype=doctype, title="created by Administrator").insert()

		user = frappe.get_doc(
			doctype="User",
			email="test_owner_only_import@example.com",
			first_name="Owner Import",
			send_welcome_email=0,
		).insert()
		user.add_roles(role_name)
		frappe.clear_cache(user=user.name)

		self.assertTrue(frappe.has_permission(doctype, "import", user=user.name))
		self.assertFalse(frappe.has_permission(doctype, "read", doc=other, user=user.name))
		self.assertFalse(frappe.has_permission(doctype, "write", doc=other, user=user.name))

	def test_user_permissions_in_doc(self):
		add_user_permission("Test Blog Category", "_Test Blog Category 1", self.test2_user)

		frappe.set_user("test2@example.com")

		post = frappe.get_doc("Test Blog Post", "_Test Blog Post")
		self.assertFalse(post.has_permission("read"))
		self.assertFalse(get_doc_permissions(post).get("read"))

		post1 = frappe.get_doc("Test Blog Post", "_Test Blog Post 1")
		self.assertTrue(post1.has_permission("read"))
		self.assertTrue(get_doc_permissions(post1).get("read"))

	def test_user_permission_denial_is_explained(self):
		add_user_permission("Test Blog Category", "_Test Blog Category 1", self.test2_user)

		with self.set_user("test2@example.com"):
			frappe.local.message_log = []
			post = frappe.get_doc("Test Blog Post", "_Test Blog Post")
			self.assertRaises(frappe.PermissionError, post.check_permission, "read")

			message = frappe.local.message_log[-1]["message"]
			self.assertIn("Test Blog Category", message)
			self.assertIn("_Test Blog Category", message)

	def test_check_without_print_logs_leaves_outer_check_logs_alone(self):
		frappe.flags.has_permission_check_logs = []
		self.addCleanup(frappe.flags.pop, "has_permission_check_logs", None)

		self.assertFalse(frappe.permissions.has_permission("ToDo", "submit", print_logs=False))
		self.assertEqual(frappe.flags.has_permission_check_logs, [])

	def test_user_permissions_in_report(self):
		add_user_permission("Test Blog Category", "_Test Blog Category 1", self.test2_user)

		frappe.set_user("test2@example.com")
		names = [d.name for d in frappe.get_list("Test Blog Post", fields=["name", "blog_category"])]

		self.assertTrue("_Test Blog Post 1" in names)
		self.assertFalse("_Test Blog Post" in names)

	def test_user_permissions_in_report_with_multiple_link_fields(self):
		from frappe.desk.query_report import get_user_match_filters

		add_user_permission("Test Blog Category", "_Test Blog Category 1", self.test2_user)
		add_user_permission("Test Blogger", "_Test Blogger 1", self.test2_user)

		frappe.set_user("test2@example.com")
		match_filters = get_user_match_filters(["Test Blog Post"], self.test2_user)

		filter_list = match_filters["Test Blog Post"]
		self.assertEqual(len(filter_list), 1)
		self.assertEqual(
			filter_list[0],
			{
				"Test Blog Category": ["_Test Blog Category 1"],
				"Test Blogger": ["_Test Blogger 1"],
			},
		)

	def test_default_values(self):
		doc = frappe.new_doc("Test Blog Post")
		self.assertFalse(doc.get("blog_category"))

		# Fetch default based on single user permission
		add_user_permission("Test Blog Category", "_Test Blog Category 1", self.test2_user)

		frappe.set_user("test2@example.com")
		doc = frappe.new_doc("Test Blog Post")
		self.assertEqual(doc.get("blog_category"), "_Test Blog Category 1")

		# Don't fetch default if user permissions is more than 1
		add_user_permission(
			"Test Blog Category", "_Test Blog Category", self.test2_user, ignore_permissions=True
		)
		frappe.clear_cache()
		doc = frappe.new_doc("Test Blog Post")
		self.assertFalse(doc.get("blog_category"))

		# Fetch user permission set as default from multiple user permission
		add_user_permission(
			"Test Blog Category",
			"_Test Blog Category 2",
			self.test2_user,
			ignore_permissions=True,
			is_default=1,
		)
		frappe.clear_cache()
		doc = frappe.new_doc("Test Blog Post")
		self.assertEqual(doc.get("blog_category"), "_Test Blog Category 2")

	def test_user_link_match_doc(self):
		blogger = frappe.get_doc("Test Blogger", "_Test Blogger 1")
		blogger.user = self.test2_user
		blogger.save()
		frappe.permissions.add_user_permission("Test Blogger", blogger.name, blogger.user)

		frappe.set_user("test2@example.com")

		post = frappe.get_doc("Test Blog Post", "_Test Blog Post 2")
		self.assertTrue(post.has_permission("read"))
		post1 = frappe.get_doc("Test Blog Post", "_Test Blog Post 1")
		self.assertFalse(post1.has_permission("read"))

	def test_user_link_match_report(self):
		blogger = frappe.get_doc("Test Blogger", "_Test Blogger 1")
		blogger.user = self.test2_user
		blogger.save()
		frappe.permissions.add_user_permission("Test Blogger", blogger.name, blogger.user)

		frappe.set_user("test2@example.com")

		names = [d.name for d in frappe.get_list("Test Blog Post", fields=["name", "owner"])]
		self.assertTrue("_Test Blog Post 2" in names)
		self.assertFalse("_Test Blog Post 1" in names)

	def test_set_user_permissions(self):
		frappe.set_user("test1@example.com")
		add_user_permission("Test Blog Post", "_Test Blog Post", self.test2_user)

	def test_not_allowed_to_set_user_permissions(self):
		frappe.set_user("test2@example.com")

		# this user can't add user permissions
		self.assertRaises(
			frappe.PermissionError,
			add_user_permission,
			"Test Blog Post",
			"_Test Blog Post",
			self.test2_user,
		)

	def test_read_if_explicit_user_permissions_are_set(self):
		self.test_set_user_permissions()

		frappe.set_user("test2@example.com")

		# user can only access permitted blog post
		doc = frappe.get_doc("Test Blog Post", "_Test Blog Post")
		self.assertTrue(doc.has_permission("read"))

		# and not this one
		doc = frappe.get_doc("Test Blog Post", "_Test Blog Post 1")
		self.assertFalse(doc.has_permission("read"))

	def test_not_allowed_to_remove_user_permissions(self):
		self.test_set_user_permissions()

		frappe.set_user("test2@example.com")

		# user cannot remove their own user permissions
		self.assertRaises(
			frappe.PermissionError,
			remove_user_permission,
			"Test Blog Post",
			"_Test Blog Post",
			self.test2_user,
		)

	def test_user_permissions_if_applied_on_doc_being_evaluated(self):
		frappe.set_user("test2@example.com")
		doc = frappe.get_doc("Test Blog Post", "_Test Blog Post 1")
		self.assertTrue(doc.has_permission("read"))

		frappe.set_user("test1@example.com")
		add_user_permission("Test Blog Post", "_Test Blog Post", self.test2_user)

		frappe.set_user("test2@example.com")
		doc = frappe.get_doc("Test Blog Post", "_Test Blog Post 1")
		self.assertFalse(doc.has_permission("read"))

		doc = frappe.get_doc("Test Blog Post", "_Test Blog Post")
		self.assertTrue(doc.has_permission("read"))

	def test_set_standard_fields_manually(self):
		# check that creation and owner cannot be set manually
		from datetime import timedelta

		fake_creation = now_datetime() + timedelta(days=-7)
		fake_owner = frappe.db.get_value("User", {"name": ("!=", frappe.session.user)})

		d = frappe.new_doc("ToDo")
		d.description = "ToDo created via test_set_standard_fields_manually"
		d.creation = fake_creation
		d.owner = fake_owner
		d.save()
		self.assertNotEqual(d.creation, fake_creation)
		self.assertNotEqual(d.owner, fake_owner)

	def test_dont_change_standard_constants(self):
		# check that Document.creation cannot be changed
		user = frappe.get_doc("User", frappe.session.user)
		user.creation = now_datetime()
		self.assertRaises(frappe.CannotChangeConstantError, user.save)

		# check that Document.owner cannot be changed
		user.reload()
		user.owner = "Guest"
		self.assertRaises(frappe.CannotChangeConstantError, user.save)

	def test_set_only_once(self):
		blog_post = frappe.get_meta("Test Blog Post")
		doc = frappe.get_doc("Test Blog Post", "_Test Blog Post 1")
		doc.db_set("title", "Old")
		blog_post.get_field("title").set_only_once = 1
		doc.title = "New"
		self.assertRaises(frappe.CannotChangeConstantError, doc.save)
		blog_post.get_field("title").set_only_once = 0

	def test_set_only_once_keeps_stored_html(self):
		"""A value stored by an older sanitizer must not block every later save."""
		blog_post = frappe.get_meta("Test Blog Post")
		doc = frappe.get_doc("Test Blog Post", "_Test Blog Post 1")
		stored = '<a href="https://example.com">link</a>'
		doc.db_set("blog_intro", stored)
		blog_post.get_field("blog_intro").set_only_once = 1
		doc.save()
		self.assertEqual(doc.blog_intro, stored)
		blog_post.get_field("blog_intro").set_only_once = 0

	def test_set_only_once_child_table_rows(self):
		doctype_meta = frappe.get_meta("DocType")
		doctype_meta.get_field("fields").set_only_once = 1
		doc = frappe.get_doc("DocType", "Test Blog Post")

		# remove last one
		doc.fields = doc.fields[:-1]
		self.assertRaises(frappe.CannotChangeConstantError, doc.save)
		frappe.clear_cache(doctype="DocType")

	def test_set_only_once_child_table_row_value(self):
		doctype_meta = frappe.get_meta("DocType")
		doctype_meta.get_field("fields").set_only_once = 1
		doc = frappe.get_doc("DocType", "Test Blog Post")
		# change one property from the child table
		doc.fields[-3].fieldtype = "Check"
		self.assertRaises(frappe.CannotChangeConstantError, doc.save)
		frappe.clear_cache(doctype="DocType")

	def test_set_only_once_child_table_okay(self):
		doctype_meta = frappe.get_meta("DocType")
		doctype_meta.get_field("fields").set_only_once = 1
		doc = frappe.get_doc("DocType", "Test Blog Post")

		doc.load_doc_before_save()
		self.assertFalse(doc.validate_set_only_once())
		frappe.clear_cache(doctype="DocType")

	def test_user_permission_doctypes(self):
		add_user_permission("Test Blog Category", "_Test Blog Category 1", self.test2_user)
		add_user_permission("Test Blogger", "_Test Blogger 1", self.test2_user)

		frappe.set_user("test2@example.com")

		frappe.clear_cache(doctype="Test Blog Post")

		doc = frappe.get_doc("Test Blog Post", "_Test Blog Post")
		self.assertFalse(doc.has_permission("read"))

		doc = frappe.get_doc("Test Blog Post", "_Test Blog Post 2")
		self.assertTrue(doc.has_permission("read"))

		frappe.clear_cache(doctype="Test Blog Post")

	def if_owner_setup(self):
		update("Test Blog Post", "Blogger", 0, "if_owner", 1)

		add_user_permission("Test Blog Category", "_Test Blog Category 1", self.test2_user)
		add_user_permission("Test Blogger", "_Test Blogger 1", self.test2_user)

		frappe.clear_cache(doctype="Test Blog Post")

	def test_insert_if_owner_with_user_permissions(self):
		"""If `If Owner` is checked for a Role, check if that document
		is allowed to be read, updated, submitted, etc. except be created,
		even if the document is restricted based on User Permissions."""
		frappe.delete_doc("Test Blog Post", "-test-blog-post-title")

		self.if_owner_setup()

		frappe.set_user("test2@example.com")

		doc = frappe.get_doc(
			{
				"doctype": "Test Blog Post",
				"blog_category": "_Test Blog Category",
				"blogger": "_Test Blogger 1",
				"title": "_Test Blog Post Title",
				"content": "_Test Blog Post Content",
			}
		)

		self.assertRaises(frappe.PermissionError, doc.insert)

		frappe.set_user("test1@example.com")
		add_user_permission("Test Blog Category", "_Test Blog Category", self.test2_user)

		frappe.set_user("test2@example.com")
		doc.insert()

		frappe.set_user("Administrator")
		remove_user_permission("Test Blog Category", "_Test Blog Category", self.test2_user)
		frappe.clear_cache()
		frappe.set_user("test2@example.com")
		doc = frappe.get_doc(doc.doctype, doc.name)

		self.assertTrue(doc.has_permission("read"))
		self.assertTrue(doc.has_permission("write"))
		self.assertFalse(doc.has_permission("create"))

		# delete created record
		frappe.set_user("Administrator")
		frappe.delete_doc("Test Blog Post", "_Test Blog Post Title")

	def test_ignore_user_permissions_if_missing(self):
		"""If there are no user permissions, then allow as per role"""

		add_user_permission("Test Blog Category", "_Test Blog Category", self.test2_user)
		frappe.set_user("test2@example.com")

		doc = frappe.get_doc(
			{
				"doctype": "Test Blog Post",
				"blog_category": "_Test Blog Category 2",
				"blogger": "_Test Blogger 1",
				"title": "_Test Blog Post Title",
				"content": "_Test Blog Post Content",
			}
		)

		self.assertFalse(doc.has_permission("write"))

		frappe.set_user("Administrator")
		remove_user_permission("Test Blog Category", "_Test Blog Category", self.test2_user)

		frappe.set_user("test2@example.com")
		self.assertTrue(doc.has_permission("write"))

	def test_strict_user_permissions(self):
		"""If `Strict User Permissions` is checked in System Settings,
		show records even if User Permissions are missing for a linked
		doctype"""

		frappe.set_user("Administrator")
		frappe.db.delete("Contact")
		frappe.db.delete("Contact Email")
		frappe.db.delete("Contact Phone")

		reset("Salutation")
		reset("Contact")

		make_test_records_for_doctype("Contact", force=True)

		add_user_permission("Salutation", "Mr", self.test3_user)
		self.set_strict_user_permissions(0)

		allowed_contact = frappe.get_doc("Contact", "_Test Contact For _Test Customer")
		other_contact = frappe.get_doc("Contact", "_Test Contact For _Test Supplier")

		frappe.set_user("test3@example.com")
		self.assertTrue(allowed_contact.has_permission("read"))
		self.assertTrue(other_contact.has_permission("read"))
		self.assertEqual(len(frappe.get_list("Contact")), 2)

		frappe.set_user("Administrator")
		self.set_strict_user_permissions(1)

		frappe.set_user("test3@example.com")
		self.assertTrue(allowed_contact.has_permission("read"))
		self.assertFalse(other_contact.has_permission("read"))
		self.assertTrue(len(frappe.get_list("Contact")), 1)

		# This is a temporary WIP doc that user is using run_doc_method on
		local_doc = frappe.copy_doc(other_contact)
		self.assertTrue(local_doc.has_permission("read"))

		frappe.set_user("Administrator")
		self.set_strict_user_permissions(0)

		clear_user_permissions_for_doctype("Salutation")
		clear_user_permissions_for_doctype("Contact")

	def test_strict_user_permissions_message_for_empty_link(self):
		frappe.set_user("Administrator")
		reset("Salutation")
		reset("Contact")
		add_user_permission("Salutation", "Mr", self.test3_user)
		self.set_strict_user_permissions(1)
		self.addCleanup(self.set_strict_user_permissions, 0)
		self.addCleanup(clear_user_permissions_for_doctype, "Salutation")
		self.addCleanup(frappe.set_user, "Administrator")

		def get_denial_message():
			contact = frappe.get_doc({"doctype": "Contact", "first_name": "No Salutation"}).insert()
			frappe.set_user("test3@example.com")
			frappe.clear_messages()
			self.assertFalse(contact.has_permission("read"))
			frappe.set_user("Administrator")
			return frappe.get_message_log()[-1]["message"]

		self.assertEqual(
			get_denial_message(),
			"Your User Permissions require field Salutation in this Contact record."
			" Set it to a Salutation that you are allowed to access.",
		)

		make_property_setter("Contact", "salutation", "fetch_from", "address.salutation", "Small Text")
		self.addCleanup(delete_property_setter, "Contact", "fetch_from", "salutation")
		self.assertEqual(
			get_denial_message(),
			"Your User Permissions require field Salutation in this Contact record."
			" It is fetched from field Address. Check that Address is set and has a Salutation"
			" that you are allowed to access.",
		)

	def test_user_permission_is_not_applied_if_user_roles_does_not_have_permission(self):
		add_user_permission("Test Blog Post", "_Test Blog Post 1", self.test3_user)
		frappe.set_user("test3@example.com")
		doc = frappe.get_doc("Test Blog Post", "_Test Blog Post 1")
		self.assertFalse(doc.has_permission("read"))

		frappe.set_user("Administrator")
		user = frappe.get_doc("User", self.test3_user)
		user.add_roles("Blogger")
		frappe.set_user("test3@example.com")
		self.assertTrue(doc.has_permission("read"))

		frappe.set_user("Administrator")
		user.remove_roles("Blogger")

	def test_contextual_user_permission(self):
		# should be applicable for across all doctypes
		add_user_permission("Test Blogger", "_Test Blogger", self.test2_user)
		# should be applicable only while accessing Blog Post
		add_user_permission(
			"Test Blogger", "_Test Blogger 1", self.test2_user, applicable_for="Test Blog Post"
		)
		# should be applicable only while accessing User
		add_user_permission("Test Blogger", "_Test Blogger 2", self.test2_user, applicable_for="User")

		posts = frappe.get_all("Test Blog Post", fields=["name", "blogger"])

		# Get all posts for admin
		self.assertEqual(len(posts), 4)

		frappe.set_user("test2@example.com")

		posts = frappe.get_list("Test Blog Post", fields=["name", "blogger"])

		# Should get only posts with allowed blogger via user permission
		# only '_Test Blogger', '_Test Blogger 1' are allowed in Blog Post
		self.assertEqual(len(posts), 3)

		for post in posts:
			self.assertIn(
				post.blogger,
				["_Test Blogger", "_Test Blogger 1"],
				f"A post from {post.blogger} is not expected.",
			)

	def test_if_owner_permission_overrides_properly(self):
		# check if user is not granted access if the user is not the owner of the doc
		# Blogger has only read access on the blog post unless he is the owner of the blog
		update("Test Blog Post", "Blogger", 0, "if_owner", 1)
		update("Test Blog Post", "Blogger", 0, "read", 1, 1)
		update("Test Blog Post", "Blogger", 0, "write", 1, 1)
		update("Test Blog Post", "Blogger", 0, "delete", 1, 1)

		# currently test2 user has not created any document
		# still he should be able to do get_list query which should
		# not raise permission error but simply return empty list
		frappe.set_user("test2@example.com")
		self.assertEqual(frappe.get_list("Test Blog Post"), [])

		frappe.set_user("Administrator")

		# creates a custom docperm with just read access
		# now any user can read any blog post (but other rights are limited to the blog post owner)
		add_permission("Test Blog Post", "Blogger")
		frappe.clear_cache(doctype="Test Blog Post")

		frappe.delete_doc("Test Blog Post", "_Test Blog Post Title")

		frappe.set_user("test1@example.com")

		doc = frappe.get_doc(
			{
				"doctype": "Test Blog Post",
				"blog_category": "_Test Blog Category",
				"blogger": "_Test Blogger 1",
				"title": "_Test Blog Post Title",
				"content": "_Test Blog Post Content",
			}
		)

		doc.insert()

		frappe.set_user("test2@example.com")
		doc = frappe.get_doc(doc.doctype, doc.name)

		self.assertTrue(doc.has_permission("read"))
		self.assertFalse(doc.has_permission("write"))
		self.assertFalse(doc.has_permission("delete"))

		# check if owner of the doc has the access that is available only for the owner of the doc
		frappe.set_user("test1@example.com")
		doc = frappe.get_doc(doc.doctype, doc.name)

		self.assertTrue(doc.has_permission("read"))
		self.assertTrue(doc.has_permission("write"))
		self.assertTrue(doc.has_permission("delete"))

		# delete the created doc
		frappe.delete_doc("Test Blog Post", "_Test Blog Post Title")

	def test_if_owner_permission_on_getdoc(self):
		update("Test Blog Post", "Blogger", 0, "if_owner", 1)
		update("Test Blog Post", "Blogger", 0, "read", 1)
		update("Test Blog Post", "Blogger", 0, "write", 1)
		update("Test Blog Post", "Blogger", 0, "delete", 1)
		frappe.clear_cache(doctype="Test Blog Post")

		frappe.set_user("test1@example.com")

		doc = frappe.get_doc(
			{
				"doctype": "Test Blog Post",
				"blog_category": "_Test Blog Category",
				"blogger": "_Test Blogger 1",
				"title": "_Test Blog Post Title New",
				"content": "_Test Blog Post Content",
			}
		)

		doc.insert()
		self.addCleanup(frappe.db.delete, "Test Blog Post", {"name": doc.name})

		getdoc("Test Blog Post", doc.name)
		doclist = [d.name for d in frappe.response.docs]
		self.assertTrue(doc.name in doclist)

		frappe.set_user("test2@example.com")
		self.assertRaises(frappe.PermissionError, getdoc, "Test Blog Post", doc.name)

	def test_if_owner_permission_on_get_list(self):
		doc = frappe.get_doc(
			{
				"doctype": "Test Blog Post",
				"blog_category": "_Test Blog Category",
				"blogger": "_Test Blogger 1",
				"title": "_Test If Owner Permissions on Get List",
				"content": "_Test Blog Post Content",
			}
		)

		doc.insert()
		self.addCleanup(frappe.delete_doc, doc.doctype, doc.name, delete_permanently=True)

		update("Test Blog Post", "Blogger", 0, "if_owner", 1)
		update("Test Blog Post", "Blogger", 0, "read", 1)
		user = frappe.get_doc("User", self.test2_user)
		user.add_roles("Website Manager")
		frappe.clear_cache(doctype="Test Blog Post")

		frappe.set_user("test2@example.com")
		self.assertIn(doc.name, frappe.get_list("Test Blog Post", pluck="name"))

		# Become system manager to remove role
		frappe.set_user("test1@example.com")
		user.remove_roles("Website Manager")
		frappe.clear_cache(doctype="Test Blog Post")

		frappe.set_user("test2@example.com")
		self.assertNotIn(doc.name, frappe.get_list("Test Blog Post", pluck="name"))

	def test_if_owner_permission_on_delete(self):
		update("Test Blog Post", "Blogger", 0, "if_owner", 1)
		update("Test Blog Post", "Blogger", 0, "read", 1, 1)
		update("Test Blog Post", "Blogger", 0, "write", 1, 1)
		update("Test Blog Post", "Blogger", 0, "delete", 1, 1)

		# Remove delete perm
		update("Test Blog Post", "Website Manager", 0, "delete", 0)

		frappe.clear_cache(doctype="Test Blog Post")

		with self.set_user("test2@example.com"):
			doc = frappe.get_doc(
				{
					"doctype": "Test Blog Post",
					"blog_category": "_Test Blog Category",
					"blogger": "_Test Blogger 1",
					"title": "_Test Blog Post Title New 1",
					"content": "_Test Blog Post Content",
				}
			)

			doc.insert()

			getdoc("Test Blog Post", doc.name)
			doclist = [d.name for d in frappe.response.docs]
			self.assertTrue(doc.name in doclist)

		with self.set_user("testperm@example.com"):
			# Website Manager able to read
			getdoc("Test Blog Post", doc.name)
			doclist = [d.name for d in frappe.response.docs]
			self.assertTrue(doc.name in doclist)

			# Website Manager should not be able to delete
			self.assertRaises(frappe.PermissionError, frappe.delete_doc, "Test Blog Post", doc.name)

		with self.set_user("test2@example.com"):
			frappe.delete_doc("Test Blog Post", "_Test Blog Post Title New 1")

		update("Test Blog Post", "Website Manager", 0, "delete", 1, 1)

	def test_child_permissions(self):
		frappe.set_user("test3@example.com")
		self.assertIsInstance(frappe.get_list("DefaultValue", parent_doctype="User", limit=1), list)

		# frappe.get_list
		self.assertRaises(frappe.PermissionError, frappe.get_list, "DefaultValue")
		self.assertRaises(frappe.PermissionError, frappe.get_list, "DefaultValue", parent_doctype="ToDo")
		self.assertRaises(
			frappe.PermissionError, frappe.get_list, "DefaultValue", parent_doctype="DefaultValue"
		)

		# frappe.get_doc
		user = frappe.get_doc("User", frappe.session.user)
		doc = user.append("defaults")
		doc.check_permission()

		# false due to missing parentfield
		doc = user.append("roles")
		doc.parentfield = None
		self.assertRaises(frappe.PermissionError, doc.check_permission)

		# false due to invalid parentfield
		doc = user.append("roles")
		doc.parentfield = "first_name"
		self.assertRaises(frappe.PermissionError, doc.check_permission)

		# false by permlevel
		doc = user.append("roles")
		self.assertRaises(frappe.PermissionError, doc.check_permission)

		# false by user permission
		user = frappe.get_doc("User", "Administrator")
		doc = user.append("defaults")
		self.assertRaises(frappe.PermissionError, doc.check_permission)

	def test_child_permission_error_reports_parent_doctype(self):
		with self.set_user("Administrator"):
			child_doctype = new_doctype(istable=1).insert().name
			parent_doctype = (
				new_doctype(
					fields=[
						{
							"label": "Rows",
							"fieldname": "rows",
							"fieldtype": "Table",
							"options": child_doctype,
							"permlevel": 1,
						}
					],
					permissions=[{"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1}],
				)
				.insert()
				.name
			)
			parent = frappe.new_doc(parent_doctype)
			parent.append("rows", {})
			parent.insert()

		row = parent.rows[0]

		# no access to the parent doctype at all
		with self.set_user("test@example.com"):
			frappe.local.message_log = []
			self.assertRaises(frappe.PermissionError, row.check_permission, "delete")

			self.assertIn(parent_doctype, frappe.local.message_log[-1]["message"])
			self.assertIn(parent_doctype, frappe.flags.error_message)

		# access to the parent doctype, denied on the table's permlevel
		with self.set_user("test1@example.com"):
			self.assertRaises(frappe.PermissionError, row.check_permission, "delete")

			self.assertIn(parent_doctype, frappe.flags.error_message)
			self.assertIn(parent.name, frappe.flags.error_message)
			self.assertNotIn(child_doctype, frappe.flags.error_message)
			self.assertNotIn(row.name, frappe.flags.error_message)

	def test_high_permlevel_child_fields_reset_on_insert(self):
		with self.set_user("Administrator"):
			child_doctype = (
				new_doctype(
					istable=1,
					fields=[
						{
							"label": "Secret",
							"fieldname": "secret",
							"fieldtype": "Data",
							"permlevel": 1,
							"default": "default",
						}
					],
				)
				.insert()
				.name
			)
			parent_doctype = (
				new_doctype(
					fields=[
						{"label": "Rows", "fieldname": "rows", "fieldtype": "Table", "options": child_doctype}
					],
					permissions=[
						{"role": "Blogger", "read": 1, "write": 1, "create": 1},
						{"role": "Website Manager", "read": 1, "write": 1, "create": 1},
						{"role": "Website Manager", "read": 1, "write": 1, "permlevel": 1},
					],
				)
				.insert()
				.name
			)

		def insert_as(user):
			with self.set_user(user):
				doc = frappe.new_doc(parent_doctype)
				doc.append("rows", {"secret": "set by user"})
				doc.append("rows", {"name": frappe.generate_hash(length=10), "secret": "set by user"})
				return [row.secret for row in doc.insert().rows]

		self.assertEqual(insert_as("test2@example.com"), ["default", "default"])
		self.assertEqual(insert_as("testperm@example.com"), ["set by user", "set by user"])

	def test_select_user(self):
		"""If test3@example.com is restricted by a User Permission to see only
		users linked to a certain doctype (in this case: Gender "Female"), he
		should not be able to query other users (Gender "Male").
		"""
		# ensure required genders exist
		for gender in ("Male", "Female"):
			if frappe.db.exists("Gender", gender):
				continue

			frappe.get_doc({"doctype": "Gender", "gender": gender}).insert()

		# asssign gender to test users
		frappe.db.set_value("User", self.test1_user, "gender", "Male")
		frappe.db.set_value("User", self.test2_user, "gender", "Female")
		frappe.db.set_value("User", self.test3_user, "gender", "Female")

		# restrict test3@example.com to see only female users
		add_user_permission("Gender", "Female", self.test3_user)

		# become user test3@example.com and see what users he can query
		frappe.set_user("test3@example.com")
		users = frappe.get_list("User", pluck="name")

		self.assertNotIn(self.test1_user, users)
		self.assertIn(self.test2_user, users)
		self.assertIn(self.test3_user, users)

	def test_automatic_permissions(self):
		def assertHasRole(*roles: str | tuple[str, ...]):
			for role in roles:
				self.assertIn(role, frappe.get_roles())

		frappe.set_user("Administrator")
		assertHasRole(*AUTOMATIC_ROLES)

		frappe.set_user("Guest")
		assertHasRole(GUEST_ROLE)

		website_user = frappe.db.get_value(
			"User",
			{"user_type": "Website User", "enabled": 1, "name": ("not in", AUTOMATIC_ROLES)},
		)
		frappe.set_user(website_user)
		assertHasRole(GUEST_ROLE, ALL_USER_ROLE)

		system_user = frappe.db.get_value(
			"User",
			{"user_type": "System User", "enabled": 1, "name": ("not in", AUTOMATIC_ROLES)},
		)
		frappe.set_user(system_user)
		assertHasRole(GUEST_ROLE, ALL_USER_ROLE, SYSTEM_USER_ROLE)

	def test_get_doctypes_with_read(self):
		with self.set_user("Administrator"):
			doctype = new_doctype(permissions=[{"select": 1, "role": "_Test Role", "read": 0}]).insert().name

		with self.set_user("test@example.com"):
			self.assertNotIn(doctype, get_doctypes_with_read())

	def test_overrides_work_as_expected(self):
		"""custom docperms should completely override standard ones"""
		standard_role = "Desk User"
		custom_role = frappe.new_doc("Role", role_name=frappe.generate_hash()).insert().name
		self.addCleanup(delete_committed_docs, "Role", custom_role)
		with self.set_user("Administrator"):
			doctype = new_doctype(permissions=[{"role": standard_role, "read": 1}]).insert().name

		with self.set_user("test@example.com"):
			self.assertIn(doctype, get_doctypes_with_read())

		with self.set_user("Administrator"):
			# Allow perm to some other role and remove standard role
			add(doctype, custom_role, 0)
			remove(doctype, standard_role, 0)

		with self.set_user("test@example.com"):
			# No one has this role, so user shouldn't have permission.
			self.assertNotIn(doctype, get_doctypes_with_read())

	def test_permission_manager_omits_not_allowed_doctypes(self):
		options = get_roles_and_doctypes()
		doctypes = [row["value"] for row in options["doctypes"]]
		for doctype in options["not_allowed_doctypes"]:
			self.assertNotIn(doctype, doctypes)
