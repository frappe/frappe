# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

from urllib.parse import quote, urlencode

import frappe

PILOT_MOUNT = "/_pilot"


def is_pilot_editor_embeddable() -> bool:
	"""Whether Pilot serves its editor on this site's own origin, so Desk can frame it.

	Pilot writes `cloud_settings_embed_url = "/_pilot"` in production, where its nginx routes both
	Cloud Settings and the editor under that path; this key stands in for both until Pilot writes
	one for the editor."""
	return frappe.conf.get("cloud_settings_embed_url") == PILOT_MOUNT


def get_pilot_editor_url(base: str, path: str) -> str | None:
	"""Pilot's code editor for this site, rooted at `base` and opened at `path`, or None without Pilot."""
	pilot_url = (
		PILOT_MOUNT
		if is_pilot_editor_embeddable()
		else frappe.conf.get("cloud_server_url") or frappe.conf.get("pilot_endpoint")
	)
	if not pilot_url:
		return None
	site = quote(frappe.local.site, safe="")
	query = urlencode({"base": base, "open": path}, quote_via=quote)
	return f"{pilot_url.rstrip('/')}/editor/site/{site}?{query}"
