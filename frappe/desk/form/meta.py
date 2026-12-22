# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import os
from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.app_state import get_disabled_modules
from frappe.model.meta import Meta
from frappe.model.utils import render_include
from frappe.model.workflow import get_workflow_names
from frappe.modules import get_module_path, load_doctype_module, scrub
from frappe.utils import get_bench_path, get_html_format
from frappe.utils.data import get_link_to_form

if TYPE_CHECKING:
	from frappe.model.document import Document

ASSET_KEYS = (
	"__js",
	"__css",
	"__list_js",
	"__kanban_js",
	"__calendar_js",
	"__print_formats",
	"__workflow_docs",
	"__form_grid_templates",
	"__listview_template",
	"__tree_js",
	"__dashboard",
	"__kanban_column_fields",
	"__templates",
	"__custom_js",
	"__custom_list_js",
)


def get_meta(doctype, cached=True) -> "FormMeta":
	# don't cache for developer mode as js files, templates may be edited
	cached = cached and not frappe.conf.developer_mode
	key = f"doctype_form_meta::{doctype}"
	if cached:
		meta = frappe.client_cache.get_value(key)
		if not meta:
			# Cache miss - explicitly get meta from DB to avoid mismatches
			meta = FormMeta(doctype, cached=False)
			frappe.client_cache.set_value(key, meta)
	else:
		# NOTE: In developer mode use cached `Meta` for better DX
		#       In prod don't use cached meta when explicitly requesting from DB.
		meta = FormMeta(doctype, cached=frappe.conf.developer_mode)

	assert isinstance(meta, FormMeta), "get_meta must return a FormMeta instance"
	return meta


class FormMeta(Meta):
	def __init__(self, doctype, *, cached=True):
		self.__dict__.update(frappe.get_meta(doctype, cached=cached).__dict__)
		self.load_assets()

	def load_assets(self):
		if self.get("__assets_loaded", False):
			return

		if not self.istable:
			self.add_code()
			self.add_custom_script()
			self.load_print_formats()
			self.load_workflows()
			self.load_templates()
			self.load_dashboard()
			self.load_kanban_meta()

		self.set("__assets_loaded", True)

	def as_dict(self, no_nulls=False, parenttype=None):
		d = super().as_dict(no_nulls=no_nulls)
		__dict = self.__dict__

		for k in ASSET_KEYS:
			d[k] = __dict.get(k)

		# add masked fields (per-user, per-meta), listed and flagged on each field
		d["masked_fields"] = [df.fieldname for df in self.get_masked_fields(parenttype=parenttype)]
		for field in d.get("fields") or []:
			if field.get("fieldname") in d["masked_fields"]:
				field["masked"] = 1

		return d

	def add_code(self):
		if self.custom:
			return

		path = os.path.join(get_module_path(self.module), "doctype", scrub(self.name))

		def _get_path(fname):
			return os.path.join(path, scrub(fname))

		system_country = frappe.get_system_settings("country")

		self._add_code(_get_path(self.name + ".js"), "__js")
		if system_country:
			self._add_code(_get_path(os.path.join("regional", system_country + ".js")), "__js")

		self._add_code(_get_path(self.name + ".css"), "__css")
		self._add_code(_get_path(self.name + "_list.js"), "__list_js")
		if system_country:
			self._add_code(_get_path(os.path.join("regional", system_country + "_list.js")), "__list_js")

		self._add_code(_get_path(self.name + "_kanban.js"), "__kanban_js")
		self._add_code(_get_path(self.name + "_calendar.js"), "__calendar_js")
		self._add_code(_get_path(self.name + "_tree.js"), "__tree_js")

		listview_template = _get_path(self.name + "_list.html")
		if os.path.exists(listview_template):
			self.set("__listview_template", get_html_format(listview_template))

		self.add_code_via_hook("doctype_js", "__js")
		self.add_code_via_hook("doctype_list_js", "__list_js")
		self.add_code_via_hook("doctype_kanban_js", "__kanban_js")
		self.add_code_via_hook("doctype_tree_js", "__tree_js")
		self.add_code_via_hook("doctype_calendar_js", "__calendar_js")
		self.add_html_templates(path)

	def _add_code(self, path, fieldname):
		js = get_js(path)
		if js:
			bench_path = get_bench_path() + "/"
			asset_path = path.replace(bench_path, "")
			comment = f"\n\n/* Adding {asset_path} */\n\n"
			sourceURL = f"\n\n//# sourceURL={scrub(self.name) + fieldname}"
			self.set(fieldname, (self.get(fieldname) or "") + comment + js + sourceURL)

	def add_html_templates(self, path):
		if self.custom:
			return

		from frappe.bundler import scrub_html_template

		templates = dict()
		for fname in os.listdir(path):
			if fname.endswith(".html"):
				with open(os.path.join(path, fname), encoding="utf-8") as f:
					templates[fname.split(".", 1)[0]] = scrub_html_template(f.read())

		self.set("__templates", templates or None)

	def add_code_via_hook(self, hook, fieldname):
		for path in get_code_files_via_hooks(hook, self.name):
			self._add_code(path, fieldname)

	def add_custom_script(self):
		"""embed all require files"""
		# custom script
		filters = {"dt": self.name, "enabled": 1}
		if disabled_modules := get_disabled_modules():
			filters["module"] = ["not in", list(disabled_modules)]

		client_scripts = (
			frappe.get_all(
				"Client Script",
				filters=filters,
				fields=["name", "script", "view"],
				order_by="creation asc",
			)
			or ""
		)

		list_script = ""
		form_script = ""
		for script in client_scripts:
			if not script.script:
				continue

			if script.view == "List":
				list_script += f"""
// {script.name}
{script.script}

"""

			elif script.view == "Form":
				form_script += f"""
// {script.name}
{script.script}

"""

		file = scrub(self.name)
		form_script += f"\n\n//# sourceURL={file}__custom_js"
		list_script += f"\n\n//# sourceURL={file}__custom_list_js"

		self.set("__custom_js", form_script)
		self.set("__custom_list_js", list_script)

	def _show_missing_doctype_msg(self, df):
		# A link field is referring to non-existing doctype, this usually happens when
		# customizations are removed or some custom app is removed but hasn't cleaned
		# up after itself.
		frappe.clear_last_message()

		msg = _("Field {0} is referring to non-existing doctype {1}.").format(
			frappe.bold(df.fieldname), frappe.bold(df.options)
		)

		if df.get("is_custom_field"):
			custom_field_link = get_link_to_form("Custom Field", df.name)
			msg += " " + _("Please delete the field from {0} or add the required doctype.").format(
				custom_field_link
			)

		frappe.throw(msg, title=_("Missing DocType"))

	def load_print_formats(self):
		print_formats = frappe.db.sql(
			"""select * FROM `tabPrint Format`
			WHERE doc_type=%s AND docstatus<2 and disabled=0""",
			(self.name,),
			as_dict=1,
			update={"doctype": ":Print Format"},
		)
		roles = frappe.get_all(
			"Has Role",
			filters={"parenttype": "Print Format", "parent": ("in", [pf.name for pf in print_formats])},
			fields=["parent", "role"],
		)
		copies = []
		# a site that is not migrated yet has no Print Format Copy table
		if frappe.db.table_exists("Print Format Copy"):
			copies = frappe.get_all(
				"Print Format Copy",
				filters={"parenttype": "Print Format", "parent": ("in", [pf.name for pf in print_formats])},
				pluck="parent",
			)
		for pf in print_formats:
			pf["__roles"] = [row.role for row in roles if row.parent == pf.name]
			pf["__copies"] = copies.count(pf.name)

		self.set("__print_formats", print_formats)

	def load_workflows(self):
		"""Ship every active workflow of the doctype; the desk picks the one that fits each document."""
		workflows = [frappe.get_doc("Workflow", name) for name in get_workflow_names(self.name)]
		states = {state.state for workflow in workflows for state in workflow.get("states")}

		self.set("__workflow_docs", [*workflows, *get_workflow_state_docs(states)])

	def load_templates(self):
		if not self.custom:
			module = load_doctype_module(self.name)
			app = module.__name__.split(".", 1)[0]
			templates = {}
			if hasattr(module, "form_grid_templates"):
				for key, path in module.form_grid_templates.items():
					templates[key] = get_html_format(frappe.get_app_path(app, path))

				self.set("__form_grid_templates", templates)

	def load_dashboard(self):
		self.set("__dashboard", self.get_dashboard_data())

	def load_kanban_meta(self):
		self.load_kanban_column_fields()

	def load_kanban_column_fields(self):
		try:
			values = frappe.get_list(
				"Kanban Board", fields=["field_name"], filters={"reference_doctype": self.name}
			)

			fields = [x["field_name"] for x in values]
			fields = list(set(fields))
			self.set("__kanban_column_fields", fields)
		except frappe.PermissionError:
			# no access to kanban board
			pass


def get_workflow_state_docs(states: set[str]) -> list["Document"]:
	"""The Workflow State masters the desk needs to colour the states it was given.

	Read in one query but returned as Documents: the meta bundle is serialized through
	Meta.as_dict, which walks __dict__ and cannot handle a plain dict.
	"""
	if not states:
		return []

	rows = frappe.get_all("Workflow State", filters={"name": ("in", sorted(states))}, fields=["*"])
	return [frappe.get_doc({"doctype": "Workflow State", **row}) for row in rows]


def get_code_files_via_hooks(hook, name):
	code_files = []
	for app_name in frappe.get_active_apps():
		code_hook = frappe.get_hooks(hook, default={}, app_name=app_name)
		if not code_hook:
			continue

		files = code_hook.get(name, [])
		if not isinstance(files, list):
			files = [files]

		for file in files:
			path = frappe.get_app_path(app_name, *file.strip("/").split("/"))
			code_files.append(path)

	return code_files


def get_js(path):
	js = frappe.read_file(path)
	if js:
		return render_include(js)
