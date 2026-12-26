# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import json
from typing import Any

import frappe
from frappe import _
from frappe.app_state import clear_cache_after_maintenance
from frappe.core.doctype.installed_applications.installed_applications import get_setup_wizard_completed_apps
from frappe.geo.country_info import get_country_info
from frappe.permissions import AUTOMATIC_ROLES
from frappe.translate import send_translations, set_default_language
from frappe.utils import cint, get_system_timezone, get_user_by_email, now, strip
from frappe.utils.background_jobs import defer_enqueue_after_commit
from frappe.utils.password import update_password
from frappe.utils.synchronization import LockTimeoutError, filelock

from . import install_fixtures


def site_requires_builtin_wizard() -> bool:
	for app in frappe.get_active_apps():
		hooks = frappe.get_hooks(app_name=app)
		if hooks.get("setup_wizard_stages") or hooks.get("setup_wizard_complete"):
			return True
	return False


def get_setup_wizard_url() -> str:
	"""Setup UI for a fresh site: an app's `setup_wizard_url` hook (last installed wins), else the desk wizard.

	`setup_wizard_url` must be a non-desk route (not under `/desk` or `/app`); it redirects the user
	out of desk to an app-owned setup UI. To customize setup within desk, use the built-in wizard via
	the `setup_wizard_stages` / `setup_wizard_complete` hooks.
	"""
	urls = frappe.get_hooks("setup_wizard_url")
	if urls and not site_requires_builtin_wizard():
		return urls[-1]
	return "/desk/setup-wizard"


def get_setup_stages(args, include_app_input_stages=True):  # nosemgrep
	# App setup stage functions should not include frappe.db.commit
	# That is done by frappe after successful completion of all stages
	stages = [
		{
			"status": _("Saving your language and region"),
			"fail_msg": _("We couldn't save your language and region"),
			"tasks": [
				{
					"fn": update_global_settings,
					"args": args,
					"fail_msg": _("We couldn't save your language and region"),
					"app_name": "frappe",
				}
			],
		}
	]

	if include_app_input_stages:
		stages += get_stages_hooks(args)
	stages += get_setup_complete_hooks(args)

	stages.append(
		{
			# post executing hooks
			"status": _("Almost done"),
			"fail_msg": _("We couldn't finish setting things up"),
			"tasks": [
				{
					"fn": run_post_setup_complete,
					"args": args,
					"fail_msg": _("We couldn't finish setting things up"),
				}
			],
		}
	)

	return stages


@frappe.whitelist(methods=["POST"])
def setup_complete(args: str | dict[str, Any]):
	"""Calls hooks for `setup_wizard_complete`, sets home page as `desktop`
	and clears cache. If wizard breaks, calls `setup_wizard_exception` hook"""

	# Setup complete: do not throw an exception, let the user continue to desk
	try:
		with filelock("setup_wizard", timeout=0.5):
			if frappe.is_setup_complete():
				return {"status": "ok"}

			kwargs = parse_args(sanitize_input(args))
			stages = get_setup_stages(kwargs)
			return process_setup_stages(stages, kwargs)
	except LockTimeoutError:
		# Duplicate request
		return {"status": "ok"}


# Set after a failed attempt, so the next login gets the desk wizard instead of another attempt.
PREFILLED_SETUP_FAILED = "prefilled_setup_failed"


def complete_prefilled_setup(login_manager=None):
	"""On login, finish setup with the region Frappe Cloud saved at sign-up, so the site owner
	skips the desk wizard. Only when an installed app asks for it with `setup_wizard_auto_complete`;
	a site set up any other way keeps the wizard."""
	args = get_prefilled_setup_args()
	if not args:
		return
	# A failed setup rolls back; the login's own rows must already be in.
	frappe.db.commit(chain=True)
	# A login through an email link is a GET, which the framework rolls back at the end
	# unless told to keep it: the finished setup, or the note of its failure, must stay.
	frappe.local.flags.commit = True
	try:
		complete_app_setup(**args)
	except Exception:
		# Whatever an app's setup hook raised, the login goes through; the wizard takes over.
		frappe.log_error(title="Setup from the saved region failed")
		frappe.db.set_default(PREFILLED_SETUP_FAILED, 1)
		# The login still succeeded; keep the wizard's failure out of its response.
		frappe.clear_messages()
		frappe.response.pop("setup_wizard_failure_message", None)


def get_prefilled_setup_args() -> dict | None:
	from frappe.core.doctype.installed_applications.installed_applications import has_non_admin_user
	from frappe.integrations.frappe_providers.cloud_settings import is_v2_site

	if frappe.is_setup_complete() or frappe.conf.skip_setup_wizard:
		return None
	if not any(frappe.get_hooks("setup_wizard_auto_complete")):
		return None
	if frappe.db.get_default(PREFILLED_SETUP_FAILED):
		return None
	if "System Manager" not in frappe.get_roles():
		return None
	if frappe.get_hooks("setup_wizard_url") or site_requires_builtin_wizard():
		return None

	settings = frappe.get_single("System Settings")
	prefilled = settings.country and settings.time_zone and settings.currency
	# Frappe Cloud v2 creates the owner but saves no region.
	if not has_non_admin_user() or not (prefilled or is_v2_site()):
		return None

	return {
		"country": settings.country,
		"currency": settings.currency,
		"timezone": settings.time_zone,
		"language": frappe.db.get_value("Language", settings.language, "language_name") or "English",
		"enable_telemetry": settings.enable_telemetry,
	}


@frappe.whitelist(methods=["POST"])
def complete_app_setup(
	country: str | None = None,
	currency: str | None = None,
	timezone: str | None = None,
	language: str | None = None,
	enable_telemetry: bool | None = None,
	allow_recording_first_session: bool | None = None,
):
	"""Complete setup for an app-provided wizard: the setup engine minus the desk-input stages."""
	frappe.only_for("System Manager")

	if site_requires_builtin_wizard():
		frappe.throw(_("This site's setup must run through the built-in wizard."))

	try:
		with filelock("setup_wizard", timeout=0.5):
			if frappe.is_setup_complete():
				return {"status": "ok"}

			args = parse_args(
				sanitize_input(
					{
						"country": country,
						"currency": currency,
						"timezone": timezone,
						"language": language,
						"enable_telemetry": enable_telemetry,
						"allow_recording_first_session": allow_recording_first_session,
					}
				)
			)
			stages = get_setup_stages(args, include_app_input_stages=False)
			return process_setup_stages(stages, args)
	except LockTimeoutError:
		if frappe.is_setup_complete():
			return {"status": "ok"}
		frappe.throw(_("Setup is already in progress. Please try again in a moment."))


@frappe.whitelist(methods=["POST"])
def initialize_system_settings_and_user(
	system_settings_data: str | dict[str, Any], user_data: str | dict[str, Any]
):
	system_settings = frappe.get_single("System Settings")

	if cint(system_settings.setup_complete):
		return

	system_settings_data = parse_args(sanitize_input(system_settings_data))
	system_settings.update(
		{
			"language": system_settings_data.get("language"),
			"country": system_settings_data.get("country"),
			"currency": system_settings_data.get("currency"),
			"time_zone": system_settings_data.get("time_zone"),
		}
	)
	system_settings.save()

	user_data = parse_args(sanitize_input(user_data))
	create_or_update_user(user_data)


def process_setup_stages(stages, user_input, is_background_task=False):
	with defer_enqueue_after_commit() as deferred_jobs:
		return _process_setup_stages(stages, user_input, is_background_task, deferred_jobs)


def _process_setup_stages(stages, user_input, is_background_task, deferred_jobs):
	from frappe.utils.telemetry import capture
	from frappe.utils.telemetry.pulse.names import name_of_app

	setup_wizard_completed_apps = get_setup_wizard_completed_apps()
	telemetry_enabled = bool(cint(user_input.get("enable_telemetry")))

	capture("initiated_server_side", "setup")
	try:
		frappe.flags.in_setup_wizard = True
		current_task = None
		for idx, stage in enumerate(stages):
			frappe.publish_realtime(
				"setup_task",
				{"progress": [idx, len(stages)], "stage_status": stage.get("status")},
				user=frappe.session.user,
			)

			for task in stage.get("tasks"):
				current_task = task
				if task.get("app_name") and task.get("app_name") in setup_wizard_completed_apps:
					continue

				if "frappe" in setup_wizard_completed_apps:
					set_missing_values(task)

				task.get("fn")(task.get("args"))

				if task.get("app_name"):
					enable_setup_wizard_complete(task.get("app_name"))
				else:
					enable_setup_wizard_complete("frappe")
	except Exception:
		deferred_jobs.cancel()
		handle_setup_exception(user_input)
		message = current_task.get("fail_msg") if current_task else _("We couldn't finish setting things up")
		stage = current_task["fn"].__name__ if current_task else None
		if stage:
			# a private app's task function is named by that app
			stage = name_of_app(current_task.get("app_name") or "frappe", stage)
		capture(
			"setup_failed",
			"setup",
			properties={
				"telemetry_enabled": telemetry_enabled,
				# function name, not the message: messages are translated and reworded
				"stage": stage,
				"app": current_task.get("app_name") if current_task else None,
			},
		)
		frappe.log_error(title=f"Setup failed: {message}")
		if not is_background_task:
			frappe.response["setup_wizard_failure_message"] = message
			raise
		frappe.publish_realtime(
			"setup_task",
			{"status": "fail", "fail_msg": message},
			user=frappe.session.user,
		)
	else:
		run_setup_success(user_input)
		capture(
			"completed_server_side",
			"setup",
			properties={
				"telemetry_enabled": telemetry_enabled,
			},
		)
		apply_telemetry_preference(telemetry_enabled)
		if not is_background_task:
			return {"status": "ok"}
		frappe.publish_realtime("setup_task", {"status": "ok"}, user=frappe.session.user)
	finally:
		frappe.flags.in_setup_wizard = False
		clear_cache_after_maintenance()


def set_missing_values(task):
	if task and task.get("args"):
		doc = frappe.get_doc("System Settings")
		task["args"].update(
			{
				"country": doc.country,
				"time_zone": doc.time_zone,
				"time_format": doc.time_format,
				"currency": doc.currency,
			}
		)


def enable_setup_wizard_complete(app_name):
	frappe.db.set_value("Installed Application", {"app_name": app_name}, "is_setup_complete", 1)


def update_global_settings(args):  # nosemgrep
	if args.language and args.language != "English":
		set_default_language(get_language_code(args.language))
	frappe.clear_cache()

	update_system_settings(args)
	create_or_update_user(args)
	frappe.enqueue(set_timezone, timezone=args.get("timezone"), enqueue_after_commit=True)


def apply_telemetry_preference(telemetry_enabled):
	# Applied only after the wizard's own completion event: on a site that already
	# has telemetry on, setup events (funnel, persona) are captured whatever the choice.
	frappe.db.set_single_value("System Settings", "enable_telemetry", cint(telemetry_enabled))


def run_post_setup_complete(args):  # nosemgrep
	disable_future_access()
	frappe.clear_cache()
	# HACK: due to race condition sometimes old doc stays in cache.
	# Remove this when we have reliable cache reset for docs
	frappe.get_cached_doc("System Settings") and frappe.get_doc("System Settings")


def run_setup_success(args):  # nosemgrep
	for hook in frappe.get_hooks("setup_wizard_success"):
		frappe.get_attr(hook)(args)
	install_fixtures.install()
	if not frappe.conf.developer_mode and not frappe._dev_server:
		login_as_first_user(args)


def login_as_first_user(args):  # nosemgrep
	email = args.get("email")
	if not email or not hasattr(frappe.local, "login_manager"):
		return

	if user_id := get_user_by_email(email):
		frappe.local.login_manager.login_as(user_id)


def get_stages_hooks(args):  # nosemgrep
	stages = []

	active_apps = frappe.get_active_apps(_ensure_on_bench=True)
	for app_name in active_apps:
		setup_wizard_stages = frappe.get_hooks(app_name=app_name).get("setup_wizard_stages")
		if not setup_wizard_stages:
			continue

		for method in setup_wizard_stages:
			_stages = frappe.get_attr(method)(args)
			update_app_details_in_stages(_stages, app_name)
			stages += _stages

	return stages


def update_app_details_in_stages(_stages, app_name):
	for stage in _stages:
		for key in stage:
			if key != "tasks":
				continue

			for task in stage[key]:
				if task.get("app_name") is None:
					task["app_name"] = app_name


def get_setup_complete_hooks(args):  # nosemgrep
	return [
		{
			"status": _("Setting up your apps"),
			"fail_msg": _("We couldn't finish setting up your apps"),
			"tasks": [
				{
					"fn": frappe.get_attr(method),
					"args": args,
					"fail_msg": _("We couldn't finish setting up your apps"),
					"app_name": method.split(".")[0],
				}
			],
		}
		for method in frappe.get_hooks("setup_wizard_complete")
	]


def handle_setup_exception(args):  # nosemgrep
	frappe.db.rollback()
	if args:
		traceback = frappe.get_traceback(with_context=True)
		print(traceback)
		for hook in frappe.get_hooks("setup_wizard_exception"):
			frappe.get_attr(hook)(traceback, args)


def update_system_settings(args):  # nosemgrep
	defaults = {
		"float_precision": 3,
		"rounding_method": "Banker's Rounding",
		"enable_scheduler": 1 if not frappe.in_test else 0,
		"backup_limit": 3,  # Default for downloadable backups
	}
	if not args.get("country"):
		# A site set up without a region (Frappe Cloud v2 saves none) still gets the site
		# defaults, written directly: saving the doc would insist on a time zone and formats.
		frappe.db.set_single_value("System Settings", defaults)
		fill_required_system_settings(get_language_code(args.get("language")))
		return

	number_format = get_country_info(args.get("country")).get("number_format", "#,###.##")

	# replace these as float number formats, as they have 0 precision
	# and are currency number formats and not for floats
	if number_format == "#.###":
		number_format = "#.###,##"
	elif number_format == "#,###":
		number_format = "#,###.##"

	system_settings = frappe.get_doc("System Settings", "System Settings")
	system_settings.update(
		{
			**defaults,
			"country": args.get("country"),
			"language": get_language_code(args.get("language")) or "en",
			"time_zone": args.get("timezone"),
			"currency": args.get("currency"),
			"date_format": frappe.db.get_value("Country", args.get("country"), "date_format"),
			"time_format": frappe.db.get_value("Country", args.get("country"), "time_format"),
			"number_format": number_format,
		}
	)
	system_settings.save()
	if args.get("allow_recording_first_session"):
		frappe.db.set_default("session_recording_start", now())


def fill_required_system_settings(language: str | None = None):
	"""Write what the site runs on into the System Settings it requires but left empty, so a later
	save of the doc, from the form or an app, gets past its mandatory fields."""
	runs_on = {
		"language": language or "en",
		"time_zone": get_system_timezone(),
		"date_format": "yyyy-mm-dd",
		"time_format": "HH:mm:ss",
		"number_format": "#,###.##",
	}
	missing = {
		field: value
		for field, value in runs_on.items()
		if not frappe.db.get_single_value("System Settings", field)
	}
	if missing:
		frappe.db.set_single_value("System Settings", missing)


def create_or_update_user(args):  # nosemgrep
	email = args.get("email")
	if not email:
		return

	first_name, last_name = args.get("full_name", ""), ""
	if " " in first_name:
		first_name, last_name = first_name.split(" ", 1)

	user = frappe.db.get_value(
		"User", {"email": email.strip().lower()}, ["name", "first_name", "last_name"], as_dict=True
	)
	if user and user.name not in frappe.STANDARD_USERS:
		if user.first_name != first_name or user.last_name != last_name:
			User = frappe.qb.DocType("User")
			(
				frappe.qb.update(User)
				.set(User.first_name, first_name)
				.set(User.last_name, last_name)
				.set(User.full_name, args.get("full_name"))
				.where(User.name == user.name)
			).run()
	else:
		_mute_emails, frappe.flags.mute_emails = frappe.flags.mute_emails, True

		user = frappe.new_doc("User")
		user.update(
			{
				"email": email,
				"first_name": first_name,
				"last_name": last_name,
			}
		)
		user.append_roles(*_get_default_roles())
		user.append_roles("System Manager")
		user.flags.no_welcome_mail = True
		user.insert()

		frappe.flags.mute_emails = _mute_emails

	if args.get("password"):
		update_password(user.name, args.get("password"))


def set_timezone(timezone=None):
	if not timezone:
		return
	frappe.db.set_value("User", {"name": ("in", frappe.STANDARD_USERS)}, "time_zone", timezone)


def parse_args(args):  # nosemgrep
	if not args:
		args = frappe.local.form_dict
	if isinstance(args, str):
		args = json.loads(args)

	args = frappe._dict(args)

	# strip the whitespace
	for key, value in args.items():
		if isinstance(value, str):
			args[key] = strip(value)

	return args


def sanitize_input(args):
	from frappe.utils import is_html, strip_html_tags

	if isinstance(args, str):
		args = json.loads(args)

	for key, value in args.items():
		if is_html(value):
			args[key] = strip_html_tags(value)

	return args


def add_all_roles_to(name):
	user = frappe.get_doc("User", name)
	user.append_roles(*_get_default_roles())
	user.save()


def _get_default_roles() -> set[str]:
	skip_roles = {
		"Administrator",
		"Customer",
		"Supplier",
		"Partner",
		"Employee",
	}.union(AUTOMATIC_ROLES)
	return set(frappe.get_all("Role", pluck="name")) - skip_roles


def disable_future_access():
	frappe.db.set_default("desktop:home_page", "workspace")
	# Enable onboarding after install
	frappe.clear_cache(doctype="System Settings")
	frappe.db.set_single_value("System Settings", "enable_onboarding", 1)
	frappe.db.set_single_value("System Settings", "setup_complete", frappe.is_setup_complete())


@frappe.whitelist(methods=["POST"])
def load_messages(language: str):
	"""Load translation messages for given language from all `setup_wizard_requires`
	javascript files"""
	from frappe.translate import get_messages_for_boot

	frappe.clear_cache()
	set_default_language(get_language_code(language))
	frappe.db.commit()
	send_translations(get_messages_for_boot())
	return frappe.local.lang


@frappe.whitelist(methods=["GET", "POST"])
def load_languages():
	Language = frappe.qb.DocType("Language")
	language_code_name = (
		frappe.qb.from_(Language)
		.select(Language.language_code, Language.language_name)
		.where(Language.enabled == 1)
		.orderby(Language.language_code)
		.run(as_dict=0)
	)

	codes_to_names = dict()
	language_opts = list()
	for code, name in language_code_name:
		codes_to_names[code] = name
		language_opts.append({"value": name, "label": name, "description": code})

	return {
		"default_language": frappe.db.get_value("Language", frappe.local.lang, "language_name")
		or frappe.local.lang,
		"languages": language_opts,
		"codes_to_names": codes_to_names,
	}


@frappe.whitelist(methods=["GET", "POST"])
def load_user_details():
	return {
		"full_name": frappe.cache.hget("full_name", "signup"),
		"email": frappe.cache.hget("email", "signup"),
	}


def prettify_args(args):  # nosemgrep
	# remove attachments
	for key, val in args.items():
		if isinstance(val, str) and "data:image" in val:
			filename = val.split("data:image", 1)[0].strip(", ")
			size = round((len(val) * 3 / 4) / 1048576.0, 2)
			args[key] = f"Image Attached: '{filename}' of size {size} MB"

	pretty_args = []
	pretty_args.extend(f"{key} = {args[key]}" for key in sorted(args))
	return pretty_args


def email_setup_wizard_exception(traceback, args):  # nosemgrep
	if not frappe.conf.setup_wizard_exception_email:
		return

	pretty_args = prettify_args(args)
	message = """

#### Traceback

<pre>{traceback}</pre>

---

#### Setup Wizard Arguments

<pre>{args}</pre>

---

#### Request Headers

<pre>{headers}</pre>

---

#### Basic Information

- **Site:** {site}
- **User:** {user}""".format(
		site=frappe.local.site,
		traceback=traceback,
		args="\n".join(pretty_args),
		user=frappe.session.user,
		headers=frappe.request.headers if frappe.request else "[no request]",
	)

	frappe.sendmail(
		recipients=frappe.conf.setup_wizard_exception_email,
		subject=f"Setup failed: {frappe.local.site}",
		message=message,
		delayed=False,
	)


def log_setup_wizard_exception(traceback, args):  # nosemgrep
	with open("../logs/setup-wizard.log", "w+") as setup_log:
		setup_log.write(traceback)
		setup_log.write(json.dumps(args))


def get_language_code(lang):
	return frappe.db.get_value("Language", {"language_name": lang})


def enable_twofactor_all_roles():
	all_role = frappe.get_doc("Role", {"role_name": "All"})
	all_role.two_factor_auth = True
	all_role.save(ignore_permissions=True)


def make_records(records, debug=False):
	from frappe import _dict
	from frappe.modules import scrub

	if debug:
		print("make_records: in DEBUG mode")

	# LOG every success and failure
	for record in records:
		doctype = record.get("doctype")
		condition = record.get("__condition")

		if condition and not condition():
			continue

		doc = frappe.new_doc(doctype)
		doc.update(record)

		# ignore mandatory for root
		parent_link_field = "parent_" + scrub(doc.doctype)
		if doc.meta.get_field(parent_link_field) and not doc.get(parent_link_field):
			doc.flags.ignore_mandatory = True

		savepoint = "setup_fixtures_creation"
		try:
			frappe.db.savepoint(savepoint)
			doc.insert(ignore_permissions=True, ignore_if_duplicate=True)
		except Exception as e:
			frappe.clear_last_message()
			frappe.db.rollback(save_point=savepoint)
			exception = record.get("__exception")
			if exception:
				config = _dict(exception)
				if isinstance(e, config.exception):
					config.handler()
				else:
					show_document_insert_error()
			else:
				show_document_insert_error()


def show_document_insert_error():
	print("Document Insert Error")
	print(frappe.get_traceback())
	frappe.log_error("Exception during Setup")
