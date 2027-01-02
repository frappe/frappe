# Copyright (c) 2021, Frappe Technologies and contributors
# For license information, please see license.txt

import json
import os
import re
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

import frappe
from frappe import _
from frappe.core.doctype.doctype.doctype import (
	validate_fields,
	validate_fields_for_doctype,
	validate_links_table_fieldnames,
	validate_permissions,
)
from frappe.core.doctype.file.utils import check_path_safety
from frappe.desk.doctype.workspace.workspace import (
	check_workspace_manager,
	is_workspace_manager,
	make_module_workspace,
	welcome_blocks,
)
from frappe.model.delete_doc import check_permission_and_not_submitted
from frappe.model.document import Document
from frappe.model.sync import get_doc_files
from frappe.modules.export_file import exported_file_path
from frappe.modules.import_file import calculate_hash, import_doc, import_file_by_path, read_doc_from_file
from frappe.utils import get_datetime, strip_html


class PackageImport(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		activate: DF.Check
		attach_package: DF.Attach | None
		force: DF.Check
		log: DF.Code | None
	# end: auto-generated types

	def validate(self):
		if self.activate:
			self.import_package()

	def import_package(self):
		attachments = frappe.get_all(
			"File",
			filters={"attached_to_doctype": self.doctype, "attached_to_name": self.name},
			fields=["name", "file_url", "content_hash"],
		)
		if self.attach_package:
			attachments = [file for file in attachments if file.file_url == self.attach_package]
		if len({(file.file_url, file.content_hash) for file in attachments}) != 1:
			frappe.throw(_("Please select one attached package."), title=_("Invalid Package"))

		attachment = frappe.get_doc("File", attachments[0].name)
		attachment.check_permission("read")

		raw_name = attachment.file_name.split(".", 1)[0].rsplit("-", 1)[0]
		package_name = re.sub(r"[^a-zA-Z0-9_-]", "", raw_name)
		if not package_name:
			frappe.throw(_("Invalid Package Name"), title=_("Invalid Package"))

		if attachment.is_remote_file or attachment.is_folder:
			frappe.throw(_("Please select an attached package file."))
		attachment.validate_file_url()
		attachment.validate_file_path()
		with TemporaryDirectory() as extract_path, open(attachment.get_full_path(), "rb") as stream:
			with tarfile.open(fileobj=stream, mode="r:gz") as tar:
				for member in tar:
					if (
						member.issym()
						or member.islnk()
						or not check_path_safety(extract_path, os.path.join(extract_path, member.name))
					):
						frappe.throw(
							_("Invalid package entry {0}").format(member.name), title=_("Invalid Package")
						)
					tar.extract(member, path=extract_path, filter="data")

			self.import_files(Path(extract_path) / package_name)

	def import_files(self, package_path):
		manifest = package_path / f"{package_path.name}.json"
		package = read_doc_from_file(manifest) if manifest.is_file() else None
		if (
			not isinstance(package, dict)
			or package.get("doctype") != "Package"
			or not package.get("name")
			or package.get("package_name") != package_path.name
		):
			frappe.throw(_("Invalid Package"), title=_("Package cannot be imported"))
		check_record(frappe.get_doc(package))

		# Check permissions for the whole package before the first schema change commits.
		module_pages = {}
		pending = {}
		doctypes = set()
		setter_doctypes = set()
		for file, record in get_package_records(package_path):
			module_pages.setdefault(record["module"], None)
			if not self.force and is_unchanged(record, file):
				continue

			doc = frappe.get_doc(record)
			if doc.doctype == "Workspace" and not is_workspace_manager() and is_default_module_page(doc):
				module_pages[doc.module] = doc
				continue

			check_record(doc)
			if doc.doctype == "DocType":
				doc.check_developer_mode()
				if not doc.istable:
					validate_permissions(doc)
				doctypes.add(doc.name)
				pending[file] = 0 if doc.istable else 1
			elif doc.doctype == "Custom Field":
				doctypes.add(doc.dt)
				# A Dynamic Link needs its controlling field to exist.
				pending[file] = 3 if doc.fieldtype == "Dynamic Link" else 2
			else:
				if doc.doctype == "Property Setter":
					setter_doctypes.add(doc.doc_type)
				pending[file] = 4

		new_modules = []
		for name in module_pages:
			if not frappe.db.exists("Module Def", name):
				module = dict(
					doctype="Module Def",
					name=name,
					module_name=name,
					custom=1,
					app_name="frappe",
					package=package["name"],
				)
				frappe.get_doc(module).check_permission("create")
				new_modules.append(module)

		log = []
		previous = frappe.flags.in_import, frappe.flags.package
		try:
			frappe.flags.package = import_doc(package, data_import=True, pre_process=check_record)
			for module in new_modules:
				import_doc(module, data_import=True, pre_process=check_record)
				if page := module_pages[module["name"]]:
					make_module_workspace(module["name"], icon=page.icon)

			for file in sorted(pending, key=pending.get):
				if import_file_by_path(
					file, force=self.force, data_import=True, pre_process=check_record, ignore_version=True
				):
					log.append(f"Imported {os.path.relpath(file, package_path.parent)}")

			for doctype in sorted(setter_doctypes):
				validate_fields_for_doctype(doctype)

			frappe.flags.package = None
			warnings = []
			for doctype in sorted(doctypes | setter_doctypes):
				meta = frappe.get_meta(doctype, cached=False)
				for validate in (validate_links_table_fieldnames, validate_fields):
					try:
						validate(meta)
					except frappe.ValidationError as e:
						frappe.clear_last_message()
						warnings.append(strip_html(str(e)))
		finally:
			frappe.flags.in_import, frappe.flags.package = previous

		if warnings:
			frappe.msgprint(warnings, _("Package imported with warnings"), as_list=True, indicator="orange")
			log.extend(f"Warning: {warning}" for warning in warnings)
		self.log = "\n".join(log)


def get_package_records(package_path):
	"""Match each document to the module and record type used by Package Release."""
	doctypes = {
		link.link_doctype for link in frappe.get_meta("Module Def").links if link.link_fieldname == "module"
	}
	for module in package_path.iterdir():
		if not module.is_dir():
			continue
		for file in get_doc_files([], module):
			record = read_doc_from_file(file)
			if (
				not isinstance(record, dict)
				or record.get("doctype") not in doctypes
				or not record.get("module")
				or not record.get("name")
				or frappe.scrub(record["module"]) != module.name
				or exported_file_path(module, record["doctype"], record["name"]) != file
			):
				frappe.throw(
					_("Invalid package record {0}").format(os.path.relpath(file, package_path)),
					frappe.PermissionError,
					title=_("Package cannot be imported"),
				)
			yield file, record


def is_unchanged(record, path):
	"""Mirror the checks in import_file_by_path before requiring permission to replace a record."""
	if record["doctype"] == "DocType":
		stored_hash = frappe.db.get_value("DocType", record["name"], "migration_hash")
		return bool(stored_hash and stored_hash == calculate_hash(path))

	modified = frappe.db.get_value(record["doctype"], record["name"], "modified")
	return bool(modified and get_datetime(record.get("modified")) <= get_datetime(modified))


def is_default_module_page(doc):
	"""Only regenerate a module's original welcome page. Its text may be in another language."""
	if not doc.public or doc.name != doc.module or not doc.creation or doc.creation != doc.modified:
		return False

	blocks = json.loads(doc.content or "[]")
	if [block.get("type") for block in blocks] != [block["type"] for block in welcome_blocks(doc.module)]:
		return False

	page = frappe.new_doc(
		"Workspace", label=doc.module, title=doc.module, module=doc.module, public=1, icon=doc.icon
	)
	return all(
		(doc.get(df.fieldname) or None) == (page.get(df.fieldname) or None)
		for df in doc.meta.fields
		if df.fieldname != "content"
	)


def check_record(doc):
	if doc.meta.istable:
		doc.raise_no_permission_to("create")
	doc.check_permission("create")
	old_doc = frappe.get_doc(doc.doctype, doc.name) if frappe.db.exists(doc.doctype, doc.name) else None
	if doc.doctype == "Server Script":
		frappe.only_for("Script Manager", True)
	if doc.doctype == "Workspace" and (doc.public or (old_doc and old_doc.public)):
		check_workspace_manager(_("You need to be Workspace Manager to import a public workspace."))

	if not old_doc:
		return

	# import_doc replaces existing records using for_reload, which skips delete permissions.
	check_permission_and_not_submitted(old_doc)
	if doc.doctype == "DocType" and not old_doc.custom and not frappe.conf.developer_mode:
		frappe.throw(
			_("Standard DocType {0} cannot be replaced").format(frappe.bold(doc.name)),
			frappe.PermissionError,
			title=_("Package cannot be imported"),
		)
