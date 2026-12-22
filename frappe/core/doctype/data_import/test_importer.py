# Copyright (c) 2019, Frappe Technologies and Contributors
# License: MIT. See LICENSE
import frappe
from frappe.core.doctype.data_import.importer import Importer, build_fields_dict_for_column_matching
from frappe.tests.test_query_builder import db_type_is, run_only_if
from frappe.tests.utils import FrappeTestCase
from frappe.utils import format_duration, getdate

doctype_name = "DocType for Import"


class TestImporter(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		create_doctype_if_not_exists(
			doctype_name,
		)

	def test_data_import_from_file(self):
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

	def test_data_import_preview(self):
		import_file = get_import_file("sample_import_file")
		data_import = self.get_importer(doctype_name, import_file)
		preview = data_import.get_preview_from_template()

		self.assertEqual(len(preview.data), 4)
		self.assertEqual(len(preview.columns), 16)

	# ignored on postgres because myisam doesn't exist on pg
	@run_only_if(db_type_is.MARIADB)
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

	def test_data_import_update(self):
		existing_doc = frappe.get_doc(
			doctype=doctype_name,
			title=frappe.generate_hash(length=8),
			table_field_1=[{"child_title": "child title to update"}],
		)
		existing_doc.save()
		frappe.db.commit()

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

	def get_importer(self, doctype, import_file, update=False):
		data_import = frappe.new_doc("Data Import")
		data_import.import_type = "Insert New Records" if not update else "Update Existing Records"
		data_import.reference_doctype = doctype
		data_import.import_file = import_file.file_url
		data_import.insert()
		# Commit so that the first import failure does not rollback the Data Import insert.
		frappe.db.commit()

<<<<<<< HEAD
=======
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
			self.addCleanup(delete_docs_if_committed, "Contact", contact[0])
		self.assertEqual(data_import.reload().status, "Success")
		self.assertTrue(frappe.db.exists("Gender", gender))
		self.assertEqual(contact[1], gender)

	def test_import_does_not_create_link_records_for_skipped_rows(self):
		gender = "Data Import Test Gender Skipped"
		data_import = self._contact_import_creating_gender(gender, "Zed Skipped Test")
		data_import.append("skipped_rows", {"row_number": 2, "row_data": "[]"})
		data_import.save()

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
			self.addCleanup(delete_docs_if_committed, "Contact", contact[0])
		self.assertEqual(data_import.reload().status, "Success")
		self.assertEqual(
			frappe.db.get_value("Gender", gender, "owner"), get_user_by_email("test@example.com")
		)
		self.assertEqual(contact[1], gender)

	def test_user_without_create_permission_gets_the_link_error(self):
		gender = "Data Import Test Gender Denied"
		user = self._user_without_gender_create()
		data_import = self._contact_import_creating_gender(gender, "Zed Denied Test", owner=user)
		# the only row fails, and the rollback after it would also remove the uncommitted import and user
		frappe.db.commit()  # nosemgrep

		with self.set_user(user):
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
		self.addCleanup(delete_docs_if_committed, "Gender", gender)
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
>>>>>>> d74ecf0 (fix(data-import): check access to the import file before reading it)
		return data_import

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

<<<<<<< HEAD
=======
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
		frappe.local.job = frappe._dict(user=get_user_by_email("test@example.com"))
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
		self.addCleanup(delete_docs_if_committed, "Currency", "_Test User Language")

		with (
			self.set_user("test@example.com"),
			patch("frappe.translate.get_user_lang", return_value="de"),
		):
			self.get_importer("Currency", import_file).start_import()

		self.assertTrue(frappe.db.exists("Currency", "_Test User Language"))

	def test_invalid_link_and_select_values_warn_once_per_column(self):
		import os
		import tempfile

		from frappe.core.doctype.data_import.importer import ImportFile
		from frappe.core.doctype.data_import.value_mapping import get_blocking_warnings

		with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
			f.write("Description,Status,Allocated To\n")
			for i in range(3):
				f.write(f"Task {i},Bogus,nobody@example.com\n")
		self.addCleanup(os.remove, f.name)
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
		self.addCleanup(drop_test_doctypes, import_doctype)

		with self.set_user("test@example.com"):
			import_doc = frappe.get_doc(
				{
					"doctype": import_doctype,
					"reference_doctype": doctype_name,
					"import_type": "Insert New Records",
					"import_file": get_import_file("sample_import_file").file_url,
				}
			).insert()
			self.addCleanup(_delete_rows, "Data Import Log", {"data_import": import_doc.name})
			self.addCleanup(delete_docs_if_committed, import_doctype, import_doc.name)

			Importer(doctype_name, data_import=import_doc).import_data()

		self.assertEqual(import_doc.payload_count, 3)
		self.assertEqual(frappe.db.get_value(import_doctype, import_doc.name, "status"), "Success")
		self.assertTrue(frappe.db.exists(doctype_name, "Test"))

	def test_import_provider_creates_the_records(self):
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
		self.addCleanup(_set_default, "number_format", frappe.db.get_default("number_format"))
		frappe.db.set_default("number_format", number_format)

		import_file = frappe.get_doc(
			doctype="File",
			content=f'Currency Name,Smallest Currency Fraction Value\n_Test Number Format,"{value}"\n',
			file_name="data_import_number_format.csv",
			is_private=1,
		)
		import_file.save(ignore_permissions=True)
		_register_file_cleanup(self, import_file)
		self.addCleanup(delete_docs_if_committed, "Currency", "_Test Number Format")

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

>>>>>>> d74ecf0 (fix(data-import): check access to the import file before reading it)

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
			doctype="File", content=frappe.read_file(full_path), file_name=file_name, is_private=1
		)
		f.save(ignore_permissions=True)

	return f


def get_csv_file_path(file_name):
	return frappe.get_app_path("frappe", "core", "doctype", "data_import", "fixtures", file_name)
