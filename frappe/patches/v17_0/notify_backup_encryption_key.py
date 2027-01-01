import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import make_notification_logs


def execute():
	if not frappe.db.get_single_value("System Settings", "encrypt_backup"):
		return

	system_managers = frappe.get_all(
		"Has Role", filters={"role": "System Manager", "parenttype": "User"}, pluck="parent"
	)
	recipients = frappe.get_all(
		"User", filters={"name": ("in", system_managers), "enabled": 1}, pluck="email"
	)
	make_notification_logs(
		{
			"type": "Alert",
			"document_type": "System Settings",
			"document_name": "System Settings",
			"subject": _("Save your backup encryption key"),
			"email_content": _(
				"Backups of this site are encrypted and can only be restored with the backup encryption key. Copy it with Get Backup Encryption Key on the Download Backups page and keep it outside this site."
			),
		},
		recipients,
	)
