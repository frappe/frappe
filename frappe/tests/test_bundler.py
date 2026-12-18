# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import gzip
import json
import os
import tempfile
from contextlib import contextmanager
from unittest.mock import patch

import click

from frappe.bundler import (
	build_framework_islands,
	is_developer_mode_enabled_on_any_site,
	remove_stale_island_toolchain,
)
from frappe.tests import UnitTestCase


class TestRemoveStaleIslandToolchain(UnitTestCase):
	def test_removes_toolchain_that_links_back_to_ui(self):
		with tempfile.TemporaryDirectory() as source:
			ui = os.path.join(source, "ui")
			os.makedirs(os.path.join(ui, "src"))
			marker = os.path.join(ui, "src", "index.ts")
			open(marker, "w").close()

			stale = os.path.join(ui, "vite", "island", "toolchain")
			scope = os.path.join(stale, "node_modules", "@framework")
			os.makedirs(scope)
			os.symlink("../../../../..", os.path.join(scope, "ui"))
			self.assertTrue(os.path.samefile(os.path.join(scope, "ui"), ui))

			with patch("frappe.get_app_source_path", return_value=source):
				remove_stale_island_toolchain()

			self.assertFalse(os.path.lexists(stale))
			self.assertTrue(os.path.exists(marker))

	def test_no_stale_toolchain(self):
		with tempfile.TemporaryDirectory() as source:
			with patch("frappe.get_app_source_path", return_value=source):
				remove_stale_island_toolchain()


@contextmanager
def failing_island_builds():
	"""A frappe source tree whose island build scripts fail."""
	with tempfile.TemporaryDirectory() as source:
		scripts = os.path.join(source, "ui", "vite", "island")
		os.makedirs(scripts)
		with open(os.path.join(scripts, "build-framework.js"), "w") as f:
			f.write("process.exit(1);\n")

		with patch("frappe.get_app_source_path", return_value=source):
			yield


class TestIslandBuilds(UnitTestCase):
	def test_failed_framework_island_build_fails_bench_build(self):
		with failing_island_builds():
			self.assertRaises(click.ClickException, build_framework_islands)


class TestStudioEditorWatcher(UnitTestCase):
	def test_developer_mode_is_read_from_every_site(self):
		with tempfile.TemporaryDirectory() as sites_path:
			self.write_config(sites_path, "common_site_config.json", {})
			self.write_config(sites_path, "one.example.com/site_config.json", {})
			self.assertFalse(is_developer_mode_enabled_on_any_site(sites_path))

			self.write_config(sites_path, "two.example.com/site_config.json", {"developer_mode": 1})
			self.assertTrue(is_developer_mode_enabled_on_any_site(sites_path))

	def write_config(self, sites_path, name, config):
		path = os.path.join(sites_path, name)
		os.makedirs(os.path.dirname(path), exist_ok=True)
		with open(path, "w") as f:
			json.dump(config, f)


class TestDeskModules(UnitTestCase):
	def test_unknown_startup_files_are_rejected(self):
		from werkzeug.wrappers import Request

		from frappe.desk.native_modules import startup

		raw = b"document.currentScript.deskAssets=[]"
		payload = {"version": "current", "body": gzip.compress(raw)}
		with patch("frappe.desk.native_modules.desk_modules", return_value={"startup": payload}):
			with patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="1"):
				self.assertEqual(startup("old").status_code, 404)
				with patch("frappe.request", Request.from_values(headers={"Accept-Encoding": "gzip"})):
					response = startup("current")
					self.assertEqual(response.headers["Content-Encoding"], "gzip")
					self.assertEqual(gzip.decompress(response.data), raw)
				with patch("frappe.request", Request.from_values(headers={"Accept-Encoding": "gzip;q=0"})):
					response = startup("current")
					self.assertNotIn("Content-Encoding", response.headers)
					self.assertEqual(response.data, raw)
				self.assertEqual(response.mimetype, "application/javascript")
				self.assertIn("immutable", response.headers["Cache-Control"])
			with patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="0"):
				self.assertEqual(startup("current").status_code, 404)

	def test_cold_worker_serves_only_the_requested_published_script(self):
		from werkzeug.wrappers import Request

		from frappe.desk.native_modules import _startup_payload, startup

		payload = _startup_payload({}, {}, {})
		with (
			patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="1"),
			patch("frappe.request", Request.from_values(headers={"Accept-Encoding": "gzip"})),
			patch("frappe.cache") as cache,
			patch("frappe.desk.native_modules.desk_modules", return_value={"startup": None}) as modules,
		):
			cache.get_value.return_value = payload
			self.assertEqual(startup(payload["version"]).data, payload["body"])
			modules.assert_not_called()
			self.assertEqual(startup("0" * 16).status_code, 404)
			cache.get_value.return_value = None
			modules.return_value = {"startup": payload}
			self.assertEqual(startup(payload["version"]).data, payload["body"])

	def test_source_aliases_use_one_stable_url(self):
		from frappe.desk.native_modules import JS, _module, _startup_payload

		key = JS + "tiny.js"
		imports = dict.fromkeys([key, JS + "tiny", "#desk/tiny.js"], key + "?v=1")
		imports["large"] = JS + "large.js?v=1"
		inline = {key: _module("export default 42")}
		payload = _startup_payload(imports, inline, {})
		raw = gzip.decompress(payload["body"])
		import_map, icons = json.loads(raw.removeprefix(b"document.currentScript.deskAssets="))
		links = json.loads(import_map)["imports"]
		self.assertEqual(icons, {})
		self.assertEqual(links.pop("large"), imports["large"])
		self.assertEqual(set(links.values()), {inline[key]})
		self.assertEqual(
			payload["version"], _startup_payload(dict(reversed(imports.items())), inline, {})["version"]
		)
		inline[key] = _module("export default 43")
		self.assertNotEqual(payload["version"], _startup_payload(imports, inline, {})["version"])

	def test_direct_list_preloads_each_shared_dependency_once(self):
		from frappe.desk.native_modules import preload_scripts

		imports = {
			"socket.io-client": "socket",
			"@popperjs/core/browser": "popper",
			"frappe-charts/dist/frappe-charts.esm": "charts",
		}
		modules = {
			"map": {"imports": imports},
			"common": ["shared", "desk"],
			"lists": ["list", "shared"],
		}
		boot = {"deferred_views": ["list.bundle.js"]}
		self.assertNotIn("list", preload_scripts(modules, boot))
		boot["preload_doctype"] = "ToDo"
		self.assertEqual(preload_scripts(modules, boot)[-3:], ["list", "shared", "desk"])

	def test_startup_sources_follow_package_imports_once(self):
		from frappe.desk.native_modules import JS, _startup_sources

		files = {
			JS + "entry.js": b'import "./a.js";',
			JS + "a.js": b'import { b } from "#desk/b.js";',
			JS + "b.js": b'import "#desk/a.js";\nexport const b = 1;',
			JS + "later.js": b"export const later = true;",
		}
		imports = {path: path + "?v=1" for path in files}
		self.assertEqual(
			_startup_sources(imports, files, ["entry.js"]),
			{JS + key: files[JS + key].decode() for key in ("a.js", "b.js")},
		)

	def test_startup_sources_check_token_boundaries(self):
		from frappe.desk.native_modules import JS, _startup_sources

		files = {
			JS + "entry.js": b'import "./safe.js";\nimport "./unsafe.js";\nimport "./meta.js";',
			JS + "safe.js": b"obj.eval(code); myFunction(); reimport();",
			JS + "unsafe.js": b"obj.eval(code); eval (code);",
			JS + "meta.js": b"const url = import.meta.url;",
		}
		imports = {key: key + "?v=1" for key in files}
		self.assertEqual(
			_startup_sources(imports, files, ["entry.js"]),
			{JS + "safe.js": files[JS + "safe.js"].decode()},
		)

	def test_startup_sources_preserve_relative_imports_and_escape_html(self):
		from frappe.desk.native_modules import JS, _module, _startup_payload, _startup_sources

		files = {
			JS
			+ "desk.js": b'import "./safe";\nimport "./dynamic.js";\nimport "./evaluate.js";\nimport "./nested.js";',
			JS + "safe.js": b'window.html = "</script>";',
			JS + "dynamic.js": b'import("./more.js")',
			JS + "evaluate.js": b"new Function(code)",
			JS + "nested.js": b'export * from "./other.js";',
		}
		imports = {key: key + "?v=1" for key in files}
		imports[JS + "safe"] = imports[JS + "safe.js"]
		sources = _startup_sources(imports, files, ["desk.js"])
		self.assertEqual(sources, {JS + "safe.js": files[JS + "safe.js"].decode()})
		payload = _startup_payload(imports, {url: _module(src) for url, src in sources.items()}, {})
		self.assertNotIn(b"</script>", gzip.decompress(payload["body"]))

	def test_direct_scripts_can_keep_compiled_styles_in_both_directions(self):
		from frappe.utils import get_assets_json

		compiled = {
			"print.bundle.css": "/assets/frappe/dist/css/print.bundle.ABC.css",
			"rtl_print.bundle.css": "/assets/frappe/dist/css-rtl/print.bundle.XYZ.css",
		}
		with (
			patch("frappe.conf") as conf,
			patch("frappe.client_cache") as cache,
			patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="1"),
		):
			conf.developer_mode = False
			cache.get_value.return_value = compiled.copy()
			assets = get_assets_json()
			self.assertEqual(assets["print.bundle.js"], "/assets/frappe/js/print_barcode.js")
			for name, path in compiled.items():
				self.assertEqual(assets[name], path)

	def test_source_mode_overrides_shared_scripts_without_changing_cached_assets(self):
		from frappe.desk.native_modules import SOURCE_MODULES
		from frappe.utils import get_assets_json

		compiled = {"barcode.bundle.js": "/assets/frappe/dist/js/barcode.bundle.ABC.js"}
		with patch("frappe.conf") as conf, patch("frappe.client_cache") as cache:
			conf.developer_mode = False
			cache.get_value.return_value = compiled.copy()
			with patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="1"):
				assets = get_assets_json()
			with patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="0"):
				self.assertEqual(get_assets_json(), compiled)

		for name, path in {
			"barcode.bundle.js": "node_modules/jsbarcode/dist/JsBarcode.all.min.js",
			"video_player.bundle.js": "node_modules/plyr/dist/plyr.polyfilled.min.js",
			"file_uploader.bundle.js": "js/frappe/file_uploader/website.js",
			"leaflet.bundle.js": "js/leaflet.bundle.js",
			"print.bundle.js": "js/print_barcode.js",
		}.items():
			self.assertIn(name, {os.path.basename(entry) for entry in SOURCE_MODULES})
			self.assertEqual(assets[name], "/assets/frappe/" + path)

	def test_source_changes_invalidate_the_module_url(self):
		from pathlib import Path
		from urllib.parse import unquote

		from frappe.desk.native_modules import JS, SOURCE_MODULES, desk_modules
		from frappe.hooks import app_include_js

		with tempfile.TemporaryDirectory() as directory:
			app = Path(directory)
			root = app / "frappe/public/js"
			for file in [
				"ui/island/host.js",
				"node_modules/vue-demi/lib/index.mjs",
				"node_modules/fast-deep-equal/index.js",
				"node_modules/air-datepicker/locale/en.js",
				"node_modules/jquery/dist/jquery.min.js",
				"node_modules/vue/dist/vue.runtime.esm-browser.prod.js",
				"frappe/public/html/print_template.html",
				"frappe/public/js/example/index.js",
			]:
				path = app / file
				path.parent.mkdir(parents=True, exist_ok=True)
				path.touch()
			for name in SOURCE_MODULES:
				(root / name).parent.mkdir(parents=True, exist_ok=True)
				(root / name).touch()
			desk_modules.cache_clear()
			self.addCleanup(desk_modules.cache_clear)
			(root / "test.html").write_text("Use `code`")
			for name in ("outside.js", "outside.html"):
				(app / name).write_text("outside")
				(root / name).symlink_to(app / name)
			shared = {}
			(root / "alias.js").write_text('import "#desk/example"')
			with patch("frappe.get_app_path", return_value=str(root)), patch("frappe.cache") as cache:
				cache.get_value.side_effect = lambda key, **kwargs: shared.get(key)
				cache.set_value.side_effect = lambda key, value, **kwargs: shared.update({key: value})
				first = desk_modules()
				desk_modules.cache_clear()
				self.assertIs(desk_modules(), first)
				imports = first["map"]["imports"]
				self.assertEqual(list(first["entries"]), app_include_js)
				self.assertNotIn(JS + "outside.js", imports)
				self.assertNotIn(JS + "outside.html", imports)
				self.assertEqual(imports[JS + "example"], imports[JS + "example/index.js"])
				self.assertIn(r"Use \`code\`", unquote(imports[JS + "test.html"]))
				self.assertIn("/assets/frappe/html/print_template.html", imports)
				self.assertIn("bottom_bar.bundle.js", first["assets"])
				self.assertIn("workflow_builder.bundle.js", first["assets"])
				self.assertEqual(len(first["assets"]), len(SOURCE_MODULES))
				self.assertIn("@fullcalendar/", imports)
				(root / "example/index.js").write_text("export default 1")
				desk_modules.cache_clear()
				second = desk_modules()
				self.assertNotEqual(imports[JS + "example"], second["map"]["imports"][JS + "example"])
				self.assertEqual(first["entries"], second["entries"])
				self.assertNotEqual(first["startup"]["version"], second["startup"]["version"])

				(app / "node_modules/jquery/dist/jquery.min.js").write_text("/* update */")
				desk_modules.cache_clear()
				third = desk_modules()
				self.assertNotEqual(second["scripts"], third["scripts"])
				self.assertEqual(second["startup"]["version"], third["startup"]["version"])

				(app / "node_modules/vue/dist/vue.runtime.esm-browser.prod.js").write_text("/* update */")
				desk_modules.cache_clear()
				fourth = desk_modules()
				self.assertNotEqual(third["phone"][0], fourth["phone"][0])
				self.assertEqual(fourth["map"]["imports"]["vue"], fourth["phone"][0])

	def test_workflow_dependencies_are_limited_to_registered_packages(self):
		from frappe.desk.native_modules import WORKFLOW_DEPENDENCIES, workflow_dependency

		with patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="0"):
			self.assertEqual(workflow_dependency("flow").status_code, 404)
		with patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="1"):
			self.assertEqual(workflow_dependency("../package.json").status_code, 404)
			with patch("pathlib.Path.read_bytes", return_value=b"export default 1;"):
				for name in WORKFLOW_DEPENDENCIES:
					response = workflow_dependency(name)
					self.assertEqual(response.mimetype, "application/javascript")
					self.assertTrue(response.data.endswith(b"export default 1;"))
					self.assertEqual(b"const process" in response.data, name == "flow")
