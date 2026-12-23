import json
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe import online_migrate
from frappe.online_migrate import (
	OnlineMigration,
	RequiresMaintenance,
	SiteBusy,
	compare_doctype,
	is_online_patch,
)
from frappe.tests import IntegrationTestCase, UnitTestCase

TABLE = "tabOnline Migrate Test"


def make_doctype(*fields: dict, **values) -> dict:
	return {"doctype": "DocType", "name": "Thing", "engine": "InnoDB", "fields": list(fields), **values}


def make_field(fieldname: str, fieldtype: str = "Data", **values) -> dict:
	return {"doctype": "DocField", "fieldname": fieldname, "fieldtype": fieldtype, **values}


class TestCompareDocType(IntegrationTestCase):
	"""What may go out while the old release serves, and what may not."""

	def compare(self, old: list[dict], new: list[dict]):
		return compare_doctype(make_doctype(*old), make_doctype(*new))

	def test_a_new_optional_field_goes_out_before_the_switch(self):
		change = self.compare([make_field("a")], [make_field("a"), make_field("b", "Int")])

		self.assertEqual([df["fieldname"] for df in change.new_fields], ["b"])
		self.assertEqual((change.refusals, change.contracts), ([], []))

	def test_what_would_reject_an_old_write_waits_for_finish(self):
		old = [make_field("a"), make_field("gone")]
		new = [make_field("a", reqd=1), make_field("b", reqd=1)]

		change = self.compare(old, new)

		self.assertEqual(change.refusals, [])
		self.assertEqual(change.contracts, ["a: reqd changed", "b is new and mandatory", "gone removed"])

	def test_a_new_option_goes_out_early_and_a_removed_one_waits(self):
		old = [make_field("status", "Select", options="Open\nHeld")]
		new = [make_field("status", "Select", options="Open\nClosed")]

		change = self.compare(old, new)

		self.assertEqual(change.widened_options, {"status": "Open\nHeld\nClosed"})
		self.assertEqual(change.contracts, ["status: options changed"])

	def test_changes_old_code_cannot_live_with_are_refused(self):
		for label, old, new in (
			("column type", make_field("a", "Data"), make_field("a", "Int")),
			("to a table", make_field("a", "Data"), make_field("a", "Table", options="Child")),
			("unique", make_field("a"), make_field("a", unique=1)),
			("not nullable", make_field("a"), make_field("a", not_nullable=1)),
		):
			with self.subTest(label):
				self.assertTrue(self.compare([old], [new]).refusals)

	def test_a_structural_change_is_refused(self):
		for key in ("istable", "issingle", "is_virtual", "is_submittable"):
			with self.subTest(key):
				change = compare_doctype(make_doctype(), make_doctype(**{key: 1}))
				self.assertEqual(change.refusals, [f"{key} changed"])

	def test_a_default_left_out_of_the_file_is_no_change(self):
		change = self.compare([make_field("a", reqd=0, hidden=0, description="")], [make_field("a")])

		self.assertEqual((change.refusals, change.contracts, change.new_fields), ([], [], []))


class TestPatchDeclaration(UnitTestCase):
	def test_only_a_patch_that_says_so_is_online(self):
		with patch.object(online_migrate, "_get_patch_module", return_value=SimpleNamespace(ONLINE=True)):
			self.assertTrue(is_online_patch("app.patches.safe"))
			self.assertFalse(is_online_patch("execute:frappe.db.commit()"))
			self.assertFalse(is_online_patch("finally:app.patches.safe"))
		with patch.object(online_migrate, "_get_patch_module", return_value=SimpleNamespace()):
			self.assertFalse(is_online_patch("app.patches.unknown"))


class TestAlter(IntegrationTestCase):
	"""DDL against a real table that another connection uses."""

	def setUp(self):
		if frappe.db.db_type != "mariadb":
			self.skipTest("MariaDB only")
		frappe.db.sql_ddl(f"CREATE OR REPLACE TABLE `{TABLE}` (name INT PRIMARY KEY, a VARCHAR(140))")
		self.addCleanup(frappe.db.sql_ddl, f"DROP TABLE IF EXISTS `{TABLE}`")
		timeout = frappe.db.sql("SELECT @@lock_wait_timeout")[0][0]
		self.addCleanup(frappe.db.sql, "SET SESSION lock_wait_timeout = %s", timeout)
		self.enterContext(patch.object(frappe.db, "_ddl_retry_seconds", 0))
		frappe.db.yield_ddl_to_transactions(0.3)

	def get_columns(self) -> list[str]:
		return [row[0] for row in frappe.db.sql(f"SHOW COLUMNS FROM `{TABLE}`")]

	def test_an_instant_column_is_added(self):
		OnlineMigration._alter(TABLE, ["ADD COLUMN b INT"], "INSTANT")

		self.assertEqual(self.get_columns(), ["name", "a", "b"])

	def test_a_table_in_use_makes_the_site_busy_instead_of_blocking(self):
		with self.secondary_connection():
			frappe.db.begin()
			frappe.db.sql(f"SELECT * FROM `{TABLE}`")
		try:
			self.assertRaises(SiteBusy, OnlineMigration._alter, TABLE, ["ADD COLUMN b INT"], "INSTANT")
		finally:
			with self.secondary_connection():
				frappe.db.rollback()

		OnlineMigration._alter(TABLE, ["ADD COLUMN b INT"], "INSTANT")
		self.assertIn("b", self.get_columns())

	def test_an_index_added_by_an_app_does_not_kill_a_users_transaction(self):
		frappe.db.sql_ddl(f"INSERT INTO `{TABLE}` VALUES (1, 'before')")
		with self.secondary_connection():
			frappe.db.begin()
			frappe.db.sql(f"SELECT * FROM `{TABLE}`")
			user = frappe.local.db

		def write_and_commit(_seconds):
			user.sql(f"UPDATE `{TABLE}` SET a = 'after'")
			user.commit()

		with patch("frappe.database.mariadb.database.time.sleep", side_effect=write_and_commit) as sleep:
			frappe.db.sql_ddl(f"ALTER TABLE `{TABLE}` ADD INDEX a_index (a)")

		sleep.assert_called_once()
		self.assertEqual(frappe.db.sql(f"SELECT a FROM `{TABLE}`")[0][0], "after")
		self.assertTrue(frappe.db.has_index(TABLE, "a_index"))

	def test_a_change_that_rebuilds_the_table_is_refused(self):
		with self.assertRaises(RequiresMaintenance):
			OnlineMigration._alter(TABLE, ["MODIFY a INT"], "INSTANT")


class TestPlan(IntegrationTestCase):
	def test_an_app_with_migrate_hooks_must_declare_its_expansion(self):
		with patch.object(frappe, "get_hooks", return_value={"after_migrate": ["app.after_migrate"]}):
			self.assertIn("online_expand", OnlineMigration._get_hook_refusal("app"))
		with patch.object(
			frappe, "get_hooks", return_value={"after_migrate": ["app.after_migrate"], "online_expand": []}
		):
			self.assertIsNone(OnlineMigration._get_hook_refusal("app"))

	def test_a_migrated_site_has_nothing_to_refuse(self):
		self.assertEqual(json.dumps(OnlineMigration().plan()), "[]")
