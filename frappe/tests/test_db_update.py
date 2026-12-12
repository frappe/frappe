import random
from unittest.case import skipIf
from unittest.mock import patch

import frappe
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.core.utils import find
from frappe.custom.doctype.property_setter.property_setter import (
	delete_property_setter,
	make_property_setter,
)
from frappe.database import savepoint
from frappe.query_builder.utils import db_type_is
from frappe.tests import IntegrationTestCase
from frappe.tests.test_query_builder import run_only_if, unimplemented_for
from frappe.utils import cstr


class TestDBUpdate(IntegrationTestCase):
	def test_db_update(self):
		doctype = "User"
		frappe.reload_doctype("User", force=True)
		frappe.model.meta.trim_tables("User")
		make_property_setter(doctype, "bio", "fieldtype", "Text", "Data")
		make_property_setter(doctype, "middle_name", "fieldtype", "Data", "Text")
		make_property_setter(doctype, "enabled", "default", "1", "Int")

		frappe.db.updatedb(doctype)

		field_defs = get_field_defs(doctype)
		table_columns = frappe.db.get_table_columns_description(f"tab{doctype}")

		self.assertEqual(len(field_defs), len(table_columns))

		for field_def in field_defs:
			fieldname = field_def.get("fieldname")
			table_column = find(table_columns, lambda d: d.get("name") == fieldname)

			fieldtype = get_fieldtype_from_def(field_def)

			fallback_default = (
				"0" if field_def.get("fieldtype") in frappe.model.numeric_fieldtypes else "NULL"
			)
			default = field_def.default if field_def.default is not None else fallback_default

			self.assertIn(fieldtype, table_column.type, msg=f"Types not matching for {fieldname}")
			self.assertIn(cstr(table_column.default) or "NULL", [cstr(default), f"'{default}'"])

	def test_index_and_unique_constraints(self):
		doctype = "User"
		frappe.reload_doctype("User", force=True)
		frappe.model.meta.trim_tables("User")

		def _cleanup():
			# DDL and inserts in this test auto-commit, so we must explicitly undo.
			# Leaving middle_name with unique=1 breaks subsequent bench migrate runs.
			delete_property_setter(doctype, field_name="middle_name")
			frappe.db.updatedb(doctype)
			frappe.reload_doctype(doctype, force=True)

		self.addCleanup(_cleanup)

		make_property_setter(doctype, "middle_name", "unique", "1", "Check")
		frappe.db.updatedb(doctype)
		middle_name_in_table = get_table_column("User", "middle_name")
		self.assertTrue(middle_name_in_table.unique)

		make_property_setter(doctype, "middle_name", "unique", "0", "Check")
		frappe.db.updatedb(doctype)
		middle_name_in_table = get_table_column("User", "middle_name")
		self.assertFalse(middle_name_in_table.unique)

		make_property_setter(doctype, "middle_name", "search_index", "1", "Check")
		frappe.db.updatedb(doctype)
		middle_name_in_table = get_table_column("User", "middle_name")
		self.assertTrue(middle_name_in_table.index)

		make_property_setter(doctype, "middle_name", "search_index", "0", "Check")
		frappe.db.updatedb(doctype)
		middle_name_in_table = get_table_column("User", "middle_name")
		self.assertFalse(middle_name_in_table.index)

		make_property_setter(doctype, "middle_name", "search_index", "1", "Check")
		make_property_setter(doctype, "middle_name", "unique", "1", "Check")
		frappe.db.updatedb(doctype)
		middle_name_in_table = get_table_column("User", "middle_name")
		self.assertTrue(middle_name_in_table.index)
		self.assertTrue(middle_name_in_table.unique)

		make_property_setter(doctype, "middle_name", "search_index", "1", "Check")
		make_property_setter(doctype, "middle_name", "unique", "0", "Check")
		frappe.db.updatedb(doctype)
		middle_name_in_table = get_table_column("User", "middle_name")
		self.assertTrue(middle_name_in_table.index)
		self.assertFalse(middle_name_in_table.unique)

		make_property_setter(doctype, "middle_name", "search_index", "0", "Check")
		make_property_setter(doctype, "middle_name", "unique", "1", "Check")
		frappe.db.updatedb(doctype)
		middle_name_in_table = get_table_column("User", "middle_name")
		self.assertFalse(middle_name_in_table.index)
		self.assertTrue(middle_name_in_table.unique)

		# explicitly make a text index
		frappe.db.add_index(doctype, ["email_signature(200)"])
		frappe.db.updatedb(doctype)
		email_sig_column = get_table_column("User", "email_signature")
		self.assertEqual(email_sig_column.index, 1)

	def check_unique_indexes(self, doctype: str, field: str):
		if frappe.db.db_type == "postgres":
			"""Check if the column has a unique index (PostgreSQL equivalent of "SHOW INDEX ... WHERE Non_unique = 0")"""
			indexes = frappe.db.sql(
				"""
				SELECT i.relname AS index_name, a.attname AS column_name
				FROM
					pg_class t
					JOIN pg_index ix ON t.oid = ix.indrelid
					JOIN pg_class i ON i.oid = ix.indexrelid
					JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(ix.indkey)
				WHERE
					t.relname = %s
					AND a.attname = %s
					AND ix.indisunique = true
				""",
				(f"tab{doctype}", field),
				as_dict=1,
			)
		elif frappe.db.db_type == "mariadb":
			indexes = frappe.db.sql(
				f"""show index from `tab{doctype}` where column_name = '{field}' and Non_unique = 0""",
				as_dict=1,
			)
		else:
			indexes = []
			for index in frappe.db.sql(f"PRAGMA index_list(`tab{doctype}`)", as_dict=True):
				if not index.unique:
					continue
				columns = frappe.db.sql(f"PRAGMA index_info(`{index.name}`)", as_dict=True)
				if any(column.name == field for column in columns):
					indexes.append(index)
		self.assertEqual(
			len(indexes), 1, msg=f"There should be 1 index on {doctype}.{field}, found {indexes}"
		)

	@run_only_if(db_type_is.POSTGRES)
	def test_type_change_keeps_dynamic_defaults_dynamic(self):
		"""A Today/Now default must not be frozen into the column when the type changes"""

		doctype = new_doctype(
			fields=[
				{"fieldname": "starts_on", "fieldtype": "Data", "default": "Now"},
				{"fieldname": "starts_day", "fieldtype": "Data", "default": "Today"},
			]
		).insert()
		table = f"tab{doctype.name}"
		# the type change below is DDL and commits itself, so the table outlives this test's
		# rollback and has to be dropped (and that drop committed) whatever the assertions do
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.sql_ddl, f'DROP TABLE IF EXISTS "{table}" CASCADE')
		self.addCleanup(doctype.delete)

		for field in doctype.fields:
			field.fieldtype = "Datetime" if field.fieldname == "starts_on" else "Date"
		doctype.save()

		for column in ("starts_on", "starts_day"):
			expression = get_column_default_expression(table, column)
			self.assertFalse(expression, msg=f"{column} kept a frozen literal default: {expression}")

	@run_only_if(db_type_is.POSTGRES)
	def test_nullability_change_keeps_dynamic_defaults_dynamic(self):
		doctype = new_doctype(
			fields=[{"fieldname": "starts_day", "fieldtype": "Date", "default": "Today"}]
		).insert()

		doctype.fields[0].not_nullable = 1
		doctype.save()

		expression = get_column_default_expression(f"tab{doctype.name}", "starts_day")
		self.assertFalse(expression, msg=f"starts_day kept a frozen literal default: {expression}")

	def test_bigint_conversion(self):
		doctype = new_doctype(fields=[{"fieldname": "int_field", "fieldtype": "Int"}]).insert()

		with self.assertRaises(frappe.CharacterLengthExceededError):
			frappe.get_doc(doctype=doctype.name, int_field=2**62 - 1).insert()

		doctype.fields[0].length = 14
		doctype.save()
		frappe.get_doc(doctype=doctype.name, int_field=2**62 - 1).insert()

	def test_bigint_conversion_with_existing_data(self):
		# existing text data beyond int4 range must survive a Data -> Int(bigint) change; length > 11
		# maps Int to a bigint column, so the postgres USING cast has to widen to bigint too
		big_value = 2**40  # > int4 max (2,147,483,647)
		doctype = new_doctype(fields=[{"fieldname": "big_field", "fieldtype": "Data"}]).insert()
		doc = frappe.get_doc(doctype=doctype.name, big_field=str(big_value)).insert()

		doctype.fields[0].fieldtype = "Int"
		doctype.fields[0].length = 14
		doctype.save()

		self.assertEqual(frappe.db.get_value(doctype.name, doc.name, "big_field"), big_value)

	def test_int_conversion_overflow_errors_on_standard_int(self):
		# a standard Int column (int4) must still reject a value out of its range; only Int with
		# length > 11 (a bigint column) may hold it
		doctype = new_doctype(fields=[{"fieldname": "big_field", "fieldtype": "Data"}]).insert()
		frappe.get_doc(doctype=doctype.name, big_field=str(2**40)).insert()

		doctype.fields[0].fieldtype = "Int"  # no length -> standard int4 column
		with self.assertRaises(frappe.ValidationError):
			doctype.save()
		frappe.db.rollback()

	@run_only_if(db_type_is.POSTGRES)
	def test_truncating_type_change_errors_cleanly(self):
		doctype = new_doctype(fields=[{"fieldname": "notes", "fieldtype": "Text"}]).insert()
		frappe.get_doc(doctype=doctype.name, notes="x" * 200).insert()

		doctype.fields[0].fieldtype = "Data"
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be converted"):
			doctype.save()
		frappe.db.rollback()

	@run_only_if(db_type_is.POSTGRES)
	def test_float_to_check_conversion(self):
		doctype = new_doctype(fields=[{"fieldname": "flag", "fieldtype": "Float"}]).insert()
		ticked = frappe.get_doc(doctype=doctype.name, flag=1).insert()
		unticked = frappe.get_doc(doctype=doctype.name, flag=0).insert()

		doctype.fields[0].fieldtype = "Check"
		doctype.save()

		self.assertEqual(frappe.db.get_value(doctype.name, ticked.name, "flag"), 1)
		self.assertEqual(frappe.db.get_value(doctype.name, unticked.name, "flag"), 0)

	def test_type_change_to_numeric_sets_not_null(self):
		fieldtypes = {"quantity": "Int", "is_done": "Check", "amount": "Currency"}
		doctype = new_doctype(
			fields=[{"fieldname": fieldname, "fieldtype": "Data"} for fieldname in fieldtypes]
		).insert()
		doc = frappe.get_doc(doctype=doctype.name).insert()

		for field in doctype.fields:
			field.fieldtype = fieldtypes[field.fieldname]
		doctype.save()

		for fieldname in fieldtypes:
			self.assertTrue(get_table_column(doctype.name, fieldname).not_nullable, fieldname)
		self.assertEqual(frappe.db.get_value(doctype.name, doc.name, list(fieldtypes)), (0, 0, 0))

	@run_only_if(db_type_is.POSTGRES)
	def test_invalid_date_conversion_errors_cleanly(self):
		doctype = new_doctype(fields=[{"fieldname": "due_on", "fieldtype": "Data"}]).insert()
		frappe.get_doc(doctype=doctype.name, due_on="next week").insert()

		doctype.fields[0].fieldtype = "Date"
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be converted"):
			doctype.save()
		frappe.db.rollback()

	@run_only_if(db_type_is.POSTGRES)
	def test_not_nullable_type_change_with_blanks(self):
		doctype = new_doctype(
			fields=[
				{"fieldname": "time_taken", "fieldtype": "Data", "not_nullable": 1},
				{"fieldname": "due_on", "fieldtype": "Data", "not_nullable": 1},
			]
		).insert()
		doc = frappe.get_doc(doctype=doctype.name).insert()

		doctype.fields[0].fieldtype = "Duration"
		doctype.save()
		self.assertEqual(frappe.db.get_value(doctype.name, doc.name, "time_taken"), 0)

		# '' is not a date, so there is no valid not-null default for the blank
		doctype.fields[1].fieldtype = "Date"
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be converted"):
			doctype.save()
		frappe.db.rollback()

	@run_only_if(db_type_is.MARIADB)
	def test_type_change_that_would_lose_values_is_refused(self):
		for old_type, value, new_type in (
			("Text", "x" * 200, "Data"),
			("Data", "not json", "JSON"),
			("Int", 1000, "Check"),
			("Float", 9.999, "Rating"),
			("Data", "2026-02-30", "Date"),
			("Int", 5, "Date"),
		):
			with self.subTest(old_type=old_type, new_type=new_type):
				dt = new_doctype(
					fields=[{"fieldname": "value", "label": "Value", "fieldtype": old_type}]
				).insert()
				frappe.get_doc(doctype=dt.name, value=value).insert()

				dt.fields[0].fieldtype = new_type
				self.assertRaisesRegex(frappe.ValidationError, "cannot be converted", dt.save)
				frappe.db.rollback()
				self.assertEqual(frappe.get_meta(dt.name).get_field("value").fieldtype, old_type)

	@run_only_if(db_type_is.MARIADB)
	def test_default_that_mariadb_rejects_is_refused(self):
		for fieldtype, default, not_nullable in (
			("Date", "26-11-2026", 0),
			("Time", "10:75", 0),
			("Date", None, 1),
			("Datetime", "Now", 1),
			("JSON", None, 1),
		):
			with self.subTest(fieldtype=fieldtype, default=default, not_nullable=not_nullable):
				dt = new_doctype(
					autoname="autoincrement",
					fields=[
						{
							"fieldname": "due",
							"fieldtype": fieldtype,
							"default": default,
							"not_nullable": not_nullable,
						}
					],
				)
				self.assertRaisesRegex(frappe.ValidationError, "[Dd]efault value", dt.insert)
				frappe.db.rollback()
				self.assertFalse(frappe.db.exists("DocType", dt.name))

		for fieldtype, default in (("Date", "2026/11/26"), ("Time", "10:00 "), ("Date", "Today")):
			new_doctype(fields=[{"fieldname": "due", "fieldtype": fieldtype, "default": default}]).insert()

		customize_form = frappe.get_doc("Customize Form")
		customize_form.doc_type = "Note"
		customize_form.fetch_to_customize()
		customize_form.get("fields", {"fieldname": "expire_notification_on"})[0].default = "26-11-2026"
		# if the check is ever missing, roll back before a later test commits this default
		self.addCleanup(frappe.db.rollback)
		self.assertRaisesRegex(frappe.ValidationError, "[Dd]efault value", customize_form.save_customization)
		frappe.db.rollback()
		self.assertFalse(
			frappe.db.exists(
				"Property Setter",
				{"doc_type": "Note", "field_name": "expire_notification_on", "property": "default"},
			)
		)

	@run_only_if(db_type_is.MARIADB)
	def test_blank_values_are_coerced_so_the_conversion_can_proceed(self):
		"""An empty string only fails to cast because it is empty; migrate makes it the default"""

		doctype = new_doctype(fields=[{"fieldname": "amount", "fieldtype": "Data"}]).insert()
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.sql_ddl, f"DROP TABLE IF EXISTS `tab{doctype.name}`")
		self.addCleanup(doctype.delete)

		blank = frappe.get_doc(doctype=doctype.name, amount="").insert()
		priced = frappe.get_doc(doctype=doctype.name, amount="99.5").insert()
		frappe.db.commit()  # nosemgrep

		doctype.fields[0].fieldtype = "Currency"
		with patch.dict(frappe.flags, {"in_migrate": True}):
			doctype.save()

		self.assertIn("decimal", frappe.db.get_column_type(doctype.name, "amount"))
		self.assertEqual(frappe.db.get_value(doctype.name, blank.name, "amount"), 0)
		self.assertEqual(frappe.db.get_value(doctype.name, priced.name, "amount"), 99.5)

	def test_unique_index_on_install(self):
		"""Only one unique index should be added"""
		for dt in frappe.get_all("DocType", {"is_virtual": 0, "issingle": 0}, pluck="name"):
			doctype = frappe.get_meta(dt)
			fields = doctype.get("fields", filters={"unique": 1})
			for field in fields:
				with self.subTest(f"Checking index {doctype.name} - {field.fieldname}"):
					self.check_unique_indexes(doctype.name, field.fieldname)

	def test_unique_index_on_alter(self):
		"""Only one unique index should be added"""

		doctype = new_doctype(unique=1).insert()
		try:
			field = "some_fieldname"

			self.check_unique_indexes(doctype.name, field)
			doctype.fields[0].length = 142
			doctype.save()
			self.check_unique_indexes(doctype.name, field)

			doctype.fields[0].unique = 0
			doctype.save()

			doctype.fields[0].unique = 1
			doctype.save()
			self.check_unique_indexes(doctype.name, field)

			# New column with a unique index
			# This works because index name is same as fieldname.
			new_field = frappe.copy_doc(doctype.fields[0])
			new_field.fieldname = "duplicate_field"
			doctype.append("fields", new_field)
			doctype.save()
			self.check_unique_indexes(doctype.name, new_field.fieldname)
		finally:
			doctype.delete()
			frappe.db.commit()

	@run_only_if(db_type_is.POSTGRES)
	def test_manual_indexes_are_not_reported_as_search_indexes(self):
		"""A partial, covering or non-btree index is never the framework's search index"""

		doctype = new_doctype(
			fields=[
				{"fieldname": "status", "fieldtype": "Data"},
				{"fieldname": "payload", "fieldtype": "Data"},
			]
		).insert()
		table = f"tab{doctype.name}"
		# add_index is DDL and commits itself, so the table outlives this test's rollback and has
		# to be dropped (and that drop committed) whatever the assertions do
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.sql_ddl, f'DROP TABLE IF EXISTS "{table}" CASCADE')
		self.addCleanup(doctype.delete)
		self.addCleanup(delete_property_setter, doctype.name, "search_index")

		for index_name, kwargs in (
			("zz_partial_idx", {"where": "status <> 'done'"}),
			("zz_covering_idx", {"include": ["payload"]}),
			("zz_trigram_idx", {"using": "gin_trgm"}),
		):
			frappe.db.add_index(doctype.name, ["status"], index_name=index_name, **kwargs)
			column = get_table_column(doctype.name, "status")
			frappe.db.sql_ddl(f'DROP INDEX IF EXISTS "{index_name}"')
			self.assertFalse(column.index, msg=f"{index_name} was taken for the search index")
		self.assertFalse(frappe.get_meta(doctype.name).get_field("status").search_index)

		# but a plain btree index on the column is exactly that
		frappe.db.add_index(doctype.name, ["status"])
		self.assertTrue(get_table_column(doctype.name, "status").index)

	@run_only_if(db_type_is.POSTGRES)
	def test_manual_index_on_one_field_survives_alter(self):
		"""A plain index added by hand on one field is kept by the next alter"""

		doctype = new_doctype(fields=[{"fieldname": "status", "fieldtype": "Data"}]).insert()
		# add_index is DDL and commits itself, so undo what it leaves behind
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.sql_ddl, f"DROP TABLE IF EXISTS `tab{doctype.name}`")
		self.addCleanup(doctype.delete)
		self.addCleanup(delete_property_setter, doctype.name, "search_index")

		frappe.db.add_index(doctype.name, ["status"])
		self.assertEqual(
			frappe.db.get_value(
				"Property Setter",
				{"doc_type": doctype.name, "field_name": "status", "property": "search_index"},
				"value",
			),
			"1",
		)
		frappe.db.updatedb(doctype.name)
		self.assertTrue(get_table_column(doctype.name, "status").index)

	def test_unique_index_name_is_scoped_to_its_table(self):
		"""Two doctypes sharing a unique fieldname must each get their own enforced index"""

		first = new_doctype(unique=1).insert()
		second = new_doctype(unique=1).insert()
		try:
			# the alter path (as opposed to table creation) is what names the index itself
			for doctype in (first, second):
				doctype.fields[0].unique = 0
				doctype.save()
				doctype.fields[0].unique = 1
				doctype.save()

			for doctype in (first, second):
				self.check_unique_indexes(doctype.name, "some_fieldname")
		finally:
			first.delete()
			second.delete()
			frappe.db.commit()

	def test_unique_index_on_field_with_search_index(self):
		"""Unique index must be created even when the field already has a search index"""

		doctype = new_doctype(
			fields=[{"fieldname": "bill_no", "fieldtype": "Data", "search_index": 1}]
		).insert()
		try:
			doctype.fields[0].unique = 1
			doctype.save()
			self.check_unique_indexes(doctype.name, "bill_no")

			frappe.get_doc(doctype=doctype.name, bill_no="INV-001").insert()
			# the duplicate insert aborts the transaction on postgres; the savepoint lets the
			# finally cleanup (and later tests sharing the connection) still run
			with savepoint():
				with self.assertRaises(frappe.UniqueValidationError):
					frappe.get_doc(doctype=doctype.name, bill_no="INV-001").insert()
				# recover transaction to continue other tests
				raise Exception
		finally:
			doctype.delete(force=True)
			frappe.db.commit()  # nosemgrep

	@run_only_if(db_type_is.POSTGRES)
	def test_unique_index_on_duplicate_blank_values(self):
		# blanks pass the DocType's duplicate check, so the index creation itself fails
		doctype = new_doctype().insert()
		for _ in range(2):
			frappe.get_doc(doctype=doctype.name, some_fieldname="").insert()

		doctype.fields[0].unique = 1
		with self.assertRaisesRegex(frappe.ValidationError, "some_fieldname field cannot be set as unique"):
			doctype.save()
		frappe.db.rollback()

	@run_only_if(db_type_is.MARIADB)
	def test_drop_index_for_accent_colliding_fields(self):
		# removing two fields whose names collide under the collation must not fail schema sync
		doctype = new_doctype(
			fields=[
				{"fieldname": "some_fieldname", "fieldtype": "Data"},
				{"fieldname": "patrimonio", "fieldtype": "Data", "unique": 1},
				{"fieldname": "patrimônio", "fieldtype": "Data", "unique": 1},
			]
		).insert()
		try:
			self.assertTrue(self.get_unique_index(doctype.name, "patrimonio"))
			self.assertTrue(self.get_unique_index(doctype.name, "patrimônio"))

			doctype.fields = [f for f in doctype.fields if f.fieldname not in ("patrimonio", "patrimônio")]
			doctype.save()

			self.assertFalse(self.get_unique_index(doctype.name, "patrimonio"))
			self.assertFalse(self.get_unique_index(doctype.name, "patrimônio"))
		finally:
			# DDL in this test auto-commits, so the cleanup delete must be committed explicitly
			doctype.delete()
			frappe.db.commit()  # nosemgrep

	def get_unique_index(self, doctype: str, column: str):
		# binary match so colliding names are compared exactly
		return frappe.db.sql(
			f"show index from `tab{doctype}` where column_name = binary %s and Non_unique = 0", column
		)

	@run_only_if(db_type_is.POSTGRES)
	def test_drop_unique_with_truncated_constraint_name(self):
		"""Unique indexes are found by column, as postgres truncates long constraint names"""
		doctype = new_doctype(
			"Test Unique Drop " + frappe.generate_hash(length=25),
			fields=[
				{"fieldname": "membership_card_number", "fieldtype": "Data", "unique": 1},
				{"fieldname": "membership_card_serial", "fieldtype": "Data", "unique": 1},
			],
		).insert()

		doctype.fields[0].unique = 0
		doctype.fields = [f for f in doctype.fields if f.fieldname != "membership_card_serial"]
		doctype.save()

		for fieldname in ("membership_card_number", "membership_card_serial"):
			self.assertFalse(get_table_column(doctype.name, fieldname).unique, msg=fieldname)

	@run_only_if(db_type_is.POSTGRES)
	def test_rename_doctype_renames_its_indexes(self):
		"""Both the renamed doctype and a new one under its old name keep syncing their own indexes"""
		old_name = "Test Index Rename " + frappe.generate_hash(length=10)
		fields = [
			{"fieldname": "membership_card_number", "fieldtype": "Data", "search_index": 1},
			{"fieldname": "membership_card_serial", "fieldtype": "Data"},
		]
		doctype = new_doctype(old_name, fields=fields).insert()
		# the alter path names the unique index itself, unlike an inline UNIQUE at create
		doctype.fields[1].unique = 1
		doctype.save()

		renamed = frappe.get_doc(
			"DocType", frappe.rename_doc("DocType", old_name, f"{old_name} Moved", force=True)
		)
		renamed.fields[0].search_index = 0
		renamed.fields[1].unique = 0
		renamed.save()
		self.assertFalse(get_table_column(renamed.name, "membership_card_number").index)
		self.assertFalse(get_table_column(renamed.name, "membership_card_serial").unique)

		recreated = new_doctype(old_name, fields=fields).insert()
		recreated.fields[1].unique = 1
		recreated.save()
		self.assertTrue(get_table_column(old_name, "membership_card_number").index)
		self.assertTrue(get_table_column(old_name, "membership_card_serial").unique)

	def test_uuid_varchar_migration(self):
		doctype = new_doctype().insert()
		doctype.autoname = "UUID"
		doctype.save()
		self.assertEqual(frappe.db.get_column_type(doctype.name, "name"), "uuid")

		doc = frappe.new_doc(doctype.name).insert()

		doctype.autoname = "hash"
		doctype.save()
		varchar = "varchar" if frappe.db.db_type in ("mariadb", "sqlite") else "character varying"
		self.assertIn(varchar, frappe.db.get_column_type(doctype.name, "name"))
		doc.reload()  # ensure that docs are still accesible

	def test_uuid_link_field(self):
		uuid_doctype = new_doctype().update({"autoname": "UUID"}).insert()
		self.assertEqual(frappe.db.get_column_type(uuid_doctype.name, "name"), "uuid")

		link = "link_field"
		referring_doctype = new_doctype(
			fields=[{"fieldname": link, "fieldtype": "Link", "options": uuid_doctype.name}]
		).insert()

		self.assertEqual(frappe.db.get_column_type(referring_doctype.name, link), "uuid")

	@run_only_if(db_type_is.POSTGRES)
	def test_uuid_link_field_on_alter(self):
		uuid_doctype = new_doctype().update({"autoname": "UUID"}).insert()
		target = frappe.new_doc(uuid_doctype.name).insert()
		doctype = new_doctype(fields=[{"fieldname": "link_field", "fieldtype": "Data"}]).insert()
		linked = frappe.get_doc(doctype=doctype.name, link_field=target.name).insert()
		blank = frappe.get_doc(doctype=doctype.name, link_field="").insert()

		doctype.fields[0].fieldtype = "Link"
		doctype.fields[0].options = uuid_doctype.name
		doctype.save()

		self.assertEqual(frappe.db.get_column_type(doctype.name, "link_field"), "uuid")
		self.assertEqual(frappe.db.get_value(doctype.name, linked.name, "link_field"), target.name)
		self.assertIsNone(frappe.db.get_value(doctype.name, blank.name, "link_field"))

	@unimplemented_for(db_type_is.SQLITE)
	def test_trim_table_keeps_generated_column(self):
		doctype = new_doctype().insert()
		column = f"key_{frappe.generate_hash(length=6)}"
		frappe.db.sql_ddl(
			f"ALTER TABLE `tab{doctype.name}` ADD COLUMN `{column}` VARCHAR(140)"
			" GENERATED ALWAYS AS (UPPER(`some_fieldname`)) STORED"
		)
		self.assertNotIn(column, frappe.model.meta.trim_table(doctype.name))

	def test_varchar_length(self):
		from frappe.database.schema import add_column

		test_doc = new_doctype().insert()
		col_name = f"col_{frappe.generate_hash(length=4)}"
		add_column(test_doc.name, fieldtype="Data", column_name=col_name, length=50)
		if frappe.db.db_type == "sqlite":
			column_type = frappe.db.get_column_type(test_doc.name, col_name)
			length = int(column_type.removeprefix("varchar(").removesuffix(")"))
		else:
			length = frappe.db.sql(
				f"SELECT CHARACTER_MAXIMUM_LENGTH FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'tab{test_doc.name}' AND COLUMN_NAME = '{col_name}' ",
			)[0][0]
		self.assertEqual(length, 64)

	def test_trim_table_drops_every_orphaned_column(self):
		from frappe.database.schema import add_column

		doctype = new_doctype().insert()
		table = f"tab{doctype.name}"
		# the DDL below commits itself, so the table outlives this test's rollback
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.sql_ddl, f"DROP TABLE IF EXISTS `{table}`")
		self.addCleanup(doctype.delete)

		orphaned_columns = ["orphan_one", "orphan_two"]
		for column in orphaned_columns:
			add_column(doctype.name, column_name=column, fieldtype="Data")
		# SQLite can't drop an indexed column, so trim has to drop these indexes first
		frappe.db.sql_ddl(f"CREATE INDEX `{table}_orphan` ON `{table}` (`orphan_one`)")
		frappe.db.sql_ddl(f"CREATE INDEX `{table}_mixed` ON `{table}` (`some_fieldname`, `orphan_two`)")
		frappe.db.sql_ddl(f"CREATE INDEX `{table}_kept` ON `{table}` (`some_fieldname`)")

		dropped_columns = frappe.model.meta.trim_table(doctype.name, dry_run=False)

		self.assertCountEqual(dropped_columns, orphaned_columns)
		for column in orphaned_columns:
			self.assertFalse(frappe.db.has_column(doctype.name, column))
		self.assertTrue(frappe.db.has_index(table, f"{table}_kept"))

	@unimplemented_for(db_type_is.SQLITE)
	def test_generated_column_keeps_unique_index(self):
		"""A generated column is never a deleted field, so sync must keep its unique index"""
		doctype = new_doctype().insert()
		table = f"tab{doctype.name}"
		column = f"key_{frappe.generate_hash(length=6)}"
		frappe.db.sql_ddl(
			f"ALTER TABLE `{table}` ADD COLUMN `{column}` VARCHAR(140)"
			" GENERATED ALWAYS AS (UPPER(`some_fieldname`)) STORED"
		)
		frappe.db.sql_ddl(f"CREATE UNIQUE INDEX `unique_{column}` ON `{table}` (`{column}`)")

		frappe.db.updatedb(doctype.name)
		self.assertTrue(frappe.db.has_index(table, f"unique_{column}"))


class TestDBUpdateSanityChecks(IntegrationTestCase):
	@skipIf(
		(frappe.conf.db_type == "sqlite"),
		"Not for SQLite for now",
	)
	def test_no_unnecessary_migrates(self):
		doctypes = frappe.get_all("DocType", {"is_virtual": 0, "custom": 0}, pluck="name")

		# Migrating all doctypes takes way too long of a time.
		# NOTE: This test mostly won't be flaky, if it fails randomly, it is because it tests
		# randomly.
		# DO NOT IGNORE FAILURES.
		random.shuffle(doctypes)
		doctypes = doctypes[:20]

		for doctype in doctypes:
			with self.subTest(f"Check {doctype}"):
				frappe.reload_doctype(doctype, force=True)
				with self.assertQueryCount(0, query_type=("alter",)):
					frappe.reload_doctype(doctype, force=True)


def get_fieldtype_from_def(field_def):
	fieldtuple = frappe.db.type_map.get(field_def.fieldtype, ("", 0))
	fieldtype = fieldtuple[0]
	if fieldtype in ("varchar", "datetime"):
		fieldtype += f"({field_def.length or fieldtuple[1]})"
	return fieldtype


def get_field_defs(doctype):
	meta = frappe.get_meta(doctype, cached=False)
	field_defs = meta.get_fieldnames_with_value(True)
	field_defs += get_other_fields_meta(meta)
	return field_defs


def get_other_fields_meta(meta):
	default_fields_map = {
		"name": ("Data", 0),
		"owner": ("Data", 0),
		"modified_by": ("Data", 0),
		"creation": ("Datetime", 0),
		"modified": ("Datetime", 0),
		"idx": ("Int", 8),
		"docstatus": ("Check", 0),
	}

	optional_fields = frappe.db.OPTIONAL_COLUMNS
	if meta.track_seen:
		optional_fields.append("_seen")

	child_table_fields_map = {}
	if meta.istable:
		child_table_fields_map.update({field: ("Data", 0) for field in frappe.db.CHILD_TABLE_COLUMNS})

	optional_fields_map = {field: ("Text", 0) for field in optional_fields}
	fields = dict(default_fields_map, **optional_fields_map, **child_table_fields_map)
	return [
		frappe._dict({"fieldname": field, "fieldtype": _type, "length": _length})
		for field, (_type, _length) in fields.items()
	]


def get_table_column(doctype, fieldname):
	table_columns = frappe.db.get_table_columns_description(f"tab{doctype}")
	return find(table_columns, lambda d: d.get("name") == fieldname)


def get_column_default_expression(table, column):
	return frappe.db.sql(
		"""SELECT pg_get_expr(d.adbin, d.adrelid)
		FROM pg_attrdef d
		JOIN pg_class c ON c.oid = d.adrelid
		JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = d.adnum
		WHERE c.relname = %s AND a.attname = %s""",
		(table, column),
		pluck=True,
	)
