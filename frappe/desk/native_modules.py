"""Browser-native Desk entry points for deployments with installed JS dependencies."""

import gzip
import hashlib
import json
import os
import posixpath
import re
from collections import Counter
from functools import cache
from pathlib import Path
from urllib.parse import quote

import orjson

import frappe
from frappe.desk.highlight import HIGHLIGHT_IMPORTS

SOURCE_MODULES = json.loads(Path(__file__).with_name("source_modules.json").read_text())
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


# These classic scripts are only needed by particular Desk features.
LAZY_GLOBALS = {name: VENDOR + GLOBALS[name][0] for name in ("showdown", "frappe-datatable")}


# Desk imports the original entry points. The website loads these same browser
# distributions directly because it has no import map.
SHARED_LIBRARIES = {
	"barcode.bundle.js": ("jsbarcode", "jsbarcode/dist/JsBarcode.all.min.js", "JsBarcode"),
	"video_player.bundle.js": ("plyr/dist/plyr.polyfilled", "plyr/dist/plyr.polyfilled.min.js", "Plyr"),
}


WORKFLOW_DEPENDENCIES = {
	"flow": ("@vue-flow/core", "dist/vue-flow-core.mjs"),
	"background": ("@vue-flow/background", "dist/vue-flow-background.mjs"),
	"core": ("@vueuse/core", "index.mjs"),
	"shared": ("@vueuse/shared", "index.mjs"),
}


@frappe.whitelist(methods=["GET"])
def workflow_dependency(name: str):
	"""Serve the workflow editor's fixed ES modules with a JavaScript MIME type."""
	from werkzeug.wrappers import Response

	if os.getenv("FRAPPE_DESK_SOURCE_MODULES") != "1" or name not in WORKFLOW_DEPENDENCIES:
		return Response(status=404)

	package, filename = WORKFLOW_DEPENDENCIES[name]
	source = (Path(__file__).resolve().parents[2] / "node_modules" / package / filename).read_bytes()
	if name == "flow":
		# Vue Flow checks process.env.NODE_ENV in its warning handler.
		source = b'const process = {env: {NODE_ENV: "production"}};\n' + source
	return Response(source, mimetype="application/javascript")


@cache
def shared_assets():
	"""Use the same public paths on Desk and website pages."""
	assets = {name: JS + name for name in ("bottom_sheet.bundle.js", "leaflet.bundle.js")}
	assets["file_uploader.bundle.js"] = JS + "frappe/file_uploader/website.js"
	assets["print.bundle.js"] = JS + "print_barcode.js"
	for name, (_, file, _) in SHARED_LIBRARIES.items():
		assets[name] = VENDOR + file
	return assets


def _module(source):
	return "data:text/javascript;charset=utf-8," + quote(source, safe="")


def _startup_json(imports, sources, icons, groups):
	# Preserve source text, even when a module contains HTML templates.
	return (
		orjson.dumps([imports, sources, icons, groups], option=orjson.OPT_SORT_KEYS)
		.decode()
		.replace("<", "\\u003c")
	)


# Search for literal candidates first. Applying the boundary checks at every
# byte of every module is expensive when a worker starts.
_MODULE_TOKEN = re.compile(rb"eval|Function|import|from")
_NEEDS_FILE_URL = re.compile(
	rb"""(?<![.\w])(?:eval|Function)\s*\(|\bimport\s*[.(]|\b(?:import|from)\s*["']\."""
)


def _startup_sources(imports, files, entries):
	"""Collect unchanged source text. Unrecognized imports use the regular file URL.

	Blob URLs have no directory. Keep modules that evaluate code or resolve
	relative URLs on the server, even if we can share their dependencies.
	"""
	sources = {}
	seen = set()
	pending = [JS + name for name in entries]
	while pending:
		url = pending.pop()
		if url in seen or url not in files:
			continue
		seen.add(url)
		source = files[url]
		if b'import "' in source or b'from "' in source:
			for specifier in re.findall(rb'(?:^import |\bfrom )"((?:#desk/|\.)[^"]+)"', source, re.M):
				path = specifier.decode()
				if path.startswith("#desk/"):
					path = JS + path.removeprefix("#desk/")
				else:
					path = posixpath.normpath(posixpath.join(posixpath.dirname(url), path))
				pending.append(imports.get(path, "").partition("?")[0])

		if ".bundle." in url or url.removeprefix(JS) in entries:
			continue
		if any(_NEEDS_FILE_URL.match(source, token.start()) for token in _MODULE_TOKEN.finditer(source)):
			continue
		sources[url] = source.decode()
	return sources


def _startup_groups(files, imports):
	"""Keep consecutive side-effect registrations in their declared order.

	Only inspect the fixed startup entry lists. A dependency, named import,
	or unrecognized line ends the group. Other modules retain their own URLs.
	"""
	# A second importer could run a whole group before its dependencies.
	uses = Counter()
	for parent, source in files.items():
		if b"import" not in source and b"from" not in source:
			continue
		for raw in re.findall(rb"""\b(?:import|from)\s*[(]?\s*["']([.#][^"'\n]+)["']""", source):
			path = raw.decode()
			if path.startswith("."):
				path = posixpath.normpath(posixpath.join(posixpath.dirname(parent), path))
			uses[imports.get(path, path).partition("?")[0]] += 1

	groups = []
	for entry in ("desk.bundle.js", "frappe/form/controls/control.js", "list_core.js"):
		group = []
		for line in [*files.get(JS + entry, b"").decode().splitlines(), ""]:
			match = re.fullmatch(r'import "(?:#desk/|\./)([^"]+\.js)";', line)
			path = JS + match[1] if match else None
			if (
				path in files
				and uses[path] == 1
				and not re.search(rb"\b(?:import|export)\b|^await\s", files[path], re.M)
			):
				group.append(path)
				continue
			if len(group) > 1:
				groups.append(group)
			group = []
	return groups


@cache
def desk_modules():
	"""Cache the import map per worker. Source deployments restart workers on upgrade."""

	root = Path(frappe.get_app_path("frappe", "public", "js"))
	app = root.parents[2]
	imports = {
		**HIGHLIGHT_IMPORTS,
		"vue": VENDOR + "vue/dist/vue.runtime.esm-browser.prod.js",
		"@sentry/browser": _module("export const init = window.Sentry.init;"),
		"cropperjs": VENDOR + "cropperjs/dist/cropper.esm.js",
		"photoswipe": VENDOR + "photoswipe/dist/photoswipe.esm.min.js",
		"pinia": VENDOR + "pinia/dist/pinia.esm-browser.js",
		"vue-demi": _module((app / "node_modules/vue-demi/lib/index.mjs").read_text()),
		"@vue/devtools-api": VENDOR + "@vue/devtools-api/lib/esm/index.js",
		"@fullcalendar/": VENDOR + "@fullcalendar/",
		"preact": VENDOR + "preact/dist/preact.module.js",
		"preact/compat": VENDOR + "preact/compat/dist/compat.module.js",
		"preact/hooks": VENDOR + "preact/hooks/dist/hooks.module.js",
		"@popperjs/core": _module(
			'import "@popperjs/core/browser"; export const { createPopper } = window.Popper;'
		),
		"@popperjs/core/browser": VENDOR + "@popperjs/core/dist/umd/popper.min.js",
		"socket.io-client": VENDOR + "socket.io-client/dist/socket.io.esm.min.js",
		"frappe-charts/dist/frappe-charts.esm": VENDOR + "frappe-charts/dist/frappe-charts.esm.js",
		"@framework/ui/island/host": _module((app / "ui/island/host.js").read_text()),
	}
	imports["@headlessui/vue"] = VENDOR + "@headlessui/vue/dist/components/combobox/combobox.js"
	draggable = VENDOR + "vuedraggable/src/"
	imports["vuedraggable"] = draggable + "vuedraggable.js"
	for path in (
		"util/htmlHelper",
		"util/console",
		"util/string",
		"util/tags",
		"core/componentBuilderHelper",
		"core/renderHelper",
		"core/sortableEvents",
		"core/componentStructure",
	):
		imports[draggable + path] = draggable + path + ".js"
	for name, (package, _) in WORKFLOW_DEPENDENCIES.items():
		imports[package] = f"/api/method/frappe.desk.native_modules.workflow_dependency?name={name}"
	for package in ("core", "daygrid", "list", "timegrid", "interaction"):
		name = "@fullcalendar/" + package
		imports[name] = VENDOR + name + "/index.js"
	imports["@fullcalendar/core/locales-all"] = VENDOR + "@fullcalendar/core/locales-all.js"

	# These UMD files set browser globals. Fetch them only when their entry is imported.
	for package, file, export in (
		*SHARED_LIBRARIES.values(),
		("@editorjs/editorjs", "@editorjs/editorjs/dist/editorjs.umd.js", "EditorJS"),
		("editorjs-undo", "editorjs-undo/dist/bundle.js", "Undo"),
		("driver.js", "driver.js/dist/driver.min.js", "Driver"),
		("localforage", "localforage/dist/localforage.min.js", "localforage"),
	):
		imports[file] = VENDOR + file
		imports[package] = _module(f'import "{file}"; export default window.{export};')

	# Quill and its plugin depend on each other's global, so load them only on editor use.
	imports["quill"] = _module("export default window.Quill")
	imports["quill-magic-url"] = _module("export default window.default")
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

	# Version transitive imports too. Release archives can preserve old file timestamps.
	files = {}
	for path in root.rglob("*.js"):
		url = JS + path.relative_to(root).as_posix()
		source = path.read_bytes()
		if len(source) <= 128_000:
			files[url] = source
		versioned = f"{url}?v={hashlib.sha256(source).hexdigest()[:16]}"
		imports[url] = versioned
		imports[url.removesuffix(".js")] = versioned
		if path.name == "index.js":
			imports.setdefault(url.removesuffix("/index.js"), versioned)

	# In the compiled build this module registers the bundled constructor.
	# Direct Desk already has the classic script or loads it on first use.
	imports[JS + "frappe/ui/datatable.js"] = _module(
		"if (window.DataTable) frappe.DataTable = window.DataTable;"
	)
	imports["frappe-datatable"] = _module("export default await frappe.require_datatable();")

	# The package adapter depends on CommonJS and Node globals.
	kanban = JS + "frappe/views/kanban_v2/core/"
	if kanban + "native_drag.js" in imports:
		imports[kanban + "drag"] = imports[kanban + "native_drag.js"]

	for path in [*root.rglob("*.html"), root.parent / "html/print_template.html"]:
		# Match the template literals used by esbuild/frappe-html.js.
		name = path.name.split(".")[0]
		template = path.read_text().replace("`", "\\`")
		imports["/assets/frappe/" + path.relative_to(root.parent).as_posix()] = _module(
			f"frappe.templates[{json.dumps(name)}] = `{template}`;"
		)

	entries = {Path(path).name: imports[JS + path] for path in SOURCE_MODULES}
	from frappe.hooks import app_include_icons, app_include_js

	sources = _startup_sources(
		imports, files, ["desk.bundle.js", "controls.bundle.js", "libs.bundle.js", "telemetry.bundle.js"]
	)
	lists = _startup_sources(imports, files, ["list_core.js", "list_filter.bundle.js"])
	full_list = _startup_sources(imports, files, ["list.bundle.js"])
	views = _startup_sources(imports, files, ["form.bundle.js"])

	# Only include Frappe's own public sprites. Other apps load their icons as usual.
	icons = {}
	for path in app_include_icons:
		if not path.startswith("/assets/frappe/icons/") or not path.endswith(".svg"):
			continue
		file = root.parent / path.removeprefix("/assets/frappe/")
		if file.is_file():
			icons[path] = file.read_text()

	# The same specifiers resolve through package.json when running Node or esbuild.
	for path in set(re.findall(rb'"#desk/([^"]+)"', b"\n".join(files.values()))):
		key = path.decode()
		if JS + key in imports:
			imports["#desk/" + key] = imports[JS + key]

	groups = _startup_groups(files, imports)
	payloads = {}
	for name, scripts in (
		("phone", sources),
		("list", sources | lists),
		("desk", sources | lists | full_list | views),
	):
		active = [group for group in groups if all(path in scripts for path in group)]
		content = "document.currentScript.deskAssets=" + _startup_json(imports, scripts, icons, active)
		body = content.encode()
		payloads[name] = {
			"version": hashlib.sha256(body).hexdigest()[:16],
			"body": gzip.compress(body, compresslevel=3),
		}

	return {
		"phone": [
			imports["vue"],
			*(
				imports[JS + file]
				for file in (
					"bottom_bar.bundle.js",
					"frappe/vue_global.js",
					"lib/es-bottom-bar.js",
					"frappe/ui/mobile_nav.js",
					"desk_pages/phone_page.js",
				)
				if JS + file in imports
			),
		],
		"scripts": [VENDOR + file for file, _ in GLOBALS.values()],
		"entries": {name: entries[name] for name in app_include_js if name in entries},
		"assets": entries,
		"map": {"imports": imports},
		"startup": payloads,
		"website_sources": _startup_sources(imports, files, ["frappe-web.bundle.js"]),
		"web_form_sources": _startup_sources(imports, files, ["web_form.bundle.js"]),
		"icons": tuple(icons),
	}


@frappe.whitelist(methods=["GET"])
def startup(page: str, v: str):
	"""Serve only fixed public files. A changed file always gets a new URL."""
	from werkzeug.wrappers import Response

	if os.getenv("FRAPPE_DESK_SOURCE_MODULES") != "1":
		return Response(status=404)
	payload = desk_modules()["startup"].get(page)
	if not payload or payload["version"] != v:
		return Response(status=404)
	return startup_response(payload)


def startup_response(payload):
	"""Reuse compressed public assets across requests and support identity encoding."""
	from werkzeug.wrappers import Response

	headers = {"Cache-Control": "private, max-age=31536000, immutable", "Vary": "Accept-Encoding"}
	body = payload["body"]
	if frappe.request.accept_encodings["gzip"]:
		headers["Content-Encoding"] = "gzip"
	else:
		body = gzip.decompress(body)
	return Response(
		body,
		mimetype="application/javascript",
		headers=headers,
	)


def preload_scripts(imports, boot):
	"""Start long dependency chains while the browser downloads the import map."""
	files = [
		"frappe/utils/dashboard_utils.js",
		"frappe/assets.js",
		"frappe/dom.js",
		"frappe/model/model.js",
		"frappe/microtemplate.js",
		"telemetry/pulse.js",
		"frappe/form/controls/phone.js",
		"frappe/form/controls/text_editor.js",
		"frappe/form/controls/link_combobox.js",
		"frappe/router.js",
		"frappe/utils/utils.js",
	]
	if boot.get("preload_doctype") or "list.bundle.js" not in boot.get("deferred_views", ()):
		files.extend(("frappe/list/list_view.js", "frappe/views/treeview.js"))
	if boot.get("preload_doctype"):
		files.extend(("list_filter.bundle.js", "frappe/list/list_filter/list_filter_menu.js"))
	return [
		imports["socket.io-client"],
		imports["@popperjs/core/browser"],
		imports["frappe-charts/dist/frappe-charts.esm"],
		*(imports[JS + file] for file in files if JS + file in imports),
	]
