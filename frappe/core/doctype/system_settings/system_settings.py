# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe
import frappe.defaults
from frappe import _
from frappe.model import no_value_fields
from frappe.model.document import Document
from frappe.utils import cint, today, validate_time_zone

MAX_SUBMISSION_QUEUE_TIMEOUT = 3600


class SystemSettings(Document):
	_DOCTYPE_NAME = "System Settings"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.core.doctype.mcp_access_role.mcp_access_role import MCPAccessRole
		from frappe.types import DF

		additional_mcp_roles: DF.TableMultiSelect[MCPAccessRole]
		agent_instructions: DF.LongText | None
		allow_clearing_link_fields: DF.Check
		allow_consecutive_login_attempts: DF.Int
		allow_error_traceback: DF.Check
		allow_guests_to_upload_files: DF.Check
		allow_login_after_fail: DF.Int
		allow_login_using_mobile_number: DF.Check
		allow_login_using_user_name: DF.Check
		allow_multiple_accounts: DF.Check
		allowed_doctypes_for_guest_uploads: DF.SmallText | None
		allowed_file_extensions: DF.SmallText | None
		app_name: DF.Data | None
		apply_strict_user_permissions: DF.Check
		attach_view_link: DF.Check
		backup_limit: DF.Int
		bypass_2fa_for_retricted_ip_users: DF.Check
		bypass_restrict_ip_check_if_2fa_enabled: DF.Check
		country: DF.Link | None
		currency: DF.Link | None
		currency_precision: DF.Literal["", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"]
		date_format: DF.Literal[
			"yyyy-mm-dd", "dd-mm-yyyy", "dd/mm/yyyy", "dd.mm.yyyy", "mm/dd/yyyy", "mm-dd-yyyy"
		]
		default_app: DF.Literal[None]
		delete_background_exported_reports_after: DF.Int
		deny_multiple_sessions: DF.Check
		disable_change_log_notification: DF.Check
		disable_document_sharing: DF.Check
		disable_product_suggestion: DF.Check
		disable_standard_email_footer: DF.Check
		disable_system_update_notification: DF.Check
		disable_user_pass_login: DF.Check
		disallow_email_change: DF.Check
		document_share_key_expiry: DF.Int
		dormant_days: DF.Int
		email_footer_address: DF.SmallText | None
		email_retry_limit: DF.Int
		enable_combobox_link_field: DF.Check
		enable_mcp: DF.Check
		enable_onboarding: DF.Check
		enable_password_policy: DF.Check
		enable_scheduler: DF.Check
		enable_snapshot_reports: DF.Check
		enable_telemetry: DF.Check
		enable_two_factor_auth: DF.Check
		encrypt_backup: DF.Check
		first_day_of_the_week: DF.Literal[
			"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"
		]
		float_precision: DF.Literal["", "2", "3", "4", "5", "6", "7", "8", "9"]
		force_user_to_reset_password: DF.Int
		force_web_capture_mode_for_uploads: DF.Check
		frequency: DF.Literal["Daily", "Weekly"]
		hide_empty_read_only_fields: DF.Check
		hide_footer_in_auto_email_reports: DF.Check
		language: DF.Link
		link_field_results_limit: DF.Int
		list_view_style: DF.Literal["Classic List View", "Modern List View"]
		log_api_requests: DF.Check
		login_with_email_link: DF.Check
		login_with_email_link_expiry: DF.Int
		logout_on_password_reset: DF.Check
		max_accounts_per_browser: DF.Int
		max_auto_email_report_per_user: DF.Int
		max_file_size: DF.Int
		max_report_rows: DF.Int
		max_signups_allowed_per_hour: DF.Int
		max_zip_extract_size: DF.Int
		minimum_password_score: DF.Literal["1", "2", "3", "4"]
		number_format: DF.Literal[
			"#,###.##",
			"#.###,##",
			"# ###.##",
			"# ###,##",
			"#'###.##",
			"#, ###.##",
			"#,##,###.##",
			"#,###.###",
			"#.###",
			"#,###",
		]
		only_allow_system_managers_to_upload_public_files: DF.Check
		otp_issuer_name: DF.Data | None
		otp_sms_template: DF.SmallText | None
		password_reset_limit: DF.Int
		rate_limit_email_link_login: DF.Int
		reset_password_link_expiry_duration: DF.Duration | None
		reset_password_template: DF.Link | None
		rounding_method: DF.Literal["Banker's Rounding (legacy)", "Banker's Rounding", "Commercial Rounding"]
		server_name: DF.Data | None
		session_expiry: DF.Data | None
		setup_complete: DF.Check
		show_absolute_datetime_in_timeline: DF.Check
		show_external_link_warning: DF.Literal["Never", "Ask", "Always"]
		store_attached_pdf_document: DF.Check
		strip_exif_metadata_from_uploaded_images: DF.Check
		submission_queue_timeout: DF.Int
		sync_in_batch: DF.Check
		sync_timeout: DF.Int
		time_format: DF.Literal["HH:mm:ss", "HH:mm"]
		time_zone: DF.Literal[None]
		two_factor_method: DF.Literal["OTP App", "SMS", "Email"]
		use_classic_charts: DF.Check
		use_number_format_from_currency: DF.Check
		welcome_email_template: DF.Link | None
	# end: auto-generated types

	def validate(self):
		from frappe.twofactor import toggle_two_factor_auth

		enable_password_policy = cint(self.enable_password_policy)
		minimum_password_score = cint(getattr(self, "minimum_password_score", 0))
		if enable_password_policy and minimum_password_score <= 0:
			frappe.throw(_("Please select Minimum Password Score"))
		elif not enable_password_policy:
			self.minimum_password_score = ""

		if self.time_zone and self.has_value_changed("time_zone"):
			validate_time_zone(self.time_zone)

		if self.session_expiry:
			parts = self.session_expiry.split(":")
			if len(parts) != 2 or not (cint(parts[0]) or cint(parts[1])):
				frappe.throw(_("Session Expiry must be in format {0}").format("hh:mm"))

		if self.has_value_changed("enable_two_factor_auth"):
			if self.enable_two_factor_auth:
				if self.two_factor_method == "SMS":
					if not frappe.db.get_single_value("SMS Settings", "sms_gateway_url"):
						frappe.throw(
							_(
								"Please setup SMS before setting it as an authentication method, via SMS Settings"
							)
						)
				toggle_two_factor_auth(True, roles=["All"])

		if not self.enable_two_factor_auth:
			self.bypass_2fa_for_retricted_ip_users = 0
			self.bypass_restrict_ip_check_if_2fa_enabled = 0

		frappe.flags.update_last_reset_password_date = False
		if self.force_user_to_reset_password and not cint(
			frappe.db.get_single_value("System Settings", "force_user_to_reset_password")
		):
			frappe.flags.update_last_reset_password_date = True

		self.validate_user_pass_login()
		self.validate_backup_limit()
		self.validate_file_extensions()
		self.validate_otp_sms_template()
		self.validate_max_accounts_per_browser()

		if not self.link_field_results_limit:
			self.link_field_results_limit = 10

		if self.link_field_results_limit > 50:
			self.link_field_results_limit = 50
			label = self.meta.get_translated_label("link_field_results_limit")
			frappe.msgprint(
				_("{0} can not be more than {1}").format(label, 50), alert=True, indicator="yellow"
			)
		self.validate_snapshot_reports()
		self.validate_submission_queue_timeout()

	def validate_otp_sms_template(self):
		if not self.enable_two_factor_auth or self.two_factor_method != "SMS" or not self.otp_sms_template:
			return

		if "{{otp}}" not in self.otp_sms_template.replace(" ", ""):
			frappe.throw(
				_("OTP SMS Template must contain <code>{0}</code> placeholder to insert the OTP.").format(
					"{{otp}}"
				)
			)

	def validate_max_accounts_per_browser(self):
		if self.allow_multiple_accounts and cint(self.max_accounts_per_browser) < 2:
			frappe.throw(
				_("{0} must be at least 2.").format(
					self.meta.get_translated_label("max_accounts_per_browser")
				),
				title=_("Invalid Value"),
			)

	def validate_user_pass_login(self):
		if not self.disable_user_pass_login:
			return

		social_login_enabled = frappe.db.exists("Social Login Key", {"enable_social_login": 1})
		ldap_enabled = frappe.db.get_single_value("LDAP Settings", "enabled")

		if not (social_login_enabled or ldap_enabled or self.login_with_email_link):
			frappe.throw(
				_(
					"Please enable atleast one Social Login Key or LDAP or Login With Email Link before disabling username/password based login."
				)
			)

	def validate_backup_limit(self):
		if not self.backup_limit or self.backup_limit < 1:
			frappe.msgprint(_("Number of backups must be greater than zero."), alert=True)
			self.backup_limit = 1

	def validate_file_extensions(self):
		if not self.allowed_file_extensions:
			return

		self.allowed_file_extensions = "\n".join(
			ext.strip().upper() for ext in self.allowed_file_extensions.strip().splitlines()
		)

	def on_update(self):
		self.set_defaults()
		clear_system_settings_cache()

		if frappe.flags.update_last_reset_password_date:
			update_last_reset_password_date()

	def set_defaults(self):
		from frappe.translate import set_default_language

		for df in self.meta.get("fields"):
			if df.fieldtype not in no_value_fields and self.has_value_changed(df.fieldname):
				frappe.db.set_default(df.fieldname, self.get(df.fieldname))

		if self.language:
			set_default_language(self.language)

	def validate_snapshot_reports(self):
		old_doc = self.get_doc_before_save()
		if (old_doc.enable_snapshot_reports != self.enable_snapshot_reports) or (
			old_doc.frequency != self.frequency
		):
			snapshot_report_scheduler(self.enable_snapshot_reports, self.frequency)

	def validate_submission_queue_timeout(self):
		if cint(self.submission_queue_timeout) > MAX_SUBMISSION_QUEUE_TIMEOUT:
			label = self.meta.get_translated_label("submission_queue_timeout")
			frappe.throw(
				_("{0} cannot be more than {1} seconds (1 hour)").format(label, MAX_SUBMISSION_QUEUE_TIMEOUT),
				title=_("Invalid Submission Queue Timeout"),
			)


def update_last_reset_password_date():
	frappe.db.sql(
		""" UPDATE `tabUser`
		SET
			last_password_reset_date = %s
		WHERE
			last_password_reset_date is null""",
		today(),
	)


@frappe.whitelist(methods=["GET", "POST"])
def load():
	from frappe.utils.momentjs import get_all_timezones

	if "System Manager" not in frappe.get_roles():
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	defaults = {}

	for df in frappe.get_meta("System Settings").get("fields"):
		if df.fieldtype in ("Select", "Data"):
			defaults[df.fieldname] = get_system_settings(df.fieldname)

	return {"timezones": get_all_timezones(), "defaults": defaults}


def get_system_settings(key: str):
	"""Return the value associated with the given `key` from System Settings DocType."""
	if not (system_settings := getattr(frappe.local, "system_settings", None)):
		try:
			system_settings = frappe.client_cache.get_doc("System Settings")
			frappe.local.system_settings = system_settings
		except frappe.DoesNotExistError:  # possible during new install
			frappe.clear_last_message()
			return

	return system_settings.get(key)


def clear_system_settings_cache():
	frappe.client_cache.delete_value(frappe.get_document_cache_key("System Settings", "System Settings"))
	frappe.cache.delete_value("system_settings")
	frappe.cache.delete_value("time_zone")


def sync_system_settings():
	if frappe.db.get_single_value("System Settings", "currency") is None:
		frappe.db.set_single_value("System Settings", "currency", frappe.defaults.get_defaults()["currency"])


def disable_duckdb_cron_job():
	if event := frappe.db.get_all("Scheduler Event", {"scheduled_against": "DuckDB Sync"}, pluck="name"):
		event = event[0]
		frappe.db.delete("Scheduled Job Type", {"scheduler_event": event})
		frappe.db.delete("Scheduler Event", event)


def enable_duckdb_cron_job(frequency: str = "Weekly"):
	cron_format = "0 0 * * *" if frequency == "Daily" else "0 0 * * 0"
	method = "frappe.database.duckdb.database.start_duckdb_sync"

	# schedule cron job
	event = frappe.get_doc(
		{
			"doctype": "Scheduler Event",
			"scheduled_against": "DuckDB Sync",
			"method": method,
		}
	).insert()
	frappe.get_doc(
		{
			"doctype": "Scheduled Job Type",
			"frequency": "Cron",
			"scheduler_event": event.name,
			"cron_format": cron_format,
			"method": method,
			"create_log": True,
		}
	).insert()


def snapshot_report_scheduler(enable: bool = False, frequency: str = "Weekly"):
	# trash old job and recreate
	disable_duckdb_cron_job()
	if enable:
		enable_duckdb_cron_job(frequency)
