# Copyright (c) 2024, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt
import json
import os
import re
import shutil
from collections.abc import Callable
from typing import Literal
from urllib.parse import quote

import frappe
from frappe import _
from frappe.studio.build import can_build_bundle, get_editor_assets
from frappe.studio.doctype.studio_component.studio_component import get_component_name
from frappe.studio.export import (
	can_export,
	delete_folder,
	validate_frappe_app,
	validate_standard_app_change,
	write_document_file,
)
from frappe.studio.files import (
	discarded_export_files,
	export_db_files_to_disk,
	get_db_files,
	restore_db_files_from_disk,
	write_db_files,
)
from frappe.studio.realtime import publish_doc_change
from frappe.studio.utils import (
	IMPORT_RE,
	get_app_file_path,
	get_export_folder,
	get_export_folder_name,
	validate_installed_app,
	walk_blocks,
)
from frappe.utils import get_files_path, sbool
from frappe.website.page_renderers.document_page import DocumentPage
from frappe.website.utils import cleanup_page_name
from frappe.website.website_generator import WebsiteGenerator

EXTENSIONS = (".ts", ".js", ".vue", ".json", ".css")
# Read one of an app's source files by its app-relative path, or None when the app has no such file.
ReadFile = Callable[[str], str | None]


class StudioAppRenderer(DocumentPage):
	def render(self):
		# redirect guests to login instead of serving a dead page.
		if frappe.session.user == "Guest" and not self.can_render_for_guest():
			frappe.flags.redirect_location = f"/login?redirect-to=/{quote(self.path)}"
			raise frappe.Redirect(http_status_code=302)
		return super().render()

	def can_render_for_guest(self):
		if self.is_preview():
			return False
		return bool(
			frappe.db.exists("Studio Page", dict(studio_app=self.docname, published=1, allow_guest=1))
		)

	def can_render(self):
		if app := self.find_app_for_path():
			self.doctype = "Studio App"
			self.docname = app
			return True

		return False

	def find_app_for_path(self):
		_path = self.path.split("/")
		if self.is_preview():
			app_route = _path[1]
		else:
			app_route = _path[0]

		studio_app = frappe.db.get_value("Studio App", dict(route=app_route), "name")
		if not studio_app:
			return None
		if self.is_preview():
			return studio_app
		has_published_pages = frappe.db.exists("Studio Page", dict(studio_app=studio_app, published=1))
		return studio_app if has_published_pages else None

	def update_context(self):
		super().update_context()
		if self.is_preview():
			self.context.is_preview = True
			self.context.app_route = f"dev/{self.context.app_route}"
			self.use_studio_renderer()
			self.context.app_pages = frappe.get_all(
				"Studio Page", dict(studio_app=self.context.app_name), ["name", "page_title", "route"]
			)
		else:
			self.context.template = "templates/generators/app_renderer.html"
			manifest = self.context.doc.get_assets_from_manifest()
			if manifest:
				self.context.stylesheets = manifest.get("stylesheets", [])
				self.context.script = manifest.get("script")
			else:
				# The browser renderer can serve a database app without a build, so warn about its
				# missing assets only when the server can build them.
				self.use_studio_renderer()
				self.context.assets_not_found = bool(self.context.doc.is_standard or can_build_bundle())

	def use_studio_renderer(self):
		"""Serve the app with the editor's own renderer instead of its published build."""
		self.context.template = "templates/generators/studio_renderer.html"
		self.context.assets = get_editor_assets("renderer.html")

	def is_preview(self):
		return self.path.startswith("dev/")


def get_desktop_apps() -> list[dict]:
	"""Apps with a published page, which is what makes `/<route>` serve them, and that show on the desktop."""
	StudioApp = frappe.qb.DocType("Studio App")
	StudioPage = frappe.qb.DocType("Studio Page")
	return (
		frappe.qb.from_(StudioApp)
		.inner_join(StudioPage)
		.on(StudioPage.studio_app == StudioApp.name)
		.select(StudioApp.name, StudioApp.app_title, StudioApp.route, StudioApp.favicon)
		.where(StudioPage.published == 1)
		.where(StudioApp.show_on_desktop == 1)
		.distinct()
		.orderby(StudioApp.app_title)
		.run(as_dict=True)
	)


class StudioApp(WebsiteGenerator):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		app_home: DF.Link | None
		app_name: DF.Data | None
		app_title: DF.Data
		data_source_version: DF.Literal["v1", "v2"]
		favicon: DF.AttachImage | None
		frappe_app: DF.Literal[None]
		is_standard: DF.Check
		publish_as_island: DF.Check
		route: DF.Data | None
		show_on_desktop: DF.Check
	# end: auto-generated types

	website = frappe._dict(
		template="templates/generators/app_renderer.html",
		page_title_field="app_title",
	)

	def get_context(self, context):
		from frappe.studio.api import check_app_permission

		csrf_token = frappe.sessions.get_csrf_token()
		frappe.db.commit()  # nosemgrep
		context.csrf_token = csrf_token
		context.no_cache = 1
		context.site_name = frappe.local.site

		context.app_name = self.app_name
		context.app_route = self.route
		context.app_title = self.app_title
		context.app_home = self.app_home
		context.favicon = self.favicon
		context.frappe_app = self.frappe_app or ""
		context.is_guest = frappe.session.user == "Guest"
		page_filters = dict(studio_app=self.name, published=1)
		if context.is_guest:
			page_filters["allow_guest"] = 1
		context.app_pages = frappe.get_all("Studio Page", page_filters, ["name", "page_title", "route"])

		context.is_developer_mode = frappe.utils.cint(frappe.conf.developer_mode)
		context.can_edit_app = bool(
			(context.is_developer_mode or not self.is_standard) and check_app_permission()
		)
		context.is_db_app = not self.is_standard
		context.router_file = self.get_router_file() if context.is_developer_mode else None

		context.base_url = frappe.utils.get_url(self.route)
		context.boot = self.get_boot()
		context.vite_dev_server_host = get_vite_dev_server_host()

	def get_router_file(self) -> str | None:
		if not (self.is_standard and self.frappe_app):
			return None
		from frappe.studio.build import get_router_file

		return get_router_file(self.frappe_app, self.name)

	def get_boot(self) -> dict:
		"""Get the boot data for this Studio app"""
		handlers = frappe.get_hooks("studio_app_boot", {}).get(self.name) or []
		if not handlers:
			return {}
		try:
			return frappe.get_attr(handlers[-1])() or {}
		except Exception:
			frappe.log_error(title=f"studio_app_boot failed for {self.name}")
			return {}

	def autoname(self):
		if self.name:
			return
		self.name = self.app_name or self.scrub(self.app_title)
		validate_app_name(self.name)

	@property
	def folder_name(self) -> str:
		"""The editor reads the folder from here, so only the server knows how a name becomes a folder."""
		return get_export_folder_name(self.name) if self.name else ""

	@property
	def is_published(self):
		return frappe.db.exists("Studio Page", dict(studio_app=self.name, published=1))

	def is_website_published(self):
		return bool(self.is_published)

	@property
	def pages(self):
		return frappe.get_all("Studio Page", filters={"studio_app": self.name}, pluck="name")

	@property
	def components(self):
		return frappe.get_all("Studio Component", filters={"studio_app": self.name}, pluck="name")

	@property
	def standard_pages(self):
		return frappe.get_all(
			"Studio Page", filters={"studio_app": self.name, "is_standard": 1}, pluck="name"
		)

	def before_insert(self):
		if not self.app_title:
			self.app_title = "My App"
		if not self.route:
			if not self.name:
				self.autoname()
			self.route = self.name

	def validate(self):
		validate_standard_app_change(self)
		validate_frappe_app(self)

	def on_update(self):
		self.export_app()
		if not self.flags.in_insert and self.has_value_changed("is_standard") and not self.is_standard:
			self.delete_app_folder()
		if self.has_value_changed("show_on_desktop"):
			frappe.db.after_commit.add(lambda: frappe.cache.delete_key("bootinfo"))
		publish_doc_change("Studio App", self.name, self.name)

	def on_trash(self):
		validate_standard_app_change(self)
		for page in self.pages:
			frappe.delete_doc("Studio Page", page, force=True)
		frappe.db.delete("Studio App File", {"studio_app": self.name})
		for component in self.components:
			doc = frappe.get_doc("Studio Component", component)
			# the components of one app can use each other
			doc.flags.is_app_deleted = True
			doc.delete(force=True)
		self.delete_app_build()

		if can_export(self):
			self.delete_app_folder()

	def delete_app_folder(self):
		path = self.get_folder_path()
		delete_folder(path)

	def delete_app_build(self):
		"""Delete the bundle so the renderer loads the current source instead of an older build."""
		if path := self.get_build_path():
			delete_folder(path)

	def get_build_path(self) -> str | None:
		if not self.is_standard:
			return os.path.abspath(get_files_path("app_builds", self.name))
		if not self.frappe_app:
			return None
		return frappe.get_app_path(self.frappe_app, "public", "app_builds", self.name)

	def before_rename(self, old, new, merge=False):
		validate_app_name(new)
		if self.is_standard and not can_export(self):
			frappe.throw(_("Exported apps can only be renamed in developer mode."))
		moves_folder = frappe.scrub(old) != frappe.scrub(new)
		if can_export(self) and moves_folder and os.path.exists(self.get_folder_path(new)):
			frappe.throw(_("Folder {0} already exists.").format(self.get_folder_path(new)))

	def after_rename(self, old, new, merge=False):
		# a component's docname carries the name of its app
		for component in frappe.get_all(
			"Studio Component", filters={"studio_app": new}, fields=["name", "component_id"]
		):
			frappe.rename_doc(
				"Studio Component",
				component.name,
				get_component_name(component.component_id, new),
				force=True,
			)
		if not can_export(self):
			return

		move_folder(self.get_folder_path(old), self.get_folder_path())
		# the app JSON is keyed by the scrubbed name (my-app and my_app share my_app.json)
		old_file = os.path.join(self.get_folder_path(), f"{frappe.scrub(old)}.json")
		if os.path.exists(old_file):
			os.replace(old_file, get_app_file_path(self.get_folder_path()))
		self.export_app()
		for component in self.components:
			doc = frappe.get_doc("Studio Component", component)
			for folder in doc.get_export_folders():
				doc.export_to_folder(folder)

	def move_export_to(self, target_app: str):
		"""Carry the export folder, files and all, into another Frappe app. Exported page scripts
		and the router file live only in these files, so re-exporting from the DB would lose them."""
		old_path = self.get_folder_path()
		new_path = self.get_folder_path(frappe_app=target_app)
		if os.path.exists(new_path):
			frappe.throw(_("Folder {0} already exists.").format(new_path))
		move_folder(old_path, new_path)

	@frappe.whitelist(methods=["POST"])
	def generate_app_build(self) -> dict:
		"""Build the app bundle. Failures are logged to an Error Log and returned as
		`build_error` instead of raised, so callers can surface them in the UI."""
		if not frappe.has_permission("Studio App", ptype="write"):
			frappe.throw(_("You do not have permission to generate the app build"), frappe.PermissionError)

		try:
			self.build_app_bundle()
			return {"build_error": None}
		except Exception as e:
			error_log = frappe.log_error(
				title=f"Studio app build failed: {self.name}",
				message=getattr(e, "output", None) or frappe.get_traceback(),
			)
			return {"build_error": {"error_log": error_log.name}}

	def build_app_bundle(self):
		"""Build the app bundle, raising on failure — background jobs enqueue this
		so a failed build marks the job as failed instead of looking successful."""
		from frappe.studio.build import StudioAppBuilder

		StudioAppBuilder(
			studio_app=self.name, is_standard=self.is_standard, frappe_app=self.frappe_app
		).build()

	@frappe.whitelist(methods=["POST"])
	def publish_app(self):
		pages = self.pages
		unresolved_variants = []
		for page in pages:
			page_doc = frappe.get_doc("Studio Page", page)
			unresolved_variants += page_doc.publish()["unresolved_variants"]

		return {
			"published_pages": len(pages),
			"unresolved_variants": unresolved_variants,
			**self.generate_app_build(),
		}

	@frappe.whitelist(methods=["POST"])
	def unpublish_app(self):
		for page in self.pages:
			page_doc = frappe.get_doc("Studio Page", page)
			page_doc.unpublish()

	def get_assets_from_manifest(self, entry: Literal["renderer", "island"] = "renderer"):
		"""
		Read the Vite manifest file for this app and return asset paths
		https://vite.dev/guide/backend-integration.html#backend-integration
		"""
		try:
			if self.is_standard:
				base_path = f"/assets/{self.frappe_app}/app_builds/{self.name}/"
			else:
				base_path = f"/files/app_builds/{self.name}/"
			build_path = self.get_build_path()
			if not build_path:
				return None
			manifest_path = os.path.join(build_path, ".vite", "manifest.json")

			if not os.path.exists(manifest_path):
				return None

			# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
			with open(manifest_path) as f:
				manifest = json.load(f)

			# find the entry point for a studio app
			entry_key = f"{entry}-{self.name}.js"
			entry_key = next((key for key in manifest if key.endswith(entry_key)), entry_key)

			if entry_key not in manifest:
				return None

			chunk = manifest[entry_key]
			result = {
				"script": f"{base_path}{chunk['file']}",
				"stylesheets": [f"{base_path}{css_file}" for css_file in chunk.get("css", [])],
			}

			# add any imported CSS files
			for chunk_key, chunk_data in manifest.items():
				if chunk_key != entry_key and "css" in chunk_data:
					result["stylesheets"].extend(f"{base_path}{css_file}" for css_file in chunk_data["css"])

			# Island builds disable CSS splitting, so Vite lists the shared stylesheet under its own key.
			if "style.css" in manifest:
				result["stylesheets"].append(f"{base_path}{manifest['style.css']['file']}")

			return result

		except Exception as e:
			frappe.log_error(f"Error reading manifest for app {self.name}: {e!s}")
			return None

	@frappe.whitelist(methods=["POST"])
	def enable_app_export(self, target_app: str):
		frappe.has_permission(self.doctype, "write", self.name, throw=True)
		validate_installed_app(target_app)
		if self.is_standard and self.frappe_app and self.frappe_app != target_app:
			self.move_export_to(target_app)

		frappe.db.set_value(
			"Studio Page",
			{"studio_app": self.name},
			{
				"is_standard": 1,
				"frappe_app": target_app,
			},
		)
		self.is_standard = 1
		self.frappe_app = target_app
		self.save()

		for page_name in self.standard_pages:
			frappe.get_doc("Studio Page", page_name).export_script_to_file()
		export_db_files_to_disk(self)

	@frappe.whitelist(methods=["GET", "POST"])
	def get_discarded_export_files(self) -> list[str]:
		"""List export files that disabling export cannot preserve in the database."""
		self.check_permission("write")
		return discarded_export_files(self)

	@frappe.whitelist(methods=["POST"])
	def disable_app_export(self, confirm_discarded: bool = False):
		discarded = discarded_export_files(self)
		if discarded and not sbool(confirm_discarded):
			frappe.throw(
				_("The database cannot store these files, so they would be deleted with {0}: {1}").format(
					self.get_folder_path(), ", ".join(discarded)
				)
			)

		for page_name in self.standard_pages:
			frappe.get_doc("Studio Page", page_name).restore_script_from_file()
		# Preserve source files before save() deletes the export folder.
		restore_db_files_from_disk(self)

		frappe.db.set_value("Studio Page", {"studio_app": self.name}, "is_standard", 0)

		self.is_standard = 0
		self.save()

	def export_app(self):
		if not can_export(self):
			return

		if not self.frappe_app:
			frappe.throw(_("Frappe App must be set to export the Studio App."))

		app_path = self.create_app_folder()
		self.export_studio_pages(app_path)

	def create_app_folder(self) -> str:
		app_path = self.get_folder_path()
		if os.path.isdir(app_path) and not os.path.isfile(get_app_file_path(app_path)):
			frappe.throw(_("Folder {0} exists and is not a Studio app.").format(app_path))
		frappe.create_folder(app_path)
		write_document_file(self, folder=app_path)
		self.write_tsconfig(app_path)
		return app_path

	def write_tsconfig(self, app_path: str) -> None:
		"""Let editors resolve the `@app/` alias (studio-app root) for go-to-definition etc.
		Mirrors the `studioRootAlias` vite plugin used by the dev server and per-app build."""
		tsconfig = {
			"compilerOptions": {
				"baseUrl": ".",
				"paths": {"@app/*": ["./*"]},
				# studio modules are .js/.ts — allowJs lets editors resolve both
				"allowJs": True,
				"module": "esnext",
				"moduleResolution": "node",
				"esModuleInterop": True,
				"allowSyntheticDefaultImports": True,
			},
		}
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
		with open(os.path.join(app_path, "tsconfig.json"), "w") as f:
			f.write(json.dumps(tsconfig, indent="\t"))
			f.write("\n")

	def export_studio_pages(self, app_path):
		page_folder_path = os.path.join(app_path, "studio_page")
		frappe.create_folder(page_folder_path)

		for page in self.pages:
			page_doc = frappe.get_doc("Studio Page", page)
			page_doc.export_page()

	def collect_files(self, script: str, script_dir: str, blocks) -> list[dict]:
		"""The custom Vue components `blocks` use and everything the script and those files import."""
		if self.is_standard:
			read = self.read_exported_file
			pending = [
				path for name in custom_vue_component_names(blocks) if (path := self.find_vue_component(name))
			]
		else:
			stored = {file["path"]: file["content"] for file in get_db_files(self.name)}
			read = stored.get
			pending = []

		files = {}
		pending += resolve_imports(script, script_dir, read)
		while pending:
			path = pending.pop()
			if path in files:
				continue
			files[path] = read(path)
			pending += resolve_imports(files[path], os.path.dirname(path), read)

		return [{"path": path, "content": files[path]} for path in sorted(files)]

	def read_exported_file(self, path: str) -> str | None:
		target = self.resolve_file_path(path)
		if not os.path.isfile(target):
			return None
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
		with open(target, encoding="utf-8") as f:
			return f.read()

	def write_files(self, files: list[dict]):
		"""Put copied files where this app keeps its source."""
		if not self.is_standard:
			write_db_files(self.name, files)
		elif can_export(self):
			self.write_exported_files(files)

	def write_exported_files(self, files: list[dict]):
		"""Add copied files without replacing incompatible files already in the export folder."""
		targets = {}
		for file in files:
			if (
				not isinstance(file, dict)
				or not isinstance(file.get("path"), str)
				or not isinstance(file.get("content"), str)
			):
				frappe.throw(_("Invalid copied file."))
			path = file["path"]
			target = self.resolve_file_path(path)
			if not target.lower().endswith(EXTENSIONS):
				frappe.throw(_("Unsupported copied file: {0}").format(path))
			if target in targets and targets[target]["content"] != file["content"]:
				frappe.throw(_("The copy contains conflicting versions of {0}.").format(path))
			targets[target] = file

		for target, file in targets.items():
			if not os.path.exists(target):
				continue
			if os.path.isfile(target) and frappe.read_file(target) == file["content"]:
				continue
			frappe.throw(
				_("{0} already exists with different content. Rename it before pasting.").format(
					file["path"]
				),
				title=_("File conflict"),
			)

		for target, file in targets.items():
			if os.path.exists(target):
				continue
			os.makedirs(os.path.dirname(target), exist_ok=True)
			# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
			with open(target, "x", encoding="utf-8") as f:
				f.write(file["content"])

	def find_vue_component(self, name: str) -> str | None:
		matches = []
		for dirpath, _dirnames, filenames in os.walk(self.get_folder_path()):
			if f"{name}.vue" in filenames:
				matches.append(os.path.relpath(os.path.join(dirpath, f"{name}.vue"), self.get_folder_path()))
		if len(matches) > 1:
			frappe.throw(
				_("Custom component {0} is ambiguous: {1}").format(name, ", ".join(sorted(matches))),
				title=_("Duplicate component name"),
			)
		return matches[0] if matches else None

	def resolve_file_path(self, path: str) -> str:
		root = os.path.realpath(self.get_folder_path())
		target = os.path.realpath(os.path.join(root, path))
		if target == root or not target.startswith(root + os.sep):
			frappe.throw(_("Invalid file path: {0}").format(path), frappe.PermissionError)
		return target

	def get_folder_path(self, name: str | None = None, frappe_app: str | None = None):
		return get_export_folder(frappe_app or self.frappe_app, name or self.name)


def validate_app_name(name: str):
	"""The name is used in the editor's URL and the export folder, so it must be URL-friendly"""
	if not name or name != cleanup_page_name(name):
		frappe.throw(_("App Name must be lowercase, with hyphens instead of spaces or punctuation."))


def move_folder(source: str, destination: str):
	if not os.path.exists(source) or os.path.exists(destination):
		return
	frappe.create_folder(os.path.dirname(destination))
	shutil.move(source, destination)


def resolve_imports(source: str, from_dir: str, read: ReadFile) -> list[str]:
	paths = []
	for spec in IMPORT_RE.findall(source or ""):
		base = spec[len("@app/") :] if spec.startswith("@app/") else os.path.join(from_dir, spec)
		if path := resolve_module(os.path.normpath(base), read):
			paths.append(path)
	return paths


def resolve_module(base: str, read: ReadFile) -> str | None:
	"""Vite's lookup: the path itself, then with an extension, then an index file."""
	if os.path.isabs(base) or base == ".." or base.startswith(f"..{os.sep}"):
		return None
	candidates = [
		base,
		*(base + ext for ext in EXTENSIONS),
		*(os.path.join(base, f"index{ext}") for ext in (".ts", ".js")),
	]
	return next((path for path in candidates if read(path) is not None), None)


def custom_vue_component_names(blocks) -> set[str]:
	return {
		block["componentName"]
		for block in walk_blocks(blocks)
		if block.get("isCustomVueComponent") and block.get("componentName")
	}


def get_vite_dev_server_port():
	port_offset = (frappe.conf.webserver_port or 8000) - 8000
	return 8080 + port_offset


def get_vite_dev_server_host():
	return f"{frappe.local.site}:{get_vite_dev_server_port()}"
