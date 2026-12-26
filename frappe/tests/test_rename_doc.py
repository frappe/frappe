# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import os
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from random import choice, sample
from unittest.mock import patch

import frappe
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.custom.doctype.custom_field.custom_field import create_custom_field
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.exceptions import DoesNotExistError
from frappe.model.document import get_controller
from frappe.model.rename_doc import bulk_rename, update_document_title
from frappe.modules.utils import get_doc_path
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import (
	delete_audit_records_on_cleanup,
	delete_docs_if_committed,
	drop_new_doctypes_on_cleanup,
	drop_test_doctypes,
)
from frappe.utils import add_to_date, now


@contextmanager
def patch_db(endpoints: list[str] | None = None):
	patched_endpoints = []

	for point in endpoints:
		x = patch(f"frappe.db.{point}", new=lambda: True)
		patched_endpoints.append(x)

	savepoint = "SAVEPOINT_for_test_bulk_rename"
	frappe.db.savepoint(save_point=savepoint)
	try:
		for x in patched_endpoints:
			x.start()
		yield
	finally:
		for x in patched_endpoints:
			x.stop()
		frappe.db.rollback(save_point=savepoint)


class TestRenameSingleDocType(IntegrationTestCase):
	def test_rename_single_document_is_rejected(self):
		doctype = new_doctype("Test Single Rename Rejected", issingle=1).insert()

		with self.assertRaisesRegex(frappe.ValidationError, "Single DocTypes cannot be renamed"):
			frappe.rename_doc(doctype.name, doctype.name, f"{doctype.name} New", force=True)

	def test_single_doctype_disables_allow_rename(self):
		doctype = new_doctype("Test Single Rename Disabled", issingle=1, allow_rename=1).insert()

		self.assertFalse(doctype.allow_rename)
		self.assertFalse(frappe.db.get_value("DocType", doctype.name, "allow_rename"))

	def test_rename_single_doctype(self):
		old_name = "Test Single Rename Old"
		new_name = "Test Single Rename New"
		new_doctype(old_name, issingle=1).insert()
		single = frappe.get_single(old_name)
		single.some_fieldname = "some value"
		single.save()

		self.assertEqual(
			new_name, frappe.rename_doc("DocType", old_name, new_name, force=True, rebuild_search=False)
		)
		self.assertEqual(frappe.db.get_single_value(new_name, "some_fieldname"), "some value")
		self.assertEqual(frappe.db.get_single_value(new_name, "name"), new_name)
		self.assertEqual(frappe.db.count("Singles", {"doctype": old_name}), 0)


class TestRenameDoc(IntegrationTestCase):
	@classmethod
	def setUpClass(self):
		"""Setting Up data for the tests defined under TestRenameDoc"""
		# set developer_mode to rename doc controllers
		super().setUpClass()
		# a per-test cleanup would roll back the documents made here, so clean up when the class ends
		delete_audit_records_on_cleanup(self)
		drop_new_doctypes_on_cleanup(self)
		self._original_developer_flag = frappe.conf.developer_mode
		frappe.conf.developer_mode = 1

		# data generation: for base and merge tests
		self.available_documents = []
		self.test_doctype = "ToDo"

		for num in range(1, 5):
			doc = frappe.get_doc(
				{
					"doctype": self.test_doctype,
					"date": add_to_date(now(), days=num),
					"description": f"this is todo #{num}",
				}
			).insert()
			self.available_documents.append(doc.name)

		#  data generation: for controllers tests
		self.doctype = frappe._dict(
			{
				"old": "Test Rename Document Old",
				"new": "Test Rename Document New",
			}
		)

		frappe.get_doc(
			{
				"doctype": "DocType",
				"module": "Custom",
				"name": self.doctype.old,
				"custom": 0,
				"fields": [{"label": "Some Field", "fieldname": "some_fieldname", "fieldtype": "Data"}],
				"permissions": [{"role": "System Manager", "read": 1}],
			}
		).insert()

	@classmethod
	def tearDownClass(self):
		"""Deleting data generated for the tests defined under TestRenameDoc"""
		# with their tables, comments and deletion records, which the tests commit
		drop_test_doctypes("Renamed Doc", *self.doctype.values())
		delete_docs_if_committed(self.test_doctype, *self.available_documents)

		# reset original value of developer_mode conf
		frappe.conf.developer_mode = self._original_developer_flag

	def setUp(self):
		frappe.flags.link_fields = {}
		if self._testMethodName == "test_doc_rename_method":
			self.property_setter = frappe.get_doc(
				{
					"doctype": "Property Setter",
					"doctype_or_field": "DocType",
					"doc_type": self.test_doctype,
					"property": "allow_rename",
					"property_type": "Check",
					"value": "1",
				}
			).insert()

		super().setUp()

	def tearDown(self) -> None:
		if self._testMethodName == "test_doc_rename_method":
			self.property_setter.delete()
		return super().tearDown()

	def test_rename_doc(self):
		"""Rename an existing document via frappe.rename_doc"""
		old_name = choice(self.available_documents)
		new_name = old_name + ".new"
		self.assertEqual(new_name, frappe.rename_doc(self.test_doctype, old_name, new_name, force=True))

	def test_merging_docs(self):
		"""Merge two documents via frappe.rename_doc"""
		first_todo, second_todo = sample(self.available_documents, 2)

		second_todo_doc = frappe.get_doc(self.test_doctype, second_todo)
		second_todo_doc.priority = "High"
		second_todo_doc.save()

		merged_todo = frappe.rename_doc(self.test_doctype, first_todo, second_todo, merge=True, force=True)
		merged_todo_doc = frappe.get_doc(self.test_doctype, merged_todo)

		with self.assertRaises(DoesNotExistError):
			frappe.get_doc(self.test_doctype, first_todo)

		self.assertEqual(merged_todo_doc.priority, second_todo_doc.priority)

	def test_merge_is_stopped_when_both_docs_have_a_unique_link(self):
		link = {
			"label": "Task",
			"fieldname": "task",
			"fieldtype": "Link",
			"options": self.test_doctype,
			"unique": 1,
		}
		linked_doctype = new_doctype(fields=[link]).insert().name
		source, target = (
			frappe.get_doc(doctype=self.test_doctype, description="merge").insert().name for _ in range(2)
		)
		source_link = frappe.get_doc(doctype=linked_doctype, task=source).insert()
		target_link = frappe.get_doc(doctype=linked_doctype, task=target).insert()

		frappe.db.savepoint("before_merge")
		with self.assertRaisesRegex(frappe.DuplicateEntryError, f"{linked_doctype}.*task"):
			frappe.rename_doc(self.test_doctype, source, target, merge=True, force=True)
		frappe.db.rollback(save_point="before_merge")
		self.assertEqual(frappe.db.get_value(linked_doctype, source_link.name, "task"), source)

		target_link.delete()
		frappe.rename_doc(self.test_doctype, source, target, merge=True, force=True)
		self.assertEqual(frappe.db.get_value(linked_doctype, source_link.name, "task"), target)

	def test_rename_controllers(self):
		"""Rename doctypes with controller code paths"""
		# check if module exists exists;
		# if custom, get_controller will return Document class
		# if not custom, a different class will be returned
		self.assertNotEqual(get_controller(self.doctype.old), frappe.model.document.Document)

		old_doctype_path = get_doc_path("Custom", "DocType", self.doctype.old)

		# rename doc via wrapper API accessible via /desk
		frappe.rename_doc("DocType", self.doctype.old, self.doctype.new, rebuild_search=False)

		# check if database and controllers are updated
		self.assertTrue(frappe.db.exists("DocType", self.doctype.new))
		self.assertFalse(frappe.db.exists("DocType", self.doctype.old))
		self.assertFalse(os.path.exists(old_doctype_path))

	def test_rename_doctype(self):
		"""Rename DocType via frappe.rename_doc"""
		from frappe.core.doctype.doctype.test_doctype import new_doctype

		if not frappe.db.exists("DocType", "Rename This"):
			new_doctype(
				"Rename This",
				fields=[
					{
						"label": "Linked To",
						"fieldname": "linked_to_doctype",
						"fieldtype": "Link",
						"options": "DocType",
						"unique": 0,
					}
				],
			).insert()

		to_rename_record = frappe.get_doc(
			{"doctype": "Rename This", "linked_to_doctype": "Rename This"}
		).insert()

		# Rename doctype
		self.assertEqual(
			"Renamed Doc",
			frappe.rename_doc("DocType", "Rename This", "Renamed Doc", force=True, rebuild_search=False),
		)

		# Test if Doctype value has changed in Link field
		linked_to_doctype = frappe.db.get_value("Renamed Doc", to_rename_record.name, "linked_to_doctype")
		self.assertEqual(linked_to_doctype, "Renamed Doc")

		# Test if there are conflicts between a record and a DocType
		# having the same name
		old_name = to_rename_record.name
		new_name = "ToDo"
		self.assertEqual(new_name, frappe.rename_doc("Renamed Doc", old_name, new_name, force=True))

	def test_rename_doctype_checks_route_conflict(self):
		doctype = new_doctype().insert()
		same_route = doctype.name.replace(" ", "-")
		# with the comment renaming it writes; a per-test cleanup would roll back the class's documents
		self.addClassCleanup(drop_test_doctypes, doctype.name, same_route)

		with self.set_user("test@example.com"):
			self.assertRaises(
				frappe.NameError, frappe.rename_doc, "DocType", doctype.name, "Permission Manager"
			)
			self.assertEqual(
				same_route, frappe.rename_doc("DocType", doctype.name, same_route, rebuild_search=False)
			)

	def test_update_document_title_api(self):
		test_doctype = "Module Def"
		test_doc = frappe.get_doc(
			{
				"doctype": test_doctype,
				"module_name": f"Test-test_update_document_title_api-{frappe.generate_hash()}",
				"custom": True,
			}
		)
		test_doc.insert(ignore_mandatory=True)

		dt = test_doc.doctype
		dn = test_doc.name
		new_name = f"{dn}-new"

		# pass invalid types to API
		with self.assertRaises(TypeError):
			update_document_title(doctype=dt, docname=dn, title={}, name={"hack": "this"})

		doc_before = frappe.get_doc(test_doctype, dn)
		return_value = update_document_title(doctype=dt, docname=dn, new_name=new_name)
		doc_after = frappe.get_doc(test_doctype, return_value)

		doc_before_dict = doc_before.as_dict(no_nulls=True, no_default_fields=True)
		doc_after_dict = doc_after.as_dict(no_nulls=True, no_default_fields=True)
		doc_before_dict.pop("module_name")
		doc_after_dict.pop("module_name")

		self.assertEqual(new_name, return_value)
		self.assertDictEqual(doc_before_dict, doc_after_dict)
		self.assertEqual(doc_after.module_name, return_value)

		test_doc.delete()

	def test_bulk_rename(self):
		input_data = [[x, f"{x}-new"] for x in self.available_documents]

		with patch_db(["commit", "rollback"]), patch("frappe.enqueue") as enqueue:
			message_log = bulk_rename(self.test_doctype, input_data, via_console=False)
			self.assertEqual(len(message_log), len(self.available_documents))
			self.assertIsInstance(message_log, list)
			enqueue.assert_called_with(
				"frappe.utils.global_search.rebuild_for_doctype",
				doctype=self.test_doctype,
			)

	def test_bulk_rename_accepts_native_merge_flag(self):
		# 3rd column as a native bool exercises sbool(row[2]); False keeps it a simple rename
		input_data = [[x, f"{x}-native", False] for x in self.available_documents]

		with patch_db(["commit", "rollback"]), patch("frappe.enqueue"):
			message_log = bulk_rename(self.test_doctype, input_data, via_console=False)
			self.assertEqual(len(message_log), len(self.available_documents))

	def test_doc_rename_method(self):
		name = choice(self.available_documents)
		new_name = f"{name}-{frappe.generate_hash(length=4)}"
		doc = frappe.get_doc(self.test_doctype, name)
		doc.rename(new_name, merge=bool(frappe.db.exists(self.test_doctype, new_name)))
		self.assertEqual(doc.name, new_name)

	def test_parenttype(self):
		child = new_doctype(istable=1).insert()
		table_field = {
			"label": "Test Table",
			"fieldname": "test_table",
			"fieldtype": "Table",
			"options": child.name,
		}

		parent_a = new_doctype(fields=[table_field], allow_rename=1, autoname="Prompt").insert()
		parent_b = new_doctype(fields=[table_field], allow_rename=1, autoname="Prompt").insert()

		parent_a_instance = frappe.get_doc(
			doctype=parent_a.name, test_table=[{"some_fieldname": "x"}], name="XYZ"
		).insert()

		parent_b_instance = frappe.get_doc(
			doctype=parent_b.name, test_table=[{"some_fieldname": "x"}], name="XYZ"
		).insert()

		parent_b_instance.rename("ABC")
		parent_a_instance.reload()

		self.assertEqual(len(parent_a_instance.test_table), 1)
		self.assertEqual(len(parent_b_instance.test_table), 1)

	def test_customizations_of_deleted_doctype_are_skipped(self):
		link = {"label": "Note", "fieldname": "note", "fieldtype": "Link", "options": "Note"}
		deleted = new_doctype(fields=[link]).insert()
		# deleted below, so the class cleanup that drops new DocTypes would miss its customizations
		self.addClassCleanup(drop_test_doctypes, deleted.name)
		create_custom_field(
			deleted.name, {"fieldname": "todo", "fieldtype": "Link", "options": self.test_doctype}
		)
		make_property_setter(deleted.name, "note", "options", self.test_doctype, "Text")
		# what an app uninstall leaves behind: the table is dropped, its customizations stay
		frappe.delete_doc("DocType", deleted.name)
		frappe.db.sql_ddl(f"DROP TABLE `tab{deleted.name}`")

		old_name = self.available_documents[-1]
		new_name = old_name + ".new"
		frappe.rename_doc(self.test_doctype, old_name, new_name, force=True)
		self.assertFalse(frappe.db.exists(self.test_doctype, old_name))
		self.assertTrue(frappe.db.exists(self.test_doctype, new_name))
		frappe.delete_doc(self.test_doctype, new_name)

	def test_rename_doctype_updates_its_own_custom_link(self):
		old_name = new_doctype().insert().name
		new_name = old_name + " Renamed"
		create_custom_field(old_name, {"fieldname": "ref_doctype", "fieldtype": "Link", "options": "DocType"})
		record = frappe.get_doc({"doctype": old_name, "ref_doctype": old_name}).insert()

		frappe.rename_doc("DocType", old_name, new_name, force=True, rebuild_search=False)

		self.assertEqual(frappe.db.get_value(new_name, record.name, "ref_doctype"), new_name)

	def test_rename_autoincrement_doc(self):
		if not frappe.db.exists("DocType", "Autoincrement DocType"):
			new_doctype(
				"Autoincrement DocType",
				naming_rule="Autoincrement",
				autoname="autoincrement",
				fields=[
					{
						"label": "First Name",
						"fieldname": "first_name",
						"fieldtype": "Data",
					}
				],
			).insert()

		if not frappe.db.exists("DocType", "Autoincrement Linked DocType"):
			new_doctype(
				"Autoincrement Linked DocType",
				fields=[
					{
						"label": "Autoincrement DocType",
						"fieldname": "autoincrement_doctype",
						"fieldtype": "Link",
						"options": "Autoincrement DocType",
					}
				],
			).insert()

		# create records
		mary = frappe.new_doc("Autoincrement DocType", first_name="Mary").insert()
		marilyn = frappe.new_doc("Autoincrement DocType", first_name="Marilyn").insert()
		linked_with_marilyn = frappe.new_doc(
			"Autoincrement Linked DocType", autoincrement_doctype=marilyn.name
		).insert()
		self.assertEqual(marilyn.name, linked_with_marilyn.autoincrement_doctype)

		# rename marilyn to mary
		frappe.rename_doc("Autoincrement DocType", marilyn.name, mary.name, merge=True)
		linked_with_marilyn.reload()

		self.assertTrue(frappe.db.exists("Autoincrement DocType", marilyn.name) is None)
		self.assertEqual(linked_with_marilyn.autoincrement_doctype, frappe.utils.cstr(mary.name))


class TestRenameForceFromAPI(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		drop_new_doctypes_on_cleanup(cls)
		cls.doctype = new_doctype(allow_rename=0, autoname="Prompt").insert().name

	def setUp(self):
		self.docs = []
		for _ in range(2):
			doc = frappe.new_doc(self.doctype)
			doc.insert(set_name=frappe.generate_hash(length=8))
			self.docs.append(doc)

	@contextmanager
	def api_request(self, path: str, body: dict | None = None, **form_dict):
		with (
			patch.object(frappe.local, "request", None, create=True),
			patch.object(frappe.local, "form_dict", frappe._dict(form_dict)),
		):
			frappe.utils.set_request(method="POST", path=path, **(body or {}))
			yield

	def assert_rename_blocked(self, path: str, merge: bool = False, body: dict | None = None, **form_dict):
		doc, other = self.docs
		new_name = other.name if merge else frappe.generate_hash(length=8)
		with self.api_request(path, body, **form_dict), self.assertRaises(frappe.ValidationError):
			doc.rename(new_name, merge=merge, force=True)
		self.assertTrue(frappe.db.exists(self.doctype, doc.name))

	def test_force_ignored_via_run_doc_method(self):
		self.assert_rename_blocked("/api/method/run_doc_method", cmd="run_doc_method", method="rename")
		self.assert_rename_blocked("/api/v2/method/run_doc_method", method="rename")
		cmd = "frappe.handler.run_doc_method"
		self.assert_rename_blocked(f"/api/method/{cmd}", cmd=cmd, method="rename")

	def test_force_ignored_via_v2_document_method(self):
		doc = self.docs[0]
		self.assert_rename_blocked(f"/api/v2/document/{self.doctype}/{doc.name}/method/rename")

	def test_force_ignored_via_resource_run_method(self):
		doc = self.docs[0]
		for path in (
			f"/api/resource/{self.doctype}/{doc.name}",
			f"/api/v1/resource/{self.doctype}/{doc.name}",
		):
			for body in (
				{"json": {"run_method": "rename"}},
				{"data": {"run_method": "rename"}},
				{"query_string": {"run_method": "rename"}, "content_type": "application/json"},
			):
				self.assert_rename_blocked(path, body=body)

	def test_force_ignored_for_merge_via_api(self):
		self.assert_rename_blocked(
			"/api/method/run_doc_method", merge=True, cmd="run_doc_method", method="rename"
		)

	def test_force_kept_for_python_callers(self):
		doc = self.docs[0]
		new_name = frappe.generate_hash(length=8)
		with patch.object(frappe.local, "request", None, create=True):
			doc.rename(new_name, force=True)
		self.assertEqual(doc.name, new_name)

	def test_force_kept_in_other_endpoints(self):
		doc = self.docs[0]
		for body in (None, {"json": {"run_method": "rename"}}):
			new_name = frappe.generate_hash(length=8)
			with self.api_request("/api/method/myapp.api.do_something", body, cmd="myapp.api.do_something"):
				doc.rename(new_name, force=True)
			self.assertEqual(doc.name, new_name)
