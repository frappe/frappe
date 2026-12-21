from typing import Any

import frappe
from frappe.deprecation_dumpster import deprecation_warning

from .names import CUSTOM, app_name, is_sendable, own_properties, scrub_properties, shipped
from .queue import EventQueue
from .transport import PulseHTTP
from .utils import anonymize_user, pulse_host, site_id, site_secret, utc_iso, website_analytics


def is_enabled() -> bool:
	# Not cached: the underlying reads are conf lookups (in-memory) and System Settings
	# (already request- and redis-cached by frappe), so a local cache here buys nothing
	# but staleness — notably at setup wizard completion, where the opt-out lands.
	if not frappe.conf.get("pulse_api_key"):
		return False

	opted_in = frappe.conf.get("pulse_force_enabled") or (
		not frappe.conf.get("developer_mode", 0) and frappe.get_system_settings("enable_telemetry")
	)
	# without its secret the site has no anonymous ID to send under
	return bool(opted_in and site_secret())


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"], rate_limit=None)  # nosemgrep: guest-whitelisted-method  # fmt: skip
def boot_config() -> dict:
	"""Direct-mode config for the browser client.

	Desk reads this from bootinfo, but frappe-ui SPAs don't have desk's
	`window.frappe.boot`, so it's also whitelisted: the telemetry plugin fetches it
	directly and app owners don't each write their own endpoint. Self-gates —
	returns ``{"enabled": False}`` when telemetry is off, so a disabled site hands
	out nothing.

	The key is a public, write-only ingest key — shipping it to the browser is by
	design. `site` and `user` are IDs only this site can make; `user` is null for a
	guest, and the browser client then mints its own per-browser `anon_` id.

	A guest gets no config, or anyone who knows the site's address could ask it for its
	ID. A signed-in Website User still gets it: a site that lets anyone sign up cannot keep
	the ID from them. A public website sets `pulse_website_analytics` in its own
	`site_config.json` and sends its real name instead (`site_id`), so its guests get the
	config. On such a site every event carries the name: the browser's, the server's and the
	app heartbeats.
	"""
	if not is_enabled():
		return {"enabled": False}

	if frappe.session.user == "Guest" and not website_analytics():
		return {"enabled": False}

	# Local import: telemetry/__init__ imports this module, so a top-level import
	# would be a cycle (site_age is defined after that import runs).
	from frappe.utils.telemetry import site_age

	host = pulse_host()

	session_user = frappe.session.user
	if session_user in frappe.STANDARD_USERS:
		# null for guests/standard users: there's no server-known identity, so the
		# client falls back to its own per-browser anon id (which signup can alias).
		session_user = None

	return {
		"enabled": True,
		"host": host,
		"client_url": f"{host}/assets/pulse/js/pulse_client.js",
		"key": frappe.conf.get("pulse_api_key"),
		"site": site_id(),
		"user": anonymize_user(session_user),
		"site_age": site_age(),
	}


@frappe.whitelist(methods=["GET"], allow_website_user=True)
def public_names() -> dict[str, list[str]]:
	"""The names a client may send as they are: what the site's public apps ship.

	Desk and frappe-ui send `custom` for any other doctype, report, page, workspace, dashboard,
	app, onboarding or step. Signed-in users ask, portal users too; a guest cannot. Nothing here is the site's own.
	"""
	if not is_enabled():
		return {}

	return {kind: sorted(names) for kind, names in shipped().items()}


def capture(
	event_name: str,
	app: str | None = None,
	user: str | None = None,
	team: str | None = None,
	captured_at: str | None = None,
	properties: dict[str, Any] | None = None,
	interval: int | str | None = None,
	*,
	site: str | None = None,
):
	"""Queue an event under this site's and user's Pulse IDs.

	`app` is the caller's own app. An event of an app that is not public, or with no app, is
	not queued unless the framework sends it (`names.OWN_EVENTS`), and then with only its own
	properties: the event's name says what the app is.
	"""
	if not is_enabled():
		return

	if team or site:
		deprecation_warning("2026-12-21", "v18", "Pulse events are anonymous: `team` and `site` are ignored.")

	try:
		if not is_sendable(event_name, app):
			return

		app = app_name(app)
		if app == CUSTOM:
			properties = own_properties(event_name, properties)

		eq = EventQueue()
		eq.add(
			{
				"event_name": event_name,
				"captured_at": captured_at or utc_iso(),
				"app": app,
				"site": site_id(),
				"user": anonymize_user(user or frappe.session.user),
				"properties": scrub_properties(properties),
			},
			interval=interval,
		)
	except Exception as e:
		frappe.logger("pulse").error(f"pulse-client - capture failed: {e!s}")


def send_queued_events():
	# Consent gates capture, not delivery: events queued while telemetry was on
	# (e.g. setup wizard events, before an opt-out lands at wizard completion)
	# must still be sent. Delivery only needs the ingest credentials.
	if not frappe.conf.get("pulse_api_key"):
		return

	http = PulseHTTP()
	endpoint = frappe.conf.get("pulse_ingest_endpoint") or "/api/method/pulse.api.bulk_ingest"

	def post_batch(events):
		http.post(endpoint, {"events": events}, label="ingest")

	EventQueue().batch_process(post_batch, batch_size=100, max_batches=10)


@frappe.whitelist(methods=["GET", "POST"])
def get_debug_info(
	fetch_events: int | str | bool | None = None, fetch_rate_limited_events: int | str | bool | None = None
):
	frappe.only_for("System Manager")

	info = frappe._dict()
	info.is_enabled = is_enabled()

	if info.is_enabled:
		eq = EventQueue()
		info.queued_event_count = eq.length

		if fetch_events:
			limit = int(fetch_events) if str(fetch_events).isdigit() else 20
			info.queued_events = eq.get_events(limit)

		if fetch_rate_limited_events:
			limit = int(fetch_rate_limited_events) if str(fetch_rate_limited_events).isdigit() else 20
			info.rate_limited_events = eq.get_last_sent_events(limit)

	return info
