# Copyright (c) 2021, Frappe Technologies and contributors
# For license information, please see license.txt

import os
import subprocess
from pathlib import Path

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.modules import scrub
from frappe.modules.export_file import (
	export_doc,
	get_custom_module_path,
	get_package_path,
	is_folder_name,
)
from frappe.query_builder.functions import Max


class PackageRelease(Document):
	_DOCTYPE_NAME = "Package Release"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		major: DF.Int
		minor: DF.Int
		package: DF.Link
		patch: DF.Int
		path: DF.SmallText | None
		publish: DF.Check
		release_notes: DF.MarkdownEditor | None
	# end: auto-generated types

	def set_version(self):
		# set the next patch release by default
		doctype = frappe.qb.DocType("Package Release")
		if not self.major:
			self.major = (
				frappe.qb.from_(doctype)
				.where(doctype.package == self.package)
				.select(Max(doctype.minor))
				.run()[0][0]
				or 0
			)

		if not self.minor:
			self.minor = (
				frappe.qb.from_(doctype)
				.where(doctype.package == self.package)
				.select(Max("minor"))
				.run()[0][0]
				or 0
			)
		if not self.patch:
			value = (
				frappe.qb.from_(doctype)
				.where(doctype.package == self.package)
				.select(Max("patch"))
				.run()[0][0]
				or 0
			)
			self.patch = value + 1

	def autoname(self):
		self.set_version()
		self.name = "{}-{}.{}.{}".format(
			frappe.db.get_value("Package", self.package, "package_name"), self.major, self.minor, self.patch
		)

	def validate(self):
		package = frappe.get_doc("Package", self.package)
		package_path = Path(frappe.get_site_path("packages", package.package_name))
		if not package_path.resolve().is_relative_to(Path(frappe.get_site_path()).resolve()):
			frappe.throw("Invalid package path: " + package_path.as_posix())

		if self.publish:
			self.export_files(package)

	def export_files(self, package):
		"""Export all the documents in this package to site/packages folder"""

		stale_folders = self.export_modules()
		self.export_package_files(package)
		self.make_tarfile(package, stale_folders)

	def export_modules(self):
		stale_folders = []
		for m in frappe.get_all("Module Def", dict(package=self.package, custom=1)):
			module = frappe.get_doc("Module Def", m.name)
			module_path = Path(get_custom_module_path(m.name))
			for l in module.meta.links:
				if l.link_doctype == "Module Def":
					continue
				# all documents of the type in the module
				names = frappe.get_all(l.link_doctype, dict(module=m.name), pluck="name")
				for name in names:
					export_doc(frappe.get_doc(l.link_doctype, name))

				doctype_path = module_path / scrub(l.link_doctype)
				if doctype_path.is_dir():
					exported = {scrub(name) for name in names}
					stale_folders += [
						p for p in doctype_path.iterdir() if p.is_dir() and p.name not in exported
					]

		return stale_folders

	def export_package_files(self, package):
		package_path = get_package_path(package.name)

		# write readme
		if package.readme:
			with open(os.path.join(package_path, "README.md"), "w") as readme:
				readme.write(package.readme)

		# write license
		if package.license:
			with open(os.path.join(package_path, "LICENSE.md"), "w") as license:
				license.write(package.license)

		# write package.json as `frappe_package.json`
		with open(os.path.join(package_path, package.package_name + ".json"), "w") as packagefile:
			packagefile.write(frappe.as_json(package.as_dict(no_nulls=True)))

	def make_tarfile(self, package, stale_folders):
		# make tarfile
		filename = f"{self.name}.tar.gz"
		if not is_folder_name(filename):
			frappe.throw(_("Invalid release name: {0}").format(self.name))
		packages_path = Path(frappe.get_site_path("packages")).resolve()
		archive = packages_path / filename
		excludes = [f"--exclude={p.resolve().relative_to(packages_path)}" for p in stale_folders]
		subprocess.check_output(
			["tar", "czf", archive, "--no-wildcards", *excludes, "--", package.package_name],
			cwd=packages_path,
		)

		# move file
		subprocess.check_output(["mv", archive, frappe.get_site_path("public", "files")])

		# make attachment
		file = frappe.get_doc(
			doctype="File",
			file_url="/" + os.path.join("files", filename),
			attached_to_doctype=self.doctype,
			attached_to_name=self.name,
		)

		# Set path to tarball
		self.path = file.file_url

		file.flags.ignore_duplicate_entry_error = True
		file.insert()
