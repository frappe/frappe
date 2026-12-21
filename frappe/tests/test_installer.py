# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import copy
import json
import os
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.defaults import _clear_cache
from frappe.installer import add_module_defs, install_app, remove_from_installed_apps
from frappe.model.sync import sync_for
from frappe.tests import IntegrationTestCase

FAKE_APP = "abc_test_install_app"
FAKE_PATCHES = [
	"abc_test_install_app.patches.v1_0.fake_patch_one",
	"abc_test_install_app.patches.v1_0.fake_patch_two",
]

install_hook_calls = []


class AfterInstallFailure(Exception):
	pass


def record_after_install():
	install_hook_calls.append("after_install_ok")


def fail_after_install():
	install_hook_calls.append("after_install_failing")
	raise AfterInstallFailure("after_install failed")


@contextmanager
def install_fake_app(after_install: str):
	from frappe.modules.patch_handler import get_patches_from_app as real_get_patches_from_app

	real_get_hooks = frappe.get_hooks
	real_get_all_apps = frappe.get_all_apps

	def fake_get_hooks(hook=None, default="_KEEP_DEFAULT_LIST", app_name=None):
		if app_name == FAKE_APP:
			return frappe._dict({"after_install": [after_install]})
		return real_get_hooks(hook, default, app_name)

	def fake_get_patches_from_app(app, patch_type=None):
		if app == FAKE_APP:
			return FAKE_PATCHES
		return real_get_patches_from_app(app, patch_type)

	with (
		patch.object(frappe, "get_hooks", fake_get_hooks),
		patch.object(frappe, "get_all_apps", lambda *a, **kw: [*real_get_all_apps(*a, **kw), FAKE_APP]),
		patch.object(frappe, "setup_module_map"),
		patch("frappe.model.sync.sync_for"),
		patch("frappe.installer.add_module_defs"),
		patch("frappe.installer.sync_dashboards"),
		patch("frappe.core.doctype.scheduled_job_type.scheduled_job_type.sync_jobs"),
		patch("frappe.utils.fixtures.sync_fixtures"),
		patch("frappe.modules.utils.sync_customizations"),
		patch("frappe.modules.patch_handler.get_patches_from_app", fake_get_patches_from_app),
	):
		yield


class TestInstallAppOrdering(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		install_hook_calls.clear()
		frappe.set_user("Administrator")
		self.addCleanup(self.delete_fake_patch_log_rows)
		self.addCleanup(self.uninstall_fake_app)

	def uninstall_fake_app(self):
		frappe.flags.in_install = False
		remove_from_installed_apps(FAKE_APP)

	def delete_fake_patch_log_rows(self):
		frappe.db.delete("Patch Log", {"patch": ["in", FAKE_PATCHES]})
		frappe.db.commit()  # nosemgrep

	def stamped_fake_patches(self) -> set[str]:
		return set(frappe.get_all("Patch Log", filters={"patch": ["in", FAKE_PATCHES]}, pluck="patch"))

	def test_after_install_success_marks_patches_complete(self):
		with install_fake_app(after_install=f"{__name__}.record_after_install"):
			install_app(FAKE_APP)

		self.assertEqual(install_hook_calls, ["after_install_ok"])
		self.assertEqual(self.stamped_fake_patches(), set(FAKE_PATCHES))

	def test_after_install_failure_leaves_patches_incomplete(self):
		with install_fake_app(after_install=f"{__name__}.fail_after_install"):
			with self.assertRaises(AfterInstallFailure):
				install_app(FAKE_APP)

		self.assertEqual(install_hook_calls, ["after_install_failing"])
		self.assertEqual(self.stamped_fake_patches(), set())

	def test_failed_install_can_be_retried(self):
		with install_fake_app(after_install=f"{__name__}.fail_after_install"):
			with self.assertRaises(AfterInstallFailure):
				install_app(FAKE_APP)

		self.assertNotIn(FAKE_APP, frappe.get_installed_apps())

		with install_fake_app(after_install=f"{__name__}.record_after_install"):
			install_app(FAKE_APP)

		self.assertEqual(install_hook_calls, ["after_install_failing", "after_install_ok"])
		self.assertIn(FAKE_APP, frappe.get_installed_apps())
		self.assertEqual(self.stamped_fake_patches(), set(FAKE_PATCHES))

	def test_failed_forced_reinstall_keeps_the_app_installed(self):
		with install_fake_app(after_install=f"{__name__}.record_after_install"):
			install_app(FAKE_APP)

		with install_fake_app(after_install=f"{__name__}.fail_after_install"):
			with self.assertRaises(AfterInstallFailure):
				install_app(FAKE_APP, force=True)

		self.assertIn(FAKE_APP, frappe.get_installed_apps())

	def test_retry_after_patches_were_stamped_stamps_each_patch_once(self):
		with install_fake_app(after_install=f"{__name__}.record_after_install"):
			with patch("frappe.utils.fixtures.sync_fixtures", side_effect=RuntimeError):
				with self.assertRaises(RuntimeError):
					install_app(FAKE_APP)

			install_app(FAKE_APP)

		self.assertCountEqual(
			frappe.get_all("Patch Log", filters={"patch": ["in", FAKE_PATCHES]}, pluck="patch"),
			FAKE_PATCHES,
		)


class TestRemoveFromInstalledApps(IntegrationTestCase):
	def test_the_removed_apps_hooks_do_not_run(self):
		"""`clear_cache` can write the hooks back to redis before it drops the request-cached
		app list, so they still hold the removed app's. The save that follows must not run them."""
		installed = frappe.db.get_global("installed_apps")
		self.addCleanup(frappe.clear_cache)
		self.addCleanup(frappe.db.set_global, "installed_apps", installed)
		stale = copy.deepcopy(dict(frappe.get_hooks()))
		on_update = stale.setdefault("doc_events", {}).setdefault("*", {}).setdefault("on_update", [])
		on_update.append(f"{FAKE_APP}.hooks.on_update")
		frappe.db.set_global("installed_apps", json.dumps([*frappe.get_installed_apps(), FAKE_APP]))
		frappe.clear_cache()

		def clear_and_recache(parent):
			_clear_cache(parent)
			frappe.cache.set_value("app_hooks", stale)

		with patch("frappe.installer._clear_cache", clear_and_recache):
			remove_from_installed_apps(FAKE_APP)

		self.assertNotIn(FAKE_APP, frappe.get_installed_apps())


class TestAddModuleDefs(IntegrationTestCase):
	def test_skips_modules_the_app_already_has(self):
		modules = frappe.get_all("Module Def", {"app_name": "frappe", "custom": 0}, pluck="name")

		with patch("frappe.get_module_list", return_value=modules):
			add_module_defs("frappe")

		self.assertCountEqual(
			frappe.get_all("Module Def", {"app_name": "frappe", "custom": 0}, pluck="name"), modules
		)


class TestSyncOrder(IntegrationTestCase):
	def test_system_settings_child_tables_sync_before_system_settings(self):
		"""Every insert's `now()` loads System Settings with its child tables, so on a new site
		each child table must exist before System Settings does."""
		synced = []
		with (
			patch(
				"frappe.model.sync.import_file_by_path",
				side_effect=lambda path, **kwargs: synced.append(path),
			),
			patch("frappe.model.sync.update_progress_bar"),
			patch("frappe.model.sync.import_desktop_icon_fixtures"),
		):
			sync_for("frappe")

		doctypes = [os.path.basename(os.path.dirname(path)) for path in synced]
		child_tables = [
			frappe.scrub(df.options) for df in frappe.get_meta("System Settings").get_table_fields()
		]
		self.assertTrue(child_tables)
		for child_table in child_tables:
			self.assertLess(doctypes.index(child_table), doctypes.index("system_settings"), child_table)
