import frappe
from frappe.utils.password import Auth, get_decrypted_password, hash_api_secret


def execute():
	"""Replace the encrypted API secret of each user with its hash.

	A secret that the encryption key of the site cannot decrypt is kept as it is. It did not
	authenticate requests before, and it does not after this patch.
	"""
	is_api_secret = (Auth.doctype == "User") & (Auth.fieldname == "api_secret")
	users = (
		frappe.qb.from_(Auth).select(Auth.name).where(is_api_secret & (Auth.encrypted == 1)).run(pluck=True)
	)

	frappe.db.auto_commit_on_many_writes = True
	try:
		for user in users:
			api_secret = get_decrypted_password("User", user, "api_secret", raise_exception=False)
			if api_secret:
				(
					frappe.qb.update(Auth)
					.set(Auth.password, hash_api_secret(api_secret))
					.set(Auth.encrypted, 0)
					.where(is_api_secret & (Auth.name == user))
					.run()
				)
	finally:
		frappe.db.auto_commit_on_many_writes = False
