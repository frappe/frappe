# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import unicodedata
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from cryptography.fernet import Fernet

import frappe
from frappe.auth import LoginManager
from frappe.core.doctype.user.user import generate_keys
from frappe.patches.v17_0.hash_user_api_secrets import execute as hash_user_api_secrets
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import TEST_PBKDF2_ROUNDS, set_test_password_rounds
from frappe.utils import get_user_by_email
from frappe.utils.password import (
	MAX_PASSWORD_SIZE,
	PBKDF2_ROUNDS,
	Auth,
	_placeholder_hash,
	check_api_secret,
	check_password,
	decrypt,
	encrypt,
	get_decrypted_password,
	get_encryption_key,
	passlibctx,
	remove_encrypted_password,
	set_encrypted_password,
	update_password,
)


class TestPassword(IntegrationTestCase):
	def setUp(self):
		frappe.delete_doc("Email Account", "Test Email Account Password")
		frappe.delete_doc("Email Account", "Test Email Account Password-new")

	def test_encrypted_password(self):
		doc = self.make_email_account()

		new_password = "test-password"
		doc.password = new_password
		doc.save()

		self.assertEqual(doc.password, "*" * len(new_password))

		password_list = get_password_list(doc)

		auth_password = password_list[0].get("password", "")

		# encrypted
		self.assertTrue(auth_password != new_password)

		# decrypted
		self.assertEqual(doc.get_password(), new_password)

		return doc, new_password

	def make_email_account(self, name="Test Email Account Password"):
		if not frappe.db.exists("Email Account", name):
			return frappe.get_doc(
				{
					"doctype": "Email Account",
					"domain": "example.com",
					"email_account_name": name,
					"append_to": "Communication",
					"smtp_server": "test.example.com",
					"pop3_server": "pop.test.example.com",
					"email_id": "test-password@example.com",
					"password": "password",
				}
			).insert()

		else:
			return frappe.get_doc("Email Account", name)

	def test_hashed_password(self, user="test@example.com"):
		old_password = "Eastern_43A1W"
		new_password = "Eastern_43A1W-new"

		update_password(user, new_password)

		auth = get_password_list(dict(doctype="User", name=user))[0]

		# is not plain text
		self.assertTrue(auth.password != new_password)

		# is valid hashing
		self.assertTrue(passlibctx.verify(new_password, auth.password))

		self.assertTrue(check_password(user, new_password))

		# revert back to old
		update_password(user, old_password)
		self.assertTrue(check_password(user, old_password))

		# shouldn't work with old password
		self.assertRaises(frappe.AuthenticationError, check_password, user, new_password)

	def test_api_secret_is_hashed(self):
		user = get_user_by_email("test@example.com")
		with self.set_user(user):
			api_secret = generate_keys(user)["api_secret"]

		self.assertEqual(len(api_secret), 64)
		self.assertTrue(check_api_secret(user, api_secret))
		self.assertFalse(check_api_secret(user, "not-the-secret"))
		self.assertIsNone(get_decrypted_password("User", user, "api_secret", raise_exception=False))

	def test_api_secret_unset(self):
		user = get_user_by_email("test@example.com")
		api_secret = generate_keys(user)["api_secret"]
		self.assertTrue(check_api_secret(user, api_secret))

		doc = frappe.get_doc("User", user)
		doc.api_secret = ""
		doc.save()

		self.assertFalse(check_api_secret(user, api_secret))

	def test_encrypted_api_secret_is_hashed_by_patch(self):
		user = get_user_by_email("test@example.com")
		api_secret = frappe.generate_hash(length=15)
		remove_encrypted_password("User", user, "api_secret")
		set_encrypted_password("User", user, api_secret, "api_secret")

		hash_user_api_secrets()

		self.assertTrue(check_api_secret(user, api_secret))
		self.assertIsNone(get_decrypted_password("User", user, "api_secret", raise_exception=False))

	def test_api_secret_patch_warns_and_can_be_retried(self):
		manager = get_user_by_email("test@example.com")
		emails = ["test2@example.com", "test3@example.com"]
		users = [get_user_by_email(email) for email in emails]
		api_secret = "encrypted-api-secret"
		for user in users:
			remove_encrypted_password("User", user, "api_secret")
			set_encrypted_password("User", user, api_secret, "api_secret")

		with self.set_user(manager):
			with (
				patch.dict(frappe.local.conf, encryption_key=Fernet.generate_key().decode()),
				patch("frappe.patches.v17_0.hash_user_api_secrets.BATCH_SIZE", 1),
				redirect_stdout(StringIO()) as output,
			):
				hash_user_api_secrets()

			subject = "Some API secrets could not be migrated"
			alerts = frappe.get_list(
				"Notification Log",
				filters={"for_user": manager, "type": "Alert", "subject": subject},
				pluck="email_content",
			)
			self.assertEqual(len(alerts), 1)
			for message in (output.getvalue(), alerts[0]):
				for email in emails:
					self.assertIn(email, message)
				self.assertIn("Generate new API secrets", message)
				self.assertNotIn(api_secret, message)

			with redirect_stdout(StringIO()) as retry:
				hash_user_api_secrets()
			self.assertNotIn(subject, retry.getvalue())
			for user in users:
				self.assertTrue(check_api_secret(user, api_secret))

	def test_weak_hash_is_upgraded_on_login(self):
		from passlib.hash import pbkdf2_sha256

		user = get_user_by_email("test@example.com")
		password = "Eastern_43A1W"
		set_test_password_rounds(False)
		self.addCleanup(set_test_password_rounds, True)
		set_raw_hash(user, password, hasher=pbkdf2_sha256.using(rounds=29000))

		self.assertTrue(check_password(user, password))

		new_hash = get_password_list(dict(doctype="User", name=user))[0].password
		self.assertEqual(int(new_hash.split("$")[2]), PBKDF2_ROUNDS)
		self.assertTrue(passlibctx.verify(password, new_hash))

	def test_test_mode_uses_fast_pbkdf2_rounds(self, user="test@example.com"):
		password = "Eastern_43A1W"
		update_password(user, password)
		stored = get_password_list(dict(doctype="User", name=user))[0].password
		self.assertEqual(int(stored.split("$")[2]), TEST_PBKDF2_ROUNDS)
		self.assertEqual(int(_placeholder_hash().split("$")[2]), TEST_PBKDF2_ROUNDS)

		set_test_password_rounds(False)
		self.addCleanup(set_test_password_rounds, True)
		self.assertEqual(int(_placeholder_hash().split("$")[2]), PBKDF2_ROUNDS)
		self.assertRaises(frappe.AuthenticationError, check_password, "missing-user@example.com", "wrong")

	def test_unicode_password_normalized(self, user="test@example.com"):
		nfc = "Caf\u00e9_43A1W"
		nfd = unicodedata.normalize("NFD", nfc)

		update_password(user, nfd)
		self.assertTrue(check_password(user, nfc))
		self.assertTrue(check_password(user, nfd))

		# old hash of raw NFD text logs in as before, then gets rehashed normalized
		set_raw_hash(user, nfd)
		self.assertTrue(check_password(user, nfd))

		stored = get_password_list(dict(doctype="User", name=user))[0].password
		self.assertTrue(passlibctx.verify(nfc, stored))
		self.assertFalse(passlibctx.verify(nfd, stored))

		self.assertRaises(frappe.AuthenticationError, check_password, user, "Cafe_43A1W")
		update_password(user, "Eastern_43A1W")

	def test_oversized_password(self):
		user = "test@example.com"
		too_long = "a" * (MAX_PASSWORD_SIZE + 1)
		self.assertRaises(frappe.ValidationError, update_password, user, too_long)
		# check paths: same error, not an AuthenticationError the login manager would swallow
		self.assertRaises(frappe.ValidationError, check_password, user, too_long)
		self.assertRaises(frappe.ValidationError, check_password, user, "a" * 5000)

		from frappe.core.doctype.user.user import update_password as update_password_api

		with self.assertRaisesRegex(frappe.ValidationError, "^New Password size"):
			update_password_api(new_password=too_long, old_password="Eastern_43A1W")
		with self.assertRaisesRegex(frappe.ValidationError, "^Old Password size"):
			update_password_api(new_password="Eastern_43A1W", old_password=too_long)

		# login: same error whether or not the account exists, so no enumeration
		login_manager = object.__new__(LoginManager)  # skip __init__, it needs a request
		for usr in (user, "no-such-user@example.com"):
			self.assertRaises(frappe.ValidationError, login_manager.authenticate, usr, too_long)

	def test_password_on_rename_user(self):
		password = "test-rename-password"

		doc = self.make_email_account()
		doc.password = password
		doc.save()

		old_name = doc.name
		new_name = old_name + "-new"
		frappe.rename_doc(doc.doctype, old_name, new_name)

		new_doc = frappe.get_doc(doc.doctype, new_name)
		self.assertEqual(new_doc.get_password(), password)
		self.assertTrue(not get_password_list(doc))

		frappe.rename_doc(doc.doctype, new_name, old_name)
		self.assertTrue(get_password_list(doc))

	def test_password_on_delete(self):
		doc = self.make_email_account()
		doc.delete()

		self.assertTrue(not get_password_list(doc))

	def test_password_unset(self):
		doc = self.make_email_account()

		doc.password = "asdf"
		doc.save()
		self.assertEqual(doc.get_password(raise_exception=False), "asdf")

		doc.password = ""
		doc.save()
		self.assertEqual(doc.get_password(raise_exception=False), None)

	def test_custom_encryption_key(self):
		text = "Frappe Framework"
		custom_encryption_key = Fernet.generate_key().decode()

		encrypted_text = encrypt(text, encryption_key=custom_encryption_key)
		decrypted_text = decrypt(encrypted_text, encryption_key=custom_encryption_key)

		self.assertEqual(text, decrypted_text)

		pass

	def test_encryption_key_another_process_wrote_is_not_replaced(self):
		key_on_disk = get_encryption_key()
		stale_conf = frappe._dict(
			{key: value for key, value in frappe.conf.items() if key != "encryption_key"}
		)

		with patch.object(frappe.local, "conf", stale_conf):
			self.assertEqual(get_encryption_key(), key_on_disk)
		self.assertEqual(frappe.get_site_config()["encryption_key"], key_on_disk)


def get_password_list(doc):
	return frappe.db.sql(
		"""SELECT `password`
			FROM `__Auth`
			WHERE `doctype`=%s
			AND `name`=%s
			AND `fieldname`='password' LIMIT 1""",
		(doc.get("doctype"), doc.get("name")),
		as_dict=1,
	)


def set_raw_hash(user, pwd, hasher=passlibctx):
	"""Stores a hash of pwd as-is, like before normalization."""
	frappe.qb.update(Auth).set(Auth.password, hasher.hash(pwd)).where(
		(Auth.doctype == "User") & (Auth.name == user) & (Auth.fieldname == "password")
	).run()
