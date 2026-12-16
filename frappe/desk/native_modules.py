"""Browser-native Desk entry points for local development."""

import json
from pathlib import Path
from urllib.parse import quote

import frappe

JS = "/assets/frappe/js/"
VENDOR = "/assets/frappe/node_modules/"

# These packages ship browser globals. Load them in order before the ES modules.
GLOBALS = {
	"jquery": ("jquery/dist/jquery.min.js", "jQuery"),
	"moment": ("moment/min/moment.min.js", "moment"),
	"moment-timezone/builds/moment-timezone-with-data-10-year-range.min.js": (
		"moment-timezone/builds/moment-timezone-with-data-10-year-range.min.js",
		"moment",
	),
	"sortablejs": ("sortablejs/Sortable.min.js", "Sortable"),
	"md5": ("md5/dist/md5.min.js", "MD5"),
	"showdown": ("showdown/dist/showdown.min.js", "showdown"),
	"frappe-datatable": ("frappe-datatable/dist/frappe-datatable.min.js", "DataTable"),
	"air-datepicker": ("air-datepicker/air-datepicker.js", "AirDatepicker"),
	"awesomplete": ("awesomplete/awesomplete.min.js", "Awesomplete"),
}


def _module(source):
	return "data:text/javascript;charset=utf-8," + quote(source, safe="")


def desk_modules():
	root = Path(frappe.get_app_path("frappe", "public", "js"))
	app = root.parents[2]
	imports = {
		"@popperjs/core": VENDOR + "@popperjs/core/lib/index.js",
		"socket.io-client": VENDOR + "socket.io-client/dist/socket.io.esm.min.js",
		"frappe-charts/dist/frappe-charts.esm": VENDOR + "frappe-charts/dist/frappe-charts.esm.js",
		"@framework/ui/island/host": _module((app / "ui/island/host.js").read_text()),
	}
	for name, (_, export) in GLOBALS.items():
		imports[name] = _module(f"export default window.{export}")

	# These two CommonJS modules are self-contained and have no browser distribution.
	for name, file in (
		("fast-deep-equal", "fast-deep-equal/index.js"),
		("air-datepicker/locale/en", "air-datepicker/locale/en.js"),
	):
		source = (app / "node_modules" / file).read_text()
		imports[name] = _module(
			"const exports = {}, module = {exports};\n"
			+ source
			+ "\nexport default module.exports.default ?? module.exports;"
		)

	for path in root.rglob("*.js"):
		url = JS + path.relative_to(root).as_posix()
		versioned = f"{url}?v={path.stat().st_mtime_ns}"
		imports[url] = versioned
		imports[url.removesuffix(".js")] = versioned
		if path.name == "index.js":
			imports.setdefault(url.removesuffix("/index.js"), versioned)

	for path in [*root.rglob("*.html"), root.parent / "html/print_template.html"]:
		# Match the template literals used by esbuild/frappe-html.js.
		name = path.name.split(".")[0]
		template = path.read_text().replace("`", "\\`")
		imports["/assets/frappe/" + path.relative_to(root.parent).as_posix()] = _module(
			f"frappe.templates[{json.dumps(name)}] = `{template}`;"
		)

	from frappe.hooks import app_include_js

	return {
		"scripts": [VENDOR + file for file, _ in GLOBALS.values()],
		"entries": {name: imports[JS + name] for name in app_include_js},
		"map": {"imports": imports},
	}
