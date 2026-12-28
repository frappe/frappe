import frappe
from frappe.utils.password import Auth, get_decrypted_password, hash_api_secret


def execute():
	"""Replace the encrypted API secret of each user with its hash.

	Unreadable secrets stay encrypted so the patch can be retried with the original site key.
	"""
	is_api_secret = (Auth.doctype == "User") & (Auth.fieldname == "api_secret")
	users = (
		frappe.qb.from_(Auth).select(Auth.name).where(is_api_secret & (Auth.encrypted == 1)).run(pluck=True)
	)

	skipped = []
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
			else:
				skipped.append(user)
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
	for batch in create_batch(users, 1000):
		emails.update(frappe.db.get_values("User", {"name": ("in", batch)}, ["name", "email"]))
	affected = ", ".join(emails.get(user) or user for user in users)
	subject = _("Some API secrets could not be migrated")
	message = _(
		"Integrations cannot authenticate with the API secrets of these users: {0}. "
		"To keep the existing secrets, restore the original encryption key in site_config.json "
		"and run the command below. Otherwise, generate new API secrets and update the affected integrations."
	).format(affected)
	command = f"bench --site {frappe.local.site} run-patch frappe.patches.v16_0.hash_user_api_secrets --force"
	click.secho(f"{subject}\n{message}\n{command}", fg="yellow")
	system_managers = ["Administrator", *get_system_managers(only_name=True)]
	# make_notification_logs looks up users by email
	recipients = frappe.get_all("User", filters={"name": ("in", system_managers)}, pluck="email")
	make_notification_logs(
		{
			"type": "Alert",
			"subject": subject,
			"email_content": f"{escape_html(message)}<br><code>{escape_html(command)}</code>",
		},
		recipients,
	)
