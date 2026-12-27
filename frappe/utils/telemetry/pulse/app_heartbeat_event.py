from contextlib import suppress

import frappe
from frappe.utils import get_app_version, get_frappe_version

from .client import capture, is_enabled
from .names import CUSTOM, app_name


def capture_app_heartbeat(app):
	if not should_capture():
		return

	if app and app != "frappe":
		# runs on every app API request, which telemetry must never fail
		with suppress(Exception):
			# a private app is `custom`, and so is its version
			is_public = app_name(app) != CUSTOM
			capture(
				event_name="app_heartbeat",
				app=app,
				properties={
					"app_version": get_app_version(app) if is_public else None,
					"frappe_version": get_frappe_version(),
				},
				interval="6h",
			)


def should_capture():
	if not is_enabled() or frappe.session.user in frappe.STANDARD_USERS:
		return False

	status_code = frappe.response.http_status_code or 0
	if status_code and not (200 <= status_code < 300):
		return False

	return True
