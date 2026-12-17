# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import os

no_cache = 1

import json
import re
from urllib.parse import urlencode

import frappe
import frappe.sessions
from frappe import _
from frappe.desk.desk_page import get as get_page
from frappe.utils.jinja_globals import is_rtl
from frappe.utils.response import json_handler

SCRIPT_TAG_PATTERN = re.compile(r"\<script[^<]*\</script\>")
CLOSING_SCRIPT_TAG_PATTERN = re.compile(r"</script\>")


def get_session_boot_failed_error(e: Exception) -> "frappe.SessionBootFailed":
	"""Build the error shown when the desk fails to boot.

	The usual cause is a site whose database is behind the code, so say that plainly and give
	the command that fixes it instead of a bare traceback."""
	error = frappe.SessionBootFailed()

	if is_schema_out_of_date(e):
		error.title = _("This site needs a migration")
		error.message = _("Don't panic. Run this command and reload the page:")
		error.command = f"bench --site {frappe.local.site} migrate"

	return error


def is_schema_out_of_date(e: Exception) -> bool:
	"""True if this failure, or anything that caused it, was a missing table or column."""
	seen = set()

	while e is not None and id(e) not in seen:
		seen.add(id(e))

		if frappe.db.is_missing_table_or_column(e):
			return True

		e = e.__cause__ or e.__context__

	return False


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.response["status_code"] = 403
		frappe.msgprint(_("Log in to access this page."))
		frappe.redirect(f"/login?{urlencode({'redirect-to': frappe.request.path})}")

	elif frappe.session.data.user_type == "Website User":
		frappe.throw(_("You are not permitted to access this page."), frappe.PermissionError)

	try:
		boot = frappe.sessions.get()
	except Exception as e:
		raise get_session_boot_failed_error(e) from e

	# this needs commit
	csrf_token = frappe.sessions.get_csrf_token()

	hooks = frappe.get_hooks()
	app_include_js = hooks.get("app_include_js", []) + frappe.conf.get("app_include_js", [])
	app_include_css = hooks.get("app_include_css", []) + frappe.conf.get("app_include_css", [])
	app_include_icons = hooks.get("app_include_icons", [])

	if frappe.get_system_settings("enable_telemetry") and os.getenv("FRAPPE_SENTRY_DSN"):
		app_include_js.append("sentry.bundle.js")

	if os.getenv("FRAPPE_DESK_SOURCE_MODULES") == "1":
		from frappe.desk.native_modules import desk_modules

		modules = desk_modules()
		context["desk_modules"] = modules
		boot["desk_source_modules"] = modules["assets"]

	# A direct visit can load the requested page with Desk, without waiting for getpage.
	route = frappe.request.path.removeprefix("/desk/").partition("/")[0]
	if route in ("profile", "notifications", "search"):
		try:
			page = get_page(route)
		except (frappe.DoesNotExistError, frappe.PermissionError):
			# Let the normal Desk router handle missing or restricted pages.
			frappe.clear_last_message()
		else:
			context["phone_page"] = route
			# Page scripts can contain closing script tags. Keep them inside the JSON string.
			context["phone_page_doc"] = frappe.utils.orjson_dumps(page, default=json_handler).replace(
				"<", "\\u003c"
			)

	if context.get("desk_modules"):
		from frappe.desk.native_modules import LAZY_GLOBALS, preload_scripts

		if not context.get("phone_page") and frappe.request.path.rstrip("/") == "/desk/" + route:
			# Match the direct DocType route in frappe.router.setup.
			doctype = next(
				(name for name in boot.user.can_read if name.lower().replace(" ", "-") == route), None
			)
			if doctype:
				boot["preload_doctype"] = doctype
				context["preload_query"] = urlencode({"doctype": doctype})
		# Third-party startup scripts may use view factories synchronously.
		if set(app_include_js) == set(modules["entries"]):
			if context.get("phone_page") or boot.get("preload_doctype"):
				# App code and Client Scripts can call frappe.markdown or construct
				# a DataTable synchronously on any later route in the same tab.
				if set(frappe.get_installed_apps()) == {"frappe"} and not frappe.db.exists(
					"Client Script", {"enabled": 1}
				):
					boot["lazy_desk_scripts"] = LAZY_GLOBALS
				boot["deferred_views"] = ["list.bundle.js", "form.bundle.js"]
				app_include_js = [name for name in app_include_js if name not in boot["deferred_views"]]
				if boot.get("preload_doctype"):
					# Only the full list entry imports workspace widgets and alternate views.
					context["list_core"] = modules["map"]["imports"]["/assets/frappe/js/list_core.js"]
				context["quick_entry_modules"] = [
					modules["map"]["imports"]["/assets/frappe/js/frappe/form/" + filename]
					for filename in ("quick_entry.js", "save.js", "script_manager.js")
				]
		# Preserve synchronous globals for apps with their own startup scripts.
		context["desk_scripts"] = [
			src for src in modules["scripts"] if src not in boot.get("lazy_desk_scripts", {}).values()
		]
		context["desk_preloads"] = preload_scripts(modules["map"]["imports"], boot)

	context.update(
		{
			"no_cache": 1,
			"build_version": frappe.utils.get_build_version(),
			"app_include_js": app_include_js,
			"app_include_css": app_include_css,
			"app_include_icons": app_include_icons,
			"layout_direction": "rtl" if is_rtl() else "ltr",
			"lang": frappe.local.lang,
			"sounds": hooks["sounds"],
			"boot": boot,
			"desk_theme": boot.get("desk_theme") or "Light",
			"csrf_token": csrf_token,
			"google_analytics_id": frappe.conf.get("google_analytics_id"),
			"google_analytics_anonymize_ip": frappe.conf.get("google_analytics_anonymize_ip"),
			"app_name": (
				frappe.get_website_settings("app_name") or frappe.get_system_settings("app_name") or "Frappe"
			),
		}
	)

	return context
