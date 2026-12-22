# Copyright (c) 2019, Frappe Technologies and Contributors
# License: MIT. See LICENSE
from unittest.mock import patch

import frappe
from frappe.core.doctype.data_import.data_import import DataImport
from frappe.core.doctype.data_import.import_provider import ImportProvider
from frappe.core.doctype.data_import.importer import (
	ACTION_INSERT,
	ACTION_UPDATE,
	INSERT,
	UPSERT,
	Column,
	Importer,
	_get_tree_node_key,
	_parse_number,
	build_fields_dict_for_column_matching,
	create_import_log,
	get_df_for_column_header,
	get_tree_alias_fieldname,
	uses_tree_alias_references,
)
from frappe.tests import IntegrationTestCase
from frappe.tests.test_query_builder import db_type_is, unimplemented_for
from frappe.utils import cint, flt, format_duration, getdate
from frappe.utils.number_format import NumberFormat

doctype_name = "DocType for Import"
SAMPLE_IMPORT_DOC_NAMES = ("Test", "Test 2", "Test 3")


def _delete_data_import(data_import_name):
	"""Remove a persisted Data Import and its logs after integration tests."""
	if not data_import_name or not frappe.db.exists("Data Import", data_import_name):
		return
	frappe.db.delete("Data Import Log", {"data_import": data_import_name})
	frappe.delete_doc("Data Import", data_import_name, force=1, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep


def _delete_file(file_name):
	if not file_name or not frappe.db.exists("File", file_name):
		return
	frappe.delete_doc("File", file_name, force=1, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep


def _delete_doctype_records(doctype, names):
	for name in names:
		if name:
			frappe.delete_doc_if_exists(doctype, name, force=1)
	frappe.db.commit()  # nosemgrep


def _delete_import_doc(doctype, name):
	"""Remove an import document and its logs; Importer commits them row by row."""
	for log in frappe.get_all("Data Import Log", filters={"data_import": name}, pluck="name"):
		frappe.delete_doc("Data Import Log", log, force=1, ignore_permissions=True)
	frappe.delete_doc(doctype, name, force=1, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep


def _register_data_import_cleanup(test_case, data_import):
	test_case.addCleanup(_delete_data_import, data_import.name)


def _register_file_cleanup(test_case, file_doc):
	test_case.addCleanup(_delete_file, file_doc.name)


class RecordingImportProvider(ImportProvider):
	def get_import_fields(self):
		return {
			"fields": [{"fieldname": "title", "label": "Title", "fieldtype": "Data", "reqd": 1}],
			"child_tables": [],
		}

	def import_row(self, importer, doc):
		record = frappe.new_doc(importer.doctype)
		record.update(doc)
		record.description = "created by provider"
		record.insert()
		return record, None


class MetaFieldsImportProvider(RecordingImportProvider):
	# the sample file uses the DocType's own fields and child tables
	def get_import_fields(self):
		return None


class UserScopedImportProvider(RecordingImportProvider):
	# offers Description only to test@example.com, like a provider hiding tables a user can't read
	def get_import_fields(self):
		schema = super().get_import_fields()
		if frappe.session.user == "test@example.com":
			schema["fields"].append({"fieldname": "description", "label": "Description", "fieldtype": "Data"})
		return schema


class RejectingImportProvider(RecordingImportProvider):
	def validate(self, import_file):
		return [{"row": import_file.data[0].row_number, "message": "Rejected by provider"}]


class UnsafeMessageImportProvider(RecordingImportProvider):
	def validate(self, import_file):
		return [{"row": 2, "message": "<b>Bad</b> row <script>alert(1)</script>", "type": "info"}]


def _provider_hooks(provider):
	return {"data_import_providers": {doctype_name: [f"{__name__}.{provider.__name__}"]}}


class TestImporter(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		create_doctype_if_not_exists(
			doctype_name,
		)

	def test_import_uses_the_document_importer(self):
		self.addCleanup(_delete_doctype_records, doctype_name, SAMPLE_IMPORT_DOC_NAMES)
		import_file = get_import_file("sample_import_file")
		data_import = self.get_importer(doctype_name, import_file)

		with patch.object(
			DataImport, "get_importer", autospec=True, side_effect=DataImport.get_importer
		) as get_importer:
			data_import.start_import()

		get_importer.assert_called()
		self.assertEqual(data_import.reload().status, "Success")
		self.assertTrue(frappe.db.exists(doctype_name, "Test"))

	def test_data_import_from_file(self):
		self.addCleanup(_delete_doctype_records, doctype_name, SAMPLE_IMPORT_DOC_NAMES)
		import_file = get_import_file("sample_import_file")
		data_import = self.get_importer(doctype_name, import_file)
		data_import.start_import()

		doc1 = frappe.get_doc(doctype_name, "Test")
		doc2 = frappe.get_doc(doctype_name, "Test 2")
		doc3 = frappe.get_doc(doctype_name, "Test 3")

		self.assertEqual(doc1.description, "test description")
		self.assertEqual(doc1.number, 1)
		self.assertEqual(format_duration(doc1.duration), "3h")

		self.assertEqual(doc1.table_field_1[0].child_title, "child title")
		self.assertEqual(doc1.table_field_1[0].child_description, "child description")

		self.assertEqual(doc1.table_field_1[1].child_title, "child title 2")
		self.assertEqual(doc1.table_field_1[1].child_description, "child description 2")

		self.assertEqual(doc1.table_field_2[1].child_2_title, "title child")
		self.assertEqual(doc1.table_field_2[1].child_2_date, getdate("2019-10-30"))
		self.assertEqual(doc1.table_field_2[1].child_2_another_number, 5)

		self.assertEqual(doc1.table_field_1_again[0].child_title, "child title again")
		self.assertEqual(doc1.table_field_1_again[1].child_title, "child title again 2")
		self.assertEqual(doc1.table_field_1_again[1].child_date, getdate("2021-09-22"))

		self.assertEqual(doc2.description, "test description 2")
		self.assertEqual(format_duration(doc2.duration), "4d 3h")

		self.assertEqual(doc3.another_number, 5)
		self.assertEqual(format_duration(doc3.duration), "5d 5h 45m")

	def test_skip_rows_during_import(self):
		self.addCleanup(_delete_doctype_records, doctype_name, ("Test 2", "Test 3"))
		for name in ("Test", "Test 2", "Test 3"):
			frappe.delete_doc_if_exists(doctype_name, name)
		frappe.db.commit()  # ensure deletions are flushed to DB before import; # nosemgrep

		import_file = get_import_file("sample_import_file")
		data_import = self.get_importer(doctype_name, import_file)
		data_import.append("skipped_rows", {"row_number": 2, "row_data": "[]"})
		data_import.save()
		data_import.start_import()
		data_import.reload()

		self.assertFalse(frappe.db.exists(doctype_name, "Test"))
		self.assertTrue(frappe.db.exists(doctype_name, "Test 2"))
		self.assertTrue(frappe.db.exists(doctype_name, "Test 3"))
		self.assertEqual(data_import.status, "Success")

	def test_data_validation_semicolon_success(self):
		import_file = get_import_file("sample_import_file_semicolon")
		data_import = self.get_importer(doctype_name, import_file, update=True, use_sniffer=True)

		doc = data_import.get_preview_from_template().get("data", [{}])

		self.assertEqual(doc[0][7], "child description with ,comma and")
		# Column count should be 14 (+1 ID)
		self.assertEqual(len(doc[0]), 15)

	def test_custom_delimiter_semicolon_without_sniffer(self):
		import_file = get_import_file("sample_import_file_semicolon")
		data_import = self.get_importer(doctype_name, import_file)
		data_import.custom_delimiters = 1
		data_import.delimiter_options = ";"
		data_import.use_csv_sniffer = 0
		data_import.save()

		preview = data_import.get_preview_from_template()
		self.assertGreater(len(preview.columns), 5)
		self.assertEqual(preview.columns[1].header_title, "Title")

	def test_data_validation_semicolon_failure(self):
		import_file = get_import_file("sample_import_file_semicolon")

		data_import = self.get_importer_semicolon(doctype_name, import_file, use_sniffer=True)
		doc = data_import.get_preview_from_template().get("data", [{}])
		# if semicolon delimiter detection fails, and falls back to comma,
		# column number will be less than 15 -> 2 (+1 id)
		self.assertLessEqual(len(doc[0]), 15)

	def test_data_import_preview(self):
		import_file = get_import_file("sample_import_file")
		data_import = self.get_importer(doctype_name, import_file)
		preview = data_import.get_preview_from_template()

		self.assertEqual(len(preview.data), 4)
		self.assertEqual(len(preview.columns), 16)

	def test_file_with_no_column_for_the_record_itself_still_saves(self):
		# like a Zoho export whose only known heading belongs to a child table
		with self.set_user("test@example.com"):
			import_file = frappe.get_doc(
				doctype="File",
				file_name="only_child_columns.csv",
				content="Child Title (Table Field 1),Not A Field\nchild title,x",
				is_private=1,
			).insert()
			_register_file_cleanup(self, import_file)
			frappe.clear_messages()

			data_import = self.get_importer(doctype_name, import_file)

		self.assertEqual(data_import.payload_count, 1)
		messages = [frappe.parse_json(message) for message in frappe.message_log]
		self.assertTrue(
			any("None of the columns in your file match" in message.message for message in messages)
		)
		self.assertTrue(all(message.alert for message in messages))

	# ignored on postgres because myisam doesn't exist on pg
	@unimplemented_for(db_type_is.POSTGRES, db_type_is.SQLITE)
	def test_data_import_without_mandatory_values(self):
		import_file = get_import_file("sample_import_file_without_mandatory")
		data_import = self.get_importer(doctype_name, import_file)
		frappe.clear_messages()
		data_import.start_import()
		data_import.reload()

		import_log = frappe.get_all(
			"Data Import Log",
			fields=["row_indexes", "success", "messages", "exception", "docname"],
			filters={"data_import": data_import.name},
			order_by="log_index",
		)

		self.assertEqual(frappe.parse_json(import_log[0]["row_indexes"]), [2, 3])
		expected_error = (
			"Error: <strong>Child 1 of DocType for Import</strong> Row #1: Value missing for: Child Title"
		)
		self.assertEqual(
			frappe.parse_json(frappe.parse_json(import_log[0]["messages"])[0])["message"], expected_error
		)
		expected_error = (
			"Error: <strong>Child 1 of DocType for Import</strong> Row #2: Value missing for: Child Title"
		)
		self.assertEqual(
			frappe.parse_json(frappe.parse_json(import_log[0]["messages"])[1])["message"], expected_error
		)

		self.assertEqual(frappe.parse_json(import_log[1]["row_indexes"]), [4])
		self.assertEqual(
			frappe.parse_json(frappe.parse_json(import_log[1]["messages"])[0])["message"],
			"Title is required",
		)

	def test_row_failure_is_logged_to_logger(self):
		import_file = get_import_file("sample_import_file_without_mandatory")
		data_import = self.get_importer(doctype_name, import_file)
		frappe.clear_messages()
		with self.assertLogs(frappe.logger("data_import"), level="ERROR") as captured:
			data_import.start_import()
		self.assertTrue(any("failed to import" in message for message in captured.output))

	def test_data_import_update(self):
		existing_doc = frappe.get_doc(
			doctype=doctype_name,
			title=frappe.generate_hash(length=8),
			table_field_1=[{"child_title": "child title to update"}],
		)
		existing_doc.save()
		frappe.db.commit()  # ensure saved document is visible to other DB connections; # nosemgrep
		self.addCleanup(_delete_doctype_records, doctype_name, [existing_doc.name])

		import_file = get_import_file("sample_import_file_for_update")
		data_import = self.get_importer(doctype_name, import_file, update=True)
		i = Importer(data_import.reference_doctype, data_import=data_import)

		# update child table id in template date
		i.import_file.raw_data[1][4] = existing_doc.table_field_1[0].name

		# uppercase to check if autoname field isn't replaced in mariadb
		if frappe.db.db_type == "mariadb":
			i.import_file.raw_data[1][0] = existing_doc.name.upper()
		else:
			i.import_file.raw_data[1][0] = existing_doc.name

		i.import_file.parse_data_from_template()
		i.import_data()

		updated_doc = frappe.get_doc(doctype_name, existing_doc.name)
		self.assertEqual(existing_doc.title, updated_doc.title)
		self.assertEqual(updated_doc.description, "test description")
		self.assertEqual(updated_doc.table_field_1[0].child_title, "child title")
		self.assertEqual(updated_doc.table_field_1[0].name, existing_doc.table_field_1[0].name)
		self.assertEqual(updated_doc.table_field_1[0].child_description, "child description")
		self.assertEqual(updated_doc.table_field_1_again[0].child_title, "child title again")

	def test_data_import_upsert(self):
		existing_doc = frappe.get_doc(
			doctype=doctype_name,
			title=frappe.generate_hash(length=8),
			description="old description",
		)
		existing_doc.insert()
		frappe.db.commit()  # nosemgrep

		new_title = frappe.generate_hash(length=8)
		self.addCleanup(_delete_doctype_records, doctype_name, [existing_doc.name, new_title])

		import_file = get_import_file("sample_import_file_for_update")
		data_import = self.get_importer(doctype_name, import_file, import_type=UPSERT)
		i = Importer(data_import.reference_doctype, data_import=data_import)
		if frappe.db.db_type == "mariadb":
			i.import_file.raw_data[1][0] = existing_doc.name.upper()
		else:
			i.import_file.raw_data[1][0] = existing_doc.name
		i.import_file.raw_data.append(
			[
				new_title,
				"new description",
				1,
				2,
				"",
				"child title",
				"child description",
				"child title",
				"14-08-2019",
				4,
				"child title again",
				"22-09-2020",
				5,
				7,
			]
		)
		i.import_file.parse_data_from_template()
		i.import_data()

		updated_doc = frappe.get_doc(doctype_name, existing_doc.name)
		self.assertEqual(existing_doc.title, updated_doc.title)
		self.assertEqual(updated_doc.description, "test description")

		self.assertTrue(frappe.db.exists(doctype_name, new_title))
		new_doc = frappe.get_doc(doctype_name, new_title)
		self.assertEqual(new_doc.description, "new description")

		import_logs = frappe.get_all(
			"Data Import Log",
			fields=["import_action", "docname", "success"],
			filters={"data_import": data_import.name, "success": 1},
			order_by="log_index",
		)
		self.assertEqual(len(import_logs), 2)
		actions_by_docname = {log.docname: log.import_action for log in import_logs}
		self.assertEqual(actions_by_docname[existing_doc.name], ACTION_UPDATE)
		self.assertEqual(actions_by_docname[new_title], ACTION_INSERT)

	def test_data_import_upsert_unchanged_existing_record(self):
		"""Upsert must succeed when an existing row has no field changes."""
		existing_doc = frappe.get_doc(
			doctype=doctype_name,
			title=frappe.generate_hash(length=8),
			description="test description",
			number=1,
			another_number=2,
		)
		existing_doc.insert()
		frappe.db.commit()  # nosemgrep
		self.addCleanup(_delete_doctype_records, doctype_name, [existing_doc.name])

		import_file = get_import_file("sample_import_file_for_update")
		data_import = self.get_importer(doctype_name, import_file, import_type=UPSERT)
		i = Importer(data_import.reference_doctype, data_import=data_import)
		row = list(i.import_file.raw_data[1])
		row[0] = existing_doc.name.upper() if frappe.db.db_type == "mariadb" else existing_doc.name
		row[1] = existing_doc.title
		i.import_file.raw_data[1] = row
		i.import_file.parse_data_from_template()
		i.import_data()

		import_logs = frappe.get_all(
			"Data Import Log",
			fields=["import_action", "success"],
			filters={"data_import": data_import.name, "success": 1},
		)
		self.assertEqual(len(import_logs), 1)
		self.assertEqual(import_logs[0].import_action, ACTION_UPDATE)

	def test_data_import_update_submits_drafts(self):
		from frappe.core.doctype.doctype.test_doctype import new_doctype

		doctype = (
			new_doctype(
				is_submittable=1,
				allow_import=1,
				permissions=[
					{"role": "System Manager", "read": 1, "write": 1, "create": 1, "submit": 1, "import": 1}
				],
			)
			.insert()
			.name
		)
		self.addCleanup(_delete_doctype_records, "DocType", [doctype])

		with self.set_user("test@example.com"):
			changed_doc = frappe.new_doc(doctype, some_fieldname="draft rate").insert()
			unchanged_doc = frappe.new_doc(doctype, some_fieldname="confirmed rate").insert()

			import_file = frappe.get_doc(
				doctype="File",
				content=f"ID,Some Field\n{changed_doc.name},confirmed rate\n{unchanged_doc.name},confirmed rate\n",
				file_name="data_import_submit_after_update.csv",
				is_private=1,
			).insert()
			_register_file_cleanup(self, import_file)

			data_import = self.get_importer(doctype, import_file, update=True)
			data_import.submit_after_import = 1
			Importer(doctype, data_import=data_import).import_data()

		submitted = frappe.get_all(
			doctype, filters={"docstatus": 1, "some_fieldname": "confirmed rate"}, pluck="name"
		)
		self.assertCountEqual(submitted, [changed_doc.name, unchanged_doc.name])

	def test_retry_after_timed_out_clears_failed_logs(self):
		self.addCleanup(_delete_doctype_records, doctype_name, SAMPLE_IMPORT_DOC_NAMES)
		for name in SAMPLE_IMPORT_DOC_NAMES:
			frappe.delete_doc_if_exists(doctype_name, name)
		frappe.db.commit()  # nosemgrep

		import_file = get_import_file("sample_import_file")
		data_import = self.get_importer(doctype_name, import_file)

		# "Test" carries a second child-table row, so its payload spans sheet rows 2-3;
		# "Test 2" is row 4 and "Test 3" is row 5. Seed a previous attempt that imported
		# "Test" and "Test 3" but failed on "Test 2" before timing out.
		for name in ("Test", "Test 3"):
			frappe.get_doc({"doctype": doctype_name, "title": name}).insert()
		frappe.db.commit()  # nosemgrep

		create_import_log(
			data_import.name,
			0,
			{"success": True, "docname": "Test", "row_indexes": [2, 3]},
		)
		create_import_log(
			data_import.name,
			1,
			{
				"success": False,
				"row_indexes": [4],
				"messages": [{"message": "Previous attempt timed out"}],
			},
		)
		create_import_log(
			data_import.name,
			2,
			{"success": True, "docname": "Test 3", "row_indexes": [5]},
		)
		frappe.db.commit()  # nosemgrep
		data_import.db_set("status", "Timed Out")

		i = Importer(data_import.reference_doctype, data_import=data_import)
		i.import_data()
		data_import.reload()

		self.assertEqual(data_import.status, "Success")
		self.assertTrue(frappe.db.exists(doctype_name, "Test 2"))

		import_logs = frappe.get_all(
			"Data Import Log",
			fields=["success", "row_indexes"],
			filters={"data_import": data_import.name},
			order_by="log_index",
		)
		self.assertEqual(len(import_logs), 3)
		self.assertFalse(any(not log.success for log in import_logs))

	def test_get_import_status_upsert_counts(self):
		existing_doc = frappe.get_doc(
			doctype=doctype_name,
			title=frappe.generate_hash(length=8),
			description="old description",
		)
		existing_doc.insert()
		frappe.db.commit()  # nosemgrep

		new_title = frappe.generate_hash(length=8)
		self.addCleanup(_delete_doctype_records, doctype_name, [existing_doc.name, new_title])

		import_file = get_import_file("sample_import_file_for_update")
		data_import = self.get_importer(doctype_name, import_file, import_type=UPSERT)
		i = Importer(data_import.reference_doctype, data_import=data_import)
		i.import_file.raw_data[1][0] = existing_doc.name
		i.import_file.raw_data.append(
			[
				new_title,
				"new description",
				1,
				2,
				"",
				"child title",
				"child description",
				"child title",
				"14-08-2019",
				4,
				"child title again",
				"22-09-2020",
				5,
				7,
			]
		)
		i.import_file.parse_data_from_template()
		i.import_data()

		from frappe.core.doctype.data_import.data_import import get_import_status

		status = get_import_status(data_import.name)
		self.assertEqual(status["inserted"], 1)
		self.assertEqual(status["updated"], 1)
		self.assertEqual(status["success"], 2)
		self.assertEqual(status["total_records"], 2)

		from frappe.core.doctype.data_import.data_import import get_import_logs

		all_logs = get_import_logs(data_import.name, status="all")
		success_logs = get_import_logs(data_import.name, status="success")
		failed_logs = get_import_logs(data_import.name, status="failed")
		self.assertEqual(len(all_logs), 2)
		self.assertEqual(len(success_logs), 2)
		self.assertEqual(len(failed_logs), 0)
		self.assertTrue(all(log.success for log in success_logs))

	def test_mapped_select_still_shows_warning_but_unmapped_blocks_import(self):
		from frappe.core.doctype.data_import.value_mapping import (
			build_lookup_from_mappings,
			get_unmapped_invalid_values_for_column,
		)

		value_lookup = build_lookup_from_mappings(
			[
				{
					"reference_doctype": "Contact",
					"fieldname": "status",
					"parent_field": "",
					"source_value": "Pasiv",
					"target_value": "Passive",
				}
			]
		)
		col = Column(
			5,
			"Status",
			"Contact",
			["Opn", "Pasiv", "Open"],
			value_row_numbers=[2, 3, 4],
		)
		self.assertEqual(col.warnings[0]["type"], "value_mapping")
		self.assertIn("Opn", col.warnings[0]["message"])
		self.assertIn("Pasiv", col.warnings[0]["message"])
		self.assertIn("is not valid", col.warnings[0]["message"])
		message = col.warnings[0]["message"]
		self.assertIn("row 3", message)
		# "Allowed:" renders on its own line below the last row-numbers line
		self.assertLess(message.index("row 3"), message.index("Allowed:"))
		unmapped = get_unmapped_invalid_values_for_column(col, value_lookup, "Contact")
		self.assertEqual(len(unmapped), 1)
		self.assertEqual(unmapped[0]["source"], "Opn")

	def test_sync_value_mappings_preserves_user_targets(self):
		from frappe.core.doctype.data_import.value_mapping import mapping_row_key, sync_value_mappings

		col = Column(
			5,
			"Status",
			"Contact",
			["Opn", "Pasiv", "Open"],
			value_row_numbers=[2, 3, 4],
		)
		import_file = frappe._dict(header=frappe._dict(columns=[col]))

		doc = frappe.get_doc(
			{
				"doctype": "Data Import",
				"reference_doctype": "Contact",
				"import_type": "Insert New Records",
				"value_mappings": [
					{
						"column": 6,
						"column_label": "Status",
						"fieldname": "status",
						"parent_field": "",
						"fieldtype": "Select",
						"select_options": "Open\nPassive",
						"source_value": "Pasiv",
						"target_value": "Passive",
						"row_numbers": "[3]",
						"no_of_rows": "1",
					}
				],
			}
		)
		# Child rows are Document objects after load — sync must accept them, not only dicts.
		self.assertTrue(hasattr(doc.value_mappings[0], "get"))

		self.assertTrue(sync_value_mappings(doc, import_file))
		rows = {mapping_row_key(row): row for row in doc.value_mappings}
		self.assertEqual(rows["6|status||Pasiv"].target_value, "Passive")
		self.assertIn("6|status||Opn", rows)
		self.assertEqual(rows["6|status||Opn"].target_value, "")

	def test_data_import_validate_populates_value_mappings(self):
		csv_content = "First Name,Status\nTest,Opn\n"
		import_file = frappe.get_doc(
			doctype="File",
			content=csv_content,
			file_name="data_import_invalid_status.csv",
			is_private=1,
		)
		import_file.save(ignore_permissions=True)

		data_import = frappe.get_doc(
			{
				"doctype": "Data Import",
				"reference_doctype": "Contact",
				"import_type": "Insert New Records",
				"import_file": import_file.file_url,
			}
		)
		data_import.insert()

		self.assertEqual(len(data_import.value_mappings), 1)
		self.assertEqual(data_import.value_mappings[0].fieldname, "status")
		self.assertEqual(data_import.value_mappings[0].source_value, "Opn")

	def test_create_field_only_for_records_named_by_one_field(self):
		from frappe.core.doctype.data_import.value_mapping import get_create_field

		self.assertEqual(get_create_field("Gender"), "gender")
		self.assertIsNone(get_create_field("User"))

	def test_create_new_mapping_counts_as_mapped(self):
		from frappe.core.doctype.data_import.value_mapping import build_lookup_from_mappings

		row = {
			"reference_doctype": "Contact",
			"fieldname": "gender",
			"source_value": " Zorblax ",
			"target_value": "",
			"create_new": 1,
			"can_create": 1,
		}
		self.assertEqual(build_lookup_from_mappings([row]), {"Contact.gender": {"Zorblax": "Zorblax"}})
		self.assertEqual(build_lookup_from_mappings([{**row, "can_create": 0}]), {})

	def test_create_field_needs_create_permission(self):
		from frappe.core.doctype.data_import.value_mapping import get_create_field

		with self.set_user(self._user_without_gender_create()):
			self.assertIsNone(get_create_field("Gender"))
		with self.set_user("test@example.com"):
			self.assertEqual(get_create_field("Gender"), "gender")

	def test_import_creates_missing_link_records_marked_create_new(self):
		gender = "Data Import Test Gender"
		data_import = self._contact_import_creating_gender(gender, "Zed Create Test")

		data_import.start_import()
		contact = frappe.db.get_value("Contact", {"first_name": "Zed Create Test"}, ["name", "gender"])
		if contact:
			self.addCleanup(_delete_doctype_records, "Contact", [contact[0]])
		self.assertEqual(data_import.reload().status, "Success")
		self.assertTrue(frappe.db.exists("Gender", gender))
		self.assertEqual(contact[1], gender)

	def test_import_does_not_create_link_records_for_skipped_rows(self):
		gender = "Data Import Test Gender Skipped"
		data_import = self._contact_import_creating_gender(gender, "Zed Skipped Test")
		data_import.append("skipped_rows", {"row_number": 2, "row_data": "[]"})
		data_import.save()
		frappe.db.commit()  # nosemgrep

		data_import.start_import()
		self.assertFalse(frappe.db.exists("Gender", gender))
		self.assertFalse(frappe.db.exists("Contact", {"first_name": "Zed Skipped Test"}))

	def test_user_with_create_permission_creates_missing_link_records(self):
		gender = "Data Import Test Gender Allowed"
		data_import = self._contact_import_creating_gender(gender, "Zed Allowed Test")

		with self.set_user("test@example.com"):
			data_import.start_import()
		contact = frappe.db.get_value("Contact", {"first_name": "Zed Allowed Test"}, ["name", "gender"])
		if contact:
			self.addCleanup(_delete_doctype_records, "Contact", [contact[0]])
		self.assertEqual(data_import.reload().status, "Success")
		self.assertEqual(frappe.db.get_value("Gender", gender, "owner"), "test@example.com")
		self.assertEqual(contact[1], gender)

	def test_user_without_create_permission_gets_the_link_error(self):
		gender = "Data Import Test Gender Denied"
<<<<<<< HEAD
		data_import = self._contact_import_creating_gender(gender, "Zed Denied Test")
=======
		user = self._user_without_gender_create()
		data_import = self._contact_import_creating_gender(gender, "Zed Denied Test", owner=user)
		# the only row fails, and the rollback after it would also remove the uncommitted import and user
		frappe.db.commit()  # nosemgrep
>>>>>>> d74ecf0 (fix(data-import): check access to the import file before reading it)

		with self.set_user(self._user_without_gender_create()):
			data_import.start_import()
		self.assertEqual(data_import.reload().status, "Error")
		self.assertFalse(frappe.db.exists("Gender", gender))
		self.assertFalse(frappe.db.exists("Contact", {"first_name": "Zed Denied Test"}))
		log = frappe.get_all(
			"Data Import Log",
			fields=["success", "messages"],
			filters={"data_import": data_import.name},
		)
		self.assertEqual(len(log), 1)
		self.assertFalse(log[0].success)
		messages = [frappe.parse_json(m)["message"] for m in frappe.parse_json(log[0].messages)]
		self.assertIn(f"Could not find Gender: {gender}", messages)

	def _contact_import_creating_gender(self, gender, first_name, owner="Administrator"):
		"""A saved Contact import whose missing Gender is marked to be created when the import runs."""
		self.addCleanup(_delete_doctype_records, "Gender", [gender])
		import_file = frappe.get_doc(
			doctype="File",
			content=f"First Name,Gender\n{first_name},{gender}\n",
			file_name="data_import_create_gender.csv",
			is_private=1,
		)
		with self.set_user(owner):
			import_file.save(ignore_permissions=True)
		_register_file_cleanup(self, import_file)

		data_import = self.get_importer("Contact", import_file)
		mapping = data_import.value_mappings[0]
		self.assertEqual((mapping.fieldname, mapping.can_create, mapping.create_new), ("gender", 1, 0))

		mapping.create_new = 1
		data_import.save()
		self.assertEqual(data_import.value_mappings[0].create_new, 1)
		frappe.db.commit()  # nosemgrep
		return data_import

	def _user_without_gender_create(self):
		"""Can create Contacts but not Genders."""
		email = "data-import-sales-user@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "Data Import Sales User",
					"send_welcome_email": 0,
					"roles": [{"role": "Sales User"}],
				}
			).insert(ignore_permissions=True)
			frappe.db.commit()  # nosemgrep
			self.addCleanup(_delete_doctype_records, "User", [email])
		return email

	def _contact_import_with_late_bad_row(self):
		rows = [f"Late Row Test {i},Open" for i in range(12)] + ["Late Row Zed,Open,extra"]
		import_file = frappe.get_doc(
			doctype="File",
			content="First Name,Status\n" + "\n".join(rows) + "\n",
			file_name="data_import_late_bad_row.csv",
			is_private=1,
		)
		import_file.save(ignore_permissions=True)
		_register_file_cleanup(self, import_file)
		return self.get_importer("Contact", import_file)

	def test_preview_carries_warned_rows_past_the_preview(self):
		data_import = self._contact_import_with_late_bad_row()
		out = Importer("Contact", data_import=data_import).get_data_for_import_preview()

		self.assertTrue(out.max_rows_exceeded)
		self.assertIn(14, [w.get("row") for w in out.warnings])
		self.assertEqual([row[0] for row in out.warning_rows], [14])
		self.assertEqual(out.warning_rows[0][1], "Late Row Zed")

	def test_skipped_rows_export_reads_cells_from_the_file(self):
		data_import = self._contact_import_with_late_bad_row()
		data_import.append("skipped_rows", {"row_number": 14, "row_data": "[]"})
		data_import.save()

		Importer("Contact", data_import=data_import).export_skipped_rows()
		self.assertIn("Late Row Zed", frappe.response["result"])

	def test_source_value_strip_applied_during_import_resolve(self):
		from frappe.core.doctype.data_import.value_mapping import (
			build_lookup_from_mappings,
			resolve_import_value,
		)

		lookup = build_lookup_from_mappings(
			[
				{
					"reference_doctype": "Contact",
					"fieldname": "status",
					"source_value": "Pasiv",
					"target_value": "Passive",
				}
			]
		)
		df = frappe._dict(fieldname="status", parent="Contact")
		self.assertEqual(resolve_import_value(" Pasiv ", df, "Contact", lookup), "Passive")

	def test_row_count_label_returns_row_count(self):
		from frappe.core.doctype.data_import.value_mapping import row_count_label

		self.assertEqual(row_count_label([]), "")
		self.assertEqual(row_count_label([3]), "1")
		self.assertEqual(row_count_label([2, 3, 4]), "3")

	def test_format_row_numbers_for_warning_truncates_long_lists(self):
		from frappe.core.doctype.data_import.importer import format_row_numbers_for_warning

		self.assertEqual(format_row_numbers_for_warning([2, 3, 4]), "2, 3, 4")
		self.assertEqual(
			format_row_numbers_for_warning([2, 3, 4, 5, 6, 7, 8, 9, 100]),
			"2, 3, 4, 5, 6, 7, ... 100",
		)

	def test_get_value_row_map_groups_rows_by_value(self):
		from frappe.core.doctype.data_import.importer import get_value_row_map

		value_rows = get_value_row_map(["Open", "Closed", None, "Open", 5, "Open"], [4, 2, 3, 2, 6, 4])
		self.assertEqual(value_rows, {"Open": [2, 4], "Closed": [2], "5": [6]})
		self.assertEqual(list(value_rows), ["Open", "Closed", "5"])

	def test_link_validation_ignores_header_row_when_not_on_first_line(self):
		"""Leading blank rows must not treat the header line as data (e.g. Gender → row 3)."""
		from frappe.core.doctype.data_import.importer import ImportFile
		from frappe.core.doctype.data_import.value_mapping import get_column_invalid_items

		for gender in ("Male", "Female"):
			if not frappe.db.exists("Gender", gender):
				frappe.get_doc({"doctype": "Gender", "gender": gender}).insert()

		csv_content = (
			"\n"
			"First Name,Last Name,Status,Salutation,Gender\n"
			"Alice,Smith,Opn,Mr.,Female\n"
			"Bob,Jones,Pasiv,Mrs,Male\n"
		)
		import_file = frappe.get_doc(
			doctype="File",
			content=csv_content,
			file_name="data_import_leading_blank_row.csv",
			is_private=1,
		)
		import_file.save(ignore_permissions=True)

		imp = ImportFile("Contact", import_file.file_url, import_type=INSERT)
		gender_col = next(c for c in imp.columns if c.df and c.df.fieldname == "gender")
		invalid_sources = {item["source"] for item in get_column_invalid_items(gender_col)}

		self.assertNotIn("Gender", invalid_sources)

	def test_link_and_select_warnings_include_row_numbers(self):
		"""Column warnings for Link/Select list invalid values with 1-based sheet row numbers."""
		if not frappe.db.exists("Salutation", "Mr"):
			frappe.get_doc({"doctype": "Salutation", "salutation": "Mr"}).insert()
		for name in ("Miss", "Ms"):
			if frappe.db.exists("Salutation", name):
				frappe.delete_doc("Salutation", name)

		link_msg = Column(
			0, "Salutation", "Contact", ["Mr.", "Mr.", "Miss"], value_row_numbers=[2, 3, 4]
		).warnings[0]["message"]
		self.assertIn("Mr.", link_msg)
		self.assertIn("is not a valid", link_msg)
		self.assertIn("rows 2, 3", link_msg)
		self.assertIn("Miss", link_msg)
		self.assertIn("row 4", link_msg)

		select_msg = Column(
			5, "Status", "Contact", ["Opn", "Pasiv", "Open"], value_row_numbers=[2, 3, 4]
		).warnings[0]["message"]
		self.assertIn("Opn", select_msg)
		self.assertIn("is not valid", select_msg)
		self.assertIn("row 2", select_msg)
		self.assertIn("Pasiv", select_msg)
		self.assertIn("row 3", select_msg)
		self.assertIn("Allowed:", select_msg)

	def test_data_import_without_label(self):
		"""Test fallback to fieldname when label is not set for a table."""

		meta = frappe.get_meta(doctype_name)
		table_field = meta.get_field("table_field_1")
		original_label = table_field.label
		table_field.label = None
		fields_dict = build_fields_dict_for_column_matching(doctype_name)
		expected_key = "Child Title (table_field_1)"
		self.assertIn(
			expected_key, fields_dict, f"Fallback failed: '{expected_key}' not found in mapping dict"
		)
		expected_id_key = "ID (table_field_1)"
		self.assertIn(expected_id_key, fields_dict, "ID fallback failed")
		table_field.label = original_label  # maintain sanity in test env

	def test_translated_header_maps_after_english_request(self):
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		self.addCleanup(frappe.local.request_cache.clear)

		frappe.local.lang = "en"
		self.assertIsNone(get_df_for_column_header(doctype_name, "Titel"))

		frappe.local.request_cache.clear()
		frappe.local.lang = "de"
		self.assertEqual(get_df_for_column_header(doctype_name, "Titel").fieldname, "title")

	def test_import_maps_headers_in_user_language(self):
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		self.addCleanup(frappe.local.request_cache.clear)
		frappe.local.lang = "en"
		frappe.local.request_cache.clear()
		frappe.local.job = frappe._dict(user="test@example.com")
		self.addCleanup(delattr, frappe.local, "job")

		import_file = frappe.get_doc(
			doctype="File",
			content="Währungsname\n_Test User Language\n",
			file_name="data_import_user_language.csv",
			is_private=1,
		)
		with self.set_user("test@example.com"):
			import_file.save(ignore_permissions=True)
		_register_file_cleanup(self, import_file)
		self.addCleanup(_delete_doctype_records, "Currency", ["_Test User Language"])

		with (
			self.set_user("test@example.com"),
			patch("frappe.translate.get_user_lang", return_value="de"),
		):
			self.get_importer("Currency", import_file).start_import()

		self.assertTrue(frappe.db.exists("Currency", "_Test User Language"))

	def test_invalid_link_and_select_values_warn_once_per_column(self):
		import tempfile

		from frappe.core.doctype.data_import.importer import ImportFile
		from frappe.core.doctype.data_import.value_mapping import get_blocking_warnings

		with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
			f.write("Description,Status,Allocated To\n")
			for i in range(3):
				f.write(f"Task {i},Bogus,nobody@example.com\n")
		import_file = ImportFile("ToDo", f.name, import_type="Insert New Records", console=True)
		# Row warnings are only raised while rows are parsed into documents.
		import_file.get_payloads_for_import()
		warnings = import_file.get_warnings()

		self.assertEqual([w for w in warnings if w.get("row")], [])
		mapping_warnings = [w for w in warnings if w.get("type") == "value_mapping"]
		self.assertEqual(len(mapping_warnings), 2)
		self.assertEqual(len(get_blocking_warnings(warnings, import_file)), 2)

		all_rows_skipped = frappe._dict(
			name="skip-test", skipped_rows=[frappe._dict(row_number=row) for row in (2, 3, 4)]
		)
		self.assertEqual(get_blocking_warnings(warnings, import_file, all_rows_skipped), [])

	def test_stop_import_without_job_marks_error(self):
		from frappe.core.doctype.data_import.data_import import stop_data_import

		data_import = self.get_importer(doctype_name, get_import_file("sample_import_file"))
		data_import.db_set("status", "In Progress")

		response = stop_data_import(data_import.name)

		self.assertEqual(response["status"], "not_running")
		self.assertEqual(frappe.db.get_value("Data Import", data_import.name, "status"), "Error")

	def test_import_through_doctype_without_payload_count(self):
		"""Apps pass their own import doctype (e.g. Bank Statement Import) that has no payload_count column."""
		import_doctype = create_import_doctype_without_payload_count()
		self.addCleanup(_delete_doctype_records, doctype_name, SAMPLE_IMPORT_DOC_NAMES)

		with self.set_user("test@example.com"):
			import_doc = frappe.get_doc(
				{
					"doctype": import_doctype,
					"reference_doctype": doctype_name,
					"import_type": "Insert New Records",
					"import_file": get_import_file("sample_import_file").file_url,
				}
			).insert()
			self.addCleanup(_delete_import_doc, import_doctype, import_doc.name)

			Importer(doctype_name, data_import=import_doc).import_data()

		self.assertEqual(import_doc.payload_count, 3)
		self.assertEqual(frappe.db.get_value(import_doctype, import_doc.name, "status"), "Success")
		self.assertTrue(frappe.db.exists(doctype_name, "Test"))

	def test_import_provider_creates_the_records(self):
		_delete_doctype_records(doctype_name, SAMPLE_IMPORT_DOC_NAMES)
		self.addCleanup(_delete_doctype_records, doctype_name, SAMPLE_IMPORT_DOC_NAMES)
		data_import = self.get_importer(doctype_name, get_import_file("sample_import_file"))

		with self.patch_hooks(_provider_hooks(MetaFieldsImportProvider)):
			data_import.start_import()

		self.assertEqual(data_import.reload().status, "Success")
		for name in SAMPLE_IMPORT_DOC_NAMES:
			self.assertEqual(frappe.db.get_value(doctype_name, name, "description"), "created by provider")

	def test_import_provider_warning_messages_are_sanitised(self):
		data_import = self.get_importer(doctype_name, get_import_file("sample_import_file"))

		with self.patch_hooks(_provider_hooks(UnsafeMessageImportProvider)):
			warnings = data_import.get_importer().import_file.get_warnings()

		message = next(w["message"] for w in warnings if "Bad" in w["message"])
		self.assertNotIn("<script", message)
		self.assertIn("<b>Bad</b>", message)

	def test_import_provider_warnings_block_the_import(self):
		_delete_doctype_records(doctype_name, SAMPLE_IMPORT_DOC_NAMES)
		self.addCleanup(_delete_doctype_records, doctype_name, SAMPLE_IMPORT_DOC_NAMES)
		data_import = self.get_importer(doctype_name, get_import_file("sample_import_file"))

		with self.patch_hooks(_provider_hooks(RejectingImportProvider)):
			data_import.start_import()

		data_import.reload()
		self.assertEqual(data_import.status, "Pending")
		self.assertIn("Rejected by provider", data_import.template_warnings)
		self.assertFalse(frappe.db.exists(doctype_name, "Test"))

	def test_get_import_fields_returns_provider_schema(self):
		from frappe.core.doctype.data_import.data_import import get_import_fields

		self.assertIsNone(get_import_fields(doctype_name))

		with self.patch_hooks(_provider_hooks(RecordingImportProvider)):
			self.assertEqual(get_import_fields(doctype_name), RecordingImportProvider().get_import_fields())
			with self.set_user("Guest"):
				self.assertRaises(frappe.PermissionError, get_import_fields, doctype_name)

	def test_provider_columns_are_matched_for_the_importing_user(self):
		frappe.local.request_cache.clear()  # a fresh request

		with self.patch_hooks(_provider_hooks(UserScopedImportProvider)):
			with self.set_user("test@example.com"):
				self.assertEqual(
					get_df_for_column_header(doctype_name, "Description").fieldname, "description"
				)
			# another user must not get the first user's columns
			with self.set_user("test1@example.com"):
				self.assertIsNone(get_df_for_column_header(doctype_name, "Description"))
				self.assertEqual(get_df_for_column_header(doctype_name, "Title").fieldname, "title")

	def get_importer(self, doctype, import_file, update=False, use_sniffer=False, import_type=None):
		data_import = frappe.new_doc("Data Import")
		if import_type:
			data_import.import_type = import_type
		else:
			data_import.import_type = "Insert New Records" if not update else "Update Existing Records"
		data_import.reference_doctype = doctype
		data_import.import_file = import_file.file_url
		data_import.use_csv_sniffer = use_sniffer
		data_import.insert()
		frappe.db.commit()  # Commit so that the first import failure does not rollback the Data Import insert.  # nosemgrep
		_register_data_import_cleanup(self, data_import)

		return data_import

	def get_importer_semicolon(self, doctype, import_file, update=False, use_sniffer=False):
		data_import = frappe.new_doc("Data Import")
		data_import.import_type = "Insert New Records" if not update else "Update Existing Records"
		data_import.reference_doctype = doctype
		data_import.import_file = import_file.file_url
		data_import.use_csv_sniffer = use_sniffer
		# deliberately overwrite default delimiter options here, causing to fail when parsing `;`
		data_import.delimiter_options = ","
		data_import.insert()
		frappe.db.commit()  # nosemgrep
		_register_data_import_cleanup(self, data_import)

		return data_import

	def test_parse_number_follows_number_format(self):
		cases = {
			"#.###,##": {
				"19,18": 19.18,
				"1.234,56": 1234.56,
				"19.18": 19.18,
				"0.125": 0.125,
				"1.234": None,
				"abc": None,
			},
			"#,###.##": {
				"1,234.56": 1234.56,
				"12,34,567.89": 1234567.89,
				"1.234": 1.234,
				"19,18": None,
				"0,125": None,
				"1.234,56": None,
			},
			"#.###": {"1.234.567": 1234567.0, "1.234": None, "1,5": None},
		}
		for number_format, values in cases.items():
			for value, expected in values.items():
				with self.subTest(number_format=number_format, value=value):
					self.assertEqual(_parse_number(value, NumberFormat.from_string(number_format)), expected)

	def start_currency_import(self, number_format, value):
		self.addCleanup(frappe.db.set_default, "number_format", frappe.db.get_default("number_format"))
		frappe.db.set_default("number_format", number_format)

		import_file = frappe.get_doc(
			doctype="File",
			content=f'Currency Name,Smallest Currency Fraction Value\n_Test Number Format,"{value}"\n',
			file_name="data_import_number_format.csv",
			is_private=1,
		)
		import_file.save(ignore_permissions=True)
		_register_file_cleanup(self, import_file)
		self.addCleanup(_delete_doctype_records, "Currency", ["_Test Number Format"])

		data_import = self.get_importer("Currency", import_file)
		data_import.start_import()
		data_import.reload()
		return data_import

	def test_import_reads_numbers_in_user_number_format(self):
		with self.set_user("test@example.com"):
			self.start_currency_import("#.###,##", "19,18")
		value = frappe.db.get_value("Currency", "_Test Number Format", "smallest_currency_fraction_value")
		self.assertEqual(flt(value), 19.18)

	def test_import_blocks_numbers_in_other_format(self):
		with self.set_user("test@example.com"):
			data_import = self.start_currency_import("#,###.##", "19,18")
		self.assertIn("is not a valid number", data_import.template_warnings)
		self.assertFalse(frappe.db.exists("Currency", "_Test Number Format"))


def create_doctype_if_not_exists(doctype_name, force=False):
	if force:
		frappe.delete_doc_if_exists("DocType", doctype_name)
		frappe.delete_doc_if_exists("DocType", "Child 1 of " + doctype_name)
		frappe.delete_doc_if_exists("DocType", "Child 2 of " + doctype_name)

	if frappe.db.exists("DocType", doctype_name):
		return

	# Child Table 1
	table_1_name = "Child 1 of " + doctype_name
	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": table_1_name,
			"module": "Custom",
			"custom": 1,
			"istable": 1,
			"fields": [
				{"label": "Child Title", "fieldname": "child_title", "reqd": 1, "fieldtype": "Data"},
				{"label": "Child Description", "fieldname": "child_description", "fieldtype": "Small Text"},
				{"label": "Child Date", "fieldname": "child_date", "fieldtype": "Date"},
				{"label": "Child Number", "fieldname": "child_number", "fieldtype": "Int"},
				{"label": "Child Number", "fieldname": "child_another_number", "fieldtype": "Int"},
			],
		}
	).insert()

	# Child Table 2
	table_2_name = "Child 2 of " + doctype_name
	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": table_2_name,
			"module": "Custom",
			"custom": 1,
			"istable": 1,
			"fields": [
				{"label": "Child 2 Title", "fieldname": "child_2_title", "reqd": 1, "fieldtype": "Data"},
				{
					"label": "Child 2 Description",
					"fieldname": "child_2_description",
					"fieldtype": "Small Text",
				},
				{"label": "Child 2 Date", "fieldname": "child_2_date", "fieldtype": "Date"},
				{"label": "Child 2 Number", "fieldname": "child_2_number", "fieldtype": "Int"},
				{"label": "Child 2 Number", "fieldname": "child_2_another_number", "fieldtype": "Int"},
			],
		}
	).insert()

	# Main Table
	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": doctype_name,
			"module": "Custom",
			"custom": 1,
			"autoname": "field:title",
			"allow_import": 1,
			"fields": [
				{"label": "Title", "fieldname": "title", "reqd": 1, "fieldtype": "Data"},
				{"label": "Description", "fieldname": "description", "fieldtype": "Small Text"},
				{"label": "Date", "fieldname": "date", "fieldtype": "Date"},
				{"label": "Duration", "fieldname": "duration", "fieldtype": "Duration"},
				{"label": "Number", "fieldname": "number", "fieldtype": "Int"},
				{"label": "Number", "fieldname": "another_number", "fieldtype": "Int"},
				{
					"label": "Table Field 1",
					"fieldname": "table_field_1",
					"fieldtype": "Table",
					"options": table_1_name,
				},
				{
					"label": "Table Field 2",
					"fieldname": "table_field_2",
					"fieldtype": "Table",
					"options": table_2_name,
				},
				{
					"label": "Table Field 1 Again",
					"fieldname": "table_field_1_again",
					"fieldtype": "Table",
					"options": table_1_name,
				},
			],
			"permissions": [{"role": "System Manager", "import": 1}],
		}
	).insert()


def create_import_doctype_without_payload_count():
	"""An import doctype with the fields Importer reads and writes, minus payload_count."""
	name = "Test Import Without Payload Count"
	if frappe.db.exists("DocType", name):
		return name

	from frappe.core.doctype.doctype.test_doctype import new_doctype

	new_doctype(
		name,
		fields=[
			{"fieldname": "reference_doctype", "fieldtype": "Data"},
			{
				"fieldname": "import_type",
				"fieldtype": "Select",
				"options": "Insert New Records\nUpdate Existing Records",
			},
			{"fieldname": "import_file", "fieldtype": "Attach"},
			{"fieldname": "google_sheets_url", "fieldtype": "Data"},
			{"fieldname": "template_options", "fieldtype": "Code"},
			{"fieldname": "template_warnings", "fieldtype": "Code"},
			{
				"fieldname": "status",
				"fieldtype": "Select",
				"options": "Pending\nIn Progress\nSuccess\nPartial Success\nError",
				"default": "Pending",
			},
			{"fieldname": "mute_emails", "fieldtype": "Check", "default": "1"},
			{"fieldname": "submit_after_import", "fieldtype": "Check"},
			{"fieldname": "custom_delimiters", "fieldtype": "Check"},
			{"fieldname": "delimiter_options", "fieldtype": "Data"},
		],
	).insert()
	return name


def get_import_file(csv_file_name, force=False):
	file_name = csv_file_name + ".csv"
	_file = frappe.db.exists("File", {"file_name": file_name})
	if force and _file:
		frappe.delete_doc_if_exists("File", _file)

	if frappe.db.exists("File", {"file_name": file_name}):
		f = frappe.get_doc("File", {"file_name": file_name})
	else:
		full_path = get_csv_file_path(file_name)
		f = frappe.get_doc(
			doctype="File",
			content=frappe.read_file(full_path, raise_not_found=True),
			file_name=file_name,
			is_private=1,
		)
		f.save(ignore_permissions=True)

	return f


def get_csv_file_path(file_name):
	return frappe.get_app_path("frappe", "core", "doctype", "data_import", "fixtures", file_name)


class TestTreeDataImport(IntegrationTestCase):
	doctype_name = "Test Tree Data Import"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._ensure_tree_doctype()

	@classmethod
	def _ensure_tree_doctype(cls):
		if frappe.db.exists("DocType", cls.doctype_name):
			return

		from frappe.core.doctype.doctype.test_doctype import new_doctype

		dt = new_doctype(
			cls.doctype_name,
			is_tree=True,
			autoname="field:node_name",
			fields=[{"label": "Node Name", "fieldname": "node_name", "fieldtype": "Data", "reqd": 1}],
		)
		dt.allow_import = 1
		dt.insert()

	def _parent_label(self):
		meta = frappe.get_meta(self.doctype_name)
		parent_field = meta.nsm_parent_field
		return meta.get_field(parent_field).label

	def _make_csv_file(self, rows):
		parent_label = self._parent_label()
		lines = [f"Node Name,Is Group,{parent_label}"] + [",".join(row) for row in rows]
		file_doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{frappe.generate_hash(length=10)}.csv",
				"content": "\n".join(lines),
				"is_private": 1,
			}
		)
		file_doc.save(ignore_permissions=True)  # test fixture — user context is not relevant here
		return file_doc

	def _get_importer(self, file_doc):
		data_import = frappe.new_doc("Data Import")
		data_import.import_type = "Insert New Records"
		data_import.reference_doctype = self.doctype_name
		data_import.import_file = file_doc.file_url
		data_import.insert()
		frappe.db.commit()  # Ensure Data Import insert is persisted before subsequent operations; # nosemgrep
		_register_data_import_cleanup(self, data_import)
		_register_file_cleanup(self, file_doc)
		return data_import

	def test_tree_preview_and_payload_order(self):
		rows = [
			("Leaf", "0", "Division"),
			("Division", "1", "Root"),
			("Root", "1", ""),
		]
		data_import = self._get_importer(self._make_csv_file(rows))
		preview = data_import.get_preview_from_template()

		self.assertIsNotNone(preview.tree_preview)
		self.assertEqual(preview.tree_preview.total_nodes, 3)
		node_ids = [node.id for node in preview.tree_preview.nodes]
		self.assertEqual(node_ids, ["Root", "Division", "Leaf"])

		imp = Importer(self.doctype_name, data_import=data_import)
		payload_ids = [p.doc.node_name for p in imp.import_file.get_payloads_for_import()]
		self.assertEqual(payload_ids, ["Root", "Division", "Leaf"])

	def test_tree_parent_overrides_update_preview(self):
		rows = [
			("Root", "1", ""),
			("Division", "1", "Root"),
			("Leaf", "0", "Division"),
		]
		data_import = self._get_importer(self._make_csv_file(rows))

		baseline = data_import.get_preview_from_template()
		leaf = next(node for node in baseline.tree_preview.nodes if node.id == "Leaf")
		self.assertEqual(leaf.parent, "Division")
		self.assertEqual(leaf.orig_parent, "Division")

		# Move Leaf under Root via the same JSON the wizard persists.
		data_import.tree_parent_overrides = frappe.as_json({leaf.row_number: {"parent": "Root"}})
		data_import.db_set("tree_parent_overrides", data_import.tree_parent_overrides)

		preview = data_import.get_preview_from_template()
		moved = next(node for node in preview.tree_preview.nodes if node.id == "Leaf")
		self.assertEqual(moved.parent, "Root")
		self.assertEqual(moved.orig_parent, "Division")
		self.assertTrue(moved.edited)

		# Import-time cell patch must follow the same override.
		imp = Importer(self.doctype_name, data_import=data_import)
		leaf_payload = next(p for p in imp.import_file.get_payloads_for_import() if p.doc.node_name == "Leaf")
		meta = frappe.get_meta(self.doctype_name)
		self.assertEqual(leaf_payload.doc.get(meta.nsm_parent_field), "Root")

	def test_tree_import(self):
		meta = frappe.get_meta(self.doctype_name)
		parent_field = meta.nsm_parent_field

		# Delete leaves before parents — NestedSet blocks deleting a node with children.
		for name in ("Leaf", "Division", "Root"):
			frappe.delete_doc_if_exists(self.doctype_name, name)
		frappe.db.commit()  # ensure deletions are flushed to DB before import; # nosemgrep

		rows = [
			("Root", "1", ""),
			("Division", "1", "Root"),
			("Leaf", "0", "Division"),
		]
		data_import = self._get_importer(self._make_csv_file(rows))
		Importer(self.doctype_name, data_import=data_import).import_data()

		self.assertEqual(frappe.db.get_value(self.doctype_name, "Leaf", parent_field), "Division")

		# Same child-first order for teardown after the import.
		for name in ("Leaf", "Division", "Root"):
			frappe.delete_doc_if_exists(self.doctype_name, name)
		frappe.db.commit()  # nosemgrep

	def test_field_autoname_tree_skips_alias_mode(self):
		self.assertFalse(uses_tree_alias_references(self.doctype_name))
		self.assertIsNone(get_tree_alias_fieldname(self.doctype_name))

	def test_tree_preview_warns_non_group_parent(self):
		rows = [
			("Grandchild", "0", "Division"),
			("Division", "0", "Root"),
			("Root", "1", ""),
		]
		data_import = self._get_importer(self._make_csv_file(rows))
		preview = data_import.get_preview_from_template()

		division = next(node for node in preview.tree_preview.nodes if node.id == "Division")
		self.assertTrue(division.warnings)
		self.assertIn("Is Group is 0", division.warnings[0])


class TestTreeAliasDataImport(IntegrationTestCase):
	doctype_name = "Test Tree Alias Import"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls._ensure_tree_doctype()

	@classmethod
	def _ensure_tree_doctype(cls):
		if frappe.db.exists("DocType", cls.doctype_name):
			return

		from frappe.core.doctype.doctype.test_doctype import new_doctype

		dt = new_doctype(
			cls.doctype_name,
			is_tree=True,
			autoname="TAL-.#####",
			title_field="node_label",
			fields=[{"label": "Node Label", "fieldname": "node_label", "fieldtype": "Data", "reqd": 1}],
		)
		dt.allow_import = 1
		dt.insert()

	def _parent_label(self):
		meta = frappe.get_meta(self.doctype_name)
		parent_field = meta.nsm_parent_field
		return meta.get_field(parent_field).label

	def _make_csv_file(self, rows, include_id=False):
		parent_label = self._parent_label()
		if include_id:
			header = f"ID,Node Label,Is Group,{parent_label}"
		else:
			header = f"Node Label,Is Group,{parent_label}"
		lines = [header] + [",".join(row) for row in rows]
		file_doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{frappe.generate_hash(length=10)}.csv",
				"content": "\n".join(lines),
				"is_private": 1,
			}
		)
		file_doc.save(ignore_permissions=True)  # test fixture — user context is not relevant here
		return file_doc

	def _get_importer(self, file_doc, update=False, import_type=None):
		data_import = frappe.new_doc("Data Import")
		if import_type:
			data_import.import_type = import_type
		else:
			data_import.import_type = "Update Existing Records" if update else "Insert New Records"
		data_import.reference_doctype = self.doctype_name
		data_import.import_file = file_doc.file_url
		data_import.insert()
		frappe.db.commit()  # Ensure Data Import insert is persisted before subsequent operations; # nosemgrep
		_register_data_import_cleanup(self, data_import)
		_register_file_cleanup(self, file_doc)
		return data_import

	def _cleanup_docs(self, labels):
		for label in reversed(labels):
			for name in frappe.get_all(self.doctype_name, filters={"node_label": label}, pluck="name"):
				frappe.delete_doc(self.doctype_name, name, force=1)
		frappe.db.commit()  # Ensure deletions are flushed to DB before continuing; # nosemgrep

	def test_upsert_update_does_not_reset_omitted_defaults(self):
		"""UPSERT update must not overwrite fields omitted from the template with DocType defaults."""
		labels = ("Root Node",)
		self._cleanup_docs(labels)

		root = frappe.get_doc(
			{"doctype": self.doctype_name, "node_label": "Root Node", "is_group": 1}
		).insert()
		frappe.db.commit()  # nosemgrep

		rows = [(root.name, "Root Node Updated", "", "")]
		data_import = self._get_importer(self._make_csv_file(rows, include_id=True), import_type=UPSERT)
		Importer(self.doctype_name, data_import=data_import).import_data()

		self.assertEqual(frappe.db.get_value(self.doctype_name, root.name, "node_label"), "Root Node Updated")
		self.assertEqual(cint(frappe.db.get_value(self.doctype_name, root.name, "is_group")), 1)

		self._cleanup_docs(labels)

	def test_tree_alias_upsert_registers_updated_parent_for_children(self):
		"""UPSERT update path must register aliases so later rows resolve parent links."""
		meta = frappe.get_meta(self.doctype_name)
		parent_field = meta.nsm_parent_field
		labels = ("Root Node", "Child Node")
		self._cleanup_docs(labels)

		root = frappe.get_doc(
			{"doctype": self.doctype_name, "node_label": "Root Node", "is_group": 1}
		).insert()
		frappe.db.commit()  # nosemgrep

		rows = [
			(root.name, "Root Node", "1", ""),
			("", "Child Node", "0", "Root Node"),
		]
		data_import = self._get_importer(self._make_csv_file(rows, include_id=True), import_type=UPSERT)
		Importer(self.doctype_name, data_import=data_import).import_data()

		child_name = frappe.db.get_value(self.doctype_name, {"node_label": "Child Node"})
		self.assertTrue(child_name)
		self.assertEqual(frappe.db.get_value(self.doctype_name, child_name, parent_field), root.name)

		self._cleanup_docs(labels)

	def test_series_autoname_tree_uses_alias_mode(self):
		self.assertTrue(uses_tree_alias_references(self.doctype_name))
		self.assertEqual(get_tree_alias_fieldname(self.doctype_name), "node_label")

	def test_tree_alias_preview_and_payload_order(self):
		rows = [
			("Child Node", "0", "Root Node"),
			("Root Node", "1", ""),
		]
		data_import = self._get_importer(self._make_csv_file(rows))
		preview = data_import.get_preview_from_template()

		self.assertIsNotNone(preview.tree_preview)
		self.assertEqual(preview.tree_preview.total_nodes, 2)
		node_ids = [node.id for node in preview.tree_preview.nodes]
		self.assertEqual(node_ids, ["Root Node", "Child Node"])

		imp = Importer(self.doctype_name, data_import=data_import)
		header = imp.import_file.header
		payload_keys = [
			_get_tree_node_key(p.doc, header.id_fieldname, header.tree_alias_field)
			for p in imp.import_file.get_payloads_for_import()
		]
		self.assertEqual(payload_keys, ["Root Node", "Child Node"])

	def test_upsert_tree_preview_warns_missing_db_parent(self):
		rows = [("New Child", "0", "Missing Parent")]
		data_import = self._get_importer(self._make_csv_file(rows), import_type=UPSERT)
		preview = data_import.get_preview_from_template()

		child = next(node for node in preview.tree_preview.nodes if node.id == "New Child")
		self.assertTrue(
			any("Parent" in w and "not found in file" in w for w in child.warnings),
			"UPSERT should warn when an out-of-file parent is missing from the database",
		)

	def test_tree_alias_existing_db_parent_is_not_a_blocking_warning(self):
		"""Parent column aliases must resolve against DB title field, not document name."""
		from frappe.core.doctype.data_import.value_mapping import get_blocking_warnings

		existing_label = "Existing Root"
		self._cleanup_docs((existing_label, "New Child"))
		frappe.get_doc({"doctype": self.doctype_name, "node_label": existing_label, "is_group": 1}).insert()
		frappe.db.commit()  # nosemgrep

		rows = [("New Child", "0", existing_label)]
		data_import = self._get_importer(self._make_csv_file(rows))
		preview = data_import.get_preview_from_template()

		child = next(node for node in preview.tree_preview.nodes if node.id == "New Child")
		self.assertFalse(any("Parent" in w and "not found in file" in w for w in child.warnings))

		imp = Importer(self.doctype_name, data_import=data_import)
		self.assertEqual(
			get_blocking_warnings(imp.import_file.get_all_warnings(), imp.import_file, data_import), []
		)
		imp.import_data()
		self.assertTrue(frappe.db.get_value(self.doctype_name, {"node_label": "New Child"}))

		self._cleanup_docs((existing_label, "New Child"))

	def test_blocked_import_resets_status_to_pending(self):
		"""A run stopped by prechecks must stay actionable instead of sticking on In Progress."""
		self._cleanup_docs(("Orphan Child",))

		# "Ghost Parent" exists neither in the file nor in the DB, so the parent warning blocks.
		rows = [("Orphan Child", "0", "Ghost Parent")]
		data_import = self._get_importer(self._make_csv_file(rows))
		data_import.db_set("status", "In Progress")

		imp = Importer(self.doctype_name, data_import=data_import)
		imp.import_data()
		data_import.reload()

		self.assertTrue(imp.blocked_by_warnings)
		self.assertEqual(data_import.status, "Pending")
		self.assertTrue(frappe.parse_json(data_import.template_warnings or "[]"))
		self.assertFalse(frappe.db.exists(self.doctype_name, {"node_label": "Orphan Child"}))

		self._cleanup_docs(("Orphan Child",))

	def test_tree_preview_nests_subtree_with_external_db_parent(self):
		"""In-file subtree under a DB-only parent is nested in preview, not shown as orphans."""
		existing_label = "Existing Root"
		labels = (existing_label, "Branch A", "Branch B", "Branch C")
		self._cleanup_docs(labels)
		frappe.get_doc({"doctype": self.doctype_name, "node_label": existing_label, "is_group": 1}).insert()
		frappe.db.commit()  # nosemgrep

		rows = [
			("Branch C", "0", "Branch B"),
			("Branch B", "0", "Branch A"),
			("Branch A", "0", existing_label),
		]
		data_import = self._get_importer(self._make_csv_file(rows))
		preview = data_import.get_preview_from_template()

		nodes_by_id = {node.id: node for node in preview.tree_preview.nodes}
		for node_id in ("Branch A", "Branch B", "Branch C"):
			self.assertFalse(getattr(nodes_by_id[node_id], "orphan", False))
		self.assertEqual(nodes_by_id["Branch A"].depth, 0)
		self.assertEqual(nodes_by_id["Branch B"].depth, 1)
		self.assertEqual(nodes_by_id["Branch C"].depth, 2)

		self._cleanup_docs(labels)

	def test_tree_alias_shared_by_existing_records_is_not_resolved(self):
		from frappe.core.doctype.data_import.value_mapping import get_blocking_warnings

		labels = ("Shared Root", "New Child")
		self._cleanup_docs(labels)
		for _ in range(2):
			frappe.get_doc(
				{"doctype": self.doctype_name, "node_label": "Shared Root", "is_group": 1}
			).insert()
		frappe.db.commit()  # nosemgrep

		data_import = self._get_importer(self._make_csv_file([("New Child", "0", "Shared Root")]))
		preview = data_import.get_preview_from_template()

		child = next(node for node in preview.tree_preview.nodes if node.id == "New Child")
		self.assertTrue(any("not found" in w for w in child.warnings))

		imp = Importer(self.doctype_name, data_import=data_import)
		self.assertTrue(
			get_blocking_warnings(imp.import_file.get_all_warnings(), imp.import_file, data_import)
		)

		self._cleanup_docs(labels)

	def test_tree_alias_import(self):
		meta = frappe.get_meta(self.doctype_name)
		parent_field = meta.nsm_parent_field
		labels = ("Root Node", "Child Node")
		self._cleanup_docs(labels)

		rows = [
			("Child Node", "0", "Root Node"),
			("Root Node", "1", ""),
		]
		data_import = self._get_importer(self._make_csv_file(rows))
		Importer(self.doctype_name, data_import=data_import).import_data()

		root_name = frappe.db.get_value(self.doctype_name, {"node_label": "Root Node"})
		child_name = frappe.db.get_value(self.doctype_name, {"node_label": "Child Node"})
		self.assertTrue(root_name)
		self.assertTrue(child_name)
		self.assertEqual(frappe.db.get_value(self.doctype_name, child_name, parent_field), root_name)

	def test_tree_alias_import_keeps_rows_with_same_label(self):
		self._cleanup_docs(("Leaf Node",))

		rows = [("Leaf Node", "0", ""), ("Leaf Node", "0", "")]
		data_import = self._get_importer(self._make_csv_file(rows))
		with self.set_user("test@example.com"):
			Importer(self.doctype_name, data_import=data_import).import_data()

		self.assertEqual(frappe.db.count(self.doctype_name, {"node_label": "Leaf Node"}), 2)

	def test_tree_alias_preview_lists_rows_with_same_label(self):
		rows = [("Leaf Node", "0", ""), ("Leaf Node", "0", "")]
		data_import = self._get_importer(self._make_csv_file(rows))
		with self.set_user("test@example.com"):
			preview = data_import.get_preview_from_template()

		self.assertEqual(len(preview.tree_preview.nodes), 2)

	def test_tree_alias_update_resolves_parent_link(self):
		"""UPDATE imports must resolve parent aliases to document names, like INSERT."""
		meta = frappe.get_meta(self.doctype_name)
		parent_field = meta.nsm_parent_field
		labels = ("Root Node", "Child Node")
		self._cleanup_docs(labels)

		root = frappe.get_doc(
			{"doctype": self.doctype_name, "node_label": "Root Node", "is_group": 1}
		).insert()
		child = frappe.get_doc(
			{
				"doctype": self.doctype_name,
				"node_label": "Child Node",
				"is_group": 0,
				parent_field: root.name,
			}
		).insert()
		frappe.db.commit()  # nosemgrep

		rows = [(child.name, "Child Node", "1", "Root Node")]
		data_import = self._get_importer(self._make_csv_file(rows, include_id=True), update=True)
		Importer(self.doctype_name, data_import=data_import).import_data()

		self.assertEqual(frappe.db.get_value(self.doctype_name, child.name, parent_field), root.name)
		self.assertEqual(cint(frappe.db.get_value(self.doctype_name, child.name, "is_group")), 1)

		self._cleanup_docs(labels)
