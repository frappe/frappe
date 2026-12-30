# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import frappe
from frappe.utils.user import get_system_managers as _get_system_managers

if TYPE_CHECKING:
	from frappe.email.doctype.email_queue.email_queue import EmailQueue


def sendmail_to_system_managers(subject, content):
	frappe.sendmail(recipients=get_system_managers(), subject=subject, content=content)


@frappe.whitelist(methods=["GET", "POST"])
def get_contact_list(txt: str, page_length: int = 20, extra_filters: str | list | None = None) -> list[dict]:
	"""Return email ids for a multiselect field."""
	if extra_filters:
		extra_filters = frappe.parse_json(extra_filters)

	filters = [
		["Contact Email", "email_id", "is", "set"],
	]
	if extra_filters:
		filters.extend(extra_filters)

	fields = ["first_name", "middle_name", "last_name", "company_name"]
	or_filters = [[field, "like", f"%{txt}%"] for field in fields] + [
		["Contact Email", "email_id", "like", f"%{txt}%"]
	]
	contacts = []
	start = 0
	while True:
		batch = frappe.get_list(
			"Contact",
			fields=["full_name", "`tabContact Email`.email_id"],
			filters=filters,
			or_filters=or_filters,
			limit_start=start,
			limit_page_length=page_length,
		)
		if not batch:
			break

		disabled_emails = {
			email.lower()
			for email in frappe.get_all(
				"User", filters={"enabled": 0, "email": ("in", [d.email_id for d in batch])}, pluck="email"
			)
		}
		contacts.extend(d for d in batch if d.email_id.lower() not in disabled_emails)
		if not page_length or len(batch) < page_length or len(contacts) >= page_length:
			break
		start += page_length

	# The multiselect field will store the `label` as the selected value.
	# The `value` is just used as a unique key to distinguish between the options.
	# https://github.com/frappe/frappe/blob/6c6a89bcdd9454060a1333e23b855d0505c9ebc2/frappe/public/js/frappe/form/controls/autocomplete.js#L29-L35
	return [
		frappe._dict(
			value=d.email_id,
			label=d.email_id,
			description=d.full_name,
		)
		for d in contacts[: page_length or None]
	]


@frappe.whitelist(methods=["GET", "POST"])
def get_recipient_avatars(emails: str | list) -> dict:
	"""User info for recipients who are users (the same info the comment stream shows),
	and contact images for the rest. Unknown addresses are absent."""
	try:
		addresses = frappe.parse_json(emails)
	except ValueError:
		addresses = None

	if not isinstance(addresses, list):
		return {"user_info": {}, "contact_images": {}}

	cleaned = (e.strip().lower() for e in addresses if isinstance(e, str) and e.strip())
	addresses = list(dict.fromkeys(cleaned))[:100]

	user_info = {}
	frappe.utils.add_user_info(addresses, user_info)

	# Contacts are the fallback, so only look up addresses without a user photo.
	contact_images = {}
	remaining = [a for a in addresses if not user_info.get(a, {}).get("image")]
	if remaining and frappe.has_permission("Contact"):
		for row in frappe.get_list(
			"Contact",
			fields=["`tabContact Email`.email_id", "image"],
			filters=[
				["Contact Email", "email_id", "in", remaining],
				["Contact", "image", "is", "set"],
			],
			limit_page_length=0,
		):
			if row.email_id:
				contact_images.setdefault(row.email_id.lower(), row.image)

	return {"user_info": user_info, "contact_images": contact_images}


def get_system_managers() -> list[str]:
	"""Return the email addresses of enabled System Managers, excluding Administrator."""
	return _get_system_managers(only_email=True)


@frappe.whitelist(methods=["POST"])
def relink(name: str, reference_doctype: str | None = None, reference_name: str | None = None):
	from frappe.core.doctype.comment.comment import relink_comment_cache

	frappe.has_permission("Communication", "write", name, throw=True)

	comm = frappe.get_doc("Communication", name)
	if comm.communication_type != "Communication":
		return

	old_reference_doctype = comm.reference_doctype
	old_reference_name = comm.reference_name

	frappe.db.sql(
		"""update
			`tabCommunication`
		set
			reference_doctype = %s,
			reference_name = %s,
			status = 'Linked'
		where
			name = %s""",
		(reference_doctype, reference_name, name),
	)

	comm.reference_doctype = reference_doctype
	comm.reference_name = reference_name
	comm.status = "Linked"
	relink_comment_cache(comm, old_reference_doctype, old_reference_name)

	comm.run_method("on_communication_relinked")


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def get_communication_doctype(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: str | list | dict
):
	can_read = frappe.get_user().get_can_read()

	com_doctypes = frappe.db.get_values(
		"DocType", {"issingle": 0, "istable": 0, "hide_toolbar": 0}, pluck="name"
	)

	results = [[dt] for dt in list(set(com_doctypes)) if dt in can_read]

	return results


def sendmail(
	recipients=None,
	sender="",
	subject="No Subject",
	message="No Message",
	as_markdown=False,
	delayed=True,
	reference_doctype=None,
	reference_name=None,
	unsubscribe_method=None,
	unsubscribe_params=None,
	unsubscribe_message=None,
	add_unsubscribe_link=1,
	attachments=None,
	content=None,
	doctype=None,
	name=None,
	reply_to=None,
	queue_separately=False,
	cc=None,
	bcc=None,
	message_id=None,
	in_reply_to=None,
	send_after=None,
	expose_recipients=None,
	send_priority=1,
	communication=None,
	retry=None,
	now=None,
	read_receipt=None,
	is_notification=False,
	inline_images=None,
	template=None,
	args=None,
	header=None,
	print_letterhead=False,
	with_container=False,
	email_read_tracker_url=None,
	x_priority: Literal[1, 3, 5] = 3,
	email_headers=None,
	raw_html=False,
	add_css=True,
	redact_message_after_send=False,
	wrapper=None,
	auto_submitted=None,
) -> EmailQueue | None:
	"""Send email using user's default **Email Account** or global default **Email Account**.


	    :param recipients: List of recipients.
	    :param sender: Email sender. Default is current user or default outgoing account.
	    :param subject: Email Subject.
	    :param message: (or `content`) Email Content.
	    :param as_markdown: Convert content markdown to HTML.
	    :param delayed: Send via scheduled email sender **Email Queue**. Don't send immediately. Default is true
	    :param send_priority: Priority for Email Queue, default 1.
	    :param reference_doctype: (or `doctype`) Append as communication to this DocType.
	    :param reference_name: (or `name`) Append as communication to this document name.
	    :param unsubscribe_method: Unsubscribe url with options email, doctype, name. e.g. `/api/method/unsubscribe`
	    :param unsubscribe_params: Unsubscribe paramaters to be loaded on the unsubscribe_method [optional] (dict).
	    :param attachments: List of attachments.
	    :param reply_to: Reply-To Email Address.
	    :param message_id: Used for threading. If a reply is received to this email, Message-Id is sent back as In-Reply-To in received email.
	    :param in_reply_to: Name of the Communication this email replies to. Its Message-Id is sent as In-Reply-To.
	    :param send_after: Send after the given datetime.
	    :param expose_recipients: Controls recipient visibility. "header" shows all TO recipients in the To header.
	"footer" adds "This email was sent to..." text in footer. None (default) hides TO recipients from each other.
	Note: CC header is always visible regardless of this setting (as per email semantics).
	    :param communication: Communication link to be set in Email Queue record
	    :param inline_images: List of inline images as {"filename", "filecontent"}. All src properties will be replaced with random Content-Id
	    :param template: Name of html template from templates/emails folder
	    :param args: Arguments for rendering the template
	    :param header: Append header in email
	    :param with_container: Wraps email inside a styled container
	    :param x_priority: 1 = HIGHEST, 3 = NORMAL, 5 = LOWEST
	    :param email_headers: Additional headers to be added in the email, e.g. {"X-Custom-Header": "value"} or {"Custom-Header": "value"}. Automatically prepends "X-" to the header name if not present.
	    :param raw_html: Whether to treat email template as a complete HTML file
	    :param add_css: Whether to add CSS from hooks/email_css to the email template
	    :param redact_message_after_send: Replace the message body with a placeholder once sent, for emails carrying sensitive content.
	    :param auto_submitted: Value of the `Auto-Submitted` header (RFC 3834), e.g. "auto-replied".
	"""

	from frappe.utils.jinja import get_email_from_template

	if retry is not None:
		from frappe.deprecation_dumpster import deprecation_warning

		deprecation_warning(
			"2026-10-14",
			"v17",
			"`retry` parameter is deprecated and will be removed in the future.",
		)

	if recipients is None:
		recipients = []
	if cc is None:
		cc = []
	if bcc is None:
		bcc = []

	text_content = None
	if template:
		message, text_content = get_email_from_template(template, args)

	message = content or message

	if as_markdown:
		from frappe.utils import md_to_html

		message = md_to_html(message)

	if not delayed:
		now = True

	if communication and not (recipients or cc or bcc):
		frappe.throw(frappe._("At least one recipient is required"))

	from frappe.email.doctype.email_queue.email_queue import QueueBuilder

	recipients, cc, bcc, (sender,) = _user_ids_to_emails(recipients, cc, bcc, [sender])
	builder = QueueBuilder(
		recipients=recipients,
		sender=sender,
		subject=subject,
		message=message,
		text_content=text_content,
		reference_doctype=doctype or reference_doctype,
		reference_name=name or reference_name,
		add_unsubscribe_link=add_unsubscribe_link,
		unsubscribe_method=unsubscribe_method,
		unsubscribe_params=unsubscribe_params,
		unsubscribe_message=unsubscribe_message,
		attachments=attachments,
		reply_to=reply_to,
		cc=cc,
		bcc=bcc,
		message_id=message_id,
		in_reply_to=in_reply_to,
		send_after=send_after,
		expose_recipients=expose_recipients,
		send_priority=send_priority,
		queue_separately=queue_separately,
		communication=communication,
		read_receipt=read_receipt,
		is_notification=is_notification,
		inline_images=inline_images,
		header=header,
		print_letterhead=print_letterhead,
		with_container=with_container,
		email_read_tracker_url=email_read_tracker_url,
		x_priority=x_priority,
		email_headers=email_headers,
		raw_html=raw_html,
		add_css=add_css,
		redact_message_after_send=redact_message_after_send,
		wrapper=wrapper,
		auto_submitted=auto_submitted,
	)

	# build email queue and send the email if send_now is True.

	q = builder.process(send_now=False)
	if now and q:
		frappe.db.after_commit.add(q.send)
	return q


def _user_ids_to_emails(*address_lists):
	"""Replace user IDs with the user's email, for callers that still pass IDs (as recipients or sender).
	Removed in v18."""
	from frappe.deprecation_dumpster import deprecation_warning
	from frappe.utils import split_emails

	address_lists = [split_emails(r) if isinstance(r, str) else list(r) for r in address_lists]
	# also look up values with an "@": a user whose ID is an old email may have a new one
	values = {value for addresses in address_lists for value in addresses} - set(frappe.STANDARD_USERS)
	if not values:
		return address_lists

	user_emails = {
		name: email
		for name, email in frappe.get_all(
			"User", filters={"name": ("in", list(values))}, fields=["name", "email"], as_list=True
		)
		if name != email
	}
	if user_emails:
		deprecation_warning(
			"2026-11-18", "v18", f"Pass emails to `sendmail`, not user IDs: {', '.join(user_emails)}"
		)

	return [[user_emails.get(value, value) for value in addresses] for addresses in address_lists]
