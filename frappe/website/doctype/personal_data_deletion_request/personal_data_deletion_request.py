# Copyright (c) 2019, Frappe Technologies and contributors
# License: MIT. See LICENSE

import json
import re

import frappe
from frappe import _
from frappe.core.doctype.user.user import rewrite_owner_fields
from frappe.core.utils import find
from frappe.model.document import Document
from frappe.utils import (
	add_days,
	get_datetime,
	get_email_addresses,
	get_fullname,
	get_user_by_email,
	now_datetime,
	time_diff_in_hours,
	validate_email_address,
)
from frappe.utils.logging import connection_for, is_log_doctype
from frappe.utils.user import get_system_managers
from frappe.utils.verified_command import get_signed_params, verify_request


class PersonalDataDeletionRequest(Document):
	_DOCTYPE_NAME = "Personal Data Deletion Request"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF
		from frappe.website.doctype.personal_data_deletion_step.personal_data_deletion_step import (
			PersonalDataDeletionStep,
		)

		anonymization_matrix: DF.Code | None
		deletion_steps: DF.Table[PersonalDataDeletionStep]
		email: DF.Data
		status: DF.Literal["Pending Verification", "Pending Approval", "On Hold", "Deleted"]
	# end: auto-generated types

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)

		user_data_fields = frappe.get_hooks("user_data_fields")

		# Log rows live in the log database, which the redaction `UPDATE` cannot reach.
		self.log_privacy_docs = [x for x in user_data_fields if is_log_doctype(x["doctype"])]
		self.user_data_fields = [x for x in user_data_fields if not is_log_doctype(x["doctype"])]
		self.full_match_privacy_docs = [x for x in self.user_data_fields if x.get("redact_fields")]
		self.partial_privacy_docs = [
			x for x in self.user_data_fields if x.get("partial") or not x.get("redact_fields")
		]
		self.anonymization_value_map = {
			"Code": "[REDACTED]: Removed due to Personal Data Deletion Request",
			"Data": "[REDACTED]",
			"Date": "1111-01-01",
			"Int": 0,
			"Phone": "+91 0000000000",
			"Name": "REDACTED",
		}

	def autoname(self):
		from frappe.model.naming import set_name_from_naming_options

		pattern = re.compile(
			r"^(([a-zA-Z]{1})|([a-zA-Z]{1}[a-zA-Z]{1})|"
			r"([a-zA-Z]{1}[0-9]{1})|([0-9]{1}[a-zA-Z]{1})|"
			r"([a-zA-Z0-9][-_.a-zA-Z0-9]{0,61}[a-zA-Z0-9]))\."
			r"([a-zA-Z]{2,13}|[a-zA-Z0-9-]{2,30}.[a-zA-Z]{2,3})$"
		)
		domain = frappe.local.site.replace("_", "-")
		site = domain if pattern.match(domain) else f"{domain}.com"
		autoname = f"format:deleted-user-{{####}}@{site}"
		set_name_from_naming_options(autoname, self)
		frappe.utils.validate_email_address(self.email, throw=True)

	def before_validate(self):
		self.email = self.email.strip().lower()

	def after_insert(self):
		self.send_verification_mail()

	def generate_url_for_confirmation(self):
		params = {"email": self.email, "name": self.name, "host_name": frappe.local.site}
		api = frappe.utils.get_url(
			"/api/method/frappe.website.doctype.personal_data_deletion_request"
			".personal_data_deletion_request.confirm_deletion"
		)
		url = f"{api}?{get_signed_params(params)}"

		if frappe.conf.developer_mode:
			print(f"URL generated for {self.doctype} {self.name}: {url}")

		return url

	def disable_user(self):
		user = frappe.get_doc("User", get_user_with_email(self.email))
		user.enabled = False
		user.save()

	def send_verification_mail(self):
		url = self.generate_url_for_confirmation()

		frappe.sendmail(
			recipients=self.email,
			subject=_("Confirm Deletion of Account"),
			template="delete_data_confirmation",
			args={
				"email": self.email,
				"name": self.name,
				"host_name": frappe.utils.get_url(),
				"link": url,
			},
			header=[_("Confirm Deletion of Account"), "green"],
		)

	def notify_system_managers(self):
		managers = set(get_system_managers(only_name=True))
		managers -= set(
			frappe.get_all(
				"Notification Settings",
				filters={"name": ("in", managers), "enable_email_notifications": 0},
				pluck="name",
			)
		)

		frappe.sendmail(
			recipients=get_email_addresses(managers),
			subject=_("User {0} has requested for data deletion").format(self.email),
			template="data_deletion_approval",
			args={"user": self.email, "url": frappe.utils.get_url(self.get_url())},
			header=[_("Approval Required"), "green"],
		)

	def validate_data_anonymization(self):
		frappe.only_for("System Manager")

		if self.status != "Pending Approval":
			frappe.throw(_("This request has not yet been approved by the user."))

	@frappe.whitelist(methods=["POST"])
	def trigger_data_deletion(self):
		"""Redact user data defined in current site's hooks under `user_data_fields`"""
		self.validate_data_anonymization()
		self.disable_user()
		self.anonymize_data()
		self.notify_user_after_deletion()

	def anonymize_data(self):
		return frappe.enqueue_doc(
			self.doctype,
			self.name,
			"_anonymize_data",
			queue="long",
			timeout=3000,
			now=frappe.in_test,
		)

	def notify_user_after_deletion(self):
		frappe.sendmail(
			recipients=self.email,
			subject=_("Your account has been deleted"),
			template="account_deletion_notification",
			args={
				"email": self.email,
				"host_name": frappe.utils.get_url(),
			},
			header=[_("Your account has been deleted"), "green"],
		)

	def add_deletion_steps(self):
		if self.deletion_steps:
			return

		for step in self.full_match_privacy_docs + self.partial_privacy_docs + self.log_privacy_docs:
			row_data = {
				"status": "Pending",
				"document_type": step.get("doctype"),
				"partial": step.get("partial", False),
				"fields": json.dumps(step.get("redact_fields", [])),
				"filtered_by": step.get("filtered_by") or "",
			}
			self.append("deletion_steps", row_data)

		self.anonymization_matrix = json.dumps(self.anonymization_value_map, indent=4)
		self.save()
		self.reload()

	def delete_log_data(self, email):
		"""Delete this user's rows from every log DocType in `user_data_fields`, and commit."""
		for ref in self.log_privacy_docs:
			doctype = ref["doctype"]
			meta = frappe.get_meta(doctype)

			# Creates the table when nothing has been logged on this site yet, so a user
			# cannot be left undeletable by the absence of the rows being deleted.
			log_db = connection_for(doctype)

			# A log DocType may record the user in `owner`, in `user`, or in both.
			columns = [ref["filter_by"]] if ref.get("filter_by") else ["owner", "user"]
			swept = False

			for column in columns:
				if column not in log_db.DEFAULT_COLUMNS and not meta.get_field(column):
					continue

				log_db.delete(doctype, {column: ("in", get_user_values(self.user, email))})
				swept = True

			# Deleting nothing because no column exists is a broken `user_data_fields` entry,
			# not a user who happens to have no rows, and must not be reported as done.
			if not swept:
				frappe.throw(
					_("{0} has no field to identify the user by. Tried: {1}.").format(
						doctype, ", ".join(columns)
					),
					title=_("Invalid Personal Data Deletion Configuration"),
				)

			log_db.commit()
			self.set_step_status(doctype)

	def redact_partial_match_data(self, doctype):
		self.__redact_partial_match_data(doctype)
		self.rename_documents(doctype)

	def rename_documents(self, doctype):
		if not doctype.get("rename"):
			return

		def new_name(email, number):
			email_user, domain = email.split("@")
			return f"{email_user}-{number}@{domain}"

		filter_by = doctype.get("filter_by", "owner")
		values = get_user_values(self.user, self.email)

		for i, name in enumerate(
			frappe.get_all(doctype["doctype"], filters={filter_by: ("in", values)}, pluck="name")
		):
			frappe.rename_doc(
				doctype["doctype"], name, new_name(self.anon, i + 1), force=True, show_alert=False
			)

	def redact_full_match_data(self, ref, email):
		"""Replaces the entire field value by the values set in the anonymization_value_map"""
		filter_by = ref.get("filter_by", "owner")

		docs = frappe.get_all(
			ref["doctype"],
			filters={filter_by: ("in", get_user_values(self.user, email))},
			fields=["name", filter_by],
		)

		# skip if there are no Documents
		if not docs:
			return

		self.anonymize_fields_dict = self.generate_anonymization_dict(ref)

		for doc in docs:
			self.redact_doc(doc, ref)

	def generate_anonymization_dict(self, ref):
		anonymize_fields_dict = {}
		meta = frappe.get_meta(ref["doctype"])

		for field in ref.get("redact_fields", []):
			field_details = meta.get_field(field)

			if not field_details:
				print(f"Incorrect personal_field {field} defined in hooks")
				continue

			field_value = (
				self.anon
				if field_details.unique
				else (
					self.anonymization_value_map.get(field_details.options)
					or self.anonymization_value_map.get(field_details.fieldtype)
					or field
				)
			)
			anonymize_fields_dict[field] = field_value

		return anonymize_fields_dict

	def redact_doc(self, doc, ref):
		filter_by = ref.get("filter_by", "owner")
		meta = frappe.get_meta(ref["doctype"])
		filter_by_meta = meta.get_field(filter_by)

		if filter_by_meta and filter_by_meta.fieldtype != "Link":
			value = doc[filter_by]
			if self.email_regex.search(value):
				value = re.sub(self.email_regex, self.anon, value)
				value = re.sub(self.full_name_regex, self.anonymization_value_map["Data"], value)
				self.anonymize_fields_dict[filter_by] = value

		frappe.db.set_value(
			ref["doctype"],
			doc["name"],
			self.anonymize_fields_dict,
			modified_by="Administrator",
		)

		if ref.get("rename") and doc["name"] != self.anon:
			frappe.rename_doc(ref["doctype"], doc["name"], self.anon, force=True, show_alert=False)

	def _anonymize_data(self, email=None, anon=None, set_data=True, commit=False):
		email = email or self.email
		anon = anon or self.name

		if set_data:
			self.__set_anonymization_data(email, anon)

		self.add_deletion_steps()

		self.full_match_doctypes = (
			doc
			for doc in self.full_match_privacy_docs
			if filter(lambda x: x.document_type == doc and x.status == "Pending", self.deletion_steps)
		)

		self.partial_match_doctypes = (
			doc
			for doc in self.partial_privacy_docs
			if filter(lambda x: x.document_type == doc and x.status == "Pending", self.deletion_steps)
		)

		for doctype in self.full_match_doctypes:
			self.redact_full_match_data(doctype, email)
			self.set_step_status(doctype["doctype"])
			if commit:
				frappe.db.commit()

		for doctype in self.partial_match_doctypes:
			self.redact_partial_match_data(doctype)
			self.set_step_status(doctype["doctype"])
			if commit:
				frappe.db.commit()

		# Must run before the rename, which rewrites `owner` to the anonymised name.
		self.delete_log_data(email)

		if validate_email_address(self.user):
			frappe.flags.in_personal_data_deletion = True
			try:
				frappe.rename_doc("User", self.user, anon, force=True, show_alert=False)
			finally:
				frappe.flags.in_personal_data_deletion = False
			rewrite_owner_fields(self.user, anon, commit=commit)

		pending = [step.document_type for step in self.deletion_steps if step.status != "Deleted"]

		if pending:
			frappe.throw(
				_("Data deletion is incomplete for: {0}").format(", ".join(pending)),
				title=_("Personal Data Deletion Failed"),
			)

		self.db_set("status", "Deleted")

		if commit:
			frappe.db.commit()

	def set_step_status(self, step, status="Deleted"):
		del_step = find(self.deletion_steps, lambda x: x.document_type == step and x.status != status)

		if not del_step:
			del_step = find(self.deletion_steps, lambda x: x.document_type == step)

		del_step.status = status
		self.save()
		self.reload()

	def __set_anonymization_data(self, email, anon):
		self.anon = anon or self.name
		self.user = get_user_with_email(email)
		self.full_name = get_fullname(self.user)
		self.email_regex = get_pattern(email)
		self.full_name_regex = get_pattern(self.full_name)
		self.is_full_name_set = email != self.full_name
		self.anonymization_value_map["Email"] = self.anon

	def __redact_partial_match_data(self, doctype):
		match_fields = []
		editable_text_fields = {
			"Small Text",
			"Text",
			"Text Editor",
			"Code",
			"HTML Editor",
			"Markdown Editor",
			"Long Text",
			"Data",
		}

		for df in frappe.get_meta(doctype["doctype"]).fields:
			if df.fieldtype not in editable_text_fields:
				continue

			match_fields += [
				f"`{df.fieldname}`= REPLACE(REPLACE(`{df.fieldname}`, %(name)s,"
				f" 'REDACTED'), %(email)s, '{self.anon}')",
			]

		filter_by = doctype.get("filter_by", "owner")
		update_predicate = f"SET  {', '.join(match_fields)}"
		where_predicate = "" if doctype.get("strict") else f"WHERE `{filter_by}` IN %(values)s"

		frappe.db.sql(
			f"UPDATE `tab{doctype['doctype']}` {update_predicate} {where_predicate}",
			{
				"name": self.full_name,
				"email": self.email,
				"values": get_user_values(self.user, self.email),
			},
		)

	@frappe.whitelist(methods=["POST"])
	def put_on_hold(self):
		frappe.only_for("System Manager")
		self.db_set("status", "On Hold")


def process_data_deletion_request():
	auto_account_deletion = frappe.db.get_single_value("Website Settings", "auto_account_deletion")
	if auto_account_deletion < 1:
		return

	requests = frappe.get_all(
		"Personal Data Deletion Request", filters={"status": "Pending Approval"}, pluck="name"
	)

	for request in requests:
		doc = frappe.get_doc("Personal Data Deletion Request", request)
		if time_diff_in_hours(get_datetime(), doc.creation) >= auto_account_deletion:
			doc.add_comment(
				"Comment",
				_(
					"The User record for this request has been auto-deleted due to inactivity by system admins."
				),
			)
			doc.trigger_data_deletion()


def remove_unverified_record():
	frappe.db.sql(
		"""
		DELETE FROM `tabPersonal Data Deletion Request`
		WHERE `status` = 'Pending Verification'
		AND `creation` < %(cutoff)s""",
		{"cutoff": add_days(now_datetime(), -7)},
	)


@frappe.whitelist(allow_guest=True, methods=["GET"], rate_limit=None)  # nosemgrep: guest-whitelisted-method
def confirm_deletion(email: str, name: str, host_name: str):
	if not verify_request():
		return

	doc = frappe.get_doc("Personal Data Deletion Request", name)
	host_name = frappe.utils.get_url()

	if doc.status == "Pending Verification":
		doc.status = "Pending Approval"
		doc.save(ignore_permissions=True)
		doc.notify_system_managers()
		frappe.db.commit()
		frappe.respond_as_web_page(
			_("Confirmed"),
			_("The process for deletion of {0} data associated with {1} has been initiated.").format(
				host_name, email
			),
			indicator_color="green",
		)

	else:
		frappe.respond_as_web_page(
			_("Link Expired"),
			_("This link has already been activated for verification."),
			indicator_color="red",
		)


def get_user_with_email(email: str) -> str:
	if user := get_user_by_email(email):
		return user

	frappe.throw(_("No user has the email {0}").format(email), frappe.DoesNotExistError)


def get_user_values(user: str, email: str) -> tuple[str, ...]:
	"""The user's ID and email: configured columns hold one or the other (`owner` the ID, `email_id`
	the email, `attached_to_name` the ID of the User record), and neither can belong to another user."""
	return tuple(dict.fromkeys((user, email)))


def get_pattern(full_match):
	return re.compile(rf"(?<!\.)\b{re.escape(full_match)}\b(?!\.)", re.IGNORECASE)
