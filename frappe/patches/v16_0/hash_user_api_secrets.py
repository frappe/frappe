import frappe
from frappe.utils.password import Auth, get_decrypted_password, set_api_secret


def execute():
	"""Replace the encrypted API secret of each user with its hash.

	A secret that the encryption key of the site cannot decrypt is kept as it is. It did not
	authenticate requests before, and it does not after this patch.
	"""
	users = (
		frappe.qb.from_(Auth)
		.select(Auth.name)
		.where((Auth.doctype == "User") & (Auth.fieldname == "api_secret") & (Auth.encrypted == 1))
		.run(pluck=True)
	)

	frappe.db.auto_commit_on_many_writes = True
	try:
		for user in users:
			api_secret = get_decrypted_password("User", user, "api_secret", raise_exception=False)
			if api_secret:
				set_api_secret(user, api_secret)
	finally:
		frappe.db.auto_commit_on_many_writes = False
