# Copyright (c) 2021, Frappe Technologies and Contributors
# See license.txt

import io
import json
import tarfile
from unittest.mock import patch

import frappe
from frappe.core.doctype.doctype.doctype import (
	HiddenAndMandatoryWithoutDefaultError,
	WrongOptionsDoctypeLinkError,
	make_module_and_roles,
)
from frappe.core.doctype.package_import.package_import import get_record_path
from frappe.core.doctype.user.test_user import test_user
from frappe.model.sync import get_doc_files
from frappe.permissions import add_permission, reset_perms, update_permission_property
from frappe.tests.utils import FrappeTestCase

PACKAGE = "test-import-package"
MODULE = "Test Import Module"


class TestPackageImport(FrappeTestCase):
	def setUp(self):
		self.addCleanup(delete_package)
		self.user = self.enterContext(test_user(roles=["System Manager"])).name
		self.task = make_doctype("Test Import Task", "Note")

	def test_permissions_are_checked_before_any_writes(self):
		script = dict(
			doctype="Server Script",
			name="Test Import Server",
			script_type="API",
			api_method="test",
			script="x = 1",
		)
		page = dict(doctype="Web Page", name="test-import-page", title="Test Import Page", main_section="one")
		for record in (script, page):
			with self.subTest(doctype=record["doctype"]), self.assertRaises(frappe.PermissionError):
				self.import_records([self.task, record])
			self.assert_nothing_imported()

		self.grant_access("Server Script", "System Manager")
		# only_for skips the role check in tests
		with (
			patch.dict(frappe.flags, in_test=False),
			self.assertRaisesRegex(frappe.PermissionError, "Script Manager"),
		):
			self.import_records([self.task, script], force=1)
		self.assert_nothing_imported()
		self.assertFalse(frappe.db.exists("Server Script", script["name"]))

	def test_only_package_exports_are_allowed(self):
		todo = dict(doctype="ToDo", name=PACKAGE, package_name=PACKAGE, description="one")
		with self.assertRaises(frappe.ValidationError):
			self.import_records([], root=todo)
		self.assertFalse(frappe.db.exists("ToDo", PACKAGE))

		report = dict(
			doctype="Report", name="Test Import Report", ref_doctype="Note", report_type="Query Report"
		)
		for record, folder in ((report, None), (todo, "Web Page")):
			with (
				self.subTest(doctype=record["doctype"]),
				self.assertRaisesRegex(frappe.PermissionError, "Invalid package record"),
			):
				self.import_records([record], folder=folder)
		self.assert_nothing_imported()

	def test_doctype_permissions_are_validated(self):
		self.task["permissions"].append({"role": "All", "read": 1})
		with self.assertRaisesRegex(frappe.ValidationError, "Non administrator user can not set the role"):
			self.import_records([self.task])
		self.assert_nothing_imported()

	def test_custom_role_needs_permissions_for_each_write(self):
		role = frappe.get_doc(doctype="Role", role_name="Test Import Role").insert().name
		self.addCleanup(frappe.delete_doc, "Role", role, force=1)
		self.grant_access("Package Import", role)
		self.user = self.enterContext(test_user(roles=[role])).name
		with self.assertRaises(frappe.PermissionError):
			self.import_records([])

		self.grant_access("Package", role)
		self.grant_access("Web Template", role)
		template = dict(doctype="Web Template", name="Test Import Template", type="Section", template="one")
		with self.assertRaises(frappe.PermissionError):
			self.import_records([template])
		self.assert_nothing_imported()

		package = frappe.get_doc(doctype="Package", name=PACKAGE, package_name=PACKAGE).insert()
		with self.set_user(self.user), patch.dict(frappe.flags, package=package):
			with self.assertRaises(frappe.PermissionError):
				make_module_and_roles(frappe._dict(module=MODULE, permissions=[]))
		self.assertFalse(frappe.db.exists("Module Def", MODULE))

		frappe.get_doc(doctype="Module Def", module_name=MODULE, app_name="frappe", custom=1).insert()
		update_permission_property("Package", role, 0, "delete", 1)
		self.import_records([template])
		with self.assertRaises(frappe.PermissionError):
			self.import_records([template | {"template": "two"}], force=1)
		self.assertEqual(frappe.db.get_value("Web Template", template["name"], "template"), "one")

	def test_app_doctypes_are_not_replaced(self):
		self.user = "Administrator"
		with patch.dict(frappe.conf, developer_mode=0), self.assertRaises(frappe.PermissionError):
			self.import_records([make_doctype("Note", "User")], force=1)
		self.assertFalse(frappe.db.get_value("DocType", "Note", "custom"))

	def test_public_workspace_requires_workspace_manager(self):
		page = dict(doctype="Workspace", name=MODULE, title=MODULE, label=MODULE, public=1, content="[]")
		with self.assertRaises(frappe.PermissionError):
			self.import_records([self.task, page])
		self.assert_nothing_imported()

	def test_circular_links_and_custom_fields(self):
		project = make_doctype("Test Import Project", self.task["name"])
		self.task["fields"][0]["options"] = project["name"]
		field = dict(
			doctype="Custom Field",
			name="Note-test_import_task",
			dt="Note",
			fieldname="test_import_task",
			label="Task",
			fieldtype="Link",
			options=self.task["name"],
		)
		doc = self.import_records([field, project, self.task])
		self.assertNotIn("Warning:", doc.log)
		for record in (field, project, self.task):
			self.assertTrue(frappe.db.exists(record["doctype"], record["name"]))

	def test_child_tables_are_imported(self):
		# Package Release leaves out empty values like is_virtual and permissions.
		row = make_doctype("Test Import Row", "Note") | {"istable": 1}
		del row["permissions"]
		self.task["fields"].append(
			dict(fieldname="rows", fieldtype="Table", label="Rows", options=row["name"])
		)
		doc = self.import_records([self.task, row])
		self.assertNotIn("Warning:", doc.log)
		self.assertTrue(frappe.get_meta(self.task["name"], cached=False).has_field("rows"))

	def test_property_setters_are_validated_together(self):
		self.task["fields"][0]["reqd"] = 1
		target = self.task["name"]
		setter = dict(
			doctype="Property Setter",
			doc_type=target,
			doctype_or_field="DocField",
			field_name="reference",
			property_type="Check",
		)
		hidden = dict(setter, name=f"{target}-reference-hidden", property="hidden", value="1")
		optional = dict(setter, name=f"{target}-reference-reqd", property="reqd", value="0")

		for reverse in (False, True):
			with (
				self.subTest(reverse=reverse),
				patch(
					"frappe.core.doctype.package_import.package_import.get_doc_files",
					lambda files, path: sorted(get_doc_files(files, path), reverse=reverse),
				),
			):
				doc = self.import_records([self.task, hidden, optional])
				self.assertNotIn("Warning:", doc.log)
				field = frappe.get_meta(target, cached=False).get_field("reference")
				self.assertEqual((field.hidden, field.reqd), (1, 0))
			delete_package()

		with self.assertRaises(HiddenAndMandatoryWithoutDefaultError):
			self.import_records([self.task, hidden])

	def test_link_validation_resumes_after_package_import(self):
		field = self.task["fields"][0]
		field.update(fieldtype="Table", options="Test Import Missing")
		outer = frappe.get_doc(doctype="Package", name="outer")
		with patch.dict(frappe.flags, package=outer):
			with self.assertRaises(WrongOptionsDoctypeLinkError):
				self.import_records([self.task])
			self.assertIs(frappe.flags.package, outer)

			field["fieldtype"] = "Link"
			doc = self.import_records([self.task])
			self.assertIn("Warning:", doc.log)
			self.assertIs(frappe.flags.package, outer)

		with self.assertRaises(WrongOptionsDoctypeLinkError):
			frappe.get_doc("DocType", self.task["name"]).save()

	def grant_access(self, doctype, role):
		add_permission(doctype, role)
		self.addCleanup(reset_perms, doctype)
		for right in ("write", "create"):
			update_permission_property(doctype, role, 0, right, 1)

	def assert_nothing_imported(self):
		self.assertFalse(frappe.db.exists("Package", PACKAGE))
		self.assertFalse(frappe.db.exists("Module Def", MODULE))
		self.assertFalse(frappe.db.exists("DocType", self.task["name"]))

	def import_records(self, records, *, root=None, folder=None, force=0):
		content = make_archive(records, root, folder)
		with self.set_user(self.user):
			doc = frappe.get_doc(doctype="Package Import", force=force).insert()
			self.addCleanup(frappe.delete_doc, "Package Import", doc.name, force=1)
			frappe.get_doc(
				doctype="File",
				file_name=f"{PACKAGE}-1.0.0.tar.gz",
				content=content,
				attached_to_doctype=doc.doctype,
				attached_to_name=doc.name,
			).insert()
			doc.activate = 1
			return doc.save()


def make_doctype(name, target):
	return dict(
		doctype="DocType",
		name=name,
		custom=1,
		fields=[dict(fieldname="reference", fieldtype="Link", label="Reference", options=target)],
		permissions=[dict(role="System Manager", read=1, create=1)],
	)


def make_archive(records, root, folder):
	root = root or dict(doctype="Package", name=PACKAGE, package_name=PACKAGE)
	files = {f"{PACKAGE}/{PACKAGE}.json": root}
	for record in records:
		path = get_record_path(
			f"{PACKAGE}/{frappe.scrub(MODULE)}", folder or record["doctype"], record["name"]
		)
		files[path] = record | {"module": MODULE}

	archive = io.BytesIO()
	with tarfile.open(fileobj=archive, mode="w:gz") as tar:
		for path, record in files.items():
			content = json.dumps(record).encode()
			member = tarfile.TarInfo(path)
			member.size = len(content)
			tar.addfile(member, io.BytesIO(content))
	return archive.getvalue()


def delete_package():
	for link in frappe.get_meta("Module Def").links:
		for name in frappe.get_all(link.link_doctype, {"module": MODULE}, pluck="name"):
			frappe.delete_doc(link.link_doctype, name, force=1)
	frappe.delete_doc("Module Def", MODULE, force=1)
	frappe.delete_doc("Package", PACKAGE, force=1)
	frappe.db.commit()  # Persist cleanup after MariaDB commits DDL.  # nosemgrep: frappe-manual-commit
