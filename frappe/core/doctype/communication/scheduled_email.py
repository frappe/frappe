import frappe
from frappe import _
from frappe.utils import now_datetime


@frappe.whitelist(methods=["POST"])
def send_scheduled_email_now(name: str) -> None:
	"""Send scheduled email `name` (a Communication the session user scheduled) right away
	instead of at its `send_after`."""
	communication, queues = get_scheduled_email(name)

	communication.db_set(
		{"send_after": None, "delivery_status": "Sending", "communication_date": now_datetime()}
	)
	for queue in queues:
		frappe.db.set_value("Email Queue", queue, "send_after", None)
		# as a send with `now`: if it cannot go out here, the queue retries it
		frappe.get_doc("Email Queue", queue).send()


@frappe.whitelist(methods=["POST"])
def cancel_scheduled_email(name: str) -> dict:
	"""Delete scheduled email `name` (a Communication the session user scheduled) before it goes
	out. Returns it as a draft to write again: subject, content, sender, recipients, cc, bcc,
	in_reply_to, and attachments (name, file_name, file_url of the record's files it carried)."""
	communication, queues = get_scheduled_email(name)
	attachments = get_record_attachments(communication)

	for queue in queues:
		frappe.delete_doc("Email Queue", queue, ignore_permissions=True, ignore_on_trash=True)
	communication.delete(ignore_permissions=True)

	return {
		"subject": communication.subject,
		"content": communication.content,
		"sender": communication.sender,
		"recipients": communication.recipients,
		"cc": communication.cc,
		"bcc": communication.bcc,
		"in_reply_to": communication.in_reply_to,
		"attachments": attachments,
	}


def get_scheduled_email(name: str):
	"""The Communication and its Email Queue names, while it still waits to go out. Locks the
	queue rows, so the scheduler cannot send them while the caller changes them."""
	communication = frappe.get_doc("Communication", name)

	if communication.owner != frappe.session.user:
		frappe.throw(_("You can only change emails you scheduled"), frappe.PermissionError)

	if communication.delivery_status != "Scheduled":
		frappe.throw(_("This email is no longer scheduled"))

	EmailQueue = frappe.qb.DocType("Email Queue")
	queues = (
		frappe.qb.from_(EmailQueue)
		.select(EmailQueue.name, EmailQueue.status)
		.where(EmailQueue.communication == name)
		.for_update()
		.run(as_dict=True)
	)
	if any(queue.status != "Not Sent" for queue in queues):
		frappe.throw(_("This email is already being sent"))

	return communication, [queue.name for queue in queues]


def get_record_attachments(communication) -> list[dict]:
	"""The files of the email's record that the email carried: a draft attaches them again."""
	file_urls = frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Communication", "attached_to_name": communication.name},
		pluck="file_url",
	)
	if not file_urls or not communication.reference_doctype:
		return []
	return frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": communication.reference_doctype,
			"attached_to_name": communication.reference_name,
			"file_url": ["in", file_urls],
		},
		fields=["name", "file_name", "file_url"],
	)
