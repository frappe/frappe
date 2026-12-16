# Copyright (c) 2020, Frappe Technologies and Contributors
# License: MIT. See LICENSE
import frappe
from frappe.core.doctype.user.test_user import test_user
from frappe.core.doctype.user.user import get_modules_blocked_by_profiles
from frappe.permissions import add_user_permission
from frappe.tests import IntegrationTestCase
from frappe.utils import get_user_by_email


class TestModuleProfile(IntegrationTestCase):
	def setUp(self):
		frappe.delete_doc_if_exists("Module Profile", "_Test Module Profile", force=1)
		frappe.delete_doc_if_exists("Module Profile", "_Test Module Profile 2", force=1)
		for email in ("test-module-user1@example.com", "test-module-user2@example.com"):
			if user := get_user_by_email(email):
				frappe.delete_doc("User", user, force=1)

	def test_make_new_module_profile(self):
		frappe.get_doc(
			{
				"doctype": "Module Profile",
				"module_profile_name": "_Test Module Profile",
				"block_modules": [{"module": "Core"}],
			}
		).insert()

		new_user = frappe.get_doc(
			{"doctype": "User", "email": "test-module-user1@example.com", "first_name": "Test User"}
		).insert()

		new_user.module_profile = "_Test Module Profile"
		new_user.save()

		self.assertEqual(new_user.block_modules[0].module, "Core")

	def test_deprecated_module_profile_field_requires_permlevel_access(self):
		frappe.get_doc(
			doctype="Module Profile",
			module_profile_name="_Test Module Profile",
			block_modules=[{"module": "Core"}],
		).insert()

		with test_user(roles=["Desk User"]) as user, self.set_user(user.name):
			doc = frappe.get_doc("User", user.name)
			doc.module_profile = "_Test Module Profile"
			doc.save()

			self.assertIsNone(doc.module_profile)
			self.assertEqual(doc.module_profiles, [])
			self.assertEqual(doc.block_modules, [])

	def test_multiple_block_modules(self):
		"""Assign multiple blocked modules from profile to user"""
		module_profile = frappe.get_doc(
			{
				"doctype": "Module Profile",
				"module_profile_name": "_Test Module Profile",
				"block_modules": [{"module": "Core"}, {"module": "Desk"}, {"module": "Website"}],
			}
		).insert()

		user = frappe.get_doc(
			{"doctype": "User", "email": "test-module-user1@example.com", "first_name": "Test User"}
		).insert()

		user.module_profile = module_profile.name
		user.save()

		self.assertSetEqual({bm.module for bm in user.block_modules}, {"Core", "Desk", "Website"})

	def test_update_module_profile_propagates_to_users(self):
		"""Updating block_modules in profile should update linked users"""
		module_profile = frappe.get_doc(
			{
				"doctype": "Module Profile",
				"module_profile_name": "_Test Module Profile",
				"block_modules": [{"module": "Core"}],
			}
		).insert()

		user = frappe.get_doc(
			{"doctype": "User", "email": "test-module-user1@example.com", "first_name": "Test User"}
		).insert()

		user.module_profile = module_profile.name
		user.save()

		self.assertEqual({bm.module for bm in user.block_modules}, {"Core"})

		module_profile.append("block_modules", {"module": "Integrations"})
		module_profile.save()

		user.reload()
		self.assertSetEqual({bm.module for bm in user.block_modules}, {"Core", "Integrations"})

	def test_clear_block_modules(self):
		"""Clearing block_modules in profile should also clear them for users"""
		module_profile = frappe.get_doc(
			{
				"doctype": "Module Profile",
				"module_profile_name": "_Test Module Profile",
				"block_modules": [{"module": "Core"}],
			}
		).insert()

		user = frappe.get_doc(
			{"doctype": "User", "email": "test-module-user1@example.com", "first_name": "Test User"}
		).insert()

		user.module_profile = module_profile.name
		user.save()
		self.assertTrue(user.block_modules)

		module_profile.block_modules = []
		module_profile.save()

		user.reload()
		self.assertEqual(user.block_modules, [])

	def test_multiple_users_same_profile(self):
		"""Updates should propagate to all users linked to the same profile"""
		module_profile = frappe.get_doc(
			{
				"doctype": "Module Profile",
				"module_profile_name": "_Test Module Profile",
				"block_modules": [{"module": "Core"}],
			}
		).insert()

		user1 = frappe.get_doc(
			{"doctype": "User", "email": "test-module-user1@example.com", "first_name": "User One"}
		).insert()
		user2 = frappe.get_doc(
			{"doctype": "User", "email": "test-module-user2@example.com", "first_name": "User Two"}
		).insert()

		for u in (user1, user2):
			u.module_profile = module_profile.name
			u.save()

		module_profile.append("block_modules", {"module": "Integrations"})
		module_profile.save()

		user1.reload()
		user2.reload()
		self.assertEqual([bm.module for bm in user1.block_modules], ["Core", "Integrations"])
		self.assertEqual([bm.module for bm in user2.block_modules], ["Core", "Integrations"])

	def test_switch_user_module_profile(self):
		"""Switching user to a different profile updates their block_modules"""
		profile1 = frappe.get_doc(
			{
				"doctype": "Module Profile",
				"module_profile_name": "_Test Module Profile",
				"block_modules": [{"module": "Core"}],
			}
		).insert()
		profile2 = frappe.get_doc(
			{
				"doctype": "Module Profile",
				"module_profile_name": "_Test Module Profile 2",
				"block_modules": [{"module": "Website"}],
			}
		).insert()

		user = frappe.get_doc(
			{"doctype": "User", "email": "test-module-user1@example.com", "first_name": "Test User"}
		).insert()

		user.module_profile = profile1.name
		user.save()
		self.assertEqual([bm.module for bm in user.block_modules], ["Core"])

		user.module_profile = profile2.name
		user.save()
		self.assertEqual([bm.module for bm in user.block_modules], ["Website"])

	def test_onload_lists_custom_modules(self):
		"""A custom module with no app can still be blocked from the profile form"""
		from frappe.desk.form.load import getdoc

		module = frappe.get_doc(
			{"doctype": "Module Def", "module_name": "_Test Site Module", "custom": 1}
		).insert(ignore_if_duplicate=True)
		self.assertFalse(module.app_name)
		profile = frappe.get_doc(
			{"doctype": "Module Profile", "module_profile_name": "_Test Module Profile"}
		).insert()
		frappe.get_doc(
			{
				"doctype": "User",
				"email": "test-module-user1@example.com",
				"first_name": "Test User",
				"roles": [{"role": "System Manager"}],
			}
		).insert()

		with self.set_user("test-module-user1@example.com"):
			frappe.response.docs = []
			getdoc("Module Profile", profile.name)
			all_modules = frappe.response.docs[0].get("__onload").get("all_modules")

		self.assertIn("_Test Site Module", all_modules)
		self.assertIn("Core", all_modules)

	def test_onload_hides_modules_from_read_only_user(self):
		"""A user who can only read the profile gets no module list and no permission message"""
		from frappe.desk.form.load import getdoc

		profile = frappe.get_doc(
			{"doctype": "Module Profile", "module_profile_name": "_Test Module Profile"}
		).insert()
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "test-module-user1@example.com",
				"first_name": "Test User",
				"roles": [{"role": "_Test Role 2"}],
			}
		).insert()
		frappe.share.add("Module Profile", profile.name, user.name, read=1)

		with self.set_user("test-module-user1@example.com"):
			frappe.clear_messages()
			frappe.response.docs = []
			getdoc("Module Profile", profile.name)
			self.assertNotIn("all_modules", frappe.response.docs[0].get("__onload"))
			self.assertFalse(frappe.message_log)

	def test_multiple_module_profiles_block_only_common_modules(self):
		"""A module stays blocked only when every selected profile blocks it"""
		frappe.get_doc(
			doctype="Module Profile",
			module_profile_name="_Test Module Profile",
			block_modules=[{"module": "Core"}, {"module": "Desk"}],
		).insert()
		frappe.get_doc(
			doctype="Module Profile",
			module_profile_name="_Test Module Profile 2",
			block_modules=[{"module": "Desk"}, {"module": "Website"}],
		).insert()

		user = frappe.get_doc(
			doctype="User",
			email="test-module-user1@example.com",
			first_name="Test User",
			module_profiles=[
				{"module_profile": "_Test Module Profile"},
				{"module_profile": "_Test Module Profile 2"},
			],
		).insert()

		self.assertEqual([bm.module for bm in user.block_modules], ["Desk"])
		self.assertEqual(user.module_profile, "_Test Module Profile")

		user.module_profiles = user.module_profiles[1:]
		user.save()
		self.assertEqual([bm.module for bm in user.block_modules], ["Desk", "Website"])
		self.assertEqual(user.module_profile, "_Test Module Profile 2")

	def test_update_reaches_users_of_profile_without_blocked_modules(self):
		module_profile = frappe.get_doc(
			doctype="Module Profile", module_profile_name="_Test Module Profile"
		).insert()
		user = frappe.get_doc(
			doctype="User",
			email="test-module-user1@example.com",
			first_name="Test User",
			module_profiles=[{"module_profile": module_profile.name}],
		).insert()
		self.assertEqual(user.block_modules, [])

		module_profile.append("block_modules", {"module": "Core"})
		module_profile.save()

		user.reload()
		self.assertEqual([bm.module for bm in user.block_modules], ["Core"])

	def test_deprecated_module_profile_field(self):
		"""Setting the old field replaces the profiles, clearing it removes them and keeps manual modules"""
		for name, module in (("_Test Module Profile", "Core"), ("_Test Module Profile 2", "Website")):
			frappe.get_doc(
				doctype="Module Profile", module_profile_name=name, block_modules=[{"module": module}]
			).insert()

		user = frappe.get_doc(
			doctype="User",
			email="test-module-user1@example.com",
			first_name="Test User",
			module_profiles=[
				{"module_profile": "_Test Module Profile"},
				{"module_profile": "_Test Module Profile 2"},
			],
		).insert()

		user.module_profile = "_Test Module Profile 2"
		user.save()
		self.assertEqual([p.module_profile for p in user.module_profiles], ["_Test Module Profile 2"])
		self.assertEqual([bm.module for bm in user.block_modules], ["Website"])

		user.module_profile = None
		user.set("block_modules", [{"module": "Desk"}])
		user.save()
		self.assertEqual(user.module_profiles, [])
		self.assertEqual([bm.module for bm in user.block_modules], ["Desk"])

	def test_get_modules_blocked_by_profiles(self):
		self.make_two_profiles()

		self.assertEqual(
			get_modules_blocked_by_profiles('["_Test Module Profile", "_Test Module Profile 2"]'), ["Desk"]
		)
		self.assertEqual(get_modules_blocked_by_profiles(["_Test Module Profile"]), ["Core", "Desk"])
		self.assertRaises(frappe.ValidationError, get_modules_blocked_by_profiles, "[]")

	def test_get_modules_blocked_by_profiles_requires_read_permission(self):
		self.make_two_profiles()
		profiles = ["_Test Module Profile"]

		with test_user(roles=["Desk User"]) as user:
			frappe.db.set_value("Module Profile", "_Test Module Profile", "owner", user.name)
			add_user_permission("Module Profile", "_Test Module Profile", user.name)
			with self.set_user(user.name):
				self.assertRaises(frappe.PermissionError, get_modules_blocked_by_profiles, profiles)

		with self.set_user("Guest"):
			self.assertRaises(frappe.PermissionError, get_modules_blocked_by_profiles, profiles)

	def test_get_modules_blocked_by_profiles_checks_each_profile(self):
		self.make_two_profiles()

		with test_user(roles=["Desk User"]) as user:
			frappe.share.add("Module Profile", "_Test Module Profile", user.name, read=1)
			with self.set_user(user.name):
				self.assertEqual(get_modules_blocked_by_profiles(["_Test Module Profile"]), ["Core", "Desk"])
				self.assertRaises(
					frappe.PermissionError,
					get_modules_blocked_by_profiles,
					["_Test Module Profile", "_Test Module Profile 2"],
				)

	def make_two_profiles(self):
		frappe.get_doc(
			doctype="Module Profile",
			module_profile_name="_Test Module Profile",
			block_modules=[{"module": "Core"}, {"module": "Desk"}],
		).insert()
		frappe.get_doc(
			doctype="Module Profile",
			module_profile_name="_Test Module Profile 2",
			block_modules=[{"module": "Desk"}, {"module": "Website"}],
		).insert()
