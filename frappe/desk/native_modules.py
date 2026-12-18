"""Browser-native Desk entry points for deployments with installed JS dependencies."""

import gzip
import hashlib
import json
import os
import posixpath
import re
from contextlib import suppress
from functools import cache
from pathlib import Path
from urllib.parse import quote

import orjson
from redis.exceptions import RedisError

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


def _module(source, *, safe=""):
	return "data:text/javascript;charset=utf-8," + quote(source, safe=safe)


def _startup_payload(imports, inline, icons):
	"""Keep one URL for every spelling of an import, including extensionless imports."""
	links = {key: inline.get(value.partition("?")[0], value) for key, value in imports.items()}
	# The browser can give this string directly to the import map parser.
	# Keep aliases adjacent so gzip can reuse a long data URL across spellings.
	ordered = dict(sorted(links.items(), key=lambda item: (item[1], item[0])))
	import_map = orjson.dumps({"imports": ordered}).decode()
	body = b"document.currentScript.deskAssets=" + orjson.dumps(
		[import_map, icons], option=orjson.OPT_SORT_KEYS
	)
	return {"version": hashlib.sha256(body).hexdigest()[:16], "body": gzip.compress(body, compresslevel=6)}


# Search for literal candidates first. Applying the boundary checks at every
# byte of every module is expensive when a worker starts.
_IMPORT_TOKEN = re.compile(rb'import "|from "')
_STATIC_IMPORT = re.compile(rb'(?:^import |\bfrom )"((?:#desk/|\.)[^"]+)"', re.M)
_MODULE_TOKEN = re.compile(rb"eval|Function|import|from")
_NEEDS_FILE_URL = re.compile(
	rb"""(?<![.\w])(?:eval|Function)\s*\(|\bimport\s*[.(]|\b(?:import|from)\s*["']\."""
)


def _dependencies(imports, files, entries):
	"""Follow static local imports for preload hints. The browser resolves the rest."""
	seen = set()
	pending = [JS + name for name in entries]
	while pending:
		url = pending.pop()
		if url in seen or url not in files:
			continue
		seen.add(url)
		source = files[url]
		if b'import "' in source or b'from "' in source:
			for token in _IMPORT_TOKEN.finditer(source):
				match = _STATIC_IMPORT.match(source, token.start())
				if not match:
					continue
				path = match[1].decode()
				if path.startswith("#desk/"):
					path = JS + path.removeprefix("#desk/")
				else:
					path = posixpath.normpath(posixpath.join(posixpath.dirname(url), path))
				pending.append(imports.get(path, "").partition("?")[0])

	return seen


def _startup_sources(imports, files, entries, *, max_size=None):
	"""Collect unchanged source text. Unrecognized imports use the regular file URL.

	Inline modules have no directory. Keep modules that evaluate code or resolve
	relative URLs on the server, even if we can share their dependencies.
	"""
	sources = {}
	for url in _dependencies(imports, files, entries):
		source = files[url]
		if max_size and len(source) > max_size:
			continue
		if ".bundle." in url or url.removeprefix(JS) in entries:
			continue
		if any(_NEEDS_FILE_URL.match(source, token.start()) for token in _MODULE_TOKEN.finditer(source)):
			continue
		sources[url] = source.decode()
	return sources


@cache
def desk_modules():
	"""Cache the import map per worker. Source deployments restart workers on upgrade."""

	root = Path(frappe.get_app_path("frappe", "public", "js"))
	app = root.parents[2]
	imports = {
		**HIGHLIGHT_IMPORTS,
		"vue": VENDOR + "vue/dist/vue.runtime.esm-browser.prod.js",
		"@sentry/browser": _module("export const init = window.Sentry.init;"),
		"frappe-gantt/timeline": VENDOR + "frappe-gantt/dist/frappe-gantt-timeline.es.js",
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
	templates = []
	for directory, _, names in os.walk(root):
		for name in names:
			if not name.endswith((".js", ".html")):
				continue
			path = Path(directory, name)
			if path.is_symlink() and not path.resolve().is_relative_to(root.resolve()):
				continue
			if name.endswith(".html"):
				templates.append(path)
				continue
			url = JS + path.relative_to(root).as_posix()
			source = path.read_bytes()
			if len(source) <= 128_000:
				files[url] = source
			versioned = f"{url}?v={hashlib.sha256(source).hexdigest()[:16]}"
			imports[url] = versioned
			imports[url.removesuffix(".js")] = versioned
			if name == "index.js":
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

	for path in [*templates, root.parent / "html/print_template.html"]:
		# Match the template literals used by esbuild/frappe-html.js.
		name = path.name.split(".")[0]
		template = path.read_text().replace("`", "\\`")
		imports["/assets/frappe/" + path.relative_to(root.parent).as_posix()] = _module(
			f"frappe.templates[{json.dumps(name)}] = `{template}`;"
		)

	entries = {Path(path).name: imports[JS + path] for path in SOURCE_MODULES}
	from frappe.hooks import app_include_icons, app_include_js

	# Only include Frappe's own public sprites. Other apps load their icons as usual.
	icons = {}
	for path in app_include_icons:
		if not path.startswith("/assets/frappe/icons/") or not path.endswith(".svg"):
			continue
		file = root.parent / path.removeprefix("/assets/frappe/")
		if file.is_file():
			icons[path] = file.read_text()

	# Use the same content versions for third-party startup files and their preloads.
	def versioned_vendor(url):
		file = app / "node_modules" / url.removeprefix(VENDOR)
		if not file.is_file():
			return url
		return f"{url}?v={hashlib.sha256(file.read_bytes()).hexdigest()[:16]}"

	scripts = [
		VENDOR + file if name in LAZY_GLOBALS else versioned_vendor(VENDOR + file)
		for name, (file, _) in GLOBALS.items()
	]
	for name in ("vue", "socket.io-client", "@popperjs/core/browser", "frappe-charts/dist/frappe-charts.esm"):
		imports[name] = versioned_vendor(imports[name])

	# Share only public, file-derived data. Recheck content after a restart,
	# including on deployments that preserve old modification timestamps.
	cache = frappe.cache if getattr(frappe.local, "cache", None) is not None else None
	if cache is not None:
		digest = hashlib.sha256(Path(__file__).read_bytes())
		digest.update(
			orjson.dumps(
				[imports, icons, app_include_js, SOURCE_MODULES, scripts], option=orjson.OPT_SORT_KEYS
			)
		)
		cache_key = "desk-modules:" + digest.hexdigest()
		with suppress(RedisError):
			if cached := cache.get_value(cache_key, shared=True, expires=True):
				return cached

	# The same specifiers resolve through package.json when running Node or esbuild.
	for path in set(re.findall(rb'"#desk/([^"]+)"', b"\n".join(files.values()))):
		key = path.decode()
		if JS + key in imports:
			imports["#desk/" + key] = imports[JS + key]

	common = ["desk.bundle.js", "controls.bundle.js", "libs.bundle.js", "telemetry.bundle.js"]
	lists = ["list_core.js", "list_filter.bundle.js"]
	# Small leaf modules travel with the cached map. Keep relative imports and
	# large files at their versioned HTTP URLs so they can be cached separately.
	sources = _startup_sources(imports, files, common + lists, max_size=5_000)
	inline = {
		url: _module(source + "\n//# sourceURL=" + url, safe="!$&'()*+,-./:;=@_~[]{}|^")
		for url, source in sources.items()
	}

	def preload(entries):
		dependencies = _dependencies(imports, files, entries)
		paths = (path for path in dependencies if path not in inline and ".bundle." not in path)
		return [imports[path] for path in sorted(paths, key=lambda key: (-len(files[key]), key))]

	modules = {
		"common": preload(common),
		"lists": preload(lists),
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
		"scripts": scripts,
		"entries": {name: entries[name] for name in app_include_js if name in entries},
		"assets": entries,
		"map": {"imports": imports},
		"startup": _startup_payload(imports, inline, icons),
		"website_sources": _startup_sources(imports, files, ["frappe-web.bundle.js"]),
		"web_form_sources": _startup_sources(imports, files, ["web_form.bundle.js"]),
		"icons": tuple(icons),
	}
	if cache is not None:
		with suppress(RedisError):
			cache.set_value(cache_key, modules, shared=True, expires_in_sec=86400)
			# A different worker can receive the script request. The URL identifies
			# the exact public bytes, including during a rolling restart.
			payload = modules["startup"]
			cache.set_value("desk-startup:" + payload["version"], payload, shared=True, expires_in_sec=86400)
	return modules


@frappe.whitelist(methods=["GET"])
def startup(v: str):
	"""Serve only fixed public files. A changed file always gets a new URL."""
	from werkzeug.wrappers import Response

	if os.getenv("FRAPPE_DESK_SOURCE_MODULES") != "1":
		return Response(status=404)
	# Never use the requested version to select the map for a new page.
	# Only reuse a previously published script under its own content hash.
	if re.fullmatch(r"[0-9a-f]{16}", v) and frappe.cache is not None:
		with suppress(RedisError):
			payload = frappe.cache.get_value("desk-startup:" + v, shared=True, expires=True)
			if payload and payload["version"] == v:
				return startup_response(payload)

	payload = desk_modules()["startup"]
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


def preload_scripts(modules, boot):
	"""List each static dependency once, including shared List and Desk imports."""
	imports = modules["map"]["imports"]
	files = modules["common"]
	if boot.get("preload_doctype") or "list.bundle.js" not in boot.get("deferred_views", ()):
		files = modules["lists"] + files
	return [
		imports["socket.io-client"],
		imports["@popperjs/core/browser"],
		imports["frappe-charts/dist/frappe-charts.esm"],
		*dict.fromkeys(files),
	]
