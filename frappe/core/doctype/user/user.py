# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import secrets
import time
from collections.abc import Iterable, Iterator
from contextlib import nullcontext
from datetime import timedelta
from functools import cached_property, lru_cache
from typing import Any

import frappe
import frappe.defaults
import frappe.permissions
import frappe.share
import frappe.twofactor
from frappe import STANDARD_USERS, _, msgprint, throw
from frappe.apps import get_default_path
from frappe.core.doctype.user_type.user_type import user_linked_with_permission_on_doctype
from frappe.database import savepoint
from frappe.desk.doctype.notification_settings.notification_settings import (
	create_notification_settings,
	toggle_notifications,
)
from frappe.desk.notifications import clear_notifications
from frappe.model.document import Document, get_controller
from frappe.model.naming import make_autoname
from frappe.model.rename_doc import rename_doc
from frappe.query_builder import Criterion, DocType, Order, Table
from frappe.query_builder.functions import IfNull
from frappe.rate_limiter import rate_limit
from frappe.sessions import clear_sessions, hash_sid
from frappe.twofactor import should_run_2fa
from frappe.utils import (
	EMAIL_MATCH_PATTERN,
	cint,
	escape_html,
	flt,
	format_datetime,
	get_fullname,
	get_mail_sender,
	get_user_by_email,
	get_user_display_id,
	now_datetime,
	today,
	validate_time_zone,
)
from frappe.utils.background_jobs import get_queue, get_queue_args, get_running_jobs_in_queue
from frappe.utils.data import sha256_hash
from frappe.utils.html_utils import sanitize_html
from frappe.utils.password import (
	check_password,
	get_password_reset_limit,
	has_password,
	is_password_reused,
	verify_against_placeholder,
)
from frappe.utils.password import update_password as _update_password
from frappe.utils.user import get_system_managers
from frappe.website.utils import get_home_page, is_signup_disabled
from frappe.www.login import sanitize_redirect

desk_properties = (
	"search_bar",
	"notifications",
	"bulk_actions",
	"view_switcher",
	"form_sidebar",
	"form_navigation_buttons",
	"timeline",
	"dashboard",
	"report_split_view",
	"show_my_space",
	"dock_mode",
)


CONTACT_FIELDS = ("first_name", "last_name", "gender", "phone", "mobile_no", "email")
EMAIL_CHANGE_CODE_EXPIRY_MINUTES = 20
EMAIL_CHANGE_CODE_ATTEMPTS = 5


class User(Document):
	_DOCTYPE_NAME = "User"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.core.doctype.block_module.block_module import BlockModule
		from frappe.core.doctype.defaultvalue.defaultvalue import DefaultValue
		from frappe.core.doctype.has_role.has_role import HasRole
		from frappe.core.doctype.user_email.user_email import UserEmail
		from frappe.core.doctype.user_module_profile.user_module_profile import UserModuleProfile
		from frappe.core.doctype.user_role_profile.user_role_profile import UserRoleProfile
		from frappe.core.doctype.user_session_display.user_session_display import UserSessionDisplay
		from frappe.core.doctype.user_social_login.user_social_login import UserSocialLogin
		from frappe.types import DF

		active_sessions: DF.Table[UserSessionDisplay]
		allowed_in_mentions: DF.Check
		api_key: DF.Data | None
		api_secret: DF.Password | None
		bio: DF.SmallText | None
		birth_date: DF.Date | None
		block_modules: DF.Table[BlockModule]
		bulk_actions: DF.Check
		bypass_restrict_ip_check_if_2fa_enabled: DF.Check
		code_editor_type: DF.Literal["vscode", "vim", "emacs"]
		dashboard: DF.Check
		default_app: DF.Literal[None]
		default_workspace: DF.Link | None
		defaults: DF.Table[DefaultValue]
		desk_theme: DF.Literal["Light", "Dark", "Automatic"]
		dock_mode: DF.Literal["Floating", "Pinned"]
		document_follow_frequency: DF.Literal["Hourly", "Daily", "Weekly"]
		document_follow_notify: DF.Check
		email: DF.Data
		email_signature: DF.TextEditor | None
		enabled: DF.Check
		first_name: DF.Data
		follow_assigned_documents: DF.Check
		follow_commented_documents: DF.Check
		follow_created_documents: DF.Check
		follow_liked_documents: DF.Check
		follow_shared_documents: DF.Check
		form_navigation_buttons: DF.Check
		form_sidebar: DF.Check
		full_name: DF.Data | None
		gender: DF.Link | None
		home_settings: DF.Code | None
		interest: DF.SmallText | None
		language: DF.Link | None
		last_active: DF.Datetime | None
		last_ip: DF.ReadOnly | None
		last_known_versions: DF.Text | None
		last_login: DF.ReadOnly | None
		last_name: DF.Data | None
		last_password_reset_date: DF.Date | None
		last_reset_password_key_generated_on: DF.Datetime | None
		location: DF.Data | None
		login_after: DF.Int
		login_before: DF.Int
		logout_all_sessions: DF.Check
		middle_name: DF.Data | None
		mobile_no: DF.Data | None
		module_profile: DF.Link | None
		module_profiles: DF.TableMultiSelect[UserModuleProfile]
		mute_sounds: DF.Check
		new_password: DF.Password | None
		notifications: DF.Check
		onboarding_status: DF.SmallText | None
		phone: DF.Data | None
		redirect_url: DF.SmallText | None
		report_split_view: DF.Check
		reset_password_key: DF.Data | None
		restrict_ip: DF.SmallText | None
		role_profile_name: DF.Link | None
		role_profiles: DF.TableMultiSelect[UserRoleProfile]
		roles: DF.Table[HasRole]
		search_bar: DF.Check
		send_me_a_copy: DF.Check
		send_read_receipt: DF.Check
		send_welcome_email: DF.Check
		show_absolute_datetime_in_timeline: DF.Check
		show_my_space: DF.Check
		simultaneous_sessions: DF.Int
		social_logins: DF.Table[UserSocialLogin]
		thread_notify: DF.Check
		time_zone: DF.Autocomplete | None
		timeline: DF.Check
		unsubscribed: DF.Check
		user_emails: DF.Table[UserEmail]
		user_image: DF.AttachImage | None
		user_type: DF.Link | None
		username: DF.Data | None
		view_switcher: DF.Check
	# end: auto-generated types

	__new_password = None

	@cached_property
	def active_sessions(self):
		sessions = frappe.qb.DocType("Sessions")
		if self.name != frappe.session.user:
			# sec: only allow users to see their sessions.
			return []

		sessions_data = (
			frappe.qb.from_(sessions)
			.select(sessions.user, sessions.sessiondata, sessions.sid)
			.where(sessions.user == self.name)
		).run(as_dict=True)

		def mask(sid_hash: str):
			return sid_hash[:4] + "*" * 10

		# `sessions.sid` is the stored hash, so compare against the hash of the current sid
		current_sid_hash = hash_sid(frappe.session.sid)

		session_docs = []
		for session in sessions_data:
			data = frappe.parse_json(session.sessiondata)
			session_docs.append(
				{
					"name": session.sid,
					"id": mask(session.sid),
					"owner": session.user,
					"modified_by": session.user,
					"ip_address": data.session_ip,
					"last_updated": data.last_updated,
					"is_current": session.sid == current_sid_hash,
					"session_created": data.creation,
					"user_agent": data.user_agent,
				}
			)
		return session_docs

	def __setup__(self):
		# because it is handled separately
		self.flags.ignore_save_passwords = ["new_password"]

	def autoname(self):
		if self.get("is_admin") or self.get("is_guest"):
			self.name = self.first_name
		elif frappe.in_test and self._email_as_id_in_test():
			self.email = self.email.strip().lower()
			self.name = self.email
		elif self.meta.autoname != "hash":
			self.name = make_autoname("hash", self.doctype)

	def _email_as_id_in_test(self) -> bool:
		if self.flags.email_as_id:
			return True
		if self.flags.random_id:
			return False
		return email_as_user_id_in_tests()

	def onload(self):
		from frappe.utils.modules import get_blockable_module_names

		if self.name == frappe.session.user and _can_request_email_change():
			self.set_onload("can_request_email_change", True)

			if provider := next(
				(d.provider for d in self.social_logins if d.provider != "frappe" and d.userid), None
			):
				self.set_onload(
					"social_login_provider",
					frappe.db.get_value("Social Login Key", provider, "provider_name")
					or _("an external account"),
				)

		if not self.has_permlevel_access_to("block_modules", permission_type="write"):
			return

		self.set_onload(
			"all_modules", get_blockable_module_names(blocked=[d.module for d in self.block_modules])
		)

	def before_insert(self):
		self.flags.in_insert = True
		throttle_user_creation()

	def after_insert(self):
		create_notification_settings(self.name)
		frappe.cache.delete_key("users_for_mentions")
		frappe.cache.delete_key("enabled_users")

	def validate(self):
		if self.new_password:
			self.__new_password = self.new_password
		self.new_password = ""

		if not frappe.in_test:
			self.password_strength_test()

		self.validate_email()
		if self.is_new():
			self.validate_id_is_not_another_users_email()

		self.move_role_profile_name_to_role_profiles()
		self.populate_role_profile_roles()
		self.check_roles_added()
		self.set_system_user()
		self.clean_name()
		self.set_full_name()
		self.check_enable_disable()
		self.ensure_unique_roles()
		self.ensure_unique_role_profiles()
		self.sync_role_profile_name()
		self.remove_all_roles_for_guest()
		self.validate_username()
		self.remove_disabled_roles()
		self.validate_user_email_inbox()
		if self.user_emails:
			ask_pass_update()
		self.move_module_profile_to_module_profiles()
		self.ensure_unique_module_profiles()
		self.sync_module_profile()
		self.populate_module_profile_modules()
		self.validate_user_image()
		self.set_time_zone()
		if self.restrict_ip and self.has_value_changed("restrict_ip"):
			self.validate_ip_addr()

		if self.language == "Loading...":
			self.language = None

		if self.default_app and self.default_app not in frappe.get_installed_apps():
			self.default_app = ""

		self.set_frappe_social_login_userid()

	def disable_email_fields_if_user_disabled(self):
		if not self.enabled:
			self.thread_notify = 0
			self.send_me_a_copy = 0
			self.allowed_in_mentions = 0

	@frappe.whitelist(methods=["POST"])
	def populate_role_profile_roles(self):
		if not self.role_profiles:
			return

		if self.name in STANDARD_USERS:
			self.role_profiles = []
			return

		new_roles = set()
		for role_profile in self.role_profiles:
			role_profile = frappe.get_cached_doc("Role Profile", role_profile.role_profile)
			new_roles.update(role.role for role in role_profile.roles)

		# Remove invalid roles and add new ones
		self.roles = [r for r in self.roles if r.role in new_roles]
		self.append_roles(*new_roles)
		assert all(r.role in new_roles for r in self.roles), (
			"roles synced from role profiles must all belong to those profiles"
		)

	def move_role_profile_name_to_role_profiles(self):
		"""This handles old role_profile_name field if programatically set.

		This behaviour will be removed in future versions."""
		if not self.role_profile_name or not self.has_value_changed("role_profile_name"):
			return

		current_role_profiles = {r.role_profile for r in self.role_profiles}
		if self.role_profile_name in current_role_profiles:
			self.role_profile_name = None
			return

		from frappe.deprecation_dumpster import deprecation_warning

		deprecation_warning(
			"unknown",
			"v16",
			"The field `role_profile_name` is deprecated and will be removed in v16, use `role_profiles` child table instead.",
		)
		self.append("role_profiles", {"role_profile": self.role_profile_name})
		self.role_profile_name = None

	def sync_role_profile_name(self):
		"""Keep deprecated role_profile_name in sync for list view display."""
		self.role_profile_name = self.role_profiles[0].role_profile if self.role_profiles else None

	def populate_module_profile_modules(self) -> None:
		"""Block only the modules that every selected module profile blocks."""
		if not self.module_profiles:
			return

		modules = _get_modules_blocked_by_profiles([p.module_profile for p in self.module_profiles])
		self.set("block_modules", [{"module": module} for module in modules])

	def move_module_profile_to_module_profiles(self) -> None:
		"""Handle the deprecated module_profile field when it is set programmatically.

		Setting it replaces all module profiles with that one; clearing it removes them all."""
		if not self.has_value_changed("module_profile"):
			return

		if self.is_new() and (
			not self.module_profile or self.module_profile in {p.module_profile for p in self.module_profiles}
		):
			return

		from frappe.deprecation_dumpster import deprecation_warning

		deprecation_warning(
			"2026-12-10",
			"v19",
			"The field `module_profile` is deprecated, use `module_profiles` child table instead.",
		)
		self.set("module_profiles", [{"module_profile": self.module_profile}] if self.module_profile else [])

	def ensure_unique_module_profiles(self) -> None:
		seen = set()
		for row in list(self.module_profiles):
			if row.module_profile in seen:
				self.module_profiles.remove(row)
			seen.add(row.module_profile)

	def sync_module_profile(self) -> None:
		"""Keep deprecated module_profile in sync for existing readers."""
		self.module_profile = self.module_profiles[0].module_profile if self.module_profiles else None

	def validate_user_image(self):
		if self.user_image and len(self.user_image) > 2000:
			frappe.throw(_("Not a valid User Image."))

	def _previous_email(self) -> str | None:
		previous = self.get_doc_before_save()
		if previous and previous.email != self.email:
			return previous.email

	def on_update(self):  # nosemgrep: frappe-modifying-but-not-comitting
		sync_contact = any(self.has_value_changed(field) for field in CONTACT_FIELDS)
		old_email = self._previous_email()

		# clear new password
		self.share_with_self()
		clear_notifications(user=self.name)
		frappe.clear_cache(user=self.name)
		self.send_password_notification(self.__new_password)
		self.__new_password = None
		if sync_contact:
			frappe.enqueue(
				"frappe.core.doctype.user.user.create_contact",
				user=self,
				ignore_mandatory=True,
				old_email=old_email,
				now=frappe.in_test or frappe.flags.in_install or bool(old_email),
				enqueue_after_commit=True,
			)

		# Set user selected timezone
		if self.time_zone:
			frappe.defaults.set_default("time_zone", self.time_zone, self.name)

		if self.has_value_changed("language"):
			locale_keys = ("date_format", "time_format", "number_format", "first_day_of_the_week")
			if self.language:
				language = frappe.get_doc("Language", self.language)
				for key in locale_keys:
					value = language.get(key)
					if value:
						frappe.defaults.set_default(key, value, self.name)
			else:
				for key in locale_keys:
					frappe.defaults.clear_default(key, parent=self.name)

		if self.has_value_changed("enabled"):
			frappe.cache.delete_key("users_for_mentions")
			frappe.cache.delete_key("enabled_users")
		elif self.has_value_changed("allowed_in_mentions") or self.has_value_changed("user_type"):
			frappe.cache.delete_key("users_for_mentions")

		if self.has_value_changed("user_type"):
			clear_sessions(user=self.name, force=True)

	def has_website_permission(self, ptype, user, verbose=False):
		"""Return True if current user is the session user."""
		return self.name == frappe.session.user

	def clean_name(self):
		for field in ("first_name", "middle_name", "last_name"):
			if field_value := self.get(field):
				self.set(field, sanitize_html(field_value, always_sanitize=True, disallowed_tags="*"))

	def set_full_name(self):
		self.full_name = " ".join(p for p in [self.first_name, self.middle_name, self.last_name] if p)

	def check_enable_disable(self):
		# do not allow disabling administrator/guest
		if not cint(self.enabled) and self.name in STANDARD_USERS:
			frappe.throw(_("User {0} cannot be disabled").format(self.name))

		if not cint(self.enabled):
			self.end_sessions()

		# toggle notifications based on the user's status
		toggle_notifications(self.name, enable=cint(self.enabled), ignore_permissions=True)
		self.disable_email_fields_if_user_disabled()

	def end_sessions(self):
		"""Log the user out everywhere, also when disabled from the CLI or a background job."""
		if login_manager := getattr(frappe.local, "login_manager", None):
			login_manager.logout(user=self.name)
		else:
			log_out_after_commit(self.name)

	def set_new_password(self, new_password=None):
		"""Set New Password for user"""
		if new_password and not self.flags.in_insert:
			_update_password(user=self.name, pwd=new_password, logout_all_sessions=self.logout_all_sessions)
			self.last_password_reset_date = today()
			frappe.db.set_value(
				"User",
				self.name,
				"last_password_reset_date",
				self.last_password_reset_date,
				update_modified=False,
			)

			if frappe.session.user != self.name:
				from frappe.desk.doctype.notification_log.notification_log import (
					enqueue_create_notification,
				)
				from frappe.utils import get_fullname

				enqueue_create_notification(
					[self.name],
					{
						"type": "Alert",
						"document_type": "User",
						"document_name": self.name,
						"from_user": frappe.session.user,
						"subject": _("Your password was changed by {0}").format(
							get_fullname(frappe.session.user)
						),
					},
				)

			outgoing_email_exists = frappe.db.exists(
				"Email Account", {"default_outgoing": 1, "awaiting_password": 0}
			)
			if outgoing_email_exists:
				email_message = _(
					"Your password has been changed and you might have been logged out of all systems.<br>Please contact the Administrator for further assistance."
				)
				user_email = frappe.db.get_value("User", self.name, "email")
				frappe.sendmail(
					recipients=[user_email],
					subject=_("Security Alert: Your password has been changed."),
					content=email_message,
				)

	def set_system_user(self):
		"""For the standard users like admin and guest, the user type is fixed."""
		user_type_mapper = {"Administrator": "System User", "Guest": "Website User"}

		if self.user_type and not frappe.get_cached_value("User Type", self.user_type, "is_standard"):
			if user_type_mapper.get(self.name):
				self.user_type = user_type_mapper.get(self.name)
			else:
				self.set_roles_and_modules_based_on_user_type()
		else:
			"""Set as System User if any of the given roles has desk_access"""
			self.user_type = "System User" if self.has_desk_access() else "Website User"

	def set_roles_and_modules_based_on_user_type(self):
		user_type_doc = frappe.get_cached_doc("User Type", self.user_type)
		if user_type_doc.role:
			self.roles = []

			# Check whether User has linked with the 'Apply User Permission On' doctype or not
			if user_linked_with_permission_on_doctype(user_type_doc, self.name):
				self.append("roles", {"role": user_type_doc.role})

				frappe.msgprint(
					_("Role has been set as per the user type {0}").format(self.user_type), alert=True
				)

		user_type_doc.update_modules_in_user(self)

	def has_desk_access(self):
		"""Return true if any of the set roles has desk access"""
		if not self.roles:
			return False

		role_table = DocType("Role")
		return frappe.db.count(
			role_table,
			((role_table.desk_access == 1) & (role_table.name.isin([d.role for d in self.roles]))),
		)

	def share_with_self(self):
		if self.name in STANDARD_USERS:
			return

		frappe.share.add_docshare(
			self.doctype, self.name, self.name, write=1, share=1, flags={"ignore_share_permission": True}
		)

	def send_password_notification(self, new_password):
		try:
			if self.flags.in_insert:
				if self.name in STANDARD_USERS:
					return
				if new_password:
					# new password given, no email required
					_update_password(
						user=self.name, pwd=new_password, logout_all_sessions=self.logout_all_sessions
					)

				if (
					not self.flags.no_welcome_mail
					and cint(self.send_welcome_email)
					and not self.flags.email_sent
				):
					self.send_welcome_mail_to_user()
					self.flags.email_sent = 1
					if frappe.session.user != "Guest":
						msgprint(_("Welcome email sent"))
					return
			else:
				self.set_new_password(new_password)

		except frappe.OutgoingEmailError:
			frappe.clear_last_message()
			frappe.msgprint(
				_("Please setup default outgoing Email Account from Settings > Email Account"), alert=True
			)
			# email server not set, don't send email
			self.log_error("Unable to send new password notification")

	@Document.hook
	def validate_reset_password(self):
		pass

	def _reset_password(self, send_email=False, password_expired=False):
		from frappe.utils import get_url

		key = frappe.generate_hash()
		hashed_key = sha256_hash(key)
		self.db_set("reset_password_key", hashed_key)
		self.db_set("last_reset_password_key_generated_on", now_datetime())

		url = "/update-password?key=" + key
		if password_expired:
			url = "/update-password?key=" + key + "&password_expired=true"

		link = get_url(url, allow_header_override=False)
		if send_email:
			self.password_reset_mail(link)

		return link

	def get_fullname(self):
		"""get first_name space last_name"""
		return (self.first_name or "") + ((self.first_name and " ") or "") + (self.last_name or "")

	def password_reset_mail(self, link):
		reset_password_template = frappe.db.get_system_setting("reset_password_template")

		expiry_seconds = cint(frappe.get_system_settings("reset_password_link_expiry_duration"))
		expiry_minutes = (expiry_seconds // 60) or None

		self.send_login_mail(
			_("Password Reset"),
			"password_reset",
			{"link": link, "expiry_minutes": expiry_minutes},
			now=True,
			custom_template=reset_password_template,
			wrapper=None if reset_password_template else "templates/emails/auth_email.html",
		)

	def send_welcome_mail_to_user(self):
		from frappe.email.email_body import get_brand_name
		from frappe.utils import get_url

		link = self._reset_password()
		subject = None
		method = frappe.get_hooks("welcome_email")
		if method:
			subject = frappe.get_attr(method[-1])()
		if not subject:
			site_name = frappe.db.get_default("site_name") or frappe.get_conf().get("site_name")
			if site_name:
				subject = _("Welcome to {0}").format(site_name)
			else:
				subject = _("Complete Registration")

		welcome_email_template = frappe.db.get_system_setting("welcome_email_template")

		self.send_login_mail(
			subject,
			"new_user",
			dict(
				link=link,
				site_url=get_url(),
				app_name=get_brand_name() or "Frappe",
			),
			custom_template=welcome_email_template,
			wrapper=None if welcome_email_template else "templates/emails/auth_email.html",
		)

	def send_login_mail(self, subject, template, add_args, now=None, custom_template=None, wrapper=None):
		"""send mail with login details"""
		if not self.enabled:
			return

		from frappe.utils import get_url
		from frappe.utils.user import get_user_fullname

		created_by = get_user_fullname(frappe.session["user"])
		if created_by == "Guest":
			created_by = "Administrator"

		args = {
			"first_name": self.first_name or self.last_name or "user",
			"user": self.name,
			"email": self.email,
			"title": subject,
			"login_url": get_url(),
			"created_by": created_by,
		}

		args.update(add_args)

		sender = get_mail_sender()

		if custom_template:
			email_template = frappe.get_doc("Email Template", custom_template).get_formatted_email(
				args, sender=sender
			)
			subject = email_template.get("subject")
			content = email_template.get("message")

		return frappe.sendmail(
			recipients=self.email,
			sender=sender,
			subject=subject,
			template=template if not custom_template else None,
			content=content if custom_template else None,
			args=args,
			with_container=True,
			wrapper=wrapper,
			delayed=(not now) if now is not None else self.flags.delay_emails,
			redact_message_after_send=True,
		)

	def on_trash(self):
		frappe.clear_cache(user=self.name)
		if self.name in STANDARD_USERS:
			throw(_("User {0} cannot be deleted").format(self.name))

		self.validate_no_pending_owner_sweep(self.name)

		# disable the user and log him/her out
		self.enabled = 0
		self.end_sessions()

		# delete todos
		frappe.db.delete("ToDo", {"allocated_to": self.name})
		todo_table = DocType("ToDo")
		(
			frappe.qb.update(todo_table)
			.set(todo_table.assigned_by, None)
			.where(todo_table.assigned_by == self.name)
		).run()

		# delete events
		frappe.db.delete("Event", {"owner": self.name, "event_type": "Private"})

		# delete shares
		frappe.db.delete("DocShare", {"user": self.name})
		# unlink contact
		table = DocType("Contact")
		frappe.qb.update(table).where(table.user == self.name).set(table.user, None).run()

		# delete notification settings
		frappe.delete_doc("Notification Settings", self.name, ignore_permissions=True)

		if self.get("allowed_in_mentions"):
			frappe.cache.delete_key("users_for_mentions")

		frappe.cache.delete_key("enabled_users")

		# delete user permissions
		frappe.db.delete("User Permission", {"user": self.name})

		# Delete OAuth data
		frappe.db.delete("OAuth Authorization Code", {"user": self.name})
		frappe.db.delete("Token Cache", {"user": self.name})

		# Remove user link from Workflow Action
		frappe.db.set_value("Workflow Action", {"user": self.name}, "user", None)

		# Delete user's List Filters
		frappe.db.delete("List Filter", {"for_user": self.name})

		frappe.defaults.clear_default(parent=self.name)
		frappe.twofactor.clear_default(self.name + "_otplogin")
		frappe.twofactor.clear_default(self.name + "_otpsecret")

		# Delete the user's own navigation arrangements: their sidebar layers and their dock.
		# Delete whole documents rather than rows, because they carry a child table and deleting
		# the document is what clears the cached set of layers. The site layer, with `user` blank,
		# is not a personal preference and stays.
		#
		# Both doctypes are in `ignore_links_on_delete`, so nothing would have complained about
		# rows left behind, and `Dock` is uniquely keyed on `user`, so a leftover layer would be
		# handed to the next user created with the same id.
		for doctype in ("Custom Sidebar", "Dock"):
			for name in frappe.get_all(doctype, filters={"user": self.name}, pluck="name"):
				frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)

		# Remove user from Note's Seen By table
		seen_notes = frappe.get_docs("Note", filters=[["Note Seen By", "user", "=", self.name]])
		for note in seen_notes:
			for row in note.seen_by:
				if row.user == self.name:
					note.remove(row)
			note.save(ignore_permissions=True)

		# Unlink user from all of its invitation docs
		invites = frappe.get_docs("User Invitation", filters={"user": self.name})
		for invite_doc in invites:
			invite_doc.user = None
			invite_doc.save(ignore_permissions=True)

	def before_rename(self, old_name, new_name, merge=False):
		# if merging, delete the old user notification settings
		if merge:
			frappe.delete_doc("Notification Settings", old_name, ignore_permissions=True)

		frappe.clear_cache(user=old_name)
		new_name = new_name.strip().lower()
		self.validate_rename(old_name, new_name)
		if not merge:
			self.validate_id_is_not_another_users_email(new_name)
		return new_name

	def validate_rename(self, old_name, new_name):
		# do not allow renaming administrator and guest
		if old_name in STANDARD_USERS:
			throw(_("User {0} cannot be renamed").format(self.name))

		self.validate_no_pending_owner_sweep(old_name, new_name)

	def validate_no_pending_owner_sweep(self, *names):
		queue = get_queue("long")
		pending_names = {
			job.kwargs["kwargs"].get(key)
			for job in queue.jobs + get_running_jobs_in_queue(queue)
			if get_queue_args(job).get("site") == frappe.local.site
			and job.kwargs.get("method") == "frappe.core.doctype.user.user.rewrite_owner_fields"
			for key in ("old_name", "new_name")
		}
		for name in names:
			if name in pending_names:
				throw(
					_(
						"A pending rename involving {0} is still being applied. Please try again later."
					).format(frappe.bold(name))
				)

	def validate_email(self):
		if not self.email:
			return

		self.email = self.email.strip().lower()
		if not self.has_value_changed("email"):
			return

		self.validate_email_change_allowed()
		self.reset_password_key = ""
		self.validate_email_type(self.email)
		self.validate_email_domain(self.email)
		self.validate_email_is_not_another_users_id()

	def validate_email_type(self, email):
		from frappe.utils import validate_email_address

		validate_email_address(email, True)

	def validate_email_change_allowed(self):
		if self.is_new():
			return

		if self.name == "Guest":
			throw(_("Guest's email can't be changed."))

		if self.flags.ignore_permissions or "System Manager" in frappe.get_roles():
			return

		throw(_("Only a System Manager can change a user's email."), frappe.PermissionError)

	def validate_email_is_not_another_users_id(self):
		"""An email and a user ID mean one user: users created before v17 have their email as ID."""
		# emails are kept lowercase; an ID from before v17 may not be
		if self.email != self.name.lower() and frappe.db.exists("User", self.email):
			throw(_("{0} is already used by another user.").format(frappe.bold(self.email)))

	def validate_id_is_not_another_users_email(self, user_id: str | None = None):
		"""A given ID (on import, in fixtures or on rename) can't be another user's email: both would mean one user."""
		user_id = (user_id or self.name).lower()
		if user_id != self.email and get_user_by_email(user_id, include_standard_users=True):
			throw(_("{0} is already another user's email.").format(frappe.bold(user_id)))

	def validate_email_domain(self, email):
		"""Users other than Administrator and Guest can't get an email on the reserved `.invalid` domain."""
		# skipped in tests, which may use `.invalid` addresses
		if frappe.in_test or self.name in STANDARD_USERS:
			return

		if email.endswith(".invalid"):
			throw(
				_("{0} is not a valid email address.").format(frappe.bold(email)),
				frappe.InvalidEmailAddressError,
			)

	def after_rename(self, old_name, new_name, merge=False):
		if not frappe.flags.in_personal_data_deletion:
			frappe.enqueue(
				"frappe.core.doctype.user.user.rewrite_owner_fields",
				old_name=old_name,
				new_name=new_name,
				commit=True,
				queue="long",
				timeout=36000,
				enqueue_after_commit=True,
			)

		if frappe.db.exists("Notification Settings", old_name):
			frappe.rename_doc("Notification Settings", old_name, new_name, force=True, show_alert=False)

		for token_cache, connected_app in frappe.get_all(
			"Token Cache", filters={"user": new_name}, fields=["name", "connected_app"], as_list=True
		):
			new_token_cache = f"{connected_app}-{new_name}"
			if token_cache != new_token_cache:
				rename_doc(
					"Token Cache",
					token_cache,
					new_token_cache,
					merge=frappe.db.exists("Token Cache", new_token_cache) == new_token_cache,
					force=True,
					ignore_permissions=True,
					show_alert=False,
				)

		if not merge:
			frappe.db.set_value("DefaultValue", {"parent": old_name}, "parent", new_name)
		frappe.twofactor.clear_default(old_name + "_otplogin")
		frappe.twofactor.clear_default(old_name + "_otpsecret")

		get_controller("Workspace").rename_private_workspaces(old_name, new_name)

		clear_sessions(user=old_name, force=True)
		clear_sessions(user=new_name, force=True)

	def append_roles(self, *roles):
		"""Add roles to user"""
		current_roles = {d.role for d in self.get("roles")}
		for role in roles:
			if role in current_roles:
				continue
			self.append("roles", {"role": role})

	def add_roles(self, *roles):
		"""Add roles to user and save"""
		self.append_roles(*roles)
		# test_user_permission.create_user depends on this
		self.save()

	def remove_roles(self, *roles):
		existing_roles = {d.role: d for d in self.get("roles")}
		for role in roles:
			if role in existing_roles:
				self.get("roles").remove(existing_roles[role])

		self.save()

	def remove_all_roles_for_guest(self):
		if self.name == "Guest":
			self.set("roles", list({d for d in self.get("roles") if d.role == "Guest"}))

	def remove_disabled_roles(self):
		disabled_roles = [d.name for d in frappe.get_all("Role", filters={"disabled": 1})]
		for role in list(self.get("roles")):
			if role.role in disabled_roles:
				self.get("roles").remove(role)

	def ensure_unique_roles(self):
		exists = set()
		for d in list(self.roles):
			if (not d.role) or (d.role in exists):
				self.roles.remove(d)
			exists.add(d.role)
		retained_roles = [d.role for d in self.roles]
		assert len(retained_roles) == len(set(retained_roles)), "roles must be unique after deduplication"

	def ensure_unique_role_profiles(self):
		seen = set()
		for rp in list(self.role_profiles):
			if rp.role_profile in seen:
				self.role_profiles.remove(rp)
			seen.add(rp.role_profile)
		retained_profiles = [rp.role_profile for rp in self.role_profiles]
		assert len(retained_profiles) == len(set(retained_profiles)), (
			"role profiles must be unique after deduplication"
		)

	def validate_username(self):
		if not self.username and self.is_new() and self.first_name:
			self.username = self.free_username(frappe.scrub(self.first_name))
			self.flags.username_from_first_name = True

		if not self.username:
			return

		# strip space and @
		self.username = self.username.strip(" @")

		if self.username_exists():
			if self.user_type == "System User":
				frappe.msgprint(_("Username {0} already exists").format(self.username))
				self.suggest_username()

			self.username = ""

	def free_username(self, base):
		if not self.username_exists(base):
			return base

		prefix = f"{base}-"
		pattern = prefix.replace("\\", "_") + "%"
		taken = frappe.get_all("User", filters={"username": ("like", pattern)}, pluck="username")
		numbers = (username.rpartition("-")[2] for username in taken)
		return f"{prefix}{max((int(n) for n in numbers if n.isdecimal()), default=0) + 1}"

	def db_insert(self, ignore_if_duplicate=False):
		if not self.flags.username_from_first_name:
			return super().db_insert(ignore_if_duplicate=ignore_if_duplicate)

		for attempt in range(5):
			messages = len(frappe.message_log)
			frappe.db.savepoint("user_username")
			try:
				super().db_insert(ignore_if_duplicate=ignore_if_duplicate)
			except frappe.UniqueValidationError as e:
				if attempt == 4 or "username" not in str(e.args[-1]):
					raise
				frappe.db.rollback(save_point="user_username")
				del frappe.message_log[messages:]
				base, sep, number = self.username.rpartition("-")
				self.username = f"{base}-{int(number) + 1}" if sep else f"{self.username}-1"
			else:
				frappe.db.release_savepoint("user_username")
				return

	def password_strength_test(self):
		"""test password strength"""
		if self.flags.ignore_password_policy:
			return

		if self.__new_password:
			user_data = (self.first_name, self.middle_name, self.last_name, self.email, self.birth_date)
			result = test_password_strength(self.__new_password, user_data=user_data)
			feedback = result.get("feedback", None)

			if feedback and not feedback.get("password_policy_validation_passed", False):
				handle_password_test_fail(feedback)

	def suggest_username(self):
		def _check_suggestion(suggestion):
			if self.username != suggestion and not self.username_exists(suggestion):
				return suggestion

			return None

		# @firstname
		username = _check_suggestion(frappe.scrub(self.first_name))

		if not username:
			# @firstname_last_name
			username = _check_suggestion(frappe.scrub("{} {}".format(self.first_name, self.last_name or "")))

		if username:
			frappe.msgprint(_("Suggested Username: {0}").format(username))

		return username

	def username_exists(self, username=None):
		return frappe.db.get_value("User", {"username": username or self.username, "name": ("!=", self.name)})

	def get_blocked_modules(self):
		"""Return list of modules blocked for that user."""
		return [d.module for d in self.block_modules] if self.block_modules else []

	def validate_user_email_inbox(self):
		"""check if same email account added in User Emails twice"""

		email_accounts = [user_email.email_account for user_email in self.user_emails]
		if len(email_accounts) != len(set(email_accounts)):
			frappe.throw(_("Email Account added multiple times"))

	def get_social_login_userid(self, provider: str):
		try:
			for p in self.social_logins:
				if p.provider == provider:
					return p.userid
		except Exception:
			return None

	def set_social_login_userid(self, provider, userid, username=None):
		social_logins = {"provider": provider, "userid": userid}

		if username:
			social_logins["username"] = username

		self.append("social_logins", social_logins)

	def set_frappe_social_login_userid(self):
		"""The `frappe` provider userid is this site's OIDC `sub` claim, so it must stay
		server-controlled: generated once and never changed by a later write."""
		if self.name in STANDARD_USERS:
			return

		stored_userid = None
		if not self.is_new():
			stored_userid = frappe.db.get_value(
				"User Social Login",
				{"parent": self.name, "provider": "frappe"},
				"userid",
			)

		frappe_logins = [d for d in self.social_logins if d.provider == "frappe"]

		if stored_userid:
			if frappe_logins:
				frappe_logins[0].userid = stored_userid
				for extra in frappe_logins[1:]:
					self.social_logins.remove(extra)
			else:
				self.set_social_login_userid("frappe", stored_userid)
		elif not frappe_logins:
			self.set_social_login_userid("frappe", frappe.generate_hash(length=39))

	def get_restricted_ip_list(self):
		return get_restricted_ip_list(self)

	def is_ip_in_restricted_networks(self, ip: str | None) -> bool:
		from frappe.utils.ip_network import get_ip_networks, is_ip_in_networks

		return is_ip_in_networks(ip, get_ip_networks(self.restrict_ip or ""))

	@classmethod
	def find_by_credentials(cls, user_name: str, password: str, validate_password: bool = True):
		"""Find the user by credentials.

		This is a login utility that needs to check login related system settings while finding the user.
		1. Find user by email ID by default
		2. If allow_login_using_mobile_number is set, you can use mobile number while finding the user.
		3. If allow_login_using_user_name is set, you can use username while finding the user.
		"""

		login_with_mobile = cint(frappe.get_system_settings("allow_login_using_mobile_number"))
		login_with_username = cint(frappe.get_system_settings("allow_login_using_user_name"))

		user_table = DocType("User")
		user_name = user_name.strip()
		normalized_user_name = user_name.lower()
		conditions = [(user_table.email == normalized_user_name) & user_table.name.notin(STANDARD_USERS)]

		if normalized_user_name == "administrator":
			conditions.append(user_table.name == "Administrator")
		if login_with_mobile:
			conditions.append(user_table.mobile_no == user_name)
		if login_with_username:
			conditions.append(user_table.username == user_name)

		users = (
			frappe.qb.from_(user_table)
			.select(user_table.name, user_table.enabled)
			.where(Criterion.any(conditions))
			.limit(1)
			.run(as_dict=True)
		)

		if not users:
			if validate_password:
				verify_against_placeholder(password)
			return

		user = users[0]
		user["is_authenticated"] = True
		if validate_password:
			try:
				check_password(user["name"], password, delete_tracker_cache=False)
			except frappe.AuthenticationError:
				user["is_authenticated"] = False

		return user

	def set_time_zone(self):
		if not self.time_zone:
			self.time_zone = frappe.get_system_settings("time_zone")
		elif self.has_value_changed("time_zone"):
			validate_time_zone(self.time_zone)

	def get_permission_log_options(self, event=None):
		return {"fields": ("role_profiles", "roles", "module_profiles", "block_modules")}

	def check_roles_added(self):
		if self.user_type != "System User" or self.roles or not self.is_new():
			return

		frappe.msgprint(
			_("Newly created user {0} has no roles enabled.").format(frappe.bold(self.email)),
			title=_("No Roles Specified"),
			indicator="orange",
			primary_action={
				"label": _("Add Roles"),
				"client_action": "frappe.set_route",
				"args": f"{self.get_url()}?scroll_to=roles_html",
			},
		)

	def validate_ip_addr(self):
		from frappe.utils.ip_network import validate_ip_networks

		networks = validate_ip_networks(self.get_restricted_ip_list())
		self.restrict_ip = ", ".join(str(network) for network in networks)


def email_as_user_id_in_tests() -> bool:
	"""Whether tests keep new users' email as their ID, like users created before v17: when any installed
	app sets `email_as_user_id_in_tests` in hooks. Otherwise tests give them random IDs, like a site does."""
	return any(frappe.get_hooks("email_as_user_id_in_tests"))


@frappe.whitelist(methods=["GET", "POST"], allow_website_user=True)
def get_timezones():
	return {"timezones": _get_timezones()}


@lru_cache(maxsize=1)
def _get_timezones():
	import pytz

	return sorted(pytz.common_timezones)


@frappe.whitelist(methods=["GET", "POST"])
def get_all_roles():
	"""return all roles"""
	frappe.has_permission("Role", "read", throw=True)
	active_domains = frappe.get_active_domains()

	Role = frappe.qb.DocType("Role")

	domain_condition = (Role.restrict_to_domain.isnull()) | (Role.restrict_to_domain == "")
	if active_domains:
		domain_condition = domain_condition | Role.restrict_to_domain.isin(active_domains)

	roles = (
		frappe.qb.from_(Role)
		.select(Role.name)
		.where(
			(Role.name.notin(frappe.permissions.AUTOMATIC_ROLES)) & (Role.disabled == 0) & domain_condition
		)
		.orderby(Role.name)
		.run(as_dict=True)
	)

	return sorted([role.get("name") for role in roles])


@frappe.whitelist(methods=["GET", "POST"])
def get_current_user_roles() -> list[str]:
	"""Return the logged-in user's roles.

	Desk reads these from `frappe.boot.user.roles`. Clients that do not load
	bootinfo have no such payload, so they fetch them here.
	"""
	return frappe.get_roles()


@frappe.whitelist(methods=["GET", "POST"])
def get_perm_info(role: str):
	"""get permission info"""
	frappe.has_permission("Role", "read", throw=True)
	from frappe.permissions import get_all_perms

	return get_all_perms(role)


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=10, seconds=600, user_based=True)
def update_password(
	new_password: str, logout_all_sessions: int = 0, key: str | None = None, old_password: str | None = None
):
	"""Update password for the current user.

	Args:
	    new_password (str): New password.
	    logout_all_sessions (int, optional): If set to 1, all other sessions will be logged out. Defaults to 0.
	    key (str, optional): Password reset key. Defaults to None.
	    old_password (str, optional): Old password. Defaults to None.
	"""
	from frappe.utils.password import validate_password_size

	if not key and not old_password:
		frappe.throw(
			_("Either a password reset key or old password is required."),
			title=_("Missing Credentials"),
		)

	if old_password:
		validate_password_size(old_password, _("Old Password"))
	validate_password_size(new_password, _("New Password"))

	result = test_password_strength(new_password)
	feedback = result.get("feedback", None)

	if feedback and not feedback.get("password_policy_validation_passed", False):
		handle_password_test_fail(feedback)

	res = _get_user_for_update_password(key, old_password)
	if res.get("message"):
		frappe.local.response.http_status_code = 410
		return res["message"]
	else:
		user = res["user"]

	if is_password_reused(user, new_password):
		frappe.throw(
			_(
				"New password cannot be the same as your current password. Please choose a different password."
			),
			title=_("Invalid Password"),
		)

	logout_all_sessions = cint(logout_all_sessions) or frappe.get_system_settings("logout_on_password_reset")
	_update_password(user, new_password, logout_all_sessions=cint(logout_all_sessions))

	user_doc, redirect_url = reset_user_data(user)

	user_doc.validate_reset_password()

	frappe.db.set_value("User", user, "last_password_reset_date", today())
	frappe.db.set_value("User", user, "reset_password_key", "")

	if key and should_run_2fa(user):
		return "/login"

	# get redirect url from cache
	redirect_to = frappe.cache.hget("redirect_after_login", user)
	if redirect_to:
		redirect_url = redirect_to
		frappe.cache.hdel("redirect_after_login", user)

	frappe.local.login_manager.login_as(user)

	if user_doc.user_type == "System User":
		return get_default_path() or "/desk"
	else:
		return redirect_url or get_default_path() or get_home_page()


@frappe.whitelist(allow_guest=True, methods=["POST"], rate_limit=None)  # nosemgrep: guest-whitelisted-method
def test_password_strength(
	new_password: str, key: str | None = None, old_password: str | None = None, user_data: tuple | None = None
):
	from frappe.utils.password_strength import test_password_strength as _test_password_strength

	if key is not None or old_password is not None:
		from frappe.deprecation_dumpster import deprecation_warning

		deprecation_warning(
			"unknown",
			"v17",
			"Arguments `key` and `old_password` are deprecated in function `test_password_strength`.",
		)

	enable_password_policy = frappe.get_system_settings("enable_password_policy")

	if not enable_password_policy:
		return {}

	if not user_data:
		user_data = frappe.db.get_value(
			"User", frappe.session.user, ["first_name", "middle_name", "last_name", "email", "birth_date"]
		)

	if new_password:
		result = _test_password_strength(new_password, user_inputs=user_data)
		password_policy_validation_passed = False
		minimum_password_score = cint(frappe.get_system_settings("minimum_password_score"))

		# score should be greater than 0 and minimum_password_score
		if result.get("score") and result.get("score") >= minimum_password_score:
			password_policy_validation_passed = True

		result["feedback"]["password_policy_validation_passed"] = password_policy_validation_passed
		return {"score": result["score"], "feedback": result["feedback"]}


@frappe.whitelist(methods=["GET", "POST"])
def has_email_account(email: str):
	return frappe.get_list("Email Account", filters={"email_id": email})


@frappe.whitelist(allow_guest=False, methods=["GET", "POST"])
def get_email_awaiting(user: str):
	if user != frappe.session.user:
		frappe.has_permission("User", "read", doc=user, throw=True)

	return frappe.get_all(
		"User Email",
		fields=["email_account", "email_id"],
		filters={"awaiting_password": 1, "parent": user, "used_oauth": 0},
	)


def ask_pass_update():
	# update the sys defaults as to awaiting users
	from frappe.utils import set_default

	password_list = frappe.get_all(
		"User Email",
		filters={"awaiting_password": 1, "used_oauth": 0},
		pluck="parent",
		distinct=True,
	)
	set_default("email_user_password", ",".join(password_list))


def _get_user_for_update_password(key, old_password):
	# verify old password
	result = frappe._dict()
	if key:
		hashed_key = sha256_hash(key)
		user = frappe.db.get_value(
			"User",
			{"reset_password_key": hashed_key},
			["name", "last_reset_password_key_generated_on"],
			for_update=True,
		)
		result.user, last_reset_password_key_generated_on = user or (None, None)
		if result.user:
			reset_password_link_expiry = cint(
				frappe.get_system_settings("reset_password_link_expiry_duration")
			)
			if (
				reset_password_link_expiry
				and now_datetime()
				> last_reset_password_key_generated_on + timedelta(seconds=reset_password_link_expiry)
			):
				result.message = _("The reset password link has been expired")
			else:
				# consume the key while the row is locked; clearing sessions later commits and releases it
				frappe.db.set_value("User", result.user, "reset_password_key", "", update_modified=False)
		else:
			result.message = _("The reset password link has either been used before or is invalid")
	else:
		# verify old password
		frappe.local.login_manager.check_password(frappe.session.user, old_password)
		user = frappe.session.user
		result.user = user
	return result


def rewrite_owner_fields(old_name: str, new_name: str, commit: bool = False, batch_size: int = 10_000):
	"""Point `owner` and `modified_by` at a renamed user's new name in every table.

	Neither column is indexed, so this runs for minutes on a large site; `commit` releases the
	read view and its row locks one statement at a time. Running it again is safe. If a new user
	has taken the old name since, rows written after that user was created are theirs and stay.

	With `commit`, each UPDATE runs at READ COMMITTED: under REPEATABLE READ, InnoDB keeps a lock
	on every row the scan reads until the statement ends, which blocks writes to the whole table.
	Doctype tables are also swept `batch_size` rows at a time by `name`, committing after each
	range, so a row the old user owns stays locked only while its range runs, not the whole scan.
	A row renamed into an already swept range meanwhile is missed; running again catches it.
	Without `commit`, the caller's transaction and its isolation level are left as they are.
	"""
	from frappe.database.utils import read_committed

	tables = frappe.db.get_tables()
	# `auto_commit` commits before each UPDATE too, so each one starts a transaction at this level
	with read_committed() if commit else nullcontext():
		for tab in tables:
			desc = frappe.db.get_table_columns_description(tab)
			has_fields = [d.get("name") for d in desc if d.get("name") in ["owner", "modified_by"]]
			if not has_fields:
				continue
			table = Table(tab)
			# `name` is the primary key of every doctype table
			batched = commit and tab.startswith("tab") and any(d.get("name") == "name" for d in desc)
			for start, end in _name_ranges(table, batch_size) if batched else [(None, None)]:
				# read per range: a new user can take the old name while the sweep runs
				taken_at = frappe.db.get_value("User", old_name, "creation")
				for field in has_fields:
					query = (
						frappe.qb.update(table).set(table[field], new_name).where(table[field] == old_name)
					)
					if start is not None:
						query = query.where(table.name >= start)
					if end is not None:
						query = query.where(table.name < end)
					if taken_at:
						written_at = table.creation if field == "owner" else table.modified
						query = query.where(written_at < taken_at)
					query.run(auto_commit=commit)
	if commit:
		# the last commit began a transaction at READ COMMITTED; begin the caller's next one at its level
		frappe.db.commit()  # nosemgrep


def _name_ranges(table: Table, size: int) -> Iterator[tuple[Any, Any]]:
	"""Yield `(start, end)` bounds of `name` that split `table` into ranges of `size` rows.

	`start` is inclusive and `end` exclusive; `None` means unbounded. Each bound is read from the
	primary key index once the previous range is done.
	"""
	start = None
	while True:
		query = frappe.qb.from_(table).select(table.name).orderby(table.name).limit(1).offset(size)
		if start is not None:
			query = query.where(table.name >= start)
		end = next(iter(query.run(pluck=True)), None)
		if end == start:  # `name` isn't unique here, or `size` < 1: sweep the rest at once
			end = None
		yield start, end
		if end is None:
			return
		start = end


def reset_user_data(user):
	user_doc = frappe.get_doc("User", user)
	redirect_url = user_doc.redirect_url
	user_doc.reset_password_key = ""
	user_doc.redirect_url = ""
	user_doc.save(ignore_permissions=True)

	return user_doc, redirect_url


@frappe.whitelist(methods=["POST"])
def verify_password(password: str):
	from frappe.deprecation_dumpster import deprecation_warning

	deprecation_warning(
		"2026-09-30",
		"v17",
		"`verify_password` is deprecated: the frontend no longer calls it, and it only gated the UI while the method in its callback could be called directly, bypassing the check.",
	)
	frappe.local.login_manager.check_password(frappe.session.user, password)


def get_signup_limit():
	return frappe.db.get_single_value("Website Settings", "max_signups_per_minute")


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=get_signup_limit, seconds=60)
def sign_up(email: str, full_name: str, redirect_to: str) -> tuple[int, str]:
	allow = True
	if is_signup_disabled():
		allow = False

	if get_user_by_email(email, include_standard_users=True):
		allow = False

	if not allow:
		return 0, _("We could not create an account with the provided details.")

	max_signups_allowed_per_hour = cint(frappe.get_system_settings("max_signups_allowed_per_hour") or 300)
	users_created_past_hour = frappe.db.get_creation_count("User", 60)
	if users_created_past_hour >= max_signups_allowed_per_hour:
		frappe.respond_as_web_page(
			_("Temporarily Disabled"),
			_(
				"Too many users signed up recently, so the registration is disabled. Please try back in an hour"
			),
			http_status_code=429,
		)
		return

	from frappe.utils import random_string

	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": escape_html(full_name),
			"enabled": 1,
			"new_password": random_string(10),
			"user_type": "Website User",
		}
	)
	user.flags.ignore_permissions = True
	user.flags.ignore_password_policy = True
	user.insert()

	from frappe.website.doctype.website_settings.website_settings import get_signup_roles

	if signup_roles := get_signup_roles():
		user.add_roles(*signup_roles)

	if redirect_to:
		frappe.cache.hset("redirect_after_login", user.name, sanitize_redirect(redirect_to))

	if user.flags.email_sent:
		return 1, _("Please check your email for verification")
	else:
		return 2, _("Please ask your administrator to verify your sign-up")


def needs_password_setup(user: str | None = None) -> bool:
	"""Whether the user was given a session without ever having a password, like a Frappe Cloud
	site owner. Asked on every site, Frappe Cloud v2 and email login links included: apps such as
	the mobile ones sign in with a password. False where a password cannot be used to sign in."""
	user = user or frappe.session.user
	if user in STANDARD_USERS or has_password(user):
		return False
	if frappe.get_system_settings("disable_user_pass_login"):
		return False
	if frappe.db.get_single_value("LDAP Settings", "enabled"):
		return False
	return not frappe.db.exists(
		"User Social Login",
		{"parenttype": "User", "parent": user, "provider": ["!=", "frappe"], "userid": ["is", "set"]},
	)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=5, seconds=60)
def set_first_password(new_password: str) -> None:
	"""A signed-in user who never had a password (a new Frappe Cloud site owner) sets one, from an
	app's setup flow, without a reset link. Anyone else changes theirs the usual way."""
	from frappe.utils.password import validate_password_size

	if frappe.request and frappe.get_request_header("Authorization"):
		frappe.throw(_("Set your first password from a signed-in browser."), frappe.PermissionError)
	if not new_password or not new_password.strip():
		frappe.throw(_("Enter a password."), title=_("Invalid Password"))
	validate_password_size(new_password, _("New Password"))
	if not needs_password_setup():
		frappe.throw(_("You already have a password. Change it from your settings."), frappe.PermissionError)
	user = frappe.get_doc("User", frappe.session.user)
	feedback = test_password_strength(
		new_password,
		user_data=(user.first_name, user.middle_name, user.last_name, user.email, user.birth_date),
	)
	if feedback and not feedback.get("feedback", {}).get("password_policy_validation_passed", False):
		handle_password_test_fail(feedback)
	_update_password(user.name, new_password)
	frappe.db.set_value("User", user.name, {"last_password_reset_date": today(), "reset_password_key": ""})


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=get_password_reset_limit, seconds=60 * 60)
def reset_password(user: str) -> None:
	"""Send a password reset link to the user whose email is given."""
	# Always return the same generic response regardless of whether the user
	# exists, is disabled, or is restricted. This prevents username enumeration
	# via different messages or HTTP status codes (CWE-204).

	try:
		if user_id := get_user_by_email(user):
			user_doc: User = frappe.get_doc("User", user_id)

			if user_doc.enabled:
				user_doc.validate_reset_password()
				user_doc._reset_password(send_email=True)
		# For Administrator or disabled users: silently skip — same response below
	except frappe.DoesNotExistError:
		frappe.clear_messages()
	except frappe.OutgoingEmailError:
		frappe.clear_messages()
		frappe.log_error(title="Password reset email could not be sent", message=frappe.get_traceback())
	except Exception:
		frappe.clear_messages()
		frappe.log_error(title="Password reset failed unexpectedly", message=frappe.get_traceback())

	frappe.msgprint(
		msg=_(
			"If this email is registered with us, we have sent password reset instructions to it. Please check your inbox."
		),
		title=_("Password Reset"),
	)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=20, seconds=60 * 60, user_based=True)
def request_email_change(new_email: str) -> str:
	"""Start changing the current user's email to `new_email`: mail a code to both emails.

	A new request replaces the previous one. Returns the current email the first code was sent to."""
	user: User = frappe.get_doc("User", frappe.session.user)
	new_email = new_email.strip().lower()
	_validate_email_change(user, new_email)
	if not _can_send_email():
		throw(_("Email isn't set up on this site yet. Ask a System Manager to change your email."))

	_validate_ldap_email_change(user.email, new_email)
	_start_email_change(user, new_email)
	return user.email


@rate_limit(limit=5, seconds=60 * 60, user_based=True)
def _start_email_change(user: "User", new_email: str) -> None:
	"""Mail the codes; only requests that send codes count towards the limit, so a typo doesn't."""
	request = {"old_email": user.email, "new_email": new_email}
	codes = {step: f"{secrets.randbelow(10**6):06}" for step in ("old_email", "new_email")}
	expiry = EMAIL_CHANGE_CODE_EXPIRY_MINUTES * 60
	frappe.cache.set_value(
		_email_change_cache_key(user.name),
		request
		| {f"{step}_code": sha256_hash(code) for step, code in codes.items()}
		| {"expires_at": time.time() + expiry},
		expires_in_sec=expiry,
	)

	for step, code in codes.items():
		_send_email_change_code(request, step, code)


@frappe.whitelist(methods=["POST"])
def confirm_email_change(current_email_code: str, new_email_code: str) -> None:
	"""Check the codes sent to both emails, then change the current user's email to the new one."""
	request = _check_email_change_codes(frappe.session.user, current_email_code, new_email_code)
	frappe.cache.delete_value(_email_change_cache_key(frappe.session.user))

	user: User = frappe.get_doc("User", frappe.session.user)
	if user.email != request["old_email"]:
		throw(
			_("Your email changed after you asked to change it. Please request new codes."),
			frappe.LinkExpired,
		)

	_validate_email_change(user, request["new_email"])
	user.email = request["new_email"]
	user.flags.ignore_permissions = True
	user.save()


def _validate_email_change(user: "User", new_email: str) -> None:
	if frappe.get_system_settings("disallow_email_change") and "System Manager" not in frappe.get_roles(
		user.name
	):
		throw(_("Only a System Manager can change your email."), frappe.PermissionError)

	if not EMAIL_MATCH_PATTERN.fullmatch(new_email):
		throw(_("Enter one email address, like name@example.com."), frappe.InvalidEmailAddressError)

	if new_email == user.email:
		throw(_("{0} is already your email.").format(frappe.bold(new_email)))

	user.validate_email_domain(new_email)

	other_user = get_user_by_email(new_email, include_standard_users=True) or frappe.db.get_value(
		"User", new_email
	)
	if other_user and other_user != user.name:
		throw(_("{0} is already used by another user.").format(frappe.bold(new_email)))


def _validate_ldap_email_change(current_email: str, new_email: str) -> None:
	if not frappe.db.get_single_value("LDAP Settings", "enabled"):
		return

	try:
		breaks_login = frappe.get_cached_doc("LDAP Settings").email_change_breaks_login(
			current_email, new_email
		)
	except Exception as e:
		if isinstance(e, frappe.ValidationError):
			frappe.clear_last_message()

		frappe.log_error("Email change: LDAP lookup failed")
		throw(_("Couldn't check your email with the company directory. Ask a System Manager to change it."))

	if breaks_login:
		throw(_("You sign in with your company directory (LDAP). Ask a System Manager to change your email."))


def _can_request_email_change() -> bool:
	return (
		"System Manager" not in frappe.get_roles()
		and not frappe.get_system_settings("disallow_email_change")
		and _can_send_email()
	)


def _can_send_email() -> bool:
	from frappe.email.doctype.email_account.email_account import EmailAccount

	return bool(EmailAccount.find_outgoing())


def _send_email_change_code(request: dict, step: str, code: str) -> None:
	from frappe.email.email_body import get_brand_name

	app_name = get_brand_name() or _("Frappe")
	if step == "old_email":
		template = "email_change_code_current"
		subject = _("{0} - Code to confirm your email change for {1}").format(code, app_name)
	else:
		template = "email_change_code_new"
		subject = _("{0} - Code to confirm your new email for {1}").format(code, app_name)

	frappe.sendmail(
		recipients=request[step],
		subject=subject,
		template=template,
		args={
			"code": code,
			"minutes": EMAIL_CHANGE_CODE_EXPIRY_MINUTES,
			"app_name": app_name,
			"new_email": request["new_email"],
		},
		with_container=True,
		wrapper="templates/emails/auth_email.html",
		now=True,
	)


def _check_email_change_codes(user: str, current_email_code: str, new_email_code: str) -> dict:
	cache_key = _email_change_cache_key(user)
	request = frappe.cache.get_value(cache_key)
	if not request or request["expires_at"] < time.time():
		throw(_("These codes have expired. Please request new ones."), frappe.LinkExpired)

	current_email_ok = secrets.compare_digest(
		request["old_email_code"], sha256_hash(current_email_code.strip())
	)
	new_email_ok = secrets.compare_digest(request["new_email_code"], sha256_hash(new_email_code.strip()))
	if current_email_ok and new_email_ok:
		return request

	# counted atomically, so wrong codes sent in parallel can't get past the limit
	attempts_key = frappe.cache.make_key(f"{cache_key}:attempts:{request['old_email_code']}")
	frappe.cache.set(  # nosemgrep: frappe-cache-breaks-multitenancy
		attempts_key, 0, ex=max(1, int(request["expires_at"] - time.time())), nx=True
	)
	if frappe.cache.incrby(attempts_key, 1) >= EMAIL_CHANGE_CODE_ATTEMPTS:
		frappe.cache.delete_value(cache_key)
		throw(_("Too many wrong codes. Please request new ones."), frappe.LinkExpired)

	if not current_email_ok:
		throw(_("The code for your current email is incorrect."))

	throw(_("The code for your new email is incorrect."))


def _email_change_cache_key(user: str) -> str:
	return f"email_change:{user}"


@frappe.whitelist(methods=["POST"])
def change_password(user: str, new_password: str, logout_all_sessions: int = 1) -> None:
	user_doc: User = frappe.get_doc("User", user)
	user_doc.check_permission("write")
	user_doc.new_password = new_password
	user_doc.logout_all_sessions = logout_all_sessions
	user_doc.save()


@frappe.whitelist(methods=["GET", "POST"], allow_website_user=True)
@frappe.validate_and_sanitize_search_inputs
def user_query(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict[str, Any]):
	doctype = "User"

	list_filters = {
		"enabled": 1,
		"docstatus": ["<", 2],
	}

	# Check if we have a search term, and decide the filters depending on the search term
	search_fields = ["full_name", "email"]
	if searchfield not in (*search_fields, "name"):
		search_fields.append(searchfield)
	or_filters = [[field, "like", f"%{txt}%"] for field in search_fields]
	or_filters.append(["name", "like", f"{txt}%"])

	if filters:
		if not (filters.get("ignore_user_type") and frappe.session.data.user_type == "System User"):
			list_filters["user_type"] = ["!=", "Website User"]

		filters.pop("ignore_user_type", None)
		list_filters.update(filters)

	return frappe.get_list(
		doctype,
		filters=list_filters,
		fields=["name", "full_name", "email"],
		limit_start=start,
		limit_page_length=page_len,
		order_by="full_name asc, name asc",
		or_filters=or_filters,
		as_list=True,
	)


def get_total_users():
	"""Return total number of system users."""
	return flt(
		frappe.db.sql(
			"""SELECT SUM(`simultaneous_sessions`)
		FROM `tabUser`
		WHERE `enabled` = 1
		AND `user_type` = 'System User'
		AND `name` NOT IN ({})""".format(", ".join(["%s"] * len(STANDARD_USERS))),
			STANDARD_USERS,
		)[0][0]
	)


def get_system_users(exclude_users: Iterable[str] | str | None = None, limit: int | None = None):
	_excluded_users = list(STANDARD_USERS)
	if isinstance(exclude_users, str):
		_excluded_users.append(exclude_users)
	elif isinstance(exclude_users, Iterable):
		_excluded_users.extend(exclude_users)

	return frappe.get_all(
		"User",
		filters={
			"enabled": 1,
			"user_type": ("!=", "Website User"),
			"name": ("not in", _excluded_users),
		},
		pluck="name",
		limit=limit,
	)


def get_active_users():
	"""Return number of system users who logged in, in the last 3 days."""
	return frappe.db.sql(
		"""select count(*) from `tabUser`
		where enabled = 1 and user_type != 'Website User'
		and name not in ({})
		and hour(timediff(now(), last_active)) < 72""".format(", ".join(["%s"] * len(STANDARD_USERS))),
		STANDARD_USERS,
	)[0][0]


def get_website_users():
	"""Return total number of website users."""
	return frappe.db.count("User", filters={"enabled": True, "user_type": "Website User"})


def get_active_website_users():
	"""Return number of website users who logged in, in the last 3 days."""
	return frappe.db.sql(
		"""select count(*) from `tabUser`
        where enabled = 1 and user_type = 'Website User'
        and hour(timediff(now(), last_active)) < 72"""
	)[0][0]


def get_permission_query_conditions(user):
	if user == "Administrator":
		return ""
	else:
		return """(`tabUser`.name not in ({standard_users}))""".format(
			standard_users=", ".join(frappe.db.escape(user) for user in STANDARD_USERS)
		)


def has_permission(doc, user):
	if (user != "Administrator") and (doc.name in STANDARD_USERS):
		# dont allow non Administrator user to view / edit Administrator user
		return False
	return True


def notify_admin_access_to_system_manager(login_manager=None):
	if (
		login_manager
		and login_manager.user == "Administrator"
		and frappe.local.conf.notify_admin_access_to_system_manager
	):
		date_and_time = format_datetime(now_datetime(), format_string="medium")
		ip_address = frappe.local.request_ip

		frappe.sendmail(
			recipients=get_system_managers(),
			subject=_("Administrator Logged In"),
			template="administrator_logged_in",
			args={
				"date_and_time": date_and_time,
				"ip_address": ip_address,
			},
			with_container=True,
			wrapper="templates/emails/auth_email.html",
		)


def handle_password_test_fail(feedback: dict):
	# Backward compatibility
	if "feedback" in feedback:
		feedback = feedback["feedback"]

	suggestions = feedback.get("suggestions", [])
	warning = feedback.get("warning", "")

	# Add fallback suggestion if nothing provided
	if not (suggestions or warning):
		suggestions = [_("Better add a few more letters or another word")]

	message_parts = []

	if warning:
		message_parts.append(f"<div>{warning}</div>")

	if suggestions:
		suggestions_html = "<ul>" + "".join(f"<li>{suggestion}</li>" for suggestion in suggestions) + "</ul>"
		message_parts.append(suggestions_html)

	frappe.throw(
		msg="".join(message_parts),
		title=_("Password requirements not met"),
	)


def log_out_after_commit(user: str) -> None:
	"""Clear the user's sessions once the current transaction commits.

	Not in the open transaction: each session delete commits, and `Sessions` has no index on
	`user`, so a delete by user would lock out every login until the commit. One callback
	serves the whole transaction, as each commit in it runs the rest of the after-commit queue.
	"""
	pending = frappe.flags.setdefault("users_to_log_out", set())
	if not pending:
		frappe.db.after_commit.add(_log_out_pending_users)
		frappe.db.after_rollback.add(pending.clear)
	pending.add(user)


def _log_out_pending_users() -> None:
	for user in frappe.flags.pop("users_to_log_out", ()):
		clear_sessions(user=user, force=True)


def throttle_user_creation():
	if frappe.flags.in_import or frappe.in_test:
		return

	if frappe.db.get_creation_count("User", 60) > frappe.local.conf.get("throttle_user_limit", 60):
		frappe.throw(_("Throttled"))


@frappe.whitelist(methods=["GET"])
@frappe.read_only()
def get_modules_blocked_by_profiles(module_profiles: list[str] | str) -> list[str]:
	"""Return the modules that every given Module Profile blocks.

	Args:
	        module_profiles: Names of Module Profiles, as a list or a JSON array.

	Returns:
	        list[str]: Module names, in the order of the first profile's blocked modules.
	"""
	module_profiles = frappe.parse_json(module_profiles)
	if not module_profiles:
		frappe.throw(_("Select at least one Module Profile"), title=_("Missing Module Profiles"))

	readable = frappe.get_list("Module Profile", filters={"name": ["in", module_profiles]}, pluck="name")
	if set(module_profiles) - set(readable):
		frappe.throw(_("You do not have access to some of these Module Profiles"), frappe.PermissionError)

	return _get_modules_blocked_by_profiles(module_profiles)


def _get_modules_blocked_by_profiles(module_profiles: list[str]) -> list[str]:
	profiles = [frappe.get_cached_doc("Module Profile", name) for name in module_profiles]
	blocked_by_all = set.intersection(*({d.module for d in p.block_modules} for p in profiles))
	return [d.module for d in profiles[0].block_modules if d.module in blocked_by_all]


def create_contact(user, ignore_links=False, ignore_mandatory=False, old_email=None):
	if user.name in ["Administrator", "Guest"]:
		return

	contact_name = get_user_contact(user, old_email)
	if not contact_name:
		contact = frappe.new_doc(
			"Contact",
			first_name=user.first_name,
			last_name=user.last_name,
			user=user.name,
			gender=user.gender,
		)

		if user.email:
			contact.add_email(user.email, is_primary=True)

		if user.phone:
			contact.add_phone(user.phone, is_primary_phone=True)

		if user.mobile_no:
			contact.add_phone(user.mobile_no, is_primary_mobile_no=True)
	else:
		contact = frappe.get_doc("Contact", contact_name)
		contact.first_name = user.first_name
		contact.last_name = user.last_name
		contact.gender = user.gender
		contact.user = user.name

		emails = {(row.email_id or "").lower() for row in contact.email_ids}
		if user.email and old_email and (contact.email_id or "").lower() == old_email:
			for row in contact.email_ids:
				row.is_primary = (row.email_id or "").lower() == user.email
			if user.email not in emails:
				contact.add_email(user.email, is_primary=True)
		elif user.email and user.email not in emails:
			contact.add_email(user.email)

		# Add mobile number if phone does not exists in contact
		if user.phone and not any(new_contact.phone == user.phone for new_contact in contact.phone_nos):
			# Set primary phone if there is no primary phone number
			contact.add_phone(
				user.phone,
				is_primary_phone=not any(
					new_contact.is_primary_phone == 1 for new_contact in contact.phone_nos
				),
			)

		# Add mobile number if mobile does not exists in contact
		if user.mobile_no and not any(
			new_contact.phone == user.mobile_no for new_contact in contact.phone_nos
		):
			# Set primary mobile if there is no primary mobile number
			contact.add_phone(
				user.mobile_no,
				is_primary_mobile_no=not any(
					new_contact.is_primary_mobile_no == 1 for new_contact in contact.phone_nos
				),
			)

	contact.flags.ignore_permissions = True
	contact.flags.ignore_links = ignore_links
	contact.flags.ignore_mandatory = ignore_mandatory
	is_new = contact.is_new()
	try:
		with savepoint(catch=frappe.DuplicateEntryError if is_new else ()):
			contact.save()
			if is_new:
				contact.db_set("owner", "Administrator", update_modified=False)
	except frappe.TimestampMismatchError:
		raise frappe.RetryBackgroundJobError


def get_user_contact(user: User, old_email: str | None = None) -> str | None:
	"""Return the user's own Contact: one linked to them that has their current or previous email,
	else an unlinked one that has their email, preferably as primary.

	Contacts that another user owns and can read only as their owner are skipped; the previous email
	counts as the user's own, as a renamed user's contacts keep their old name as owner for a while."""
	from frappe.contacts.doctype.contact.contact import reads_contacts_only_as_owner

	contact = DocType("Contact")
	query = frappe.qb.from_(contact).select(
		contact.name, contact.owner, contact.user, contact.email_id, contact.creation
	)
	if user.email:
		contact_email = DocType("Contact Email")
		query = (
			query.join(contact_email)
			.on((contact_email.parent == contact.name) & (contact_email.parenttype == "Contact"))
			.where(contact_email.email_id.isin([user.email, old_email or user.email]))
			.where(
				(contact.user == user.name)
				| ((IfNull(contact.user, "") == "") & (contact_email.email_id == user.email))
			)
		)
	else:
		query = query.where(contact.user == user.name)

	candidates = query.distinct().orderby(contact.creation, order=Order.desc).run(as_dict=True)

	users_emails = {user.email, old_email} - {None}

	def rank(candidate):
		is_linked = candidate.user == user.name
		has_users_email_as_primary = candidate.email_id in users_emails
		return is_linked, has_users_email_as_primary

	candidates.sort(key=rank, reverse=True)
	for candidate in candidates:
		if candidate.owner in (user.name, old_email) or not reads_contacts_only_as_owner(candidate.owner):
			return candidate.name


def get_restricted_ip_list(user) -> list[str] | None:
	if not user.restrict_ip:
		return

	return [entry.strip() for entry in user.restrict_ip.split(",") if entry.strip()]


@frappe.whitelist(methods=["POST"])
def generate_keys(user: str):
	"""
	generate api key and api secret

	:param user: str
	"""
	frappe.only_for("System Manager")
	user_details: User = frappe.get_doc("User", user)
	api_secret = frappe.generate_hash(length=15)
	# if api key is not set generate api key
	if not user_details.api_key:
		api_key = frappe.generate_hash(length=15)
		user_details.api_key = api_key
	user_details.api_secret = api_secret
	user_details.save()

	return {"api_key": user_details.api_key, "api_secret": api_secret}


@frappe.whitelist(methods=["POST"], allow_website_user=True)
def switch_theme(theme: str):
	if theme in ["Dark", "Light", "Automatic"]:
		frappe.db.set_value("User", frappe.session.user, "desk_theme", theme)


def get_enabled_users():
	def _get_enabled_users():
		enabled_users = frappe.get_all("User", filters={"enabled": "1"}, pluck="name")
		return enabled_users

	return frappe.cache.get_value("enabled_users", _get_enabled_users)


@frappe.whitelist(methods=["POST"])
def impersonate(user: str, reason: str):
	frappe.has_permission("User", "impersonate", doc=user, throw=True)

	impersonator = get_fullname(frappe.session.user)
	frappe.get_doc(
		{
			"doctype": "Activity Log",
			"user": user,
			"status": "Success",
			"subject": _("User {0} impersonated as {1}").format(
				get_user_display_id(frappe.session.user), get_user_display_id(user)
			),
			"operation": "Impersonate",
		}
	).insert(ignore_permissions=True, ignore_links=True)

	notification = frappe.new_doc(
		"Notification Log",
		for_user=user,
		from_user=frappe.session.user,
		subject=_("{0} just impersonated as you. They gave this reason: {1}").format(impersonator, reason),
	)
	notification.set("type", "Alert")
	notification.insert(ignore_permissions=True)
	# notify user via email too
	outgoing_email_exists = frappe.db.exists("Email Account", {"default_outgoing": 1, "awaiting_password": 0})
	if outgoing_email_exists:
		user_email = frappe.db.get_value("User", user, "email")
		email_message = _(
			"User {0} has started an impersonation session as you. <br><br><b>Reason provided:</b> {1}"
		).format(escape_html(impersonator), escape_html(reason))

		frappe.sendmail(
			recipients=[user_email],
			subject=_("Security Alert: Your account is being impersonated"),
			content=email_message,
		)
	frappe.local.login_manager.impersonate(user)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60, methods="POST")
def clear_session(sid_hash: str):
	from frappe.sessions import delete_session

	sessions = frappe.qb.DocType("Sessions")
	owned = (
		frappe.qb.from_(sessions)
		.select(sessions.sid)
		.where(sessions.user == frappe.session.user)
		.where(sessions.sid == sid_hash)
	).run(pluck=True)

	if owned:
		delete_session(sid_hash=owned[0], reason="Force Logged out by the user", user=frappe.session.user)
		frappe.toast(_("Successfully signed out"))


@frappe.whitelist(methods=["POST"])
def bulk_add_roles(users: str | list, roles: str | list) -> None:
	"""Bulk assign roles to multiple users without overwriting existing roles."""
	frappe.has_permission("User", "write", throw=True)

	users, roles = _validate_bulk_role_args(users, roles)

	if not users or not roles:
		return

	if len(users) > 500:
		frappe.throw(_("Bulk role assignment is limited to 500 users at a time."))

	if len(users) > 20:
		frappe.enqueue(
			"frappe.core.doctype.user.user._assign_roles",
			users=users,
			roles=roles,
			queue="long",
			enqueue_after_commit=True,
		)
		frappe.msgprint(
			_("Role assignment for {0} users has been queued in the background.").format(len(users)),
			alert=True,
		)
	else:
		_assign_roles(users, roles)
		frappe.msgprint(
			_("Roles successfully added to {0} users.").format(len(users)), alert=True, indicator="green"
		)


@frappe.whitelist(methods=["POST"])
def bulk_remove_roles(users: str | list, roles: str | list) -> None:
	"""Remove roles from multiple users, leaving their other roles intact."""
	frappe.has_permission("User", "write", throw=True)

	users, roles = _validate_bulk_role_args(users, roles)

	if not users or not roles:
		return

	if len(users) > 500:
		frappe.throw(_("Bulk role unassignment is limited to 500 users at a time."))

	if len(users) > 20:
		frappe.enqueue(
			"frappe.core.doctype.user.user._unassign_roles",
			users=users,
			roles=roles,
			queue="long",
			enqueue_after_commit=True,
		)
		frappe.msgprint(
			_("Role removal for {0} users has been queued in the background.").format(len(users)),
			alert=True,
		)
	else:
		_unassign_roles(users, roles)
		frappe.msgprint(
			_("Roles successfully removed from {0} users.").format(len(users)), alert=True, indicator="green"
		)


def _validate_bulk_role_args(users: str | list, roles: str | list) -> tuple[list, list]:
	"""Parse and type-check arguments shared by the bulk role endpoints."""
	if isinstance(users, str):
		users = frappe.parse_json(users)
	if isinstance(roles, str):
		roles = frappe.parse_json(roles)

	if not isinstance(users, list) or not all(isinstance(u, str) for u in users):
		frappe.throw(_("Users must be a list of string identifiers."))

	if not isinstance(roles, list) or not all(isinstance(r, str) for r in roles):
		frappe.throw(_("Roles must be a list of string identifiers."))

	return users, roles


def _assign_roles(users: list, roles: list) -> None:
	"""Internal method to handle the DB loop, either synchronously or via background job."""
	for user_id in users:
		user_doc = frappe.get_doc("User", user_id)
		user_doc.add_roles(*roles)


def _unassign_roles(users: list, roles: list) -> None:
	"""Internal method to handle the DB loop, either synchronously or via background job."""
	for user_id in users:
		user_doc = frappe.get_doc("User", user_id)
		user_doc.remove_roles(*roles)
