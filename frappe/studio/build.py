# Copyright (c) 2026, Frappe Technologies Pvt Ltd and contributors
# For license information, please see license.txt
import json
import os
import re
import shutil
import subprocess
import tempfile
import traceback
from pathlib import Path

import click

import frappe
from frappe import _
from frappe.bundler import get_node_env
from frappe.studio.doctype.studio_component.studio_component import find_component
from frappe.studio.utils import (
	find_component_scripts,
	find_script_file,
	get_export_folder,
	get_exported_app_folders,
	get_exported_app_name,
	get_studio_folder,
	read_exported_app,
	walk_blocks,
)
from frappe.utils import get_files_path

ANSI_ESCAPE_REGEX = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
EDITOR_ASSETS_BASE = "/assets/frappe/studio/"
LUCIDE_ICON_REGEX = re.compile(r"\blucide-[a-z0-9]+(?:-[a-z0-9]+)*")


def can_build_bundle() -> bool:
	"""Check whether Yarn is available to build an app bundle.

	Without Yarn, database apps use the browser compiler and do not need a build warning.
	"""
	return bool(shutil.which("yarn"))


class StudioAppBuildError(RuntimeError):
	"""Build failure carrying the full build output on `output`."""

	def __init__(self, message: str, output: str):
		super().__init__(message)
		self.output = output


class StudioAppBuilder:
	def __init__(self, studio_app: str, is_standard: bool, frappe_app: str | None = None):
		self.app_name = studio_app
		self.is_standard = is_standard
		self.publish_as_island = False
		self.frappe_app = frappe_app
		self.components = set()
		self.studio_component_blocks = {}
		self.custom_vue_components: dict[str, str] = {}  # {ComponentName: absolute_path}
		self.missing_components: set[str] = set()
		self.page_scripts: list[dict] = []  # [{page_name, file_path}]
		self.component_scripts: dict[str, str] = {}  # {component_id: file_path}
		self.router_file: str | None = None
		self.app_folder: str | None = None
		self.icons: set[str] = set()
		self.tailwind_content: list[str] = []
		self.page_sources: list[str] = []

		if self.is_standard:
			"""Build a standard (exported) studio app.
			Output goes to: apps/{frappe_app}/{frappe_app}/public/app_builds/{app_name}/
			Served at: /assets/{frappe_app}/app_builds/{app_name}/
			"""
			self.out_dir = frappe.get_app_path(self.frappe_app, "public", "app_builds", self.app_name)
			self.base = f"/assets/{self.frappe_app}/app_builds/{self.app_name}/"
		else:
			"""Build a custom (DB) studio app for the current site.
			Output goes to: sites/{sitename}/public/files/app_builds/{app_name}/
			Served at: /files/app_builds/{app_name}/
			"""
			self.out_dir = os.path.abspath(get_files_path("app_builds", self.app_name))
			self.base = f"/files/app_builds/{self.app_name}/"

	def build(self):
		if self.is_standard:
			self.app_folder = self.get_app_folder()
			if not os.path.isdir(self.app_folder):
				raise StudioAppBuildError(
					f"No export folder found for app '{self.app_name}'",
					f"Expected the exported app at {self.app_folder}.",
				)
			self.publish_as_island = bool(read_exported_app(self.app_folder).get("publish_as_island"))
			self.get_app_components_from_files()
			self._validate_components_resolved()
			self.get_page_scripts_from_files()
			self.component_scripts = {
				script["component_id"]: script["file_path"]
				for script in find_component_scripts(os.path.join(self.app_folder, "studio_components"))
			}
			self.router_file = get_router_file(self.frappe_app, self.app_name)
			self.tailwind_content = get_tailwind_content(self.app_folder)
			self._run_vite_build()
		else:
			self.publish_as_island = bool(
				frappe.db.get_value("Studio App", self.app_name, "publish_as_island")
			)
			with tempfile.TemporaryDirectory() as temp_root:
				# The same `studio/<app>/` layout as an export: the `@app/` resolver finds this
				# path segment in the importing file's path.
				self.app_folder = os.path.join(temp_root, "studio", frappe.scrub(self.app_name))
				self.page_scripts = write_db_files_to_folder(self.app_name, self.app_folder)
				self.get_app_components()
				self.router_file = find_router_file(self.app_folder)
				with self._write_page_sources() as page_sources:
					self.tailwind_content = [*get_tailwind_content(self.app_folder), page_sources.name]
					self._run_vite_build()

	def _write_page_sources(self):
		"""Write page source to a temporary file so Tailwind can find its CSS classes."""
		page_sources = tempfile.NamedTemporaryFile("w", suffix=".txt")
		page_sources.write("\n".join(self.page_sources))
		page_sources.flush()
		return page_sources

	def get_app_folder(self) -> str:
		return get_export_folder(self.frappe_app, self.app_name)

	def _validate_components_resolved(self) -> None:
		"""An unresolved component builds into an unknown element, which renders blank and silent."""
		if not self.missing_components:
			return
		names = ", ".join(sorted(self.missing_components))
		raise StudioAppBuildError(
			f"Components used by '{self.app_name}' are missing from its export: {names}",
			f"Looked under {self.app_folder}. Export them with the app, or drop the blocks using them.",
		)

	def get_page_scripts_from_files(self):
		"""Collect the page script files for the app's published pages, so the build bundles a
		`setup()` module per page (code mode)."""
		page_folder = os.path.join(self.app_folder, "studio_page")
		if not os.path.isdir(page_folder):
			return

		scripts = []
		for entry in sorted(os.listdir(page_folder)):
			page_dir = os.path.join(page_folder, entry)
			if not os.path.isdir(page_dir):
				continue
			script_path = find_script_file(page_dir, entry)
			json_path = os.path.join(page_dir, f"{entry}.json")
			if not (os.path.exists(script_path) and os.path.exists(json_path)):
				continue
			try:
				# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
				with open(json_path) as f:
					page_data = json.load(f)
			except (OSError, json.JSONDecodeError):
				continue
			if page_data.get("published") and page_data.get("page_name"):
				scripts.append({"page_name": page_data["page_name"], "file_path": script_path})

		self.page_scripts = scripts
		return scripts

	def _run_vite_build(self) -> None:
		"""Execute the yarn build-studio-app command with the given parameters."""
		if not (self.components or self.custom_vue_components or self.page_scripts or self.router_file):
			click.echo(f"Nothing to build for {self.app_name}, skipping build")
			return

		os.makedirs(self.out_dir, exist_ok=True)

		# an argument list, never a shell string: component names come from page JSON
		command = [
			"yarn",
			"build-studio-app",
			"--app",
			self.app_name,
			"--components",
			",".join(sorted(self.components)),
			"--out-dir",
			self.out_dir,
			"--base",
			self.base,
		]

		if self.custom_vue_components:
			command += ["--custom-components", json.dumps(self.custom_vue_components)]

		if self.page_scripts:
			command += ["--page-scripts", json.dumps(self.page_scripts)]

		if self.component_scripts:
			command += ["--component-scripts", json.dumps(self.component_scripts)]

		if self.router_file:
			command += ["--router-file", self.router_file]

		if self.icons:
			command += ["--icons", ",".join(sorted(self.icons))]

		if self.app_folder:
			command += ["--app-folder", self.app_folder]

		for glob in self.tailwind_content:
			command += ["--tailwind-content", glob]

		if not self.is_standard:
			command += ["--database-app"]

		if self.publish_as_island:
			command += ["--publish-as-island"]

		studio_app_path = frappe.get_app_source_path("frappe", "studio", "frontend")
		result = subprocess.run(
			command,
			cwd=studio_app_path,
			env={**os.environ, **get_node_env()},
			capture_output=True,
			text=True,
		)
		if result.stdout:
			click.echo(result.stdout)
		if result.stderr:
			click.echo(result.stderr, err=True)
		if result.returncode:
			output = ANSI_ESCAPE_REGEX.sub("", f"{result.stdout or ''}\n{result.stderr or ''}")
			raise StudioAppBuildError(
				f"build failed for app '{self.app_name}' (exit status {result.returncode})", output
			)

	def get_app_components(self) -> set[str]:
		pages = frappe.get_all(
			"Studio Page",
			filters={"studio_app": self.app_name, "published": 1, "blocks": ("is", "set")},
			fields=["blocks", "script"],
		)
		if not pages:
			return set()

		for page in pages:
			self._add_icons(page.script)
			self._add_page_source(page.script)
			self._add_page_source(page.blocks)
			blocks = page.blocks
			if not blocks:
				continue
			self._add_icons(blocks if isinstance(blocks, str) else None)
			if isinstance(blocks, str):
				self._add_h_function_components(blocks)
				blocks = frappe.parse_json(blocks)
			if not blocks:
				continue
			root_block = blocks[0]
			self._add_block_components(root_block)

	def get_app_components_from_files(self):
		"""Extract component names from exported JSON files on disk instead of DB records,
		used during `bench build` when there's no DB access.
		"""
		# bench build can call this method directly, before build() sets app_folder.
		app_folder = self.app_folder = self.app_folder or self.get_app_folder()
		page_folder = os.path.join(app_folder, "studio_page")
		if not os.path.exists(page_folder):
			return self.components

		self._load_studio_components_from_files(app_folder)

		for entry in os.listdir(page_folder):
			page_dir = os.path.join(page_folder, entry)
			if not os.path.isdir(page_dir):
				continue
			page_path = os.path.join(page_dir, f"{entry}.json")
			if not os.path.exists(page_path):
				continue
			try:
				# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
				with open(page_path) as f:
					page_text = f.read()
				page_data = json.loads(page_text)
			except (json.JSONDecodeError, OSError) as e:
				click.secho(f"Warning: Could not read {page_path}: {e}", fg="yellow")
				continue

			if not page_data.get("published"):
				continue

			self._add_icons(page_text)
			self._add_h_function_components(page_text)

			blocks = page_data.get("blocks")
			if not blocks:
				continue

			if isinstance(blocks, str):
				blocks = json.loads(blocks)

			if isinstance(blocks, list) and blocks:
				self._add_block_components(blocks[0])

	def _add_icons(self, text: str | None) -> None:
		self.icons.update(LUCIDE_ICON_REGEX.findall(text or ""))

	def _add_h_function_components(self, text: str) -> None:
		"""Extract component names from h(ComponentName...) function calls"""
		pattern = r"\bh\(\s*([A-Z][a-zA-Z0-9_]*)"

		matches = re.findall(pattern, text)
		for match in matches:
			self.components.add(match)

	def _add_block_components(self, blocks) -> None:
		for block in walk_blocks(blocks):
			if block.get("isStudioComponent"):
				self._add_studio_components(block)
			elif block.get("isCustomVueComponent"):
				self._add_custom_vue_component(block.get("componentName"))
			elif is_vue_component(block.get("componentName")):
				self.components.add(block.get("componentName"))

	def _add_studio_components(self, block: dict):
		if self.is_standard:
			comp_name = block.get("componentName")
			if comp_name and comp_name in self.studio_component_blocks:
				self._add_block_components(self.studio_component_blocks[comp_name])
			elif comp_name:
				self.missing_components.add(comp_name)
		else:
			name = block.get("componentName")
			component_block, script = frappe.db.get_value(
				"Studio Component", find_component(name, self.app_name), ["block", "script"]
			) or (None, None)
			self._add_icons(component_block if isinstance(component_block, str) else None)
			self._add_page_source(component_block)
			self._add_component_script(name, script)
			if isinstance(component_block, str):
				component_block = frappe.parse_json(component_block)
			self._add_block_components(component_block)

	def _add_component_script(self, name: str, script: str | None) -> None:
		"""Write a database component's script where the browser runtime loads it from, so its
		imports resolve the same way in the build."""
		if not script or name in self.component_scripts:
			return
		path = write_build_file(self.app_folder, f"studio_components/{name}.js", script)
		self.component_scripts[name] = path
		self._add_icons(script)
		self._add_page_source(script)

	def _add_page_source(self, source) -> None:
		if source:
			self.page_sources.append(source if isinstance(source, str) else json.dumps(source))

	def _load_studio_components_from_files(self, app_folder: str):
		"""Load all studio component definitions from disk for recursive component resolution."""
		self.studio_component_blocks = {}
		components_folder = os.path.join(app_folder, "studio_components")

		if not os.path.exists(components_folder):
			return self.studio_component_blocks
		for file in os.listdir(components_folder):
			if not file.endswith(".json"):
				continue

			component_file_path = os.path.join(components_folder, file)
			try:
				# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
				with open(component_file_path) as f:
					component_text = f.read()
				component = json.loads(component_text)
				self._add_icons(component_text)

				component_name = component.get("component_id") or component.get("name")
				block = component.get("block")

				if component_name and block:
					if isinstance(block, str):
						block = json.loads(block)
					self.studio_component_blocks[component_name] = block
			except (json.JSONDecodeError, OSError):
				continue

	def _add_custom_vue_component(self, componentName: str):
		if not componentName or not self.app_folder:
			return

		for dirpath, _dirnames, filenames in os.walk(self.app_folder):
			if f"{componentName}.vue" in filenames:
				self.custom_vue_components[componentName] = os.path.join(dirpath, f"{componentName}.vue")
				return

		self.missing_components.add(componentName)


def build_standard_apps(apps: list[str] | None = None) -> None:
	"""Scan passed apps on the bench for studio/ folders and build each exported app.

	This function works without DB access — it reads component data from
	exported JSON files on disk.
	"""
	failed_apps = []
	for frappe_app in apps or frappe.get_all_apps():
		for app_folder in get_exported_app_folders(get_studio_folder(frappe_app)):
			studio_app = get_exported_app_name(app_folder)
			click.echo(f"\nBuilding Studio App: {studio_app} (from {frappe_app})")

			try:
				StudioAppBuilder(studio_app, is_standard=True, frappe_app=frappe_app).build()
				click.echo(click.style("✔", fg="green") + f" Built {studio_app}")
			except Exception:
				traceback.print_exc()
				click.echo(click.style("✖", fg="red") + f" Build failed for {studio_app}")
				failed_apps.append(studio_app)

	if failed_apps:
		raise RuntimeError(f"Studio app builds failed: {', '.join(failed_apps)}")


def build_custom_apps() -> None:
	"""Build all published custom (DB) studio apps for the current site.
	Requires site context (DB access).
	"""
	from frappe.studio.doctype.studio_app.studio_app import validate_app_name

	custom_apps = get_published_custom_apps()

	for app_name in custom_apps:
		click.echo(f"\nBuilding Custom Studio App: {app_name}")
		try:
			validate_app_name(app_name)
			StudioAppBuilder(app_name, is_standard=False).build()
		except Exception as e:
			click.secho(f"Failed to build {app_name}: {e}", fg="red")


def get_published_custom_apps() -> list[str]:
	StudioApp = frappe.qb.DocType("Studio App")
	StudioPage = frappe.qb.DocType("Studio Page")
	custom_apps = (
		(
			frappe.qb.from_(StudioApp)
			.inner_join(StudioPage)
			.on(StudioPage.studio_app == StudioApp.name)
			.select(StudioApp.name)
			.where(StudioApp.is_standard == 0)
			.where(StudioPage.published == 1)
		)
		.distinct()
		.run(pluck=True)
	)

	return custom_apps


def get_router_file(frappe_app: str, studio_app: str) -> str | None:
	"""Path of the app's router.ts or router.js, if it ships one."""
	return find_router_file(get_export_folder(frappe_app, studio_app))


def find_router_file(app_folder: str) -> str | None:
	path = find_script_file(app_folder, "router")
	return path if os.path.exists(path) else None


def write_db_files_to_folder(studio_app: str, app_folder: str) -> list[dict]:
	"""Write database source files to the export layout for Vite to build.

	Store shared files at the app root and published page scripts at
	`studio_page/<stem>/<stem>.js`. Return each page script's name and file path.
	"""
	from frappe.studio.files import get_db_files

	frappe.create_folder(app_folder)
	for file in get_db_files(studio_app):
		write_build_file(app_folder, file["path"], file["content"])

	pages = frappe.get_all(
		"Studio Page",
		filters={"studio_app": studio_app, "published": 1, "script": ("is", "set")},
		fields=["name", "page_title", "script"],
	)
	page_scripts = []
	for page in pages:
		stem = frappe.scrub(page.page_title)
		path = write_build_file(app_folder, f"studio_page/{stem}/{stem}.js", page.script)
		page_scripts.append({"page_name": page.name, "file_path": path})
	return page_scripts


def write_build_file(app_folder: str, path: str, content: str) -> str:
	"""Write a database file into `app_folder` and return its full path."""
	from frappe.studio.files import ALLOWED_DB_FILE_EXTENSIONS, TAILWIND_CONFIG_FILES

	full_path = os.path.join(app_folder, path)
	is_inside = Path(full_path).resolve().is_relative_to(Path(app_folder).resolve())
	is_config = os.path.basename(path).lower() in TAILWIND_CONFIG_FILES
	# The build matches extensions by case and takes `?` as the start of an import query.
	is_source = os.path.splitext(path)[1] in ALLOWED_DB_FILE_EXTENSIONS and "?" not in path
	if not is_inside or is_config or not is_source:
		frappe.throw(_("{0} cannot be part of an app build.").format(path))
	frappe.create_folder(os.path.dirname(full_path))
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
	with open(full_path, "w", encoding="utf-8") as f:
		f.write(content)
	return full_path


def get_tailwind_content(folder: str) -> list[str]:
	"""Tailwind content globs for every source file in `folder`."""
	return [
		os.path.join(folder, "**", "*.{vue,js,ts,jsx,tsx,json}"),
		"!" + os.path.join(folder, "**", "node_modules", "**"),
	]


def is_vue_component(component_name: str | None) -> bool:
	"""Vue components are PascalCase; lowercase names are native elements (div, span, …)
	or layout blocks (container) that need no import."""
	return bool(component_name) and component_name[0].isupper()


def get_editor_assets(entry: str) -> dict | None:
	"""Script, module preloads and stylesheets vite's manifest lists for the editor entry
	`index.html` or `renderer.html`, or None until `bench build` has built the editor."""
	manifest_path = frappe.get_app_path("frappe", "public", "studio", ".vite", "manifest.json")
	if not os.path.exists(manifest_path):
		return None
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-security-file-traversal
	with open(manifest_path) as f:
		manifest = json.load(f)
	if entry not in manifest:
		return None

	preloads, stylesheets, seen = [], [], set()

	def collect(key):
		if key in seen:
			return
		seen.add(key)
		chunk = manifest[key]
		for imported in chunk.get("imports", []):
			collect(imported)
		if key != entry:
			preloads.append(EDITOR_ASSETS_BASE + chunk["file"])
		stylesheets.extend(EDITOR_ASSETS_BASE + css for css in chunk.get("css", []))

	collect(entry)
	return {
		"script": EDITOR_ASSETS_BASE + manifest[entry]["file"],
		"preloads": preloads,
		"stylesheets": list(dict.fromkeys(stylesheets)),
	}


def after_app_build(built_apps: list[str]) -> None:
	"""Hook called after any app is built. Builds studio apps for the built apps."""
	if not built_apps:
		return
	click.secho("\nBuilding Studio Apps...", fg="cyan")
	build_standard_apps(built_apps)
