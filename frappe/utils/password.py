# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import hashlib
import hmac
import unicodedata
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from passlib.context import CryptContext
from pypika.terms import Values

import frappe
from frappe import _
from frappe.query_builder import Table
from frappe.utils import cstr, encode

Auth = Table("__Auth")
MAX_PASSWORD_SIZE = 512

PBKDF2_ROUNDS = 600_000

passlibctx = CryptContext(
	schemes=[
		"pbkdf2_sha256",
		"argon2",
	],
	pbkdf2_sha256__default_rounds=PBKDF2_ROUNDS,
	pbkdf2_sha256__min_rounds=PBKDF2_ROUNDS,
)


def normalize_password(pwd):
	"""Same text typed as NFC or NFD must hash the same (RFC 8265)."""
	return unicodedata.normalize("NFC", pwd)


def validate_password_size(pwd, label=None):
	if len(pwd) > MAX_PASSWORD_SIZE:
		frappe.throw(_("{0} size exceeded the maximum allowed size.").format(label or _("Password")))


def verify_password(pwd, hashed):
	normalized = normalize_password(pwd)
	if passlibctx.verify(normalized, hashed):
		return True, passlibctx.needs_update(hashed)

	# hash saved before normalization, check raw input as before, rehash on match
	if normalized != pwd and passlibctx.verify(pwd, hashed):
		return True, True

	if passlibctx.needs_update(hashed):
		verify_against_placeholder(pwd)

	return False, False


def get_decrypted_password(doctype, name, fieldname="password", raise_exception=True):
	result = (
		frappe.qb.from_(Auth)
		.select(Auth.password)
		.where(
			(Auth.doctype == doctype)
			& (Auth.name == name)
			& (Auth.fieldname == fieldname)
			& (Auth.encrypted == 1)
		)
		.limit(1)
	).run()

	if result and result[0][0]:
		try:
			return decrypt(result[0][0], key=f"{doctype}.{name}.{fieldname}")
		except frappe.ValidationError as e:
			if raise_exception:
				raise e

			return None

	if raise_exception:
		frappe.throw(
			_("Password not found for {0} {1} {2}").format(doctype, name, fieldname),
		)


def set_encrypted_password(doctype, name, pwd, fieldname="password"):
	query = frappe.qb.into(Auth).columns(
		Auth.doctype, Auth.name, Auth.fieldname, Auth.password, Auth.encrypted
	)

	assert frappe.db.db_type in ("mariadb", "sqlite", "postgres"), (
		"exactly one db_type branch must build the insert query"
	)

	# TODO: Simplify this via aliasing methods in `frappe.qb`
	if frappe.db.db_type == "mariadb":
		query = query.insert(doctype, name, fieldname, encrypt(pwd), 1).on_duplicate_key_update(
			Auth.password, Values(Auth.password)
		)
	elif frappe.db.db_type == "sqlite":
		query = query.insert_or_replace(doctype, name, fieldname, encrypt(pwd), 1)
	elif frappe.db.db_type == "postgres":
		query = (
			query.insert(doctype, name, fieldname, encrypt(pwd), 1)
			.on_conflict(Auth.doctype, Auth.name, Auth.fieldname)
			.do_update(Auth.password)
		)

	try:
		query.run()

	except frappe.db.DataError as e:
		if frappe.db.is_data_too_long(e):
			frappe.throw(_("Most probably your password is too long."), exc=e)
		raise e


def remove_encrypted_password(doctype, name, fieldname="password"):
	frappe.db.delete("__Auth", {"doctype": doctype, "name": name, "fieldname": fieldname})


def hash_api_secret(api_secret: str) -> str:
	"""Return the hash that is stored for the API secret of a user. The encryption key of the site
	is the key of the hash, so the stored hashes cannot be searched for a secret without it."""
	return hmac.new(get_encryption_key().encode(), api_secret.encode(), hashlib.sha256).hexdigest()


def set_api_secret(user: str, api_secret: str) -> None:
	remove_encrypted_password("User", user, "api_secret")
	frappe.qb.into(Auth).columns(
		Auth.doctype, Auth.name, Auth.fieldname, Auth.password, Auth.encrypted
	).insert("User", user, "api_secret", hash_api_secret(api_secret), 0).run()


def check_api_secret(user: str, api_secret: str) -> bool:
	result = (
		frappe.qb.from_(Auth)
		.select(Auth.password)
		.where(
			(Auth.doctype == "User")
			& (Auth.name == user)
			& (Auth.fieldname == "api_secret")
			& (Auth.encrypted == 0)
		)
		.limit(1)
		.run()
	)
	stored_hash = result[0][0] if result else ""

	return hmac.compare_digest(stored_hash, hash_api_secret(api_secret))


def is_password_reused(user, pwd, doctype="User", fieldname="password"):
	"""Return True if pwd matches the stored password for user, else False."""
	result = (
		frappe.qb.from_(Auth)
		.select(Auth.password)
		.where(
			(Auth.doctype == doctype)
			& (Auth.name == user)
			& (Auth.fieldname == fieldname)
			& (Auth.encrypted == 0)
		)
		.limit(1)
		.run(as_dict=True)
	)

	return bool(result and verify_password(pwd, result[0].password)[0])


@lru_cache(maxsize=1)
def _placeholder_hash() -> str:
	return passlibctx.hash(frappe.generate_hash())


def verify_against_placeholder(pwd):
	"""Spend the time of a real verification, so a missing password cannot be told from a wrong one."""
	verify_password(pwd, _placeholder_hash())


def has_password(user: str) -> bool:
	"""Whether a password is stored for the user. Passwords are hashed rows, which
	`get_decrypted_password` does not read."""
	return bool(
		frappe.qb.from_(Auth)
		.select(Auth.name)
		.where(
			(Auth.doctype == "User")
			& (Auth.name == user)
			& (Auth.fieldname == "password")
			& (Auth.encrypted == 0)
		)
		.limit(1)
		.run()
	)


def check_password(user, pwd, doctype="User", fieldname="password", delete_tracker_cache=True):
	"""Checks if user and password are correct, else raises frappe.AuthenticationError"""

	validate_password_size(pwd)

	result = (
		frappe.qb.from_(Auth)
		.select(Auth.name, Auth.password)
		.where(
			(Auth.doctype == doctype)
			& (Auth.name == user)
			& (Auth.fieldname == fieldname)
			& (Auth.encrypted == 0)
		)
		.limit(1)
		.run(as_dict=True)
	)

	if result:
		matched, needs_rehash = verify_password(pwd, result[0].password)
	else:
		verify_against_placeholder(pwd)
		matched = needs_rehash = False
	if not matched:
		raise frappe.AuthenticationError(_("Incorrect User or Password"))

	# lettercase agnostic
	user = result[0].name
	assert user, "authenticated user name must be non-empty"

	# TODO: This need to be deleted after checking side effects of it.
	# We have a `LoginAttemptTracker` that can take care of tracking related cache.
	if delete_tracker_cache:
		delete_login_failed_cache(user)

	if needs_rehash:
		update_password(user, pwd, doctype, fieldname)

	return user


def delete_login_failed_cache(user):
	from frappe.auth import LoginAttemptTracker

	LoginAttemptTracker(user).add_success_attempt()


def update_password(user, pwd, doctype="User", fieldname="password", logout_all_sessions=False):
	"""
	Update the password for the User

	:param user: username
	:param pwd: new password
	:param doctype: doctype name (for encryption)
	:param fieldname: fieldname (in given doctype) (for encryption)
	:param logout_all_session: delete all other session
	"""

	validate_password_size(pwd)
	hashPwd = passlibctx.hash(normalize_password(pwd))

	query = frappe.qb.into(Auth).columns(
		Auth.doctype, Auth.name, Auth.fieldname, Auth.password, Auth.encrypted
	)

	assert frappe.db.db_type in ("mariadb", "sqlite", "postgres"), (
		"exactly one db_type branch must build the insert query"
	)

	# TODO: Simplify this via aliasing methods in `frappe.qb`
	if frappe.db.db_type == "mariadb":
		query = (
			query.insert(doctype, user, fieldname, hashPwd, 0)
			.on_duplicate_key_update(Auth.password, hashPwd)
			.on_duplicate_key_update(Auth.encrypted, 0)
		)
	elif frappe.db.db_type == "sqlite":
		query = query.insert_or_replace(doctype, user, fieldname, hashPwd, 0)

	elif frappe.db.db_type == "postgres":
		query = (
			query.insert(doctype, user, fieldname, hashPwd, 0)
			.on_conflict(Auth.doctype, Auth.name, Auth.fieldname)
			.do_update(Auth.password, hashPwd)
			.do_update(Auth.encrypted, 0)
		)

	query.run()

	# clear all the sessions except current
	if logout_all_sessions:
		from frappe.sessions import clear_sessions

		clear_sessions(user=user, keep_current=True, force=True)


def delete_all_passwords_for(doctype, name):
	try:
		frappe.db.delete("__Auth", {"doctype": doctype, "name": name})
	except Exception as e:
		if not frappe.db.is_missing_column(e):
			raise


def delete_child_row_passwords(child_doctype: str, filters: dict):
	"""Delete stored passwords of the `child_doctype` rows matching `filters`, before the rows are deleted."""
	if not frappe.get_meta(child_doctype).get("fields", {"fieldtype": "Password"}):
		return

	if names := frappe.get_all(child_doctype, filters=filters, pluck="name"):
		frappe.db.delete("__Auth", {"doctype": child_doctype, "name": ("in", names)})


def rename_password(doctype, old_name, new_name):
	# NOTE: fieldname is not considered, since the document is renamed
	frappe.qb.update(Auth).set(Auth.name, new_name).where(
		(Auth.doctype == doctype) & (Auth.name == old_name)
	).run()


def rename_password_field(doctype, old_fieldname, new_fieldname):
	frappe.qb.update(Auth).set(Auth.fieldname, new_fieldname).where(
		(Auth.doctype == doctype) & (Auth.fieldname == old_fieldname)
	).run()


def create_auth_table():
	# same as Framework.sql
	frappe.db.create_auth_table()


def encrypt(txt, encryption_key=None):
	# Only use Fernet.generate_key().decode() to enter encyption_key value

	try:
		cipher_suite = Fernet(encode(encryption_key or get_encryption_key()))
	except Exception:
		# encryption_key is not in 32 url-safe base64-encoded format
		frappe.throw(_("Encryption key is in invalid format!"))

	return cstr(cipher_suite.encrypt(encode(txt)))


def decrypt(txt, encryption_key=None, key: str | None = None):
	# Only use encryption_key value generated with Fernet.generate_key().decode()

	try:
		cipher_suite = Fernet(encode(encryption_key or get_encryption_key()))
		return cstr(cipher_suite.decrypt(encode(txt)))
	except InvalidToken:
		# encryption_key in site_config is changed and not valid
		frappe.throw(
			(_("Failed to decrypt key {0}").format(key) + "<br><br>" if key else "")
			+ _("Encryption key is invalid! Please check site_config.json")
			+ "<br><br>"
			+ _(
				"If you have recently restored the site, you may need to copy the site_config.json containing the original encryption key."
			)
			+ "<br><br>"
			+ _(
				"Please visit https://frappecloud.com/docs/sites/migrate-an-existing-site#encryption-key for more information."
			),
		)


def get_encryption_key():
	if "encryption_key" not in frappe.local.conf:
		from frappe.installer import update_site_config

		# the cached config may predate a key another process has just written to the file
		encryption_key = frappe.get_site_config().get("encryption_key")
		if not encryption_key:
			encryption_key = Fernet.generate_key().decode()
			update_site_config("encryption_key", encryption_key)
		frappe.local.conf.encryption_key = encryption_key

	return frappe.local.conf.encryption_key


def get_password_reset_limit():
	# Signed-in users (e.g. admins triggering reset for others) should not
	# share the same rate-limit bucket used to throttle anonymous abuse.
	if "System Manager" in frappe.get_roles():
		return 1000
	return frappe.get_system_settings("password_reset_limit") or 3
