# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
"""Expose only the self-contained CommonJS modules used by the Desk highlighter."""

import os
from pathlib import Path

from werkzeug.wrappers import Response

import frappe

_FILES = {
	"core": "core",
	**{
		name: f"languages/{name}"
		for name in (
			"javascript",
			"python",
			"xml",
			"django",
			"bash",
			"css",
			"markdown",
			"diff",
			"json",
			"less",
			"nginx",
			"scss",
			"shell",
			"sql",
		)
	},
}
HIGHLIGHT_IMPORTS = {
	f"highlight.js/lib/{file}": f"/api/method/frappe.desk.highlight.get_module?name={name}"
	for name, file in _FILES.items()
}


@frappe.whitelist(methods=["GET"], allow_guest=True, rate_limit=None)
def get_module(name: str) -> Response:
	"""Load each language on demand without putting its source on every Desk page."""
	if os.getenv("FRAPPE_DESK_SOURCE_MODULES", "1") != "1" or name not in _FILES:
		return Response(status=404)

	root = Path(__file__).resolve().parents[2] / "node_modules" / "highlight.js" / "lib"
	source = (root / f"{_FILES[name]}.js").read_bytes()
	return Response(
		b"const module = { exports: {} };\n" + source + b"\nexport default module.exports;",
		mimetype="application/javascript",
	)
