# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

"""Adds Flow's launcher to the pages of Desk, Studio and the apps-screen apps, which share no script."""

import json
import os

import frappe
from frappe.flow.lib.model import is_enabled
from frappe.flow.permissions import can_connect
from frappe.utils import get_assets_json
from frappe.utils.jinja_globals import bundled_asset

ISLAND = "frappe.flow.chat"
# apps with an integration of their own, where neither the panel nor Cmd/Ctrl+I belongs
WITHOUT_LAUNCHER = {"raven"}
# Frappe's own pages that aren't on the apps screen
OWN_ROOTS = {"studio"}


def add_to_page(response, request):
	"""Adds the launcher's script to app pages of users who may use Flow, once it can chat or
	when they can set it up."""
	if (
		request.method != "GET"
		or response.status_code != 200
		or response.mimetype != "text/html"
		or request.path.split("/")[1] not in get_app_roots()
		or not frappe.has_permission("Flow Session", "read")
		or not (is_enabled() or can_connect())
	):
		return

	head, body_end, tail = response.get_data(as_text=True).rpartition("</body>")
	if body_end:
		assets = get_assets_json()
		if os.getenv("FRAPPE_DESK_SOURCE_MODULES", "1") == "1":
			from frappe.desk.native_modules import desk_modules

			modules = desk_modules()
			src = modules["assets"]["flow_launcher.bundle.js"]
			# Studio and apps have no Desk import map. Bind the host only inside
			# this launcher so its imports cannot affect the app's own modules.
			if request.path.split("/")[1] != "desk":
				host = "@framework/ui/island/host"
				scope = {"scopes": {src: {host: modules["map"]["imports"][host]}}}
				head += f'<script type="importmap">{json.dumps(scope)}</script>'
			attributes = 'type="module" data-flow-launcher'
		else:
			src = bundled_asset("flow_launcher.bundle.js")
			attributes = "defer"
		script = (
			f'<script src="{src}" {attributes}'
			f' data-island="{assets.get(f"{ISLAND}.island.js", "")}"'
			f' data-island-css="{assets.get(f"{ISLAND}.island.css", "")}"></script>'
		)
		response.set_data(head + script + body_end + tail)


def get_app_roots() -> set[str]:
	"""The first path segment of each apps screen route, and of Studio; Frappe's own is the Desk."""
	routes = (app.get("route") or "" for app in frappe.get_hooks("add_to_apps_screen"))
	return ({route.strip("/").split("/")[0] for route in routes} | OWN_ROOTS) - {""} - WITHOUT_LAUNCHER
