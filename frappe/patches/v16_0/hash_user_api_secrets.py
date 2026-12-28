import frappe
from frappe.utils.password import Auth, get_decrypted_password, hash_api_secret

BATCH_SIZE = 1000


def execute():
	"""Replace the encrypted API secret of each user with its hash.

	Secrets that cannot be decrypted are left as they are. They did not authenticate requests before.
	"""
	is_api_secret = (Auth.doctype == "User") & (Auth.fieldname == "api_secret")
	encrypted_users = (
		frappe.qb.from_(Auth)
		.select(Auth.name)
		.where(is_api_secret & (Auth.encrypted == 1))
		.orderby(Auth.name)
		.limit(BATCH_SIZE)
	)

	skipped = []
	last_user = ""
	frappe.db.auto_commit_on_many_writes = True
	try:
		while users := encrypted_users.where(Auth.name > last_user).run(pluck=True):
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
				else:
					skipped.append(user)
			last_user = users[-1]
	finally:
		frappe.db.auto_commit_on_many_writes = False

	if skipped:
		notify_system_managers(skipped)


def notify_system_managers(users: list[str]) -> None:
	import click

	from frappe import _
	from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
	from frappe.utils import create_batch, escape_html
	from frappe.utils.user import get_system_managers

	emails = {}
	for batch in create_batch(users, BATCH_SIZE):
		emails.update(frappe.db.get_values("User", {"name": ("in", batch)}, ["name", "email"]))
	affected = ", ".join(emails.get(user) or user for user in users)
	subject = _("Some API secrets could not be migrated")
	message = _(
		"Integrations cannot authenticate with the API secrets of these users: {0}. "
		"Generate new API secrets for them and update the affected integrations."
	).format(affected)
	click.secho(f"{subject}\n{message}", fg="yellow")
	system_managers = ["Administrator", *get_system_managers(only_name=True)]
	# make_notification_logs looks up users by email
	recipients = frappe.get_all("User", filters={"name": ("in", system_managers)}, pluck="email")
	make_notification_logs(
		{
			"type": "Alert",
			"subject": subject,
			"email_content": escape_html(message),
		},
		recipients,
	)
