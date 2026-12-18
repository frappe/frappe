# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
"""Public pages share one import map with the controls used by Web Forms."""

import gzip
import hashlib
import json
import os
from functools import cache

from werkzeug.wrappers import Response

import frappe
from frappe.desk.native_modules import GLOBALS, JS, VENDOR, desk_modules, startup_response


@cache
def website_modules(form: bool):
	modules = desk_modules()
	packages = {"fast-deep-equal", "socket.io-client", "@popperjs/core", "@popperjs/core/browser"}
	globals_ = [
		"jquery",
		"moment",
		"moment-timezone/builds/moment-timezone-with-data-10-year-range.min.js",
		"sortablejs",
		"md5",
	]
	sources = modules["website_sources"]
	if form:
		globals_ += ["air-datepicker", "awesomplete"]
		packages.update(("air-datepicker/locale/en", "quill", "quill-magic-url"))
		sources = sources | modules["web_form_sources"]
	scripts = [VENDOR + GLOBALS[name][0] for name in globals_]
	if form:
		scripts += [VENDOR + "quill/dist/quill.js", VENDOR + "quill-magic-url/dist/index.js"]
	imports = {
		key: value
		for key, value in modules["map"]["imports"].items()
		if key in packages
		or key in globals_
		or key.startswith("highlight.js/lib/")
		or (key.startswith((JS, "#desk/")) and not key.endswith(".html"))
	}
	payload = json.dumps([imports, sources], sort_keys=True, separators=(",", ":"))
	body = b"document.currentScript.websiteAssets=" + payload.encode()
	return {
		"entry": imports[JS + "frappe-web.bundle.js"],
		"form_entry": imports[JS + "web_form.bundle.js"],
		"scripts": scripts,
		"page": "form" if form else "website",
		"version": hashlib.sha256(body).hexdigest()[:16],
		"body": gzip.compress(body, compresslevel=3),
	}


@frappe.whitelist(methods=["GET"], allow_guest=True, rate_limit=None)
def startup(page: str, v: str):
	"""Serve fixed public scripts only, with no website, form or session data."""
	if os.getenv("FRAPPE_DESK_SOURCE_MODULES", "1") != "1" or page not in ("form", "website"):
		return Response(status=404)
	payload = website_modules(page == "form")
	if payload["version"] != v:
		return Response(status=404)
	return startup_response(payload)
