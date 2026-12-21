# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import gzip
import json
from pathlib import Path

import frappe
from frappe.integrations.doctype.oauth_signing_key.oauth_signing_key import (
	PRIVATE_KEY_TABLE,
	get_or_create_signing_key,
)
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import delete_committed_docs
from frappe.utils.backups import new_backup


class TestOAuthSigningKey(IntegrationTestCase):
	def test_key_pair_cannot_be_supplied_or_changed(self):
		self.assertFalse(frappe.has_permission("OAuth Signing Key", "create", user="test1@example.com"))

		own_key = json.dumps({"kid": "own-key", "kty": "EC"})
		key = frappe.new_doc("OAuth Signing Key", public_key=own_key).insert()
		self.assertNotEqual(key.name, "own-key")
		self.assertEqual(json.loads(key.public_key)["kid"], key.name)

		key.public_key = own_key
		self.assertRaises(frappe.CannotChangeConstantError, key.save)

	def test_unreadable_private_key_is_replaced(self):
		kid, _private_key = get_or_create_signing_key()
		self.assertEqual(get_or_create_signing_key()[0], kid)

		frappe.db.set_value(
			PRIVATE_KEY_TABLE, {"name": kid}, "private_key", "not decryptable", update_modified=False
		)

		new_kid, _private_key = get_or_create_signing_key()
		self.assertNotEqual(new_kid, kid)
		self.assertTrue(frappe.db.exists("OAuth Signing Key", kid))
		self.assertFalse(frappe.db.exists(PRIVATE_KEY_TABLE, {"name": kid}))

	def test_deleting_a_key_deletes_its_private_key(self):
		kid, _private_key = get_or_create_signing_key()
		frappe.delete_doc("OAuth Signing Key", kid)
		self.assertFalse(frappe.db.exists(PRIVATE_KEY_TABLE, {"name": kid}))

	def test_backup_leaves_out_private_key(self):
		key = frappe.new_doc("OAuth Signing Key").insert()
		# the dump tools read committed data over their own connection
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		self.addCleanup(delete_committed_docs, "OAuth Signing Key", key.name)
		encrypted = frappe.db.get_value(PRIVATE_KEY_TABLE, {"name": key.name}, "private_key", order_by=None)

		self.assert_not_in_backups(encrypted, public_key_name=key.name)

	def test_backup_leaves_out_deleted_private_key(self):
		key = frappe.new_doc("OAuth Signing Key").insert()
		encrypted = frappe.db.get_value(PRIVATE_KEY_TABLE, {"name": key.name}, "private_key", order_by=None)
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		delete_committed_docs("OAuth Signing Key", key.name)
		self.assertFalse(frappe.db.count(PRIVATE_KEY_TABLE))

		self.assert_not_in_backups(encrypted)

	def test_partial_backup_cannot_include_private_keys(self):
		self.assertRaises(
			frappe.ValidationError,
			new_backup,
			ignore_files=True,
			force=True,
			include_doctypes=PRIVATE_KEY_TABLE,
		)

	def assert_not_in_backups(self, encrypted, public_key_name=None):
		dump_formats = [False]
		if frappe.db.db_type == "sqlite":
			dump_formats.append(True)
		for for_mariadb in dump_formats:
			with self.subTest(for_mariadb=for_mariadb):
				backup = new_backup(ignore_files=True, force=True, for_mariadb=for_mariadb)
				self.addCleanup(Path(backup.backup_path_db).unlink, missing_ok=True)
				self.addCleanup(Path(backup.backup_path_conf).unlink, missing_ok=True)

				self.assertNotIn("-partial-", backup.backup_path_db)
				with gzip.open(backup.backup_path_db) as dump:
					content = dump.read()
				if public_key_name:
					self.assertTrue(public_key_name.encode() in content, "public key missing from the backup")
				self.assertFalse(encrypted.encode() in content, "private key found in the backup")
