# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import datetime
import sqlite3
from decimal import Decimal
from math import ceil
from random import choice
from unittest.mock import patch
from zoneinfo import ZoneInfo

import frappe
from frappe.core.utils import find
from frappe.custom.doctype.custom_field.custom_field import create_custom_field
from frappe.database import get_db, savepoint
from frappe.database.database import get_query_execution_timeout
from frappe.database.utils import FallBackDateTimeStr, convert_backtick_identifiers
from frappe.query_builder import Field
from frappe.query_builder.functions import Concat_ws
from frappe.tests import IntegrationTestCase, UnitTestCase, timeout
from frappe.tests.test_query_builder import db_type_is, run_only_if, unimplemented_for
from frappe.tests.utils import delete_committed_docs
from frappe.utils import add_days, get_user_by_email, now, random_string, set_request
from frappe.utils.data import now_datetime
from frappe.utils.testutils import clear_custom_fields


class TestDB(IntegrationTestCase):
	def test_datetime_format(self):
		now_str = now()
		self.assertEqual(frappe.db.format_datetime(None), FallBackDateTimeStr)
		self.assertEqual(frappe.db.format_datetime(now_str), now_str)

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_busy_timeout_allows_short_writer_contention(self):
		self.assertEqual(frappe.db.sql("PRAGMA busy_timeout")[0][0], 15_000)

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_restore_discards_wal_of_replaced_database(self):
		import tempfile
		from pathlib import Path

		from frappe.database.sqlite.setup_db import copy_db

		with tempfile.TemporaryDirectory() as directory:
			site = Path(directory)
			(site / "db").mkdir()
			source = site / "backup.db"
			with sqlite3.connect(source) as connection:
				connection.execute("create table restored (value text)")
				connection.execute("insert into restored values ('from backup')")
			destination = site / "db" / "restore_test.db"
			destination.write_bytes(b"old database")
			for suffix in ("-wal", "-shm"):
				Path(f"{destination}{suffix}").write_bytes(b"stale")

			with (
				patch.object(frappe, "get_site_path", return_value=directory),
				patch.dict(frappe.local.conf, {"db_name": "restore_test"}),
			):
				copy_db(source)

			self.assertFalse(Path(f"{destination}-wal").exists())
			self.assertFalse(Path(f"{destination}-shm").exists())
			with sqlite3.connect(destination) as connection:
				self.assertEqual(
					connection.execute("select value from restored").fetchall(), [("from backup",)]
				)

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_write_request_takes_writer_lock_at_begin(self):
		previous_request = getattr(frappe.local, "request", None)
		self.addCleanup(setattr, frappe.local, "request", previous_request)
		set_request(method="POST", path="/api/method/ping")

		db = get_db(cur_db_name=frappe.conf.db_name)
		db.connect()
		self.addCleanup(db.close)
		other = sqlite3.connect(db.get_db_path(), timeout=0)
		self.addCleanup(other.close)

		with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
			other.execute("BEGIN IMMEDIATE")

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_read_request_does_not_take_writer_lock(self):
		previous_request = getattr(frappe.local, "request", None)
		self.addCleanup(setattr, frappe.local, "request", previous_request)
		set_request(method="GET", path="/api/method/ping")

		db = get_db(cur_db_name=frappe.conf.db_name)
		db.connect()
		self.addCleanup(db.close)
		other = sqlite3.connect(db.get_db_path(), timeout=0)
		self.addCleanup(other.close)

		other.execute("BEGIN IMMEDIATE")
		other.rollback()

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_write_request_callbacks_run_before_writer_lock_is_retaken(self):
		previous_request = getattr(frappe.local, "request", None)
		self.addCleanup(setattr, frappe.local, "request", previous_request)
		set_request(method="POST", path="/api/method/ping")

		db = get_db(cur_db_name=frappe.conf.db_name)
		db.connect()
		self.addCleanup(db.close)
		other = sqlite3.connect(db.get_db_path(), timeout=0)
		self.addCleanup(other.close)

		def take_and_release_writer_lock():
			other.execute("BEGIN IMMEDIATE")
			other.rollback()

		for end_transaction, callbacks in ((db.commit, db.after_commit), (db.rollback, db.after_rollback)):
			ran = []
			callbacks.add(take_and_release_writer_lock)
			callbacks.add(lambda: ran.append(1))
			end_transaction()
			self.assertEqual(ran, [1])
			with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
				other.execute("BEGIN IMMEDIATE")

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_handled_write_request_does_not_retake_writer_lock(self):
		previous_request = getattr(frappe.local, "request", None)
		self.addCleanup(setattr, frappe.local, "request", previous_request)
		self.addCleanup(frappe.local.flags.pop, "request_handled", None)
		set_request(method="POST", path="/api/method/ping")

		db = get_db(cur_db_name=frappe.conf.db_name)
		db.connect()
		self.addCleanup(db.close)
		other = sqlite3.connect(db.get_db_path(), timeout=0)
		self.addCleanup(other.close)

		frappe.local.flags.request_handled = True
		db.commit()
		other.execute("BEGIN IMMEDIATE")
		other.rollback()

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_add_index_keeps_single_quoted_column_index(self):
		self.addCleanup(frappe.db.sql_ddl, "DROP INDEX IF EXISTS `todo_quoted_reference_name_index`")
		self.addCleanup(
			frappe.db.delete,
			"Property Setter",
			{"doc_type": "ToDo", "field_name": "reference_name", "property": "search_index"},
		)
		frappe.db.add_index("ToDo", ["`reference_name`"], "todo_quoted_reference_name_index")
		self.assertEqual(
			frappe.db.get_value(
				"Property Setter",
				{"doc_type": "ToDo", "field_name": "reference_name", "property": "search_index"},
				"value",
			),
			"1",
		)

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_add_index_accepts_quoted_columns(self):
		frappe.db.add_index("ToDo", ["`status`", "allocated_to"], "todo_quoted_status_index")
		self.assertTrue(frappe.db.has_index("tabToDo", "todo_quoted_status_index"))
		frappe.db.sql_ddl("DROP INDEX IF EXISTS `todo_quoted_status_index`")

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_binds_uuid_values(self):
		from uuid import uuid4

		value = uuid4()
		self.assertEqual(frappe.db.sql("select %s", (value,))[0][0], str(value))

	@run_only_if(db_type_is.MARIADB)
	def test_get_column_type(self):
		desc_data = frappe.db.sql("desc `tabUser`", as_dict=1)
		user_name_type = find(desc_data, lambda x: x["Field"] == "name")["Type"]
		self.assertEqual(frappe.db.get_column_type("User", "name"), user_name_type)

	def test_get_database_size(self):
		self.assertIsInstance(frappe.db.get_database_size(), (float, int))

	def test_get_tables_cached(self):
		frappe.client_cache.delete_keys("db_tables*")
		tables = frappe.db.get_tables(cached=True)
		self.assertIn("tabDocType", tables)
		with self.assertQueryCount(0):
			self.assertEqual(frappe.db.get_tables(cached=True), tables)
		with self.assertQueryCount(1):
			frappe.db.get_tables(cached=False)

	@run_only_if(db_type_is.POSTGRES)
	def test_rollback_after_ddl_clears_schema_cache(self):
		# postgres DDL is transactional: what was cached after it must not outlive a rollback
		doctype = "Schema Cache Test"
		frappe.db.sql('CREATE TABLE "tabSchema Cache Test" ("name" varchar(140))')
		self.assertTrue(frappe.db.table_exists(doctype))
		self.assertEqual(frappe.db.get_db_table_columns(f"tab{doctype}"), ["name"])

		frappe.db.rollback()

		self.assertFalse(frappe.db.table_exists(doctype))
		self.assertEqual(frappe.db.get_db_table_columns(f"tab{doctype}"), [])

	@unimplemented_for(db_type_is.SQLITE)
	def test_db_statement_execution_timeout(self):
		frappe.db.set_execution_timeout(2)
		# Setting 0 means no timeout.
		self.addCleanup(frappe.db.set_execution_timeout, 0)

		try:
			savepoint = "statement_timeout"
			frappe.db.savepoint(savepoint)
			frappe.db.multisql(
				{
					"mariadb": "select sleep(10)",
					"postgres": "select pg_sleep(10)",
				}
			)
		except Exception as e:
			self.assertTrue(frappe.db.is_statement_timeout(e), f"exepcted {e} to be timeout error")
			frappe.db.rollback(save_point=savepoint)
		else:
			frappe.db.rollback(save_point=savepoint)
			self.fail("Long running queries not timing out")

	@patch.dict(frappe.conf, {"http_timeout": 20, "enable_db_statement_timeout": 1})
	def test_db_timeout_computation(self):
		set_request(method="GET", path="/")
		self.assertEqual(get_query_execution_timeout(), 30)
		frappe.local.request = None
		self.assertEqual(get_query_execution_timeout(), 0)

	def test_get_value(self):
		self.assertEqual(frappe.db.get_value("User", {"name": ["=", "Administrator"]}), "Administrator")
		self.assertEqual(frappe.db.get_value("User", {"name": ["like", "Admin%"]}), "Administrator")
		self.assertNotEqual(frappe.db.get_value("User", {"name": ["!=", "Guest"]}), "Guest")
		self.assertEqual(
			frappe.db.get_value("User", {"name": ["<", "Adn"]}),
			frappe.db.sql("""SELECT name FROM `tabUser` WHERE name < 'Adn' ORDER BY creation DESC""")[0][0],
		)
		self.assertEqual(
			frappe.db.get_value("User", {"name": ["<=", "Administrator"]}),
			frappe.db.sql(
				"""SELECT name FROM `tabUser` WHERE name <= 'Administrator' ORDER BY creation DESC"""
			)[0][0],
		)
		self.assertEqual(
			frappe.db.get_value("User", {}, [{"MAX": "name"}], order_by=None),
			frappe.db.sql("SELECT Max(name) FROM tabUser")[0][0],
		)
		self.assertEqual(
			frappe.db.get_value("User", {}, [{"MIN": "name"}], order_by=None),
			frappe.db.sql("SELECT Min(name) FROM tabUser")[0][0],
		)
		locking_query = frappe.db.get_value(
			"User", Field("name") == "Administrator", for_update=True, run=False
		).lower()
		if frappe.db.db_type == "sqlite":
			self.assertNotIn("for update", locking_query)
		else:
			self.assertIn("for update", locking_query)
		user_doctype = frappe.qb.DocType("User")
		self.assertEqual(
			frappe.qb.from_(user_doctype).select(user_doctype.name, user_doctype.email).run(),
			frappe.db.get_values(
				user_doctype,
				filters={},
				fieldname=[user_doctype.name, user_doctype.email],
				order_by=None,
			),
		)
		self.assertEqual(
			frappe.db.sql("""SELECT name FROM `tabUser` WHERE name > 'A' ORDER BY creation DESC""")[0][0],
			frappe.db.get_value("User", {"name": [">", "A"]}),
		)

		self.assertEqual(
			frappe.db.sql("""SELECT name FROM `tabUser` WHERE name >= 'G' ORDER BY creation DESC""")[0][0],
			frappe.db.get_value("User", {"name": [">=", "G"]}),
		)
		self.assertEqual(
			frappe.db.get_values(
				"User",
				filters={"name": "Administrator"},
				distinct=True,
				fieldname="email",
			),
			frappe.qb.from_(user_doctype)
			.where(user_doctype.name == "Administrator")
			.select("email")
			.distinct()
			.run(),
		)

		self.assertIn(
			"concat_ws",
			frappe.db.get_value(
				"User",
				filters={"name": "Administrator"},
				fieldname=Concat_ws(" ", "LastName"),
				run=False,
			).lower(),
		)
		self.assertEqual(
			frappe.db.sql("select email from tabUser where name='Administrator' order by creation DESC"),
			frappe.db.get_values("User", filters=[["name", "=", "Administrator"]], fieldname="email"),
		)

		# test multiple orderby's
		delimiter = "`" if frappe.db.db_type == "mariadb" else '"'
		self.assertIn(
			"ORDER BY {deli}creation{deli} DESC,{deli}modified{deli} ASC,{deli}name{deli} DESC".format(
				deli=delimiter
			),
			frappe.db.get_value("DocType", "DocField", order_by="creation desc, modified asc, name", run=0),
		)

		# Test with list of fields and cache=True
		result = frappe.db.get_value("User", "Administrator", ["name", "email"], cache=True)
		self.assertEqual(result, ("Administrator", "admin@example.com"))
		# Verify cache hit - second call should not execute any queries
		with self.assertQueryCount(0):
			cached_result = frappe.db.get_value("User", "Administrator", ["name", "email"], cache=True)
		self.assertEqual(result, cached_result)

	def test_escape(self):
		frappe.db.escape("香港濟生堂製藥有限公司 - IT".encode())

	def test_get_single_value(self):
		# setup
		values_dict = {
			"Float": 1.5,
			"Int": 1,
			"Percent": 55.5,
			"Currency": 12.5,
			"Data": "Test",
			"Date": datetime.datetime.now().date(),
			"Datetime": datetime.datetime.now(),
			"Time": datetime.timedelta(hours=9, minutes=45, seconds=10),
		}
		test_inputs = [{"fieldtype": fieldtype, "value": value} for fieldtype, value in values_dict.items()]
		for fieldtype in values_dict:
			create_custom_field(
				"Print Settings",
				{
					"fieldname": f"test_{fieldtype.lower()}",
					"label": f"Test {fieldtype}",
					"fieldtype": fieldtype,
				},
			)

		# test
		for inp in test_inputs:
			fieldname = f"test_{inp['fieldtype'].lower()}"
			frappe.db.set_single_value("Print Settings", fieldname, inp["value"])
			self.assertEqual(frappe.db.get_single_value("Print Settings", fieldname), inp["value"])

		# teardown
		clear_custom_fields("Print Settings")

	def test_get_single_value_destructuring(self):
		[[lang, date_format]] = frappe.db.get_values_from_single(
			["language", "date_format"], None, "System Settings"
		)
		self.assertEqual(lang, frappe.db.get_single_value("System Settings", "language"))
		self.assertEqual(date_format, frappe.db.get_single_value("System Settings", "date_format"))

	def test_casted_get_value_singles(self):
		telemetry = frappe.db.get_value("System Settings", None, "enable_telemetry")
		self.assertEqual(type(telemetry), int)
		telemetry = frappe.db.get_value("System Settings", "System Settings", "enable_telemetry")
		self.assertEqual(type(telemetry), int)

		# Edge case in calling get_value
		dt_name = frappe.db.get_value("DocType", "DocType", "name")
		self.assertEqual(dt_name, "DocType")

		timestamp = frappe.db.get_value("System Settings", None, "modified")
		self.assertEqual(type(timestamp), datetime.datetime)

	def test_singles_get_values_variant(self):
		[[lang, date_format]] = frappe.db.get_values("System Settings", fieldname=["language", "date_format"])
		self.assertEqual(lang, frappe.db.get_single_value("System Settings", "language"))
		self.assertEqual(date_format, frappe.db.get_single_value("System Settings", "date_format"))

	def test_get_value_casts_singles(self):
		doc = frappe.get_doc("System Settings")
		results = frappe.db.get_value("System Settings", None, ["language", "date_format"], as_dict=True)
		self.assertEqual(doc.language, results.language)
		self.assertEqual(doc.date_format, results.date_format)

		# Multiple fields as ordered result
		doc = frappe.get_doc("System Settings")
		[lang, date_format] = frappe.db.get_value("System Settings", None, ["language", "date_format"])
		self.assertEqual(doc.language, lang)
		self.assertEqual(doc.date_format, date_format)

		# single field as dict
		results = frappe.db.get_value("System Settings", None, "enable_telemetry", as_dict=True)
		self.assertEqual(results, {"enable_telemetry": doc.enable_telemetry})

	def test_log_touched_tables(self):
		frappe.flags.in_migrate = True
		frappe.flags.touched_tables = set()
		frappe.db.set_single_value("System Settings", "backup_limit", 5)
		self.assertIn("tabSingles", frappe.flags.touched_tables)

		frappe.flags.touched_tables = set()
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Random Description"})
		todo.save()
		self.assertIn("tabToDo", frappe.flags.touched_tables)

		frappe.flags.touched_tables = set()
		todo.description = "Another Description"
		todo.save()
		self.assertIn("tabToDo", frappe.flags.touched_tables)

		if frappe.db.db_type != "postgres":
			frappe.flags.touched_tables = set()
			frappe.db.sql("UPDATE tabToDo SET description = 'Updated Description' WHERE name = %s", todo.name)
			self.assertNotIn("tabToDo SET", frappe.flags.touched_tables)
			self.assertIn("tabToDo", frappe.flags.touched_tables)

		frappe.flags.touched_tables = set()
		todo.delete()
		self.assertIn("tabToDo", frappe.flags.touched_tables)
		frappe.flags.in_migrate = False
		frappe.flags.touched_tables.clear()

	def test_log_touched_tables_for_custom_field(self):
		drop_custom_field("ToDo", "todo_custom_field")
		frappe.flags.in_migrate = True
		frappe.flags.touched_tables = set()
		create_custom_field("ToDo", {"label": "ToDo Custom Field"})
		self.addCleanup(drop_custom_field, "ToDo", "todo_custom_field")
		self.assertIn("tabToDo", frappe.flags.touched_tables)
		self.assertIn("tabCustom Field", frappe.flags.touched_tables)
		frappe.flags.in_migrate = False
		frappe.flags.touched_tables.clear()

	def test_db_keywords_as_fields(self):
		"""Tests if DB keywords work as docfield names. If they're wrapped with grave accents."""
		# Using random.choices, picked out a list of 40 keywords for testing
		all_keywords = {
			"sqlite": ["SELECT"],
			"mariadb": [
				"CHARACTER",
				"DELAYED",
				"LINES",
				"EXISTS",
				"YEAR_MONTH",
				"LOCALTIME",
				"BOTH",
				"MEDIUMINT",
				"LEFT",
				"BINARY",
				"DEFAULT",
				"KILL",
				"WRITE",
				"SQL_SMALL_RESULT",
				"CURRENT_TIME",
				"CROSS",
				"INHERITS",
				"SELECT",
				"TABLE",
				"ALTER",
				"CURRENT_TIMESTAMP",
				"XOR",
				"CASE",
				"ALL",
				"WHERE",
				"INT",
				"TO",
				"SOME",
				"DAY_MINUTE",
				"ERRORS",
				"OPTIMIZE",
				"REPLACE",
				"HIGH_PRIORITY",
				"VARBINARY",
				"HELP",
				"IS",
				"CHAR",
				"DESCRIBE",
				"KEY",
			],
			"postgres": [
				"WORK",
				"LANCOMPILER",
				"REAL",
				"HAVING",
				"REPEATABLE",
				"DATA",
				"USING",
				"BIT",
				"DEALLOCATE",
				"SERIALIZABLE",
				"CURSOR",
				"INHERITS",
				"ARRAY",
				"TRUE",
				"IGNORE",
				"PARAMETER_MODE",
				"ROW",
				"CHECKPOINT",
				"SHOW",
				"BY",
				"SIZE",
				"SCALE",
				"UNENCRYPTED",
				"WITH",
				"AND",
				"CONVERT",
				"FIRST",
				"SCOPE",
				"WRITE",
				"INTERVAL",
				"CHARACTER_SET_SCHEMA",
				"ADD",
				"SCROLL",
				"NULL",
				"WHEN",
				"TRANSACTION_ACTIVE",
				"INT",
				"FORTRAN",
				"STABLE",
			],
		}
		created_docs = []

		# edit by rushabh: added [:1]
		# don't run every keyword! - if one works, they all do
		fields = all_keywords[frappe.conf.db_type][:1]
		test_doctype = "ToDo"

		def add_custom_field(field):
			create_custom_field(
				test_doctype,
				{
					"fieldname": field.lower(),
					"label": field.title(),
					"fieldtype": "Data",
				},
			)
			self.addCleanup(drop_custom_field, test_doctype, field.lower())

		# Create custom fields for test_doctype
		for field in fields:
			add_custom_field(field)

		# Create documents under that doctype and query them via ORM
		for _ in range(10):
			docfields = {key.lower(): random_string(10) for key in fields}
			doc = frappe.get_doc({"doctype": test_doctype, "description": random_string(20), **docfields})
			doc.insert()
			created_docs.append(doc.name)

		random_field = choice(fields).lower()
		random_doc = choice(created_docs)
		random_value = random_string(20)

		# Testing read
		self.assertEqual(next(iter(frappe.get_all("ToDo", fields=[random_field], limit=1)[0])), random_field)
		self.assertEqual(
			next(iter(frappe.get_all("ToDo", fields=[f"`{random_field}` as total"], limit=1)[0])), "total"
		)

		# Testing read for distinct and sql functions
		self.assertEqual(
			next(
				iter(
					frappe.get_all(
						"ToDo",
						fields=[f"`{random_field}` as total"],
						distinct=True,
						limit=1,
					)[0]
				)
			),
			"total",
		)
		self.assertEqual(
			next(
				iter(
					frappe.get_all(
						"ToDo",
						fields=[f"`{random_field}`"],
						distinct=True,
						limit=1,
					)[0]
				)
			),
			random_field,
		)
		count_field = next(
			iter(frappe.get_all("ToDo", fields=[{"COUNT": random_field}], limit=1, order_by=None)[0])
		)
		if frappe.conf.db_type == "postgres":
			self.assertEqual(count_field, "count")
		elif frappe.conf.db_type == "sqlite":
			self.assertEqual(count_field, f'COUNT("{random_field}")')
		else:
			self.assertEqual(count_field, f"COUNT(`{random_field}`)")

		# Testing update
		frappe.db.set_value(test_doctype, random_doc, random_field, random_value)
		self.assertEqual(frappe.db.get_value(test_doctype, random_doc, random_field), random_value)

		# Cleanup - delete records and remove custom fields
		for doc in created_docs:
			frappe.delete_doc(test_doctype, doc)
		clear_custom_fields(test_doctype)

	def test_multi_statements(self):
		with self.assertRaises(frappe.db.ProgrammingError):
			frappe.db.sql("select 1; select 1")

	@run_only_if(db_type_is.POSTGRES)
	def test_multi_statements_postgres_lexing(self):
		for query in (
			"select 1 /* ; */; select 2",
			"select 1 -- ;\n; select 2",
			"select 1 /* /* */ */; select 2",
			"select 'a\\'; select 2",
			"select E'\\''; select 2",
			'select 1 as a$b$; select 2 as "$b$"',
			'select 1 as é$b$; select 2 as "$b$"',
			'select 1 as a\u00a0$b$; select 2 as "$b$"',
			"select 1 -- \r; select 2",
			"select E'a'\n'\\''; select 2 --'",
			"select E'a' -- c\n\n'\\''; select 2 --'",
			"select E'a' '\\'; select 2 --'",
			"select E''\v\n'\\' -- '; select 2",
		):
			with (
				self.subTest(query=query),
				self.assertRaisesRegex(frappe.db.ProgrammingError, "Multiple SQL statements"),
			):
				frappe.db.sql(query)

		for query in (
			"select 1;",
			"select 1; -- trailing",
			"select 'a''; select 2'",
			"select E'\\'; select 2'",
			'select 1 as "a;b"',
			"select $$;$$",
			"select $t$ $$; $t$",
			"select 1 /* /* */ ; */",
			"select E'a'\n'\\'; select 2'",
		):
			with self.subTest(query=query):
				frappe.db.sql(query)

		frappe.db.savepoint("bound_comment")
		with self.assertRaises(frappe.db.ProgrammingError):
			frappe.db.sql("select 1 -- %s", ("\n; select 2 --",))
		frappe.db.rollback(save_point="bound_comment")

		self.assertEqual(frappe.db.sql("select %s", ("a; b",)), (("a; b",),))

	@run_only_if(db_type_is.POSTGRES)
	def test_multi_statements_postgres_nonstandard_strings(self):
		frappe.db.sql("SET LOCAL standard_conforming_strings = off")
		self.addCleanup(frappe.db.sql, "RESET standard_conforming_strings")
		with self.assertRaises(frappe.db.ProgrammingError):
			frappe.db.sql("select '\\'' ; select 2 --'")
		with self.assertRaises(frappe.db.ProgrammingError):
			frappe.db.sql("select B'1\\' ; select 2 -- '")

		frappe.db.sql("select 'a\\'; select 2'")

	def test_savepoints(self):
		frappe.db.rollback()
		save_point = "todonope"

		created_docs = []
		failed_docs = []

		for _ in range(5):
			frappe.db.savepoint(save_point)
			doc_gone = frappe.get_doc(doctype="ToDo", description="nope").save()
			failed_docs.append(doc_gone.name)
			frappe.db.rollback(save_point=save_point)
			doc_kept = frappe.get_doc(doctype="ToDo", description="nope").save()
			created_docs.append(doc_kept.name)
		self.addCleanup(delete_committed_docs, "ToDo", *created_docs)
		frappe.db.commit()

		for d in failed_docs:
			self.assertFalse(frappe.db.exists("ToDo", d))
		for d in created_docs:
			self.assertTrue(frappe.db.exists("ToDo", d))

	def test_savepoints_wrapper(self):
		frappe.db.rollback()

		class SpecificExc(Exception):
			pass

		created_docs = []
		failed_docs = []

		for _ in range(5):
			with savepoint(catch=SpecificExc):
				doc_kept = frappe.get_doc(doctype="ToDo", description="nope").save()
				created_docs.append(doc_kept.name)

			with savepoint(catch=SpecificExc):
				doc_gone = frappe.get_doc(doctype="ToDo", description="nope").save()
				failed_docs.append(doc_gone.name)
				raise SpecificExc
		self.addCleanup(delete_committed_docs, "ToDo", *created_docs)
		frappe.db.commit()

		for d in failed_docs:
			self.assertFalse(frappe.db.exists("ToDo", d))
		for d in created_docs:
			self.assertTrue(frappe.db.exists("ToDo", d))

	def test_transaction_writes_error(self):
		from frappe.database.database import Database

		frappe.db.rollback()

		frappe.db.MAX_WRITES_PER_TRANSACTION = 1
		note = frappe.get_last_doc("ToDo")
		note.description = "changed"
		with self.assertRaises(frappe.TooManyWritesError):
			note.save()

		frappe.db.MAX_WRITES_PER_TRANSACTION = Database.MAX_WRITES_PER_TRANSACTION

	def test_transaction_write_counting(self):
		note = frappe.get_doc(doctype="Note", title="transaction counting").insert()

		writes = frappe.db.transaction_writes
		frappe.db.set_value("Note", note.name, "content", "abc")
		self.assertEqual(1, frappe.db.transaction_writes - writes)
		writes = frappe.db.transaction_writes

		frappe.db.sql(
			"""
			update `tabNote`
			set content = 'abc'
			where name = %s
			""",
			note.name,
		)
		self.assertEqual(1, frappe.db.transaction_writes - writes)

	def test_transactions_disabled_during_writes(self):
		hook_name = f"{bad_hook.__module__}.{bad_hook.__name__}"
		nested_hook_name = f"{bad_nested_hook.__module__}.{bad_nested_hook.__name__}"

		with self.patch_hooks(
			{"doc_events": {"*": {"before_validate": hook_name, "on_update": nested_hook_name}}}
		):
			note = frappe.new_doc("Note", title=frappe.generate_hash())
			note.insert()
		self.assertGreater(frappe.db.transaction_writes, 0)  # This would've reset for commit/rollback

		self.assertFalse(frappe.db._disable_transaction_control)

	def test_pk_collision_ignoring(self):
		# note has `name` generated from title
		for _ in range(3):
			frappe.get_doc(doctype="Note", title="duplicate name").insert(ignore_if_duplicate=True)

		with savepoint():
			self.assertRaises(
				frappe.DuplicateEntryError, frappe.get_doc(doctype="Note", title="duplicate name").insert
			)
			# recover transaction to continue other tests
			raise Exception

	@run_only_if(db_type_is.POSTGRES)
	def test_unique_value_containing_pkey_is_not_a_primary_key_violation(self):
		# the error message quotes the duplicate value, which must not decide the violated key
		frappe.db.savepoint("unique_pkey_value")
		self.addCleanup(frappe.db.rollback, save_point="unique_pkey_value")
		frappe.db.set_value("User", get_user_by_email("test1@example.com"), "username", "ops_pkey")
		user = frappe.get_doc("User", get_user_by_email("test@example.com"))
		user.username = "ops_pkey"

		with self.set_user("test@example.com"):
			self.assertRaises(frappe.UniqueValidationError, user.db_update)

	def test_read_only_errors(self):
		frappe.db.rollback()
		frappe.db.begin(read_only=True)
		self.addCleanup(frappe.db.rollback)

		with self.assertRaises(frappe.InReadOnlyMode):
			frappe.db.set_value("User", "Administrator", "full_name", "Haxor")

	def test_exists(self):
		dt, dn = "User", "Administrator"
		self.assertEqual(frappe.db.exists(dt, dn, cache=True), dn)
		self.assertEqual(frappe.db.exists(dt, dn), dn)
		self.assertEqual(frappe.db.exists(dt, {"name": ("=", dn)}), dn)

		filters = {"doctype": dt, "name": ("like", "Admin%")}
		self.assertEqual(frappe.db.exists(filters), dn)
		self.assertEqual(filters["doctype"], dt)  # make sure that doctype was not removed from filters

		self.assertEqual(frappe.db.exists(dt, [["name", "=", dn]]), dn)

	def test_estimated_count(self):
		self.assertGreater(frappe.db.estimate_count("DocField"), 100)

	@run_only_if(db_type_is.POSTGRES)
	def test_estimated_count_clamps_unanalyzed_table(self):
		with patch.object(frappe.db, "sql", return_value=((-1.0,),)):
			self.assertEqual(frappe.db._estimate_count("tabUser"), 0)

	def test_datetime_serialization(self):
		dt = now_datetime()
		dt = dt.replace(microsecond=0)
		self.assertEqual(str(dt), str(frappe.db.sql("select %s", dt)[0][0]))

		frappe.db.exists("User", {"creation": (">", dt)})
		self.assertIn(str(dt), str(frappe.db.last_query))

		before = now_datetime()
		note = frappe.get_doc(doctype="Note", title=frappe.generate_hash(), content="something").insert()
		after = now_datetime()
		self.assertEqual(note.name, frappe.db.exists("Note", {"creation": ("between", (before, after))}))

	def test_bulk_insert(self):
		current_count = frappe.db.count("ToDo")
		test_body = f"test_bulk_insert - {random_string(10)}"
		chunk_size = 10

		for number_of_values in (1, 2, 5, 27):
			current_transaction_writes = frappe.db.transaction_writes

			frappe.db.bulk_insert(
				"ToDo",
				["name", "description"],
				[[f"ToDo Test Bulk Insert {i}", test_body] for i in range(number_of_values)],
				ignore_duplicates=True,
				chunk_size=chunk_size,
			)

			# check that all records were inserted
			self.assertEqual(number_of_values, frappe.db.count("ToDo") - current_count)

			# check if inserts were done in chunks
			expected_number_of_writes = ceil(number_of_values / chunk_size)
			self.assertEqual(
				expected_number_of_writes, frappe.db.transaction_writes - current_transaction_writes
			)

		frappe.db.delete("ToDo", {"description": test_body})

	def test_bulk_insert_counts_a_write_per_chunk(self):
		# postgres streams this through COPY instead of INSERT; both must count a chunk as one write
		test_body = f"test_bulk_insert_writes - {random_string(10)}"
		writes = frappe.db.transaction_writes

		frappe.db.bulk_insert(
			"ToDo",
			["name", "description"],
			[[f"{test_body} {i}", test_body] for i in range(27)],
			chunk_size=10,
		)

		self.assertEqual(frappe.db.transaction_writes - writes, 3)
		self.assertEqual(frappe.db.count("ToDo", {"description": test_body}), 27)

	def test_bulk_insert_keeps_quotes_percent_signs_and_nulls(self):
		prefix = f"test_bulk_insert_values {random_string(10)}"
		descriptions = ["it's", "back\\slash", "100% done %s %(name)s", None]
		self.addCleanup(frappe.db.delete, "ToDo", {"name": ("like", f"{prefix}%")})

		frappe.db.bulk_insert(
			"ToDo",
			["name", "description", "date"],
			[[f"{prefix} {i}", description, "2026-12-07"] for i, description in enumerate(descriptions)],
		)

		rows = frappe.get_all(
			"ToDo",
			filters={"name": ("like", f"{prefix}%")},
			fields=["description", "date"],
			order_by="name asc",
		)
		self.assertEqual([row.description for row in rows], descriptions)
		self.assertEqual({str(row.date) for row in rows}, {"2026-12-07"})

	@run_only_if(db_type_is.SQLITE)
	def test_bulk_insert_stays_under_the_sqlite_parameter_limit(self):
		test_body = f"test_bulk_insert_sqlite_limit {random_string(10)}"
		limit = frappe.db._conn.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)
		self.addCleanup(frappe.db._conn.setlimit, sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, limit)
		self.addCleanup(frappe.db.delete, "ToDo", {"description": test_body})
		frappe.db._conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 50)

		frappe.db.bulk_insert(
			"ToDo", ["name", "description"], [[f"{test_body} {i}", test_body] for i in range(40)]
		)

		self.assertEqual(frappe.db.count("ToDo", {"description": test_body}), 40)

	@run_only_if(db_type_is.SQLITE)
	def test_bulk_insert_keeps_the_chunk_size_checks_on_sqlite(self):
		test_body = f"test_bulk_insert_chunk_size {random_string(10)}"
		self.addCleanup(frappe.db.delete, "ToDo", {"description": test_body})
		rows = [[f"{test_body} {i}", test_body] for i in range(3)]

		frappe.db.bulk_insert("ToDo", ["name", "description"], rows, chunk_size=0)

		self.assertEqual(frappe.db.count("ToDo", {"description": test_body}), 0)
		with self.assertRaises(ValueError):
			frappe.db.bulk_insert("ToDo", ["name", "description"], rows, chunk_size=-1)

	def test_bulk_insert_rejects_a_row_with_the_wrong_number_of_values(self):
		test_body = f"test_bulk_insert_row_length {random_string(10)}"
		self.addCleanup(frappe.db.delete, "ToDo", {"description": test_body})

		with self.assertRaises(ValueError):
			frappe.db.bulk_insert(
				"ToDo",
				["name", "description"],
				[[f"{test_body} short"], [f"{test_body} long", test_body, test_body]],
				ignore_duplicates=True,
			)

		self.assertEqual(frappe.db.count("ToDo", {"description": test_body}), 0)

	def test_bulk_insert_takes_time_and_decimal_values(self):
		test_body = f"test_bulk_insert_types {random_string(10)}"
		self.addCleanup(frappe.db.delete, "Event Notifications", {"parent": test_body})
		self.addCleanup(frappe.db.delete, "Currency", {"name": ("like", f"{test_body}%")})

		for ignore_duplicates in (False, True):
			frappe.db.bulk_insert(
				"Event Notifications",
				["name", "parent", "time"],
				[
					[
						f"{test_body} {ignore_duplicates} 1",
						test_body,
						datetime.timedelta(hours=9, minutes=30),
					],
					[f"{test_body} {ignore_duplicates} 2", test_body, datetime.time(18, 15, 5)],
				],
				ignore_duplicates=ignore_duplicates,
			)
			frappe.db.bulk_insert(
				"Currency",
				["name", "smallest_currency_fraction_value"],
				[[f"{test_body} {ignore_duplicates}", Decimal("0.05")]],
				ignore_duplicates=ignore_duplicates,
			)

		self.assertCountEqual(
			frappe.get_all("Event Notifications", filters={"parent": test_body}, pluck="time"),
			[datetime.timedelta(hours=9, minutes=30), datetime.timedelta(hours=18, minutes=15, seconds=5)]
			* 2,
		)
		self.assertEqual(
			frappe.get_all(
				"Currency",
				filters={"name": ("like", f"{test_body}%")},
				pluck="smallest_currency_fraction_value",
			),
			[0.05, 0.05],
		)

	def test_bulk_insert_saves_a_time_with_a_utc_offset_as_the_time_of_day(self):
		test_body = f"test_bulk_insert_time_offset {random_string(10)}"
		self.addCleanup(frappe.db.delete, "Event Notifications", {"parent": test_body})
		time_with_offset = datetime.time(
			18, 15, 5, tzinfo=datetime.timezone(datetime.timedelta(hours=5, minutes=30))
		)

		for ignore_duplicates in (False, True):
			frappe.db.bulk_insert(
				"Event Notifications",
				["name", "parent", "time"],
				[[f"{test_body} {ignore_duplicates}", test_body, time_with_offset]],
				ignore_duplicates=ignore_duplicates,
			)

		self.assertEqual(
			frappe.get_all("Event Notifications", filters={"parent": test_body}, pluck="time"),
			[datetime.timedelta(hours=18, minutes=15, seconds=5)] * 2,
		)

	@run_only_if(db_type_is.POSTGRES)
	def test_bulk_insert_skipping_duplicates_takes_more_values_than_postgres_binds(self):
		test_body = f"test_bulk_insert_postgres_limit {random_string(10)}"
		self.addCleanup(frappe.db.delete, "ToDo", {"description": test_body})
		fields = ["name", "description", "status", "priority", "date", "role", "color"]

		frappe.db.bulk_insert(
			"ToDo",
			fields,
			[
				[f"{test_body} {i}", test_body, "Open", "Medium", "2026-12-08", None, None]
				for i in range(9400)
			],
			ignore_duplicates=True,
		)

		self.assertEqual(frappe.db.count("ToDo", {"description": test_body}), 9400)

	def test_bulk_insert_skips_duplicates_when_asked(self):
		name = f"test_bulk_insert_duplicate {random_string(10)}"
		self.addCleanup(frappe.db.delete, "ToDo", {"name": ("like", f"{name}%")})

		frappe.db.bulk_insert("ToDo", ["name", "description"], [[name, "first"]])
		frappe.db.bulk_insert(
			"ToDo",
			["name", "description"],
			[[name, "second"], [f"{name} new", "third"]],
			ignore_duplicates=True,
		)

		self.assertEqual(frappe.db.get_value("ToDo", name, "description"), "first")
		self.assertEqual(frappe.db.get_value("ToDo", f"{name} new", "description"), "third")

	def test_bulk_insert_rejects_a_doctype_that_is_not_a_plain_name(self):
		name = f"test_bulk_insert_names {random_string(10)}"
		self.addCleanup(frappe.db.delete, "ToDo", {"name": ("like", f"{name}%")})

		with self.assertRaises(frappe.ValidationError):
			frappe.db.bulk_insert(
				f"ToDo` (`name`, `description`) SELECT '{name} extra', 'extra' -- x",
				["name", "description"],
				[[name, "first"]],
			)

		self.assertEqual(frappe.db.count("ToDo", {"name": ("like", f"{name}%")}), 0)

	def test_bulk_insert_keeps_each_field_as_one_column_name(self):
		query = frappe.db._get_bulk_insert_query("__Auth", ["field name", "field`) SELECT 1 -- x"], 1, False)

		self.assertEqual(
			query, "INSERT INTO `__Auth` (`field name`, `field``) SELECT 1 -- x`) VALUES (%s, %s)"
		)

	def test_bulk_insert_stops_at_the_transaction_write_limit(self):
		test_body = f"test_bulk_insert_write_limit - {random_string(10)}"
		self.addCleanup(frappe.db.delete, "ToDo", {"description": test_body})

		with patch.object(frappe.db, "MAX_WRITES_PER_TRANSACTION", frappe.db.transaction_writes + 1):
			with self.assertRaises(frappe.TooManyWritesError):
				frappe.db.bulk_insert(
					"ToDo",
					["name", "description"],
					[[f"{test_body} {i}", test_body] for i in range(20)],
					chunk_size=10,
				)

		self.assertEqual(frappe.db.count("ToDo", {"description": test_body}), 10)

	@run_only_if(db_type_is.POSTGRES)
	def test_bulk_insert_raises_query_timeout_error_for_a_locked_row(self):
		name = f"test_bulk_insert_locked {random_string(10)}"
		other = get_db(
			socket=frappe.db.socket,
			host=frappe.db.host,
			port=frappe.db.port,
			user=frappe.db.user,
			password=frappe.db.password,
			cur_db_name=frappe.db.cur_db_name,
		)
		self.addCleanup(other.close)
		other.sql('INSERT INTO "tabToDo" ("name") VALUES (%s)', name)

		frappe.db.savepoint("test_bulk_insert_locked")
		self.addCleanup(frappe.db.rollback, save_point="test_bulk_insert_locked")
		frappe.db.sql("SET LOCAL lock_timeout = '100ms'")

		with self.assertRaises(frappe.QueryTimeoutError):
			frappe.db.bulk_insert("ToDo", ["name"], [[name]])

	def test_bulk_update(self):
		test_body = f"test_bulk_update - {random_string(10)}"

		frappe.db.bulk_insert(
			"ToDo",
			["name", "description"],
			[[f"ToDo Test Bulk Update {i}", test_body] for i in range(20)],
			ignore_duplicates=True,
		)

		record_names = frappe.get_all("ToDo", filters={"description": test_body}, pluck="name")

		new_descriptions = {name: f"{test_body} - updated - {random_string(10)}" for name in record_names}

		# update with same fields to update
		frappe.db.bulk_update(
			"ToDo", {name: {"description": new_descriptions[name]} for name in record_names}
		)

		# check if all records were updated
		updated_records = dict(
			frappe.get_all(
				"ToDo", filters={"name": ("in", record_names)}, fields=["name", "description"], as_list=True
			)
		)
		self.assertDictEqual(new_descriptions, updated_records)

		# update with different fields to update
		updates = {
			record_names[0]: {"priority": "High", "status": "Closed"},
			record_names[1]: {"status": "Closed"},
		}
		frappe.db.bulk_update("ToDo", updates)

		priority, status = frappe.db.get_value("ToDo", record_names[0], ["priority", "status"])

		self.assertEqual(priority, "High")
		self.assertEqual(status, "Closed")

		# further updates with different fields to update
		updates = {record_names[0]: {"status": "Open"}, record_names[1]: {"priority": "Low"}}
		frappe.db.bulk_update("ToDo", updates)

		priority, status = frappe.db.get_value("ToDo", record_names[0], ["priority", "status"])
		self.assertEqual(priority, "High")  # should stay the same
		self.assertEqual(status, "Open")

		priority, status = frappe.db.get_value("ToDo", record_names[1], ["priority", "status"])
		self.assertEqual(priority, "Low")
		self.assertEqual(status, "Closed")  # should stay the same

		# cleanup
		frappe.db.delete("ToDo", {"name": ("in", record_names)})

	def test_count(self):
		frappe.db.delete("Note")

		frappe.get_doc(doctype="Note", title="note1", content="something").insert()
		frappe.get_doc(doctype="Note", title="note2", content="someting else").insert()

		# Count with no filtes
		self.assertEqual((frappe.db.count("Note")), 2)

		# simple filters
		self.assertEqual((frappe.db.count("Note", [["title", "=", "note1"]])), 1)

		frappe.get_doc(doctype="Note", title="note3", content="something other").insert()

		# List of list filters with tables
		self.assertEqual(
			(
				frappe.db.count(
					"Note",
					[["Note", "title", "like", "note%"], ["Note", "content", "like", "some%"]],
				)
			),
			3,
		)

		frappe.db.rollback()

	def test_get_list_return_value_data_type(self):
		frappe.db.delete("Note")

		frappe.get_doc(doctype="Note", title="note1", content="something").insert()
		frappe.get_doc(doctype="Note", title="note2", content="someting else").insert()

		note_docs = frappe.db.sql("select * from `tabNote`")

		# should return both records
		self.assertEqual(len(note_docs), 2)

		self.assertIsInstance(note_docs, (list, tuple))

	@unimplemented_for(db_type_is.MARIADB)
	def test_column_metadata_queries_bind_table_name(self):
		self.assertFalse(frappe.db.get_table_columns_description("tabUser' OR TRUE --"))
		self.assertFalse(frappe.db.describe("User' OR TRUE --"))

	@run_only_if(db_type_is.POSTGRES)
	def test_modify_query(self):
		from frappe.database.postgres.database import modify_query

		query = "select * from `tabtree b` where lft > 13 and rgt <= 16 and name =1.0 and parent = 4134qrsdc and isgroup = 1.00045"
		self.assertEqual(
			"select * from \"tabtree b\" where lft > '13' and rgt <= '16' and name = '1' and parent = 4134qrsdc and isgroup = 1.00045",
			modify_query(query),
		)
		self.assertEqual(
			"""select 'a=1', E'b\\' =1', "c=1", $$d=1$$ where e= '1'""",
			modify_query("""select 'a=1', E'b\\' =1', "c=1", $$d=1$$ where e=1"""),
		)

		query = 'select locate(".io", "frappe.io"), locate("3", cast(3 as varchar)), locate("3", 3::varchar)'
		self.assertEqual(
			'select strpos( "frappe.io", ".io"), strpos( cast(3 as varchar), "3"), strpos( 3::varchar, "3")',
			modify_query(query),
		)

	@run_only_if(db_type_is.POSTGRES)
	def test_modify_query_rewrites_regexp_operator_only(self):
		from frappe.database.postgres.database import modify_query

		self.assertEqual("select 'a' ~* 'b'", modify_query("select 'a' REGEXP 'b'"))
		self.assertEqual("select 'a' !~* 'b'", modify_query("select 'a' NOT REGEXP 'b'"))

		# the operator only exists outside quoted tokens and comments
		self.assertEqual("select 'A REGEXP B'", modify_query("select 'A REGEXP B'"))
		self.assertEqual("select 1 -- a REGEXP here", modify_query("select 1 -- a REGEXP here"))
		self.assertEqual("select 1 /* a REGEXP here */", modify_query("select 1 /* a REGEXP here */"))
		self.assertEqual("select $$a REGEXP b$$", modify_query("select $$a REGEXP b$$"))
		self.assertEqual("select $t$a REGEXP b$t$", modify_query("select $t$a REGEXP b$t$"))
		# backticks become double quotes before this runs, so a doctype whose name contains the
		# word must keep its table name intact
		self.assertEqual(
			'select 1 from "tabMy Regexp Rules"', modify_query("select 1 from `tabMy Regexp Rules`")
		)
		self.assertEqual('select "col REGEXP name"', modify_query('select "col REGEXP name"'))
		self.assertEqual(r"select E'a\' REGEXP b'", modify_query(r"select E'a\' REGEXP b'"))
		# an escape string must not desynchronise the scan: a real operator after one still converts
		self.assertEqual(
			r"select E'x\' REGEXP y' , 'z' ~* 'w'",
			modify_query(r"select E'x\' REGEXP y' , 'z' REGEXP 'w'"),
		)
		# ... while a standard literal ends at its closing quote even with a trailing backslash
		self.assertEqual(r"select 'a\' as c, 'b' ~* 'c'", modify_query(r"select 'a\' as c, 'b' REGEXP 'c'"))

		# and the rewritten operators are valid SQL
		self.assertEqual(frappe.db.sql("select 'abc' REGEXP 'B'")[0][0], True)
		self.assertEqual(frappe.db.sql("select 'abc' NOT REGEXP 'z'")[0][0], True)
		self.assertEqual(frappe.db.sql("select 'A REGEXP B'")[0][0], "A REGEXP B")

	@run_only_if(db_type_is.SQLITE)
	def test_modify_query_transpiles_mariadb_sql_to_sqlite(self):
		from frappe.database.sqlite.database import modify_query

		# identifier quoting: backtick -> double quote, structurally, not by
		# text substitution
		self.assertEqual(
			'SELECT "a", "b" FROM "tabItem"',
			modify_query("select `a`, `b` from `tabItem`"),
		)

		# SQLite has no row-level locking; a raw query written against
		# MariaDB/Postgres that ends in FOR UPDATE (and its OF/NOWAIT/SKIP
		# LOCKED variants) would otherwise be a syntax error here.
		self.assertEqual(
			'SELECT * FROM "tabItem" LIMIT 1',
			modify_query("select * from `tabItem` limit 1\n\t\tfor update"),
		)
		self.assertEqual(
			'SELECT * FROM "tabItem" LIMIT 1',
			modify_query("select * from `tabItem` limit 1 for update of `tabItem`"),
		)
		self.assertEqual(
			'SELECT * FROM "tabItem" LIMIT 1',
			modify_query("select * from `tabItem` limit 1 for update nowait"),
		)
		self.assertEqual(
			'SELECT * FROM "tabItem" LIMIT 1',
			modify_query("select * from `tabItem` limit 1 for update skip locked"),
		)

		# LOCATE(needle, haystack) -> INSTR(haystack, needle): SQLite has no
		# LOCATE, and the argument order is swapped between the two
		self.assertEqual(
			"SELECT INSTR(name, 'a') FROM \"tabItem\"",
			modify_query("select locate('a', name) from `tabItem`"),
		)

		# other common MariaDB functions with no direct SQLite equivalent
		self.assertEqual(
			"SELECT FRAPPE_DATE_FORMAT(creation, '%Y-%m-%d') FROM \"tabItem\"",
			modify_query("select date_format(creation, '%Y-%m-%d') from `tabItem`"),
		)
		self.assertEqual(
			frappe.db.sql("select date_format(%s, '%f')", ("2026-01-01 12:34:56.123456",))[0][0],
			"123456",
		)
		self.assertEqual(
			"SELECT IIF(a > 0, 'x', 'y') FROM \"tabItem\"",
			modify_query("select if(a > 0, 'x', 'y') from `tabItem`"),
		)
		# Raw SQL does not have to use backticks to need translation.
		self.assertEqual(
			"SELECT IIF(name = %s, %(yes)s, %(no)s) FROM tabUser",
			modify_query("select if(name = %s, %(yes)s, %(no)s) from tabUser for update"),
		)

		# both %(name)s and bare %s placeholders must round-trip unchanged,
		# since sqlglot can't parse either as valid SQL on its own
		self.assertEqual(
			'SELECT * FROM "tabItem" WHERE item_code = %(item_code)s AND name = %s',
			modify_query("select * from `tabItem` where item_code = %(item_code)s and name = %s for update"),
		)
		self.assertEqual(
			"SELECT INSTR(%(haystack)s, %(needle)s)",
			modify_query("select locate(%(needle)s, %(haystack)s)"),
		)

		# a column/table name that merely starts with "for" must not
		# false-positive as part of a locking clause
		self.assertEqual(
			'SELECT * FROM "tabForum Post"',
			modify_query("select * from `tabForum Post`"),
		)
		# nor must "for update" appearing inside a string literal
		self.assertEqual(
			"SELECT 'please for update your records' FROM \"tabItem\"",
			modify_query("select 'please for update your records' from `tabItem`"),
		)

		# a query that already quotes identifiers the SQLite way is not transpiled,
		# and must still lose its locking clause
		self.assertEqual(
			'select name as "timestamp" from "tabItem" limit 1',
			modify_query('select name as "timestamp" from `tabItem` limit 1\n\t\tfor update'),
		)
		self.assertEqual(
			frappe.db.sql('select name as "timestamp" from `tabUser` where name = %s for update', "Guest"),
			(("Guest",),),
		)

		# Placeholder-looking text in literals and comments is data, not a
		# parameter. Only the final %s should be masked and restored.
		translated = modify_query(
			"select 'literal %s', `name` from `tabUser` where `name`=%s -- %(ignored)s\n"
		)
		self.assertIn("'literal %s'", translated)
		self.assertIn('"name" = %s', translated)
		self.assertIn("%(ignored)s", translated)

		# SQLGlot changes MySQL's LIMIT offset,count into LIMIT count OFFSET offset.
		self.assertEqual(
			'SELECT "name" FROM "tabUser" ORDER BY "name" LIMIT %(count)s OFFSET %(offset)s',
			modify_query("select `name` from `tabUser` order by `name` limit %(offset)s, %(count)s"),
		)

		# MariaDB accepts COALESCE(x), but SQLite requires at least two arguments.
		self.assertEqual(
			"SELECT 'Stock Entry' AS \"voucher_type\"",
			modify_query("select coalesce('Stock Entry') as `voucher_type`"),
		)
		self.assertEqual(
			frappe.db.sql("select coalesce(coalesce(name)) from `tabDocType` where name = %s", ("DocType",))[
				0
			][0],
			"DocType",
		)

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_binds_named_sequence_parameters(self):
		values = {"names": ["Administrator", "Guest"], "suffix": "O'Reilly", "optional": None}
		original = {key: value.copy() if isinstance(value, list) else value for key, value in values.items()}

		rows = frappe.db.sql(
			"select name, %(suffix)s, %(optional)s from `tabUser` where name in %(names)s order by name",
			values,
		)

		self.assertEqual([row[0] for row in rows], ["Administrator", "Guest"])
		self.assertTrue(all(row[1:] == ("O'Reilly", None) for row in rows))
		self.assertEqual(values, original, "binding must not mutate the caller's dictionary")
		self.assertEqual(
			frappe.db.sql("select name from `tabUser` where name in (%(names)s)", {"names": ["Guest"]}),
			(("Guest",),),
		)
		self.assertEqual(
			frappe.db.sql("select name from `tabUser` where name in %(names)s", {"names": []}),
			(),
		)

		frappe.db.sql("select '100%', name from `tabUser` where name in %(names)s", {"names": ["Guest"]})
		logged_query = str(frappe.db.last_query)
		self.assertIn("'100%'", logged_query)
		self.assertIn("IN ('Guest')", logged_query)
		self.assertNotIn("%(names)s", logged_query)

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_only_rewrites_real_query_parameters(self):
		self.assertEqual(
			frappe.db.sql("select '%(literal)s', %(value)s, %(value)s -- %(comment)s\n", {"value": "safe"})[
				0
			],
			("%(literal)s", "safe", "safe"),
		)
		self.assertEqual(
			frappe.db.sql("select %s where %s in %s", ("bound", "Guest", ["Administrator", "Guest"]))[0][0],
			"bound",
		)
		self.assertEqual(
			frappe.db.sql("select 10%score, %(value)s from (select 3 as score)", {"value": "safe"})[0],
			(1, "safe"),
		)

		expected = frappe.db.sql("select name from `tabUser` order by name limit 1 offset 0")
		self.assertEqual(
			frappe.db.sql(
				"select name from `tabUser` order by name limit %(offset)s, %(count)s",
				{"offset": 0, "count": 1},
			),
			expected,
		)
		self.assertEqual(
			frappe.db.sql("select name from `tabUser` order by name limit %s, %s", (0, 1)),
			expected,
		)
		self.assertIn("LIMIT 1 OFFSET 0", str(frappe.db.last_query))

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_time_columns_return_timedelta(self):
		table = "__sqlite_time_converter_test"
		frappe.db.sql_ddl(f"DROP TABLE IF EXISTS `{table}`")
		self.addCleanup(frappe.db.sql_ddl, f"DROP TABLE IF EXISTS `{table}`")
		frappe.db.sql_ddl(f"CREATE TABLE `{table}` (`value` TIME)")

		for raw, expected in (
			("09:45:10.123456", datetime.timedelta(hours=9, minutes=45, seconds=10, microseconds=123456)),
			("25:03:00", datetime.timedelta(hours=25, minutes=3)),
			("-03:55:00", -datetime.timedelta(hours=3, minutes=55)),
		):
			frappe.db.sql(f"DELETE FROM `{table}`")
			frappe.db.sql(f"INSERT INTO `{table}` (`value`) VALUES (%s)", (raw,))
			self.assertEqual(frappe.db.sql(f"SELECT `value` FROM `{table}`")[0][0], expected)

	@run_only_if(db_type_is.SQLITE)
	def test_sqlite_compatibility_functions(self):
		original_timezone = str(frappe.db._session_time_zone)
		try:
			frappe.db.set_session_time_zone("Asia/Kolkata")
			(
				combined,
				formatted,
				contains,
				timestamp,
				date_difference,
				null_date_difference,
				invalid_date_difference,
			) = frappe.db.sql(
				"""SELECT
					frappe_combine_datetime('2024-02-03', '25:00:00'),
					frappe_date_format('2024-02-03 04:05:06', '%M %e, %Y %r'),
					frappe_json_contains('{"nested":{"enabled":true}}', '{"nested":{"enabled":true}}'),
					frappe_unix_timestamp('1970-01-02 00:00:00'),
					datediff('2024-01-10 01:00:00', '2024-01-01 23:00:00'),
					datediff(NULL, '2024-01-01'),
					datediff('not-a-date', '2024-01-01')"""
			)[0]

			self.assertEqual(combined, "2024-02-04 01:00:00")
			self.assertEqual(formatted, "February 3, 2024 04:05:06 AM")
			self.assertEqual(contains, 1)
			self.assertEqual(date_difference, 9)
			self.assertIsNone(null_date_difference)
			self.assertIsNone(invalid_date_difference)
			self.assertEqual(
				timestamp,
				int(datetime.datetime(1970, 1, 2, tzinfo=ZoneInfo("Asia/Kolkata")).timestamp()),
			)
		finally:
			frappe.db.set_session_time_zone(original_timezone)

	@run_only_if(db_type_is.SQLITE)
	def test_query_builder_sql_skips_mariadb_transpilation(self):
		user = frappe.qb.DocType("User")
		query = frappe.qb.from_(user).select(user.name).where(user.name == "Administrator")

		# frappe.qb already emits SQLite SQL. Re-parsing its double-quoted
		# identifiers as MariaDB would turn them into string literals.
		with patch(
			"frappe.database.sqlite.database._modify_query",
			side_effect=AssertionError("query-builder SQL was transpiled again"),
		):
			self.assertEqual(query.run(), (("Administrator",),))
			self.assertEqual(frappe.db.sql(query), (("Administrator",),))

	@run_only_if(db_type_is.SQLITE)
	def test_raw_sql_preserves_sqlite_quoted_identifiers(self):
		self.assertEqual(
			frappe.db.sql(
				'SELECT "name" FROM "tabUser" WHERE "name" = %s',
				("Administrator",),
			),
			(("Administrator",),),
		)
		self.assertEqual(
			frappe.db.sql("SELECT IF(1, '{\"key\": \"value\"}', 'no')")[0][0],
			'{"key": "value"}',
		)

	@run_only_if(db_type_is.SQLITE)
	def test_modify_query_falls_back_for_unparseable_queries(self):
		import sqlglot
		from sqlglot.errors import SqlglotError

		from frappe.database.sqlite.database import modify_query

		# Include a backtick so the legacy fallback has an observable identifier
		# conversion after SQLGlot rejects the malformed query.
		garbage = "select * from `tabItem` where ((( not valid for update"
		# confirm it genuinely fails to parse, so this is testing what it says it is
		self.assertRaises(SqlglotError, sqlglot.parse_one, garbage, read="mysql")

		# modify_query() must not raise - it should degrade to the legacy
		# text-rewrite fallback (backtick -> double-quote and no locking
		# clause, in this case) rather than propagate the parse error
		self.assertEqual(
			'select * from "tabItem" where ((( not valid',
			modify_query(garbage),
		)

	@run_only_if(db_type_is.SQLITE)
	def test_regexp_operator_executes_via_regexp_like_udf(self):
		# MariaDB's `X REGEXP Y` transpiles to `REGEXP_LIKE(X, Y)`, a
		# function SQLite has no built-in for - regression-guards the
		# regexp_like() UDF registered specifically to back it (argument
		# order reversed from the pre-existing `regexp` UDF, which matches
		# SQLite's own native `X REGEXP Y` -> `regexp(Y, X)` convention).
		self.assertEqual(
			1, frappe.db.sql("select `name` REGEXP 'Adm' from `tabUser` where `name` = 'Administrator'")[0][0]
		)
		self.assertEqual(
			0,
			frappe.db.sql(
				"select `name` REGEXP 'zzz-no-match' from `tabUser` where `name` = 'Administrator'"
			)[0][0],
		)
		self.assertIsNone(frappe.db.sql("select NULL REGEXP 'Adm'")[0][0])
		self.assertIsNone(frappe.db.sql("select 'Administrator' REGEXP NULL")[0][0])

	@run_only_if(db_type_is.SQLITE)
	def test_transpilation_preserves_parameter_identity(self):
		self.assertEqual(frappe.db.sql("select locate(%s, %s)", ("bar", "foobar"))[0][0], 4)
		self.assertEqual(
			frappe.db.sql(query="select locate(%s, %s)", values=["bar", "foobar"])[0][0],
			4,
		)
		self.assertEqual(
			frappe.db.sql(
				"select locate(%(needle)s, %(haystack)s)",
				{"needle": "bar", "haystack": "foobar"},
			)[0][0],
			4,
		)

	@run_only_if(db_type_is.SQLITE)
	def test_transpilation_is_cached(self):
		import sqlglot

		from frappe.database.sqlite.database import _transpile_to_sqlite, modify_query

		self.addCleanup(_transpile_to_sqlite.cache_clear)
		_transpile_to_sqlite.cache_clear()
		query = "select if(`enabled`, 'yes', 'no') from `tabUser`"
		with patch("frappe.database.sqlite.database.sqlglot.parse", wraps=sqlglot.parse) as parse:
			modify_query(query)
			modify_query(query)

		self.assertEqual(parse.call_count, 1)

	@run_only_if(db_type_is.SQLITE)
	def test_transpiled_mariadb_functions_execute(self):
		self.assertEqual(frappe.db.sql("select if(%s, 'yes', 'no')", (1,))[0][0], "yes")
		# SQLGlot keeps MariaDB's NOW() spelling, so SQLite provides a small
		# compatibility function for it.
		self.assertIsInstance(frappe.db.sql("select now()")[0][0], str)

	def test_regex_filter_operator(self):
		# pypika's Term.regex renders " REGEX ", which is not an operator on either backend
		matched = frappe.get_all("User", filters={"name": ["regex", "^Administrator$"]}, pluck="name")
		self.assertEqual(matched, ["Administrator"])

	@run_only_if(db_type_is.POSTGRES)
	def test_bind_values(self):
		from frappe.database.postgres.database import bind_values

		self.assertEqual(
			("a = %(a)s and b = %(b)s", {"a": "23", "b": 23.5, "c": "wow"}),
			bind_values("a = %(a)s and b = %(b)s", {"a": 23, "b": 23.5, "c": "wow"}),
		)
		# bool is a subclass of int, it must not end up as "True"
		self.assertEqual(("%s %s", ["1", "0"]), bind_values("%s %s", (True, False)))
		self.assertEqual(
			("a = ANY(%s) and b like '1%%' and c <> ALL(%s) and d = %s", [["1", "abc"], ["x"], None]),
			bind_values("a in %s and b like '1%%' and c NOT IN %s and d = %s", ([1, "abc"], ("x",), None)),
		)
		self.assertEqual(
			("a = ANY(%(a)s) or %(b)s", {"a": ["1", "abc"], "b": "x"}),
			bind_values("a in %(a)s or %(b)s", {"a": (1, "abc"), "b": "x", "unused": 1}),
		)
		self.assertEqual(
			("(a, b) in ((%s, %s), (%s, %s)) and c = (%s, %s)", ["1", "2", "3", "4", "x", "y"]),
			bind_values("(a, b) in %s and c = %s", (((1, 2), (3, 4)), ("x", "y"))),
		)
		self.assertEqual(
			(
				"(a, b) = (%(pair__0_)s, %(pair__1)s) and c = %(pair__0)s",
				{"pair__0_": "x", "pair__1": "y", "pair__0": "z"},
			),
			bind_values("(a, b) = %(pair)s and c = %(pair__0)s", {"pair": ("x", "y"), "pair__0": "z"}),
		)

	@run_only_if(db_type_is.POSTGRES)
	def test_session_settings_are_set_after_connecting(self):
		from frappe.automation_engine.tests.test_drainer import connect_again

		other = connect_again()
		self.addCleanup(other.close)
		# PgBouncer rejects or drops startup options
		self.assertNotIn("options", other._conn.info.get_parameters())
		self.assertEqual(other.sql("show transaction_isolation")[0][0], "repeatable read")
		other.rollback()
		self.assertEqual(other.sql("show transaction_isolation")[0][0], "repeatable read")
		self.assertEqual(other.sql("show search_path"), frappe.db.sql("show search_path"))

	@run_only_if(db_type_is.POSTGRES)
	def test_close_leaves_no_transaction_open(self):
		from psycopg.pq import TransactionStatus

		from frappe.automation_engine.tests.test_drainer import connect_again

		other = connect_again()
		other.sql("select 1")
		conn = other._conn
		statuses = []
		close = conn.close
		with patch.object(conn, "close", lambda: statuses.append(conn.info.transaction_status) or close()):
			other.close()
		self.assertEqual(statuses, [TransactionStatus.IDLE])

	@run_only_if(db_type_is.POSTGRES)
	def test_transactions_after_commit_use_the_session_isolation(self):
		from frappe.automation_engine.tests.test_drainer import connect_again

		other = connect_again()
		self.addCleanup(other.close)
		other.commit()
		self.assertEqual(other.sql("show transaction_isolation")[0][0], "repeatable read")
		other.sql("SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL READ COMMITTED")
		other.commit()
		self.assertEqual(other.sql("show transaction_isolation")[0][0], "read committed")

	@run_only_if(db_type_is.POSTGRES)
	def test_server_bound_parameters_postgres_cannot_type(self):
		from frappe.query_builder.functions import Concat

		doctype = frappe.qb.DocType("DocType")
		query = frappe.qb.from_(doctype).select(Concat("DT-", doctype.name)).where(doctype.name == "User")
		self.assertEqual(query.run(), (("DT-User",),))
		self.assertEqual(frappe.db.sql("select 1 where 1.5 in %s", ([1, 1.5],)), ((1,),))
		names = [f"name-{i}" for i in range(70_000)]
		in_list = ", ".join(["%s"] * len(names))
		self.assertEqual(
			frappe.db.sql(f"select count(*) from tabDocType where name in ({in_list})", names), ((0,),)
		)

	@run_only_if(db_type_is.POSTGRES)
	def test_reconnect_closes_the_replaced_connection(self):
		frappe.db.sql("select 1 where 1 in %s", ([1],))
		replaced = frappe.db._conn
		frappe.db.connect()
		self.assertTrue(replaced.closed)

	@run_only_if(db_type_is.POSTGRES)
	def test_search_path_keeps_the_schema_case(self):
		from frappe.automation_engine.tests.test_drainer import connect_again

		with patch.dict(frappe.conf, {"db_schema": "Tenant A"}):
			other = connect_again()
		self.addCleanup(other.close)
		self.assertEqual(other.sql("show search_path")[0][0], '"Tenant A"')

	@run_only_if(db_type_is.POSTGRES)
	def test_escape_round_trips_backslashes(self):
		value = "C:\\temp\\it's"
		self.assertEqual(frappe.db.sql(f"select {frappe.db.escape(value, percent=False)}")[0][0], value)

	@run_only_if(db_type_is.POSTGRES)
	def test_sql_binds_sequences_and_utility_statements(self):
		names = frappe.db.sql(
			"select name from tabDocType where name in %s order by name", (["Role", "User"],)
		)
		self.assertEqual(names, (("Role",), ("User",)))
		self.assertFalse(frappe.db.sql("select name from tabDocType where issingle in %s", ((5, 6),)))
		self.assertFalse(frappe.db.sql("select name from tabDocType where name in %s", ((),)))
		frappe.db.sql("set local statement_timeout = %s", 1234)
		self.assertEqual(frappe.db.sql("show statement_timeout")[0][0], "1234ms")

	def test_callbacks(self):
		order_of_execution = []

		def f(val):
			nonlocal order_of_execution
			order_of_execution.append(val)

		frappe.db.before_commit.add(lambda: f(0))
		frappe.db.before_commit.add(lambda: f(1))

		frappe.db.after_commit.add(lambda: f(2))
		frappe.db.after_commit.add(lambda: f(3))

		frappe.db.before_rollback.add(lambda: f("IGNORED"))
		frappe.db.before_rollback.add(lambda: f("IGNORED"))

		frappe.db.commit()

		frappe.db.after_commit.add(lambda: f("IGNORED"))
		frappe.db.after_commit.add(lambda: f("IGNORED"))

		frappe.db.before_rollback.add(lambda: f(4))
		frappe.db.before_rollback.add(lambda: f(5))
		frappe.db.after_rollback.add(lambda: f(6))
		frappe.db.after_rollback.add(lambda: f(7))
		frappe.db.after_rollback(lambda: f(8))

		frappe.db.rollback()

		self.assertEqual(order_of_execution, list(range(0, 9)))

	def test_failing_after_commit_callback(self):
		executed = []

		def fail():
			raise ValueError("Outgoing mail server is unreachable")

		frappe.db.after_commit.add(fail)
		frappe.db.after_commit.add(lambda: executed.append("cache cleared"))

		with patch("frappe.log_error") as log_error:
			frappe.db.commit()

		self.assertEqual(executed, ["cache cleared"])
		log_error.assert_called_once()
		self.assertEqual(len(frappe.db.after_commit), 0)

	def test_failing_after_rollback_callback(self):
		executed = []

		def fail():
			raise OSError("File on disk is gone")

		frappe.db.after_rollback.add(fail)
		frappe.db.after_rollback.add(lambda: executed.append("cache cleared"))

		with patch("frappe.log_error") as log_error:
			frappe.db.rollback()

		self.assertEqual(executed, ["cache cleared"])
		log_error.assert_called_once()
		self.assertEqual(len(frappe.db.after_rollback), 0)

	def test_db_explain(self):
		frappe.db.sql("select 1", debug=1, explain=1)

	@unimplemented_for(db_type_is.SQLITE)
	def test_session_time_zone_follows_system_timezone(self):
		with patch("frappe.database.database.get_system_timezone", return_value="America/New_York"):
			db = get_db(
				socket=frappe.db.socket,
				host=frappe.db.host,
				user=frappe.db.user,
				password=frappe.db.password,
				port=frappe.db.port,
				cur_db_name=frappe.db.cur_db_name,
			)
			try:
				db_now = db.sql("select LOCALTIMESTAMP")[0][0]
			finally:
				db.close()

		expected = datetime.datetime.now(ZoneInfo("America/New_York")).replace(tzinfo=None)
		self.assertLess(abs((expected - db_now).total_seconds()), 10)

	@run_only_if(db_type_is.MARIADB)
	def test_session_time_zone_falls_back_to_utc_offset(self):
		from frappe.database.mariadb.database import MariaDBDatabase

		with patch.object(
			MariaDBDatabase, "sql", side_effect=[MariaDBDatabase.OperationalError, None]
		) as mocked_sql:
			MariaDBDatabase(cur_db_name=frappe.db.cur_db_name).set_session_time_zone("Asia/Kolkata")

		mocked_sql.assert_called_with("set session time_zone = %s", "+05:30")

	@unimplemented_for(db_type_is.SQLITE)
	def test_connect_survives_session_time_zone_failure(self):
		with patch(
			"frappe.database.database.get_system_timezone", side_effect=Exception("timezone unavailable")
		):
			db = get_db(
				socket=frappe.db.socket,
				host=frappe.db.host,
				user=frappe.db.user,
				password=frappe.db.password,
				port=frappe.db.port,
				cur_db_name=frappe.db.cur_db_name,
			)
			try:
				self.assertEqual(db.sql("select 1")[0][0], 1)
			finally:
				db.close()


@run_only_if(db_type_is.MARIADB)
class TestDDLCommandsMaria(IntegrationTestCase):
	test_table_name = "TestNotes"

	def setUp(self) -> None:
		frappe.db.sql_ddl(
			f"""
			CREATE TABLE IF NOT EXISTS `tab{self.test_table_name}` (`id` INT NULL, content TEXT, PRIMARY KEY (`id`));
			"""
		)

	def tearDown(self) -> None:
		frappe.db.sql(f"DROP TABLE tab{self.test_table_name};")
		self.test_table_name = "TestNotes"

	def test_rename(self) -> None:
		new_table_name = f"{self.test_table_name}_new"
		frappe.db.rename_table(self.test_table_name, new_table_name)
		check_exists = frappe.db.sql(
			f"""
			SELECT * FROM INFORMATION_SCHEMA.TABLES
			WHERE TABLE_NAME = N'tab{new_table_name}';
			"""
		)
		self.assertGreater(len(check_exists), 0)
		self.assertIn(f"tab{new_table_name}", check_exists[0])

		# * so this table is deleted after the rename
		self.test_table_name = new_table_name

	def test_describe(self) -> None:
		self.assertSequenceEqual(
			[
				("id", "int(11)", "NO", "PRI", None, ""),
				("content", "text", "YES", "", None, ""),
			],
			frappe.db.describe(self.test_table_name),
		)

	def test_change_type(self) -> None:
		def get_table_description():
			return frappe.db.sql(f"DESC `tab{self.test_table_name}`")

		# try changing from int to varchar
		frappe.db.change_column_type("TestNotes", "id", "varchar(255)")
		self.assertIn("varchar(255)", get_table_description()[0])

		# try changing from varchar to bigint
		frappe.db.change_column_type("TestNotes", "id", "bigint")
		self.assertIn("bigint(20)", get_table_description()[0])

	def test_add_index(self) -> None:
		index_name = "test_index"
		frappe.db.add_index(self.test_table_name, ["id", "content(50)"], index_name)
		indexs_in_table = frappe.db.sql(
			f"""
			SHOW INDEX FROM tab{self.test_table_name}
			WHERE Key_name = '{index_name}';
			"""
		)
		self.assertEqual(len(indexs_in_table), 2)

	def test_db_table_columns_only_from_site_database(self) -> None:
		self.assertEqual(frappe.db.get_db_table_columns("COLUMNS"), [])

	def test_table_count_cache_only_from_site_database(self) -> None:
		from frappe.cache_manager import build_table_count_cache

		counts = build_table_count_cache()
		self.assertIn(self.test_table_name, counts)
		self.assertNotIn("COLUMNS", counts)


@run_only_if(db_type_is.SQLITE)
class TestDDLCommandsSQLite(IntegrationTestCase):
	def setUp(self) -> None:
		suffix = frappe.generate_hash(length=8)
		self.doctype = f"SQLiteSchema{suffix}"
		self.table_name = f"tab{self.doctype}"
		self.audit_table = f"__sqlite_schema_audit_{suffix}"
		self.other_tables = []

	def tearDown(self) -> None:
		for table_name in [self.table_name, self.audit_table, *self.other_tables]:
			frappe.db.sql_ddl(f"DROP TABLE IF EXISTS `{table_name}`")

	def create_doctype_table(self, field_definition: str) -> None:
		frappe.db.sql_ddl(
			f"""CREATE TABLE `{self.table_name}` (
				`name` varchar(140) PRIMARY KEY,
				`creation` timestamp,
				`modified` timestamp,
				`modified_by` varchar(140),
				`owner` varchar(140),
				`docstatus` INTEGER NOT NULL DEFAULT 0,
				`idx` INTEGER NOT NULL DEFAULT 0,
				{field_definition}
			)"""
		)

	def test_connection_starts_an_enclosing_transaction(self) -> None:
		from frappe.database import get_db

		database = get_db(cur_db_name=frappe.conf.db_name)
		self.addCleanup(database.close)
		database.connect()

		self.assertTrue(database._conn.in_transaction)
		database.savepoint("nested_write")
		database.sql(f"CREATE TABLE `{self.table_name}` (`name` TEXT)")
		database.release_savepoint("nested_write")
		database.rollback()
		self.assertFalse(database.table_exists(self.doctype, cached=False))

	def test_schema_cache_is_invalidated_after_rollback(self) -> None:
		from frappe.database import get_db

		database = get_db(cur_db_name=frappe.conf.db_name)
		self.addCleanup(database.close)
		database.connect()

		database.sql(f"CREATE TABLE `{self.table_name}` (`name` TEXT)")
		self.assertTrue(database.table_exists(self.doctype))

		database.rollback()
		self.assertFalse(database.table_exists(self.doctype))

	def test_schema_cache_is_invalidated_after_commit(self) -> None:
		from frappe.database import get_db

		database = frappe.db
		secondary_database = get_db(cur_db_name=frappe.conf.db_name)
		self.addCleanup(secondary_database.close)
		secondary_database.connect()
		cache_key = f"table_columns::{self.table_name}"
		frappe.db.sql_ddl(f"CREATE TABLE `{self.table_name}` (`name` TEXT)")

		database.sql(f"ALTER TABLE `{self.table_name}` ADD COLUMN `value` TEXT")
		self.assertEqual(database.get_db_table_columns(self.table_name), ["name", "value"])
		self.assertIsNone(frappe.client_cache.get_value(cache_key))

		self.assertEqual(secondary_database.get_db_table_columns(self.table_name), ["name"])
		secondary_database.rollback()

		database.commit()
		self.assertIsNone(frappe.client_cache.get_value(cache_key))
		self.assertEqual(secondary_database.get_db_table_columns(self.table_name), ["name", "value"])
		secondary_database.rollback()

	def get_test_meta(self, field: frappe._dict):
		class TestMeta(frappe._dict):
			def get(self, key, default=None):
				return super().get(key) if key in self else default

			def get_fieldnames_with_value(self, **kwargs):
				return self.fields

		return TestMeta(
			istable=1,
			issingle=0,
			autoname="hash",
			sort_field="creation",
			track_seen=0,
			is_virtual=0,
			fields=[field],
		)

	def test_only_known_equivalent_types_skip_a_rebuild(self) -> None:
		from frappe.database.sqlite.schema import SQLiteTable, types_are_compatible

		self.assertTrue(types_are_compatible("TEXT", "varchar(140)"))
		self.assertTrue(types_are_compatible("DATETIME", "timestamp"))
		self.assertFalse(types_are_compatible("varchar(140)", "varchar(255)"))
		self.assertFalse(types_are_compatible("DATE", "timestamp"))
		self.assertFalse(types_are_compatible("TEXT", "uuid"))
		self.assertFalse(types_are_compatible("INT", "bigint"))

		self.create_doctype_table("`payload` TEXT")
		table = SQLiteTable(
			self.doctype,
			self.get_test_meta(frappe._dict(fieldname="payload", fieldtype="Data")),
		)
		table.validate()
		with patch("frappe.database.sqlite.database.rebuild_table") as rebuild_table:
			table.alter()
		rebuild_table.assert_not_called()
		self.assertEqual(frappe.db.get_column_type(self.doctype, "payload"), "text")

	def test_numeric_type_change_validates_syntax_and_range(self) -> None:
		from frappe.database.sqlite.schema import SQLiteTable

		self.create_doctype_table("`amount` TEXT")
		table = SQLiteTable.__new__(SQLiteTable)
		table.doctype = self.doctype
		table.table_name = self.table_name

		invalid_values = (
			("Int", None, "not-a-number"),
			("Int", None, str(2**31)),
			("Long Int", None, str(2**63)),
			("Float", None, "1e999"),
			("Float", None, "1e-999"),
		)
		for fieldtype, length, value in invalid_values:
			with self.subTest(fieldtype=fieldtype, value=value):
				frappe.db.sql(f"DELETE FROM `{self.table_name}`")
				frappe.db.sql(
					f"INSERT INTO `{self.table_name}` (`name`, `amount`) VALUES ('row', %s)",
					(value,),
				)
				column = frappe._dict(fieldname="amount", fieldtype=fieldtype, length=length)
				with self.assertRaisesRegex(frappe.ValidationError, "cannot be converted"):
					table.validate_type_change(column)

		valid_values = (
			("Int", None, str(-(2**31))),
			("Int", None, str(2**31 - 1)),
			("Long Int", None, str(-(2**63))),
			("Long Int", None, str(2**63 - 1)),
			("Float", None, "1.25e100"),
		)
		for fieldtype, length, value in valid_values:
			with self.subTest(fieldtype=fieldtype, value=value):
				frappe.db.sql(f"DELETE FROM `{self.table_name}`")
				frappe.db.sql(
					f"INSERT INTO `{self.table_name}` (`name`, `amount`) VALUES ('row', %s)",
					(value,),
				)
				column = frappe._dict(fieldname="amount", fieldtype=fieldtype, length=length)
				table.validate_type_change(column)

	def test_numeric_type_change_replaces_blanks_with_the_default(self) -> None:
		from frappe.database.sqlite.schema import SQLiteTable

		self.create_doctype_table("`amount` TEXT")
		frappe.db.sql(
			f"INSERT INTO `{self.table_name}` (`name`, `amount`) VALUES (%s, %s), (%s, %s)",
			("blank", "", "number", "12.5"),
		)
		table = SQLiteTable(
			self.doctype,
			self.get_test_meta(frappe._dict(fieldname="amount", fieldtype="Currency", default="7.5")),
		)
		table.validate()
		table.alter()

		self.assertEqual(frappe.db.get_column_type(self.doctype, "amount"), "real")
		self.assertEqual(
			frappe.db.sql(f"SELECT `name`, `amount` FROM `{self.table_name}` ORDER BY `name`"),
			(("blank", 7.5), ("number", 12.5)),
		)

	def test_rename_column_uses_the_column_name_from_pragma(self) -> None:
		frappe.db.sql_ddl(f"CREATE TABLE `{self.table_name}` (`name` TEXT PRIMARY KEY, `old_name` TEXT)")
		frappe.db.sql(
			f"INSERT INTO `{self.table_name}` (`name`, `old_name`) VALUES (%s, %s)",
			("row-1", "value"),
		)

		frappe.db.rename_column(self.doctype, "old_name", "new_name")

		columns = frappe.db.sql(f"PRAGMA table_info(`{self.table_name}`)", as_dict=True)
		self.assertEqual([column.name for column in columns], ["name", "new_name"])
		self.assertEqual(frappe.db.sql(f"SELECT `new_name` FROM `{self.table_name}`")[0][0], "value")

	def test_change_type_preserves_schema_and_an_unrelated_new_table(self) -> None:
		legacy_temp_table = f"{self.table_name}_new"
		self.other_tables.append(legacy_temp_table)
		frappe.db.sql_ddl(f"CREATE TABLE `{self.audit_table}` (`row_id` INTEGER)")
		frappe.db.sql_ddl(f"CREATE TABLE `{legacy_temp_table}` (`value` TEXT)")
		frappe.db.sql(f"INSERT INTO `{legacy_temp_table}` VALUES ('keep me')")
		frappe.db.sql_ddl(
			f"""CREATE TABLE `{self.table_name}` (
				`id` INTEGER PRIMARY KEY AUTOINCREMENT,
				`code` TEXT NOT NULL DEFAULT 'fallback' UNIQUE,
				`payload` TEXT
			)"""
		)
		frappe.db.sql_ddl(f"CREATE INDEX `{self.table_name}_payload_idx` ON `{self.table_name}` (`payload`)")
		frappe.db.sql_ddl(
			f"CREATE INDEX `{self.table_name}_partial_idx` ON `{self.table_name}` (`code`) "
			"WHERE `payload` IS NOT NULL"
		)
		frappe.db.sql_ddl(
			f"""CREATE TRIGGER `{self.table_name}_audit`
			AFTER INSERT ON `{self.table_name}`
			BEGIN
				INSERT INTO `{self.audit_table}` (`row_id`) VALUES (NEW.`id`);
			END"""
		)
		frappe.db.sql(
			f"INSERT INTO `{self.table_name}` (`code`, `payload`) VALUES (%s, %s)",
			("first", "one"),
		)

		frappe.db.change_column_type(self.doctype, "payload", "varchar(140)", nullable=True)

		columns = {
			column.name: column
			for column in frappe.db.sql(f"PRAGMA table_info(`{self.table_name}`)", as_dict=True)
		}
		self.assertEqual(columns["id"].pk, 1)
		self.assertEqual(columns["code"].notnull, 1)
		self.assertEqual(columns["code"].dflt_value, "'fallback'")
		self.assertEqual(columns["payload"].type.lower(), "varchar(140)")

		from frappe.database.sqlite.database import get_table_indexes

		indexes = get_table_indexes(self.table_name)
		self.assertTrue(any(index["unique"] and index["columns"] == ("code",) for index in indexes))
		self.assertTrue(any(index["columns"] == ("payload",) for index in indexes))
		self.assertTrue(any(index["partial"] for index in indexes))

		frappe.db.sql(
			f"INSERT INTO `{self.table_name}` (`code`, `payload`) VALUES (%s, %s)",
			("second", "two"),
		)
		self.assertEqual(frappe.db.sql(f"SELECT `id` FROM `{self.table_name}` ORDER BY `id`"), ((1,), (2,)))
		self.assertEqual(
			frappe.db.sql(f"SELECT `row_id` FROM `{self.audit_table}` ORDER BY `row_id`"),
			((1,), (2,)),
		)
		self.assertEqual(frappe.db.sql(f"SELECT `value` FROM `{legacy_temp_table}`"), (("keep me",),))

	def test_schema_sync_preserves_unique_expression_indexes(self) -> None:
		from frappe.database.sqlite.database import get_table_indexes
		from frappe.database.sqlite.schema import SQLiteTable

		index_name = f"{self.table_name}_code_expression_unique"
		self.create_doctype_table("`code` varchar(140), `other` varchar(140)")
		frappe.db.sql_ddl(
			f"CREATE UNIQUE INDEX `{index_name}` ON `{self.table_name}` (`code`, LOWER(`other`))"
		)

		table = SQLiteTable(
			self.doctype,
			self.get_test_meta(frappe._dict(fieldname="code", fieldtype="Data", unique=0)),
		)
		table.validate()
		table.alter()

		self.assertTrue(frappe.db.has_index(self.table_name, index_name))
		expression_index = next(
			index for index in get_table_indexes(self.table_name) if index["name"] == index_name
		)
		self.assertEqual(expression_index["columns"], ("code", None))
		frappe.db.sql(
			f"INSERT INTO `{self.table_name}` (`name`, `code`, `other`) VALUES (%s, %s, %s)",
			("first", "same", "VALUE"),
		)
		with self.assertRaises(sqlite3.IntegrityError):
			frappe.db.sql(
				f"INSERT INTO `{self.table_name}` (`name`, `code`, `other`) VALUES (%s, %s, %s)",
				("second", "same", "value"),
			)

	def test_rebuild_failure_rolls_back_to_the_original_table(self) -> None:
		frappe.db.sql_ddl(f"CREATE TABLE `{self.table_name}` (`name` TEXT PRIMARY KEY, `value` TEXT)")
		frappe.db.sql_ddl(f"CREATE INDEX `{self.table_name}_value_idx` ON `{self.table_name}` (`value`)")
		frappe.db.sql(f"INSERT INTO `{self.table_name}` VALUES (%s, %s)", ("row-1", "value"))

		with (
			patch(
				"frappe.database.sqlite.database._restore_explicit_indexes",
				side_effect=RuntimeError("injected rebuild failure"),
			),
			self.assertRaisesRegex(RuntimeError, "injected rebuild failure"),
		):
			frappe.db.change_column_type(self.doctype, "value", "varchar(140)", nullable=True)

		columns = {
			column.name: column
			for column in frappe.db.sql(f"PRAGMA table_info(`{self.table_name}`)", as_dict=True)
		}
		self.assertEqual(columns["value"].type.lower(), "text")
		self.assertEqual(frappe.db.sql(f"SELECT * FROM `{self.table_name}`"), (("row-1", "value"),))
		self.assertTrue(frappe.db.has_index(self.table_name, f"{self.table_name}_value_idx"))

	def test_schema_changes_remain_in_the_caller_transaction(self) -> None:
		from frappe.database.sqlite.schema import SQLiteTable

		frappe.db.sql_ddl(f"CREATE TABLE `{self.audit_table}` (`value` TEXT)")
		frappe.db.sql(f"INSERT INTO `{self.audit_table}` VALUES ('pending')")
		SQLiteTable.run_schema_queries([f"CREATE TABLE `{self.table_name}` (`name` TEXT)"])

		frappe.db.rollback()
		self.assertFalse(frappe.db.table_exists(self.doctype, cached=False))
		self.assertEqual(frappe.db.sql(f"SELECT * FROM `{self.audit_table}`"), ())

	def test_schema_batch_failure_does_not_commit_pending_writes(self) -> None:
		import sqlite3

		from frappe.database.sqlite.schema import SQLiteTable

		frappe.db.sql_ddl(f"CREATE TABLE `{self.audit_table}` (`value` TEXT)")
		frappe.db.sql(f"INSERT INTO `{self.audit_table}` VALUES ('pending')")

		with self.assertRaises(frappe.db.OperationalError):
			SQLiteTable.run_schema_queries(
				[
					f"CREATE TABLE `{self.table_name}` (`name` TEXT)",
					f"CREATE TABLE `{self.table_name}` (`duplicate` TEXT)",
				]
			)

		with sqlite3.connect(frappe.db.get_db_path()) as observer:
			self.assertEqual(observer.execute(f'SELECT * FROM "{self.audit_table}"').fetchall(), [])
		self.assertFalse(frappe.db.table_exists(self.doctype, cached=False))

	def test_rebuild_remains_in_the_caller_transaction(self) -> None:
		frappe.db.sql_ddl(f"CREATE TABLE `{self.audit_table}` (`value` TEXT)")
		frappe.db.sql_ddl(f"CREATE TABLE `{self.table_name}` (`name` TEXT PRIMARY KEY, `value` TEXT)")
		frappe.db.sql(f"INSERT INTO `{self.audit_table}` VALUES ('pending')")

		frappe.db.change_column_type(self.doctype, "value", "varchar(140)", nullable=True)
		self.assertEqual(frappe.db.get_column_type(self.doctype, "value"), "varchar(140)")

		frappe.db.rollback()
		self.assertEqual(frappe.db.get_column_type(self.doctype, "value"), "text")
		self.assertEqual(frappe.db.sql(f"SELECT * FROM `{self.audit_table}`"), ())

	def test_rebuild_rejects_schema_features_it_cannot_preserve(self) -> None:
		definitions: dict[str, str | None] = {
			"check": "`name` TEXT PRIMARY KEY, `value` TEXT CHECK (`value` <> '')",
			"collation": "`name` TEXT PRIMARY KEY, `value` TEXT COLLATE NOCASE",
			"foreign key": "`name` TEXT PRIMARY KEY, `value` TEXT, `parent` TEXT REFERENCES `parent` (`name`)",
			"generated": "`name` TEXT PRIMARY KEY, `value` TEXT, `normalized` TEXT AS (LOWER(`value`))",
			"strict": None,
			"without rowid": None,
		}

		for feature, definition in definitions.items():
			with self.subTest(feature=feature):
				frappe.db.sql_ddl(f"DROP TABLE IF EXISTS `{self.table_name}`")
				if feature == "strict":
					frappe.db.sql_ddl(
						f"CREATE TABLE `{self.table_name}` (`name` TEXT PRIMARY KEY, `value` TEXT) STRICT"
					)
				elif feature == "without rowid":
					frappe.db.sql_ddl(
						f"CREATE TABLE `{self.table_name}` (`name` TEXT PRIMARY KEY, `value` TEXT) WITHOUT ROWID"
					)
				else:
					assert definition is not None
					frappe.db.sql_ddl(f"CREATE TABLE `{self.table_name}` ({definition})")

				with self.assertRaisesRegex(RuntimeError, "unsupported schema features"):
					frappe.db.change_column_type(self.doctype, "value", "varchar(140)", nullable=True)

	def test_schema_alter_uses_the_preserving_rebuild(self) -> None:
		from frappe.database.sqlite.schema import SQLiteTable

		class TestMeta(frappe._dict):
			def get(self, key, default=None):
				return super().get(key) if key in self else default

			def get_fieldnames_with_value(self, **kwargs):
				return self.fields

		frappe.db.sql_ddl(f"CREATE TABLE `{self.audit_table}` (`name` TEXT)")
		frappe.db.sql_ddl(
			f"""CREATE TABLE `{self.table_name}` (
				`name` varchar(140) PRIMARY KEY,
				`creation` timestamp,
				`modified` timestamp,
				`modified_by` varchar(140),
				`owner` varchar(140),
				`docstatus` INTEGER NOT NULL DEFAULT 0,
				`idx` INTEGER NOT NULL DEFAULT 0,
				`payload` TEXT NOT NULL DEFAULT 'before' UNIQUE
			)"""
		)
		frappe.db.sql_ddl(f"CREATE INDEX `{self.table_name}_payload_idx` ON `{self.table_name}` (`payload`)")
		frappe.db.sql_ddl(
			f"""CREATE TRIGGER `{self.table_name}_audit`
			AFTER INSERT ON `{self.table_name}`
			BEGIN
				INSERT INTO `{self.audit_table}` (`name`) VALUES (NEW.`name`);
			END"""
		)
		frappe.db.sql(f"INSERT INTO `{self.table_name}` (`name`) VALUES ('first')")

		meta = TestMeta(
			istable=0,
			issingle=0,
			autoname="hash",
			sort_field="modified",
			track_seen=0,
			is_virtual=0,
			fields=[
				frappe._dict(
					fieldname="payload",
					fieldtype="Data",
					default="after",
					search_index=1,
					unique=1,
				)
			],
		)
		table = SQLiteTable(self.doctype, meta)
		table.validate()
		table.alter()

		columns = {
			column.name: column
			for column in frappe.db.sql(f"PRAGMA table_info(`{self.table_name}`)", as_dict=True)
		}
		self.assertEqual(columns["payload"].type.lower(), f"varchar({frappe.db.VARCHAR_LEN})")
		self.assertEqual(columns["payload"].dflt_value, "'after'")
		self.assertTrue(frappe.db.get_column_index(self.table_name, "payload", unique=True))
		self.assertTrue(frappe.db.get_column_index(self.table_name, "payload", unique=False))

		frappe.db.sql(f"INSERT INTO `{self.table_name}` (`name`) VALUES ('second')")
		self.assertEqual(
			frappe.db.sql(f"SELECT `name` FROM `{self.audit_table}` ORDER BY `name`"),
			(("first",), ("second",)),
		)

	def test_table_creation_uses_framework_declared_types_and_indexes(self) -> None:
		from frappe.database.sqlite.schema import SQLiteTable

		class TestMeta(frappe._dict):
			def get(self, key, default=None):
				return super().get(key) if key in self else default

			def get_fieldnames_with_value(self, **kwargs):
				return self.fields

		indexed_field = frappe._dict(
			fieldname="indexed_value",
			fieldtype="Data",
			search_index=1,
		)
		meta = TestMeta(
			istable=0,
			issingle=0,
			autoname="UUID",
			sort_field="modified",
			track_seen=0,
			is_virtual=0,
			fields=[indexed_field],
		)

		table = SQLiteTable(self.doctype, meta)
		table.create()

		columns = {
			column.name: column.type.lower()
			for column in frappe.db.sql(f"PRAGMA table_info(`{self.table_name}`)", as_dict=True)
		}
		self.assertEqual(columns["name"], "uuid")
		self.assertEqual(columns["creation"], "timestamp")
		self.assertEqual(columns["modified"], "timestamp")
		self.assertEqual(columns["owner"], f"varchar({frappe.db.VARCHAR_LEN})")
		self.assertEqual(columns["indexed_value"], f"varchar({frappe.db.VARCHAR_LEN})")
		self.assertTrue(frappe.db.get_column_index(self.table_name, "indexed_value", unique=False))


class TestDBSetValue(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.todo1 = frappe.get_doc(doctype="ToDo", description="test_set_value 1").insert()
		self.todo2 = frappe.get_doc(doctype="ToDo", description="test_set_value 2").insert()

	def test_update_single_doctype_field(self):
		value = frappe.db.get_single_value("System Settings", "deny_multiple_sessions")
		changed_value = not value

		frappe.db.set_single_value("System Settings", "deny_multiple_sessions", changed_value)
		current_value = frappe.db.get_single_value("System Settings", "deny_multiple_sessions")
		self.assertEqual(current_value, changed_value)

		changed_value = not current_value
		frappe.db.set_single_value("System Settings", "deny_multiple_sessions", changed_value)
		current_value = frappe.db.get_single_value("System Settings", "deny_multiple_sessions")
		self.assertEqual(current_value, changed_value)

		changed_value = not current_value
		frappe.db.set_single_value("System Settings", "deny_multiple_sessions", changed_value)
		current_value = frappe.db.get_single_value("System Settings", "deny_multiple_sessions")
		self.assertEqual(current_value, changed_value)

	def test_none_no_set_value(self):
		frappe.db.set_value("User", None, "middle_name", "test")
		with self.assertQueryCount(0):
			frappe.db.set_value("User", None, "middle_name", "test")
			frappe.db.set_value("User", "User", "middle_name", "test")

	def test_update_single_row_single_column(self):
		frappe.db.set_value("ToDo", self.todo1.name, "description", "test_set_value change 1")
		updated_value = frappe.db.get_value("ToDo", self.todo1.name, "description")
		self.assertEqual(updated_value, "test_set_value change 1")

	@patch("frappe.db.set_single_value")
	def test_set_single_value_with_set_value(self, single_set):
		frappe.db.set_value("Contact Us Settings", None, "country", "India")
		single_set.assert_called_once()

	def test_update_single_row_multiple_columns(self):
		description, status = "Upated by test_update_single_row_multiple_columns", "Closed"

		frappe.db.set_value(
			"ToDo",
			self.todo1.name,
			{
				"description": description,
				"status": status,
			},
			update_modified=False,
		)

		updated_desciption, updated_status = frappe.db.get_value(
			"ToDo", filters={"name": self.todo1.name}, fieldname=["description", "status"]
		)

		self.assertEqual(description, updated_desciption)
		self.assertEqual(status, updated_status)

	def test_update_multiple_rows_single_column(self):
		frappe.db.set_value("ToDo", {"description": ("like", "%test_set_value%")}, "description", "change 2")

		self.assertEqual(frappe.db.get_value("ToDo", self.todo1.name, "description"), "change 2")
		self.assertEqual(frappe.db.get_value("ToDo", self.todo2.name, "description"), "change 2")

	def test_update_multiple_rows_multiple_columns(self):
		todos_to_update = frappe.get_all(
			"ToDo",
			filters={"description": ("like", "%test_set_value%"), "status": ("!=", "Closed")},
			pluck="name",
		)

		frappe.db.set_value(
			"ToDo",
			{"description": ("like", "%test_set_value%"), "status": ("!=", "Closed")},
			{"status": "Closed", "priority": "High"},
		)

		test_result = frappe.get_all(
			"ToDo", filters={"name": ("in", todos_to_update)}, fields=["status", "priority"]
		)

		self.assertTrue(all(x for x in test_result if x["status"] == "Closed"))
		self.assertTrue(all(x for x in test_result if x["priority"] == "High"))

	def test_update_modified_options(self):
		self.todo2.reload()

		todo = self.todo2
		updated_description = f"{todo.description} - by `test_update_modified_options`"
		custom_modified = datetime.datetime.fromisoformat(add_days(now(), 10))
		custom_modified_by = "user_that_doesnt_exist@example.com"

		frappe.db.set_value("ToDo", todo.name, "description", updated_description, update_modified=False)
		self.assertEqual(updated_description, frappe.db.get_value("ToDo", todo.name, "description"))
		self.assertEqual(todo.modified, frappe.db.get_value("ToDo", todo.name, "modified"))

		frappe.db.set_value(
			"ToDo",
			todo.name,
			"description",
			"test_set_value change 1",
			modified=custom_modified,
			modified_by=custom_modified_by,
		)
		self.assertTupleEqual(
			(custom_modified, custom_modified_by),
			frappe.db.get_value("ToDo", todo.name, ["modified", "modified_by"]),
		)

	def test_set_value(self):
		self.todo1.reload()

		frappe.db.set_value(
			self.todo1.doctype,
			self.todo1.name,
			"description",
			f"{self.todo1.description}-edit by `test_for_update`",
		)
		query = str(frappe.db.last_query)

		if frappe.conf.db_type == "postgres":
			from frappe.database.postgres.database import modify_query

			self.assertTrue(modify_query("UPDATE `tabToDo` SET") in query)
		if frappe.conf.db_type == "mariadb":
			self.assertTrue("UPDATE `tabToDo` SET" in query)

	def test_bool_value_for_check_field(self):
		# postgres does not accept `true` in a smallint (Check) column
		frappe.db.set_value("User", "Administrator", "mute_sounds", True)
		self.assertEqual(frappe.db.get_value("User", "Administrator", "mute_sounds"), 1)

		frappe.db.set_value("User", "Administrator", "mute_sounds", False)
		self.assertEqual(frappe.db.get_value("User", "Administrator", "mute_sounds"), 0)

	def test_cleared_cache(self):
		self.todo2.reload()
		frappe.get_cached_doc(self.todo2.doctype, self.todo2.name)  # init cache

		description = f"{self.todo2.description}-edit by `test_cleared_cache`"

		frappe.db.set_value(self.todo2.doctype, self.todo2.name, "description", description)
		cached_doc = frappe.get_cached_doc(self.todo2.doctype, self.todo2.name)
		self.assertEqual(cached_doc.description, description)


@run_only_if(db_type_is.POSTGRES)
class TestDDLCommandsPost(IntegrationTestCase):
	test_table_name = "TestNotes"

	def setUp(self) -> None:
		# several tests here call APIs that commit (add_index, advisory_lock, ...), so this table
		# outlives a rollback. Drop first, and unconditionally in tearDown, or one failing test
		# leaves it behind and every later run dies in setUp with "relation already exists".
		self._drop_test_tables()
		frappe.db.sql(
			f"""
			CREATE TABLE "tab{self.test_table_name}" ("id" INT NULL, content text, PRIMARY KEY ("id"))
			"""
		)

	def tearDown(self) -> None:
		self.test_table_name = "TestNotes"
		self._drop_test_tables()

	def _drop_test_tables(self) -> None:
		for table in ("tabTestNotes", "tabTestNotes_new"):
			frappe.db.sql_ddl(f'DROP TABLE IF EXISTS "{table}" CASCADE')

	def test_rename(self) -> None:
		new_table_name = f"{self.test_table_name}_new"
		frappe.db.rename_table(self.test_table_name, new_table_name)
		check_exists = frappe.db.sql(
			f"""
			SELECT EXISTS (
			SELECT FROM information_schema.tables
			WHERE  table_name = 'tab{new_table_name}'
			);
			"""
		)
		self.assertTrue(check_exists[0][0])

		# * so this table is deleted after the rename
		self.test_table_name = new_table_name

	def test_describe(self) -> None:
		self.assertSequenceEqual([("id",), ("content",)], frappe.db.describe(self.test_table_name))

	def test_change_type(self) -> None:
		from psycopg.errors import DatatypeMismatch

		def get_table_description():
			return frappe.db.sql(
				f"""
				SELECT
					table_name,
					column_name,
					data_type
				FROM
					information_schema.columns
				WHERE
					table_name = 'tab{self.test_table_name}'"""
			)

		# try changing from int to varchar
		frappe.db.change_column_type(self.test_table_name, "id", "varchar(255)")
		self.assertIn("character varying", get_table_description()[0])

		# try changing from varchar to int
		try:
			frappe.db.change_column_type(self.test_table_name, "id", "bigint")
		except DatatypeMismatch:
			frappe.db.rollback()

		# try changing from varchar to int (using cast)
		frappe.db.change_column_type(self.test_table_name, "id", "bigint", use_cast=True)
		self.assertIn("bigint", get_table_description()[0])

	def test_add_index(self) -> None:
		index_name = "test_index"
		frappe.db.add_index(self.test_table_name, ["id", "content(50)"], index_name)
		indexs_in_table = frappe.db.sql(
			f"""
			SELECT indexname
			FROM pg_indexes
			WHERE tablename = 'tab{self.test_table_name}'
			AND indexname = '{index_name}' ;
			""",
		)
		self.assertEqual(len(indexs_in_table), 1)

	def test_advisory_lock(self) -> None:
		def advisory_count():
			return frappe.db.sql("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'")[0][0]

		before = advisory_count()
		with frappe.db.advisory_lock("frappe-test-lock"):
			self.assertEqual(advisory_count(), before + 1)
		self.assertEqual(advisory_count(), before)

	def test_advisory_lock_released_after_query_error(self) -> None:
		# A DB error inside the block aborts the transaction; the session-scoped lock must still be
		# released on exit, not leaked. Regression: the unlock in `finally` runs on the aborted txn.
		def advisory_count():
			return frappe.db.sql("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'")[0][0]

		before = advisory_count()
		with self.assertRaises(Exception):
			with frappe.db.advisory_lock("frappe-test-lock-error"):
				frappe.db.sql("SELECT * FROM tab_does_not_exist")
		frappe.db.rollback()
		self.assertEqual(advisory_count(), before)

	def test_advisory_lock_query_error_keeps_the_callers_savepoint(self) -> None:
		from psycopg.errors import UndefinedTable

		frappe.db.sql(f'INSERT INTO "tab{self.test_table_name}" VALUES (1, %s)', ("before the lock",))
		with savepoint(catch=UndefinedTable):
			with frappe.db.advisory_lock("frappe-test-lock-savepoint"):
				frappe.db.sql("SELECT * FROM tab_does_not_exist")

		self.assertEqual(
			frappe.db.sql(f'SELECT content FROM "tab{self.test_table_name}"'), (("before the lock",),)
		)

	def _indexdef(self, field: str, using: str) -> str:
		from frappe.database.postgres.schema import get_qualified_index_name

		name = get_qualified_index_name(f"tab{self.test_table_name}", [field], using)
		return frappe.db.sql("SELECT indexdef FROM pg_indexes WHERE indexname = %s", (name,))[0][0]

	def test_add_index_trigram(self) -> None:
		frappe.db.add_index(self.test_table_name, ["content"], using="gin_trgm")
		indexdef = self._indexdef("content", "gin_trgm")
		self.assertIn("USING gin", indexdef)
		self.assertIn("gin_trgm_ops", indexdef)

	def test_add_index_fulltext(self) -> None:
		frappe.db.add_index(self.test_table_name, ["content"], using="gin_fulltext")
		indexdef = self._indexdef("content", "gin_fulltext")
		self.assertIn("USING gin", indexdef)
		self.assertIn("to_tsvector", indexdef)

	def test_add_index_partial(self) -> None:
		frappe.db.add_index(self.test_table_name, ["id"], index_name="test_partial", where="id > 0")
		indexdef = frappe.db.sql("SELECT indexdef FROM pg_indexes WHERE indexname = 'test_partial'")[0][0]
		self.assertIn("WHERE", indexdef)

	def test_covering_index(self) -> None:
		frappe.db.add_index(self.test_table_name, ["id"], index_name="test_covering", include=["content"])
		indexdef = frappe.db.sql("SELECT indexdef FROM pg_indexes WHERE indexname = 'test_covering'")[0][0]
		self.assertIn("INCLUDE", indexdef)
		self.assertIn("content", indexdef)

	def test_bulk_insert_matches_insert_for_time_values(self) -> None:
		import datetime

		from frappe.core.doctype.doctype.test_doctype import new_doctype

		doctype = new_doctype(fields=[{"fieldname": "shift", "fieldtype": "Time"}]).insert()
		table = f"tab{doctype.name}"
		self.addCleanup(frappe.db.commit)
		self.addCleanup(frappe.db.sql_ddl, f'DROP TABLE IF EXISTS "{table}" CASCADE')
		self.addCleanup(doctype.delete)

		# a Time field is a timedelta and MariaDB's TIME accepts well past 24h, so migrated data
		# can carry one. COPY must not reject what the row-by-row INSERT path accepts.
		for value in (
			datetime.timedelta(hours=13, minutes=3, seconds=4),
			datetime.timedelta(hours=25, minutes=3, seconds=4),
			datetime.timedelta(hours=49),
		):
			frappe.db.sql(f'DELETE FROM "{table}"')
			frappe.db.bulk_insert(doctype.name, ["name", "shift"], [["copied", value]])
			frappe.db.sql(f'INSERT INTO "{table}" (name, shift) VALUES (%s, %s)', ("inserted", value))
			rows = dict(frappe.db.sql(f'SELECT name, shift FROM "{table}"'))
			self.assertEqual(rows["copied"], rows["inserted"], msg=f"COPY differs from INSERT for {value}")

	def test_default_index_names_separate_plain_partial_and_covering(self) -> None:
		frappe.db.add_index(self.test_table_name, ["id"])
		frappe.db.add_index(self.test_table_name, ["id"], where="id > 0")
		frappe.db.add_index(self.test_table_name, ["id"], where="id > 100")
		frappe.db.add_index(self.test_table_name, ["id"], include=["content"])

		defs = frappe.db.sql(
			"""SELECT indexdef FROM pg_indexes
			WHERE tablename = %s AND indexname LIKE %s""",
			(f"tab{self.test_table_name}", f"tab{self.test_table_name}_id%_index"),
			pluck=True,
		)
		self.assertEqual(len(defs), 4, msg=f"each definition needs its own index, got {defs}")
		self.assertEqual(len([d for d in defs if "WHERE (id > 0)" in d]), 1)
		self.assertEqual(len([d for d in defs if "WHERE (id > 100)" in d]), 1)
		self.assertEqual(len([d for d in defs if "INCLUDE (content)" in d]), 1)

	def test_default_index_name_is_stable_for_one_definition(self) -> None:
		from frappe.database.postgres.schema import get_qualified_index_name

		table = f"tab{self.test_table_name}"
		# a comment is whitespace to SQL, so it does not change which index a predicate names
		for formatted, plain in (
			("id  >   0", "id > 0"),
			("id > 0 /* why */ AND id < 9", "id > 0 AND id < 9"),
			("id > 0 -- why\nAND id < 9", "id > 0 AND id < 9"),
		):
			self.assertEqual(
				get_qualified_index_name(table, ["id"], where=formatted),
				get_qualified_index_name(table, ["id"], where=plain),
				msg=f"{formatted!r} and {plain!r} are the same predicate",
			)

		# ... but the newline ending a line comment decides what is code, so it stays significant
		self.assertNotEqual(
			get_qualified_index_name(table, ["id"], where="id > 0 -- why\nAND id < 9"),
			get_qualified_index_name(table, ["id"], where="id > 0 -- why AND id < 9"),
		)
		# but whitespace inside a quoted token is part of the predicate, not formatting
		for two_spaces, one_space in (
			("content = 'a  b'", "content = 'a b'"),
			('"a  b" > 0', '"a b" > 0'),
			("content = $$a  b$$", "content = $$a b$$"),
			("content = $t$a  b$t$", "content = $t$a b$t$"),
			(r"content = E'a\'  b'", r"content = E'a\' b'"),
		):
			self.assertNotEqual(
				get_qualified_index_name(table, ["id"], where=two_spaces),
				get_qualified_index_name(table, ["id"], where=one_space),
				msg=f"{two_spaces!r} and {one_space!r} must not share a name",
			)
		self.assertNotEqual(
			get_qualified_index_name(table, ["id"]),
			get_qualified_index_name(table, ["id"], where="id > 0"),
		)
		self.assertNotEqual(
			get_qualified_index_name(table, ["id"], include=["content"]),
			get_qualified_index_name(table, ["id"]),
		)

	def test_long_non_ascii_index_names_fit_the_identifier_limit(self) -> None:
		from frappe.database.postgres.schema import get_qualified_index_name

		names = {get_qualified_index_name("tabToDo", ["custom_" + "é" * 24 + key]) for key in "ab"}
		self.assertEqual(len(names), 2)
		self.assertTrue(all(len(name.encode()) <= 63 for name in names), msg=names)

	def test_add_index_rejects_unknown_method(self) -> None:
		# `using` reaches the DDL string verbatim, so an unknown method must be refused, not run.
		with self.assertRaises(frappe.ValidationError):
			frappe.db.add_index(self.test_table_name, ["content"], using="gin; DROP TABLE x")

	def test_add_index_rejects_unsafe_columns(self) -> None:
		# field and include column names are interpolated into the DDL, so reject non-identifiers.
		with self.assertRaises(frappe.ValidationError):
			frappe.db.add_index(self.test_table_name, ['id") ; DROP TABLE x --'])
		with self.assertRaises(frappe.ValidationError):
			frappe.db.add_index(self.test_table_name, ["id"], include=['content") ; DROP TABLE x --'])

	def test_json_columns_return_strings(self) -> None:
		# Regression: psycopg auto-parses json/jsonb into python objects, but frappe models JSON
		# fields as strings (like MariaDB's longtext) and json.loads them on demand. A parsed value
		# diverges from MariaDB and breaks re-saving a doc whose JSON field came back as a list.
		row = frappe.db.sql("""SELECT '[1, 2]'::jsonb AS a, '{"k": 1}'::json AS b""", as_dict=True)[0]
		self.assertIsInstance(row.a, str)
		self.assertIsInstance(row.b, str)

	def test_search_index_unique_across_tables(self) -> None:
		# Regression: postgres index names are unique per schema (not per table like
		# MariaDB), so two doctypes that share a search_index fieldname used to collide --
		# `CREATE INDEX IF NOT EXISTS` skipped all but the first, leaving the other tables
		# without their single-column index.
		from frappe.core.doctype.doctype.test_doctype import new_doctype

		def _search_indexed_doctype():
			return new_doctype(
				fields=[
					{
						"label": "Shared",
						"fieldname": "shared_field",
						"fieldtype": "Data",
						"search_index": 1,
					}
				]
			).insert(ignore_permissions=True)

		dt1 = _search_indexed_doctype()
		dt2 = _search_indexed_doctype()
		try:
			self.assertTrue(
				frappe.db.get_column_index(f"tab{dt1.name}", "shared_field", unique=False),
				msg=f"{dt1.name} is missing its search index",
			)
			self.assertTrue(
				frappe.db.get_column_index(f"tab{dt2.name}", "shared_field", unique=False),
				msg=f"{dt2.name} is missing its search index (schema-global index name collision)",
			)
		finally:
			dt1.delete(ignore_permissions=True)
			dt2.delete(ignore_permissions=True)

	def test_add_index_unique_across_tables(self) -> None:
		# Regression: a manual frappe.db.add_index() with the default name used to produce an
		# unqualified, schema-global name (`field1_field2_index`), so two tables requesting an
		# index on the same fields collided -- the second `CREATE INDEX IF NOT EXISTS` was
		# skipped and that table never got its composite index. The default name is now
		# table-qualified, so each table gets its own.
		from frappe.core.doctype.doctype.test_doctype import new_doctype
		from frappe.database.postgres.schema import get_qualified_index_name

		def _two_field_doctype():
			return new_doctype(
				fields=[
					{"label": "Alpha", "fieldname": "alpha", "fieldtype": "Data"},
					{"label": "Beta", "fieldname": "beta", "fieldtype": "Data"},
				]
			).insert(ignore_permissions=True)

		dt1 = _two_field_doctype()
		dt2 = _two_field_doctype()
		try:
			frappe.db.add_index(dt1.name, ["alpha", "beta"])
			frappe.db.add_index(dt2.name, ["alpha", "beta"])
			for dt in (dt1, dt2):
				index_name = get_qualified_index_name(f"tab{dt.name}", ["alpha", "beta"])
				self.assertTrue(
					frappe.db.sql(
						"""SELECT 1 FROM pg_indexes
						WHERE schemaname = current_schema() AND tablename = %s AND indexname = %s""",
						(f"tab{dt.name}", index_name),
					),
					msg=f"{dt.name} is missing its composite add_index (schema-global name collision)",
				)
		finally:
			dt1.delete(ignore_permissions=True)
			dt2.delete(ignore_permissions=True)

	def test_sequence_table_creation(self):
		from frappe.core.doctype.doctype.test_doctype import new_doctype

		# fixed name: an earlier failed run would otherwise make every later one fail on insert
		if frappe.db.exists("DocType", "autoinc_dt_seq_test"):
			frappe.delete_doc("DocType", "autoinc_dt_seq_test", force=True, ignore_permissions=True)

		dt = new_doctype("autoinc_dt_seq_test", autoname="autoincrement").insert(ignore_permissions=True)
		self.addCleanup(
			lambda: (
				frappe.db.exists("DocType", "autoinc_dt_seq_test")
				and frappe.delete_doc("DocType", "autoinc_dt_seq_test", force=True, ignore_permissions=True)
			)
		)

		if frappe.db.db_type == "postgres":
			self.assertTrue(
				frappe.db.sql(
					"""select sequence_name FROM information_schema.sequences
				where sequence_name ilike 'autoinc_dt_seq_test%'"""
				)[0][0]
			)
		else:
			self.assertTrue(
				frappe.db.sql(
					"""select data_type FROM information_schema.tables
				where table_type = 'SEQUENCE' and table_name like 'autoinc_dt_seq_test%'"""
				)[0][0]
			)

		dt.delete(ignore_permissions=True)

	def test_is(self):
		user = frappe.qb.DocType("User")
		query_is_set = frappe.db.get_values(user, filters={user.name: ("is", "set")}, run=False).lower()

		query_is_not_set = frappe.db.get_values(
			user, filters={user.name: ("is", "not set")}, run=False
		).lower()
		self.assertIn('"name"<>%(param1)s', query_is_set)
		self.assertIn('"name" is null or "name"=%(param1)s', query_is_not_set)


@run_only_if(db_type_is.POSTGRES)
class TestTransactionManagement(IntegrationTestCase):
	def test_create_proper_transactions(self):
		def _get_transaction_id():
			return frappe.db.sql("select txid_current()", pluck=True)

		self.assertEqual(_get_transaction_id(), _get_transaction_id())

		frappe.db.rollback()
		self.assertEqual(_get_transaction_id(), _get_transaction_id())

		frappe.db.commit()
		self.assertEqual(_get_transaction_id(), _get_transaction_id())

	def test_transaction_advisory_lock(self):
		def advisory_count():
			return frappe.db.sql("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'")[0][0]

		before = advisory_count()
		frappe.db.transaction_advisory_lock("frappe-test-xact-lock")
		self.assertEqual(advisory_count(), before + 1)
		frappe.db.transaction_advisory_lock("frappe-test-xact-lock")  # re-entrant
		frappe.db.rollback()
		self.assertEqual(advisory_count(), before)


class TestReadOnlyTransaction(IntegrationTestCase):
	def setUp(self):
		frappe.db.rollback()

	def test_reads_work_and_every_write_is_refused(self):
		with frappe.db.read_only():
			self.assertTrue(frappe.db.exists("User", "Administrator"))
			self.assertRaises(frappe.InReadOnlyMode, frappe.get_doc(doctype="ToDo", description="x").insert)
			# a commit inside begins another read-only transaction, and runs no after-commit callback
			ran = []
			frappe.db.after_commit.add(lambda: ran.append(1))
			frappe.db.commit()
			self.assertRaises(frappe.InReadOnlyMode, frappe.db.set_value, "User", "Guest", "bio", "x")
			frappe.db.rollback()
			self.assertRaises(frappe.InReadOnlyMode, frappe.db.set_value, "User", "Guest", "bio", "x")
			self.assertEqual(ran, [])
		self.assertFalse(frappe.db.in_read_only_transaction)
		todo = frappe.get_doc(doctype="ToDo", description="after").insert()
		self.assertTrue(frappe.db.exists("ToDo", todo.name))

	@run_only_if(db_type_is.MARIADB)
	def test_ddl_cannot_leave_it(self):
		with frappe.db.read_only():
			self.assertRaises(frappe.InReadOnlyMode, frappe.db.sql, "create table `_read_only_t` (a int)")
			frappe.db.sql("commit")
			self.assertRaises(frappe.InReadOnlyMode, frappe.db.set_value, "User", "Guest", "bio", "x")

	def test_nested_use_keeps_the_outer_one(self):
		with frappe.db.read_only():
			with frappe.db.read_only():
				pass
			self.assertTrue(frappe.db.in_read_only_transaction)
			self.assertRaises(frappe.InReadOnlyMode, frappe.db.set_value, "User", "Guest", "bio", "x")

	def test_an_open_transaction_with_writes_must_end_first(self):
		frappe.db.set_value("User", "Guest", "bio", "before")
		with self.assertRaises(frappe.ValidationError):
			with frappe.db.read_only():
				pass
		self.assertFalse(frappe.db.in_read_only_transaction)
		self.assertEqual(frappe.db.get_value("User", "Guest", "bio"), "before")

	def test_an_error_log_inside_is_deferred(self):
		with frappe.db.read_only():
			frappe.log_error("read-only scope")
			self.assertEqual(frappe.db.transaction_writes, 0)


# Treat same DB as replica for tests, a separate connection will be opened
class TestReplicaConnections(IntegrationTestCase):
	def test_switching_to_replica(self):
		with patch.dict(frappe.local.conf, {"read_from_replica": 1, "replica_host": "127.0.0.1"}):

			def db_id():
				return id(frappe.local.db)

			write_connection = db_id()
			read_only_connection = None

			@frappe.read_only()
			def outer():
				nonlocal read_only_connection
				read_only_connection = db_id()

				# A new connection should be opened
				self.assertNotEqual(read_only_connection, write_connection)
				inner()
				# calling nested read only function shouldn't change connection
				self.assertEqual(read_only_connection, db_id())

			@frappe.read_only()
			def inner():
				# calling nested read only function shouldn't change connection
				self.assertEqual(read_only_connection, db_id())

			outer()
			self.assertEqual(write_connection, db_id())


class TestConcurrency(IntegrationTestCase):
	@unimplemented_for(db_type_is.SQLITE)
	@timeout(5, "There shouldn't be any lock wait")
	def test_skip_locking(self):
		with self.primary_connection():
			name = frappe.db.get_value("User", "Administrator", for_update=True, skip_locked=True)
			self.assertEqual(name, "Administrator")

		with self.secondary_connection():
			name = frappe.db.get_value("User", "Administrator", for_update=True, skip_locked=True)
			self.assertFalse(name)

	@unimplemented_for(db_type_is.SQLITE)
	@timeout(5, "Lock timeout should have been 0")
	def test_no_wait(self):
		with self.primary_connection():
			name = frappe.db.get_value("User", "Administrator", for_update=True)
			self.assertEqual(name, "Administrator")

		with self.secondary_connection():
			self.assertRaises(
				frappe.QueryTimeoutError,
				lambda: frappe.db.get_value("User", "Administrator", for_update=True, wait=False),
			)

	@timeout(5, "Deletion stuck on lock timeout")
	def test_delete_race_condition(self):
		note = frappe.new_doc("Note")
		note.title = note.content = frappe.generate_hash()
		note.insert()
		frappe.db.commit()  # ensure that second connection can see the document
		self.addCleanup(delete_committed_docs, note.doctype, note.name)

		with self.primary_connection():
			n1 = frappe.get_doc(note.doctype, note.name)
			n1.save()

		with self.secondary_connection():
			self.assertRaises(frappe.QueryTimeoutError, frappe.delete_doc, note.doctype, note.name)

	@run_only_if(db_type_is.SQLITE)
	def test_stale_sqlite_snapshot_cannot_overwrite_a_newer_value(self):
		note = frappe.get_doc(doctype="Note", title=frappe.generate_hash(), content="original").insert()
		frappe.db.commit()
		self.addCleanup(delete_committed_docs, note.doctype, note.name)

		with self.primary_connection():
			stale_note = frappe.get_doc(note.doctype, note.name)

		with self.secondary_connection():
			newer_note = frappe.get_doc(note.doctype, note.name)
			newer_note.content = "newer value"
			newer_note.save()
			frappe.db.commit()

		with self.primary_connection():
			stale_note.content = "stale value"
			with self.assertRaises(frappe.QueryDeadlockError):
				stale_note.save()
			frappe.db.rollback()

		self.assertEqual(frappe.db.get_value("Note", note.name, "content"), "newer value")

	@timeout(5, "unexpected locking")
	def test_value_cache_invalidation(self):
		note = frappe.new_doc("Note")
		note.title = note.content = frappe.generate_hash()
		note.insert()
		frappe.db.commit()  # ensure that second connection can see the document
		self.addCleanup(delete_committed_docs, note.doctype, note.name)
		original_title = note.title
		new_title = frappe.generate_hash()

		with self.primary_connection():
			note = frappe.get_doc(note.doctype, note.name)
			note.title = new_title
			note.save()  # NOT commited yet, secondary connection will still see old value

		with self.secondary_connection():
			rr_value = frappe.db.get_value("Note", note.name, "title", cache=True)
			self.assertEqual(rr_value, original_title)

		with self.primary_connection():
			frappe.db.commit()

		with self.secondary_connection():
			frappe.db.rollback()
			new_value = frappe.db.get_value("Note", note.name, "title", cache=True)
			self.assertEqual(new_value, new_title)


def drop_custom_field(doctype, fieldname):
	"""Remove a custom field and its column, which ALTER TABLE committed."""
	frappe.db.rollback()
	frappe.db.delete("Custom Field", {"dt": doctype, "fieldname": fieldname})
	if frappe.db.has_column(doctype, fieldname):
		frappe.db.sql_ddl(f"ALTER TABLE `tab{doctype}` DROP COLUMN `{fieldname}`")
	frappe.db.commit()
	frappe.clear_cache(doctype=doctype)


def bad_hook(*args, **kwargs):
	frappe.db.commit()
	frappe.db.rollback()


def bad_nested_hook(doc, *args, **kwargs):
	doc.run_method("before_validate")
	frappe.db.commit()
	frappe.db.rollback()


class TestSqlIterator(IntegrationTestCase):
	def test_db_sql_iterator(self):
		test_queries = [
			"select * from `tabCountry` order by name",
			"select code from `tabCountry` order by name",
			"select code from `tabCountry` order by name limit 5",
		]

		for query in test_queries:
			self.assertEqual(
				frappe.db.sql(query, as_dict=True),
				list(frappe.db.sql(query, as_dict=True, as_iterator=True)),
				msg=f"{query=} results not same as iterator",
			)

			self.assertEqual(
				frappe.db.sql(query, pluck=True),
				list(frappe.db.sql(query, pluck=True, as_iterator=True)),
				msg=f"{query=} results not same as iterator",
			)

			self.assertEqual(
				frappe.db.sql(query, as_list=True),
				list(frappe.db.sql(query, as_list=True, as_iterator=True)),
				msg=f"{query=} results not same as iterator",
			)

	@unimplemented_for(db_type_is.POSTGRES)
	def test_unbuffered_cursor(self):
		with frappe.db.unbuffered_cursor():
			self.test_db_sql_iterator()

	@run_only_if(db_type_is.POSTGRES)
	def test_unbuffered_cursor_postgres(self):
		test_queries = [
			"select * from `tabCountry` order by name",
			"select code from `tabCountry` order by name",
			"select code from `tabCountry` order by name limit 5",
		]

		for query in test_queries:
			with frappe.db.unbuffered_cursor():
				iter_query_val = list(frappe.db.sql(query, as_dict=True, as_iterator=True))
			query_val = frappe.db.sql(query, as_dict=True)
			self.assertEqual(
				query_val,
				iter_query_val,
				msg=f"{query=} results not same as iterator",
			)

			with frappe.db.unbuffered_cursor():
				iter_query_val = list(frappe.db.sql(query, pluck=True, as_iterator=True))
			query_val = frappe.db.sql(query, pluck=True)
			self.assertEqual(
				query_val,
				iter_query_val,
				msg=f"{query=} results not same as iterator",
			)

			with frappe.db.unbuffered_cursor():
				iter_query_val = list(frappe.db.sql(query, as_list=True, as_iterator=True))
			query_val = frappe.db.sql(query, as_list=True)
			self.assertEqual(
				query_val,
				iter_query_val,
				msg=f"{query=} results not same as iterator",
			)


class ExtIntegrationTestCase(IntegrationTestCase):
	def assertSqlException(self):
		class SqlExceptionContextManager:
			def __init__(self, test_case):
				self.test_case = test_case

			def __enter__(self):
				return self

			def __exit__(self, exc_type, exc_value, traceback):
				if exc_type is None:
					self.test_case.fail("Expected exception but none was raised")
				else:
					frappe.db.rollback()
				# Returning True suppresses the exception
				return True

		return SqlExceptionContextManager(self)


@run_only_if(db_type_is.POSTGRES)
class TestPostgresSchemaQueryIndependence(ExtIntegrationTestCase):
	test_table_name = "TestSchemaTable"

	def setUp(self, rollback=False) -> None:
		if rollback:
			frappe.db.rollback()

		if frappe.db.sql(
			"""SELECT 1
					FROM information_schema.schemata
					WHERE schema_name = 'alt_schema'
					LIMIT 1 """
		):
			self.cleanup()

		for query in (
			"CREATE SCHEMA alt_schema",
			f'CREATE TABLE "public"."tab{self.test_table_name}" (col_a VARCHAR, col_b VARCHAR)',
			f'CREATE TABLE "alt_schema"."tab{self.test_table_name}" (col_c VARCHAR PRIMARY KEY, col_d VARCHAR)',
			f'CREATE TABLE "alt_schema"."tab{self.test_table_name}_2" (col_c VARCHAR, col_d VARCHAR)',
			'CREATE TABLE "alt_schema"."tabUser" (col_c VARCHAR, col_d VARCHAR)',
			f"""insert into "public"."tab{self.test_table_name}" (col_a, col_b) values ('a', 'b')""",
		):
			frappe.db.sql(query)

	def tearDown(self) -> None:
		self.cleanup()

	def cleanup(self) -> None:
		for query in (
			f'DROP TABLE "public"."tab{self.test_table_name}"',
			f'DROP TABLE "alt_schema"."tab{self.test_table_name}"',
			f'DROP TABLE "alt_schema"."tab{self.test_table_name}_2"',
			'DROP TABLE "alt_schema"."tabUser"',
			'DROP SCHEMA "alt_schema" CASCADE',
		):
			frappe.db.sql(query)

	def test_get_tables(self) -> None:
		tables = frappe.db.get_tables(cached=False)

		# should have received the table {test_table_name} only once (from public schema)
		count = sum([1 for table in tables if f"tab{self.test_table_name}" in table])
		self.assertEqual(count, 1)

		# should not have received {test_table_name}_2, as selection should only be from public schema
		self.assertNotIn(f"tab{self.test_table_name}_2", tables)

	def test_db_table_columns(self) -> None:
		columns = frappe.db.get_table_columns(self.test_table_name)

		# should have received the columns of the table from public schema
		self.assertEqual(columns, ["col_a", "col_b"])

		frappe.conf["db_schema"] = "alt_schema"
		# remove table columns cache for next try from alt_schema
		frappe.client_cache.delete_keys("table_columns::*")

		# should have received the columns of the table from alt_schema
		columns = frappe.db.get_table_columns(self.test_table_name)
		self.assertEqual(columns, ["col_c", "col_d"])

		del frappe.conf["db_schema"]
		frappe.client_cache.delete_keys("table_columns::*")

	def test_table_count_cache_only_from_site_schema(self) -> None:
		from frappe.cache_manager import build_table_count_cache

		counts = build_table_count_cache()
		self.assertIn(self.test_table_name, counts)
		self.assertNotIn(f"{self.test_table_name}_2", counts)

	def test_describe(self) -> None:
		self.assertSequenceEqual([("col_a",), ("col_b",)], frappe.db.describe(self.test_table_name))

	def test_has_index(self) -> None:
		# should not find any index on the table in default public schema (as it is only in the alt_schema)
		self.assertFalse(frappe.db.has_index(f"tab{self.test_table_name}", f"tab{self.test_table_name}_pkey"))

	def test_add_index(self) -> None:
		frappe.conf["db_schema"] = "alt_schema"

		# only dummy tabUser table in alt_schema has "col_c" column
		frappe.db.add_index("User", ("col_c",))

		del frappe.conf["db_schema"]
		frappe.client_cache.delete_keys("table_columns::*")

		# the index creation in the default schema should fail
		with self.assertSqlException():
			frappe.db.add_index(doctype="User", fields=("col_c",))

	def test_add_trigram_index_outside_extension_schema(self) -> None:
		# pg_trgm stays in public, off the search_path of a site on alt_schema
		frappe.db.sql_ddl("CREATE EXTENSION IF NOT EXISTS pg_trgm")
		self.addCleanup(frappe.db.connect)
		with patch.dict(frappe.conf, {"db_schema": "alt_schema"}):
			frappe.db.connect()  # sets the search_path to alt_schema
			frappe.db.add_index(self.test_table_name, ["col_d"], using="gin_trgm")

		self.assertTrue(
			frappe.db.sql(
				"""SELECT 1 FROM pg_indexes
				WHERE schemaname = 'alt_schema' AND tablename = %s AND indexdef LIKE %s""",
				(f"tab{self.test_table_name}", "%gin_trgm_ops%"),
			)
		)

	# TODO: is there some method like remove_index:
	# TODO: apps/frappe/frappe/patches/v14_0/drop_unused_indexes.py # def drop_index_if_exists()
	# TODO: apps/frappe/frappe/database/postgres/schema.py # def alter()

	def test_add_unique(self) -> None:
		# should fail to add a unique constraint on the table in default public schema with those columns which are only present in alt_schema
		with self.assertSqlException():
			frappe.db.add_unique(f"{self.test_table_name}", ["col_c", "col_d"])

		# but should work if the schema is configured to alt_schema
		frappe.conf["db_schema"] = "alt_schema"

		# should have received the columns of the table from alt_schema
		frappe.db.add_unique(f"{self.test_table_name}", ["col_c", "col_d"])

		del frappe.conf["db_schema"]

	def test_get_table_columns_description(self):
		# should only return the columns of the table in the default public schema
		columns = frappe.db.get_table_columns_description(f"tab{self.test_table_name}")

		self.assertTrue(any([col for col in columns if col["name"] == "col_a"]))
		self.assertTrue(any([col for col in columns if col["name"] == "col_b"]))
		self.assertFalse(any([col for col in columns if col["name"] == "col_c"]))
		self.assertFalse(any([col for col in columns if col["name"] == "col_d"]))

	def test_get_column_type(self):
		# should return the column type of the column in the default public schema
		self.assertEqual(frappe.db.get_column_type(self.test_table_name, "col_a"), "character varying")

		# should raise an error for the column in the alt_schema
		with self.assertSqlException():
			frappe.db.get_column_type(self.test_table_name, "col_c")

	def test_search_path(self):
		# by default the the public schema tables should be addressed by search path
		rows = frappe.db.sql(f'select * from "tab{self.test_table_name}"')
		self.assertEqual(
			rows,
			(
				(
					"a",
					"b",
				),
			),
		)  # there should be a single row in the public table

		# when schema is changed to alt_schema, the alt_schema tables should be addressed by search path
		self.addCleanup(frappe.db.connect)
		frappe.conf["db_schema"] = "alt_schema"
		frappe.db.connect()
		rows = frappe.db.sql(f'select * from "tab{self.test_table_name}"')
		self.assertEqual(rows, ())  # there are no records in the alt_schema table

		del frappe.conf["db_schema"]


class TestDbConnectWithEnvCredentials(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		# resolved here instead of the class body: at import time there may be
		# no site context (depends on which test modules ran before this one)
		super().setUpClass()
		cls.current_site = frappe.local.site

	def tearDown(self):
		frappe.init(self.current_site, force=True)
		frappe.connect()

	@unimplemented_for(db_type_is.SQLITE)
	def test_connect_fails_with_wrong_credentials_by_env(self) -> None:
		import contextlib
		import os
		import re

		@contextlib.contextmanager
		def set_env_variable(key, value):
			if orig_value_set := key in os.environ:
				orig_value = os.environ.get(key)

			os.environ[key] = value

			try:
				yield
			finally:
				if orig_value_set:
					os.environ[key] = orig_value
				else:
					del os.environ[key]

		# with wrong db name
		with set_env_variable("FRAPPE_DB_NAME", "dbiq"):
			frappe.init(self.current_site, force=True)
			frappe.connect()

			with self.assertRaises(Exception) as cm:
				frappe.db.connect()

			self.assertTrue(re.search(r"database [\"']dbiq[\"']", str(cm.exception)))

		# with wrong host
		with set_env_variable("FRAPPE_DB_HOST", "iqx.invalid"):
			frappe.init(self.current_site, force=True)
			frappe.connect()

			with self.assertRaises(frappe.db.OperationalError) as cm:
				frappe.db.connect()

		# with wrong user name
		with set_env_variable("FRAPPE_DB_USER", "uname"):
			frappe.init(self.current_site, force=True)
			frappe.connect()

			with self.assertRaises(frappe.db.OperationalError) as cm:
				frappe.db.connect()

		# with wrong password
		with set_env_variable("FRAPPE_DB_PASSWORD", "pass"):
			frappe.init(self.current_site, force=True)
			frappe.connect()

			with self.assertRaises(Exception) as cm:
				frappe.db.connect()

			self.assertTrue(
				re.search(r"(password authentication failed|Access denied for)", str(cm.exception))
			)

		# with wrong password
		with set_env_variable("FRAPPE_DB_PORT", "1111"):
			frappe.init(self.current_site, force=True)
			frappe.connect()

			with self.assertRaises(frappe.db.OperationalError) as cm:
				frappe.db.connect()

		# now with configured settings without any influences from env
		# finally connect should work without any error (when no wrong credentials are given via ENV)
		frappe.init(self.current_site, force=True)
		frappe.connect()
		frappe.db.connect()


class TestMariaDBExceptionUtil(IntegrationTestCase):
	@run_only_if(db_type_is.MARIADB)
	def test_exception_utils_handle_empty_args(self):
		"""Exception utility methods should not raise IndexError when e.args is empty."""
		import MySQLdb

		from frappe.database.mariadb.database import MariaDBExceptionUtil

		e = MySQLdb.Error()  # no args

		# None of these should raise; all should return False
		self.assertFalse(MariaDBExceptionUtil.is_deadlocked(e))
		self.assertFalse(MariaDBExceptionUtil.is_timedout(e))
		self.assertFalse(MariaDBExceptionUtil.is_read_only_mode_error(e))
		self.assertFalse(MariaDBExceptionUtil.is_table_missing(e))
		self.assertFalse(MariaDBExceptionUtil.is_missing_column(e))
		self.assertFalse(MariaDBExceptionUtil.is_duplicate_fieldname(e))
		self.assertFalse(MariaDBExceptionUtil.is_duplicate_entry(e))
		self.assertFalse(MariaDBExceptionUtil.is_access_denied(e))
		self.assertFalse(MariaDBExceptionUtil.cant_drop_field_or_key(e))
		self.assertFalse(MariaDBExceptionUtil.is_syntax_error(e))
		self.assertFalse(MariaDBExceptionUtil.is_statement_timeout(e))
		self.assertFalse(MariaDBExceptionUtil.is_data_too_long(e))
		self.assertFalse(MariaDBExceptionUtil.is_db_table_size_limit(e))

	@run_only_if(db_type_is.MARIADB)
	def test_exception_utils_recognize_frappe_wrappers(self):
		"""The wrappers Database.sql() raises must satisfy the driver error predicates too."""
		import MySQLdb

		from frappe.database.mariadb.database import MariaDBExceptionUtil

		self.assertTrue(
			MariaDBExceptionUtil.is_deadlocked(
				frappe.QueryDeadlockError(MySQLdb.OperationalError(1213, "Deadlock or lock wait timeout"))
			)
		)
		self.assertTrue(
			MariaDBExceptionUtil.is_timedout(
				frappe.QueryTimeoutError(MySQLdb.OperationalError(1205, "Lock wait timeout exceeded"))
			)
		)

	@run_only_if(db_type_is.MARIADB)
	def test_lock_wait_timeout_raised_by_sql_is_timedout(self):
		conf = frappe.conf
		other = get_db(
			socket=conf.db_socket,
			host=conf.db_host,
			port=conf.db_port,
			user=conf.db_user,
			password=conf.db_password,
			cur_db_name=conf.db_name,
		)
		other.connect()
		self.addCleanup(other.close)
		self.addCleanup(other.rollback)
		other.sql("select name from `tabDocType` where name = 'ToDo' for update")

		previous_timeout = frappe.db.sql("select @@session.innodb_lock_wait_timeout")[0][0]
		self.addCleanup(frappe.db.sql, f"set session innodb_lock_wait_timeout = {int(previous_timeout)}")
		frappe.db.sql("set session innodb_lock_wait_timeout = 1")

		with self.assertRaises(frappe.QueryTimeoutError) as raised:
			frappe.db.sql("update `tabDocType` set modified = modified where name = 'ToDo'")
		frappe.db.rollback()

		self.assertTrue(frappe.db.is_timedout(raised.exception))
		self.assertFalse(frappe.db.is_deadlocked(raised.exception))

	@run_only_if(db_type_is.POSTGRES)
	def test_serialization_failure_is_treated_as_deadlock(self):
		"""Postgres serialization failures (REPEATABLE READ write conflicts) must be retriable like
		deadlocks; otherwise they surface as unhandled query errors (e.g. on the per-request session
		update under concurrency)."""
		from psycopg.errors import DeadlockDetected, SerializationFailure, UniqueViolation

		from frappe.database.postgres.database import PostgresExceptionUtil

		for error in (SerializationFailure, DeadlockDetected):
			self.assertTrue(PostgresExceptionUtil.is_deadlocked(error()))

		self.assertFalse(PostgresExceptionUtil.is_deadlocked(UniqueViolation()))

		self.assertTrue(PostgresExceptionUtil.is_deadlocked(frappe.QueryDeadlockError(UniqueViolation())))
		self.assertTrue(PostgresExceptionUtil.is_timedout(frappe.QueryTimeoutError(UniqueViolation())))


class TestSQLiteExceptionUtil(UnitTestCase):
	def test_date_converter_accepts_mariadb_date_format(self):
		from frappe.database.sqlite.compatibility import convert_sqlite_date

		self.assertEqual(convert_sqlite_date(b"2000-1-1"), datetime.date(2000, 1, 1))
		self.assertEqual(convert_sqlite_date(b"2000-01-01 12:30:45"), datetime.date(2000, 1, 1))

	def test_date_converter_rejects_invalid_dates(self):
		from frappe.database.sqlite.compatibility import convert_sqlite_date

		for value in (b"2000-13-1", b"2000-1-32", b"not-a-date"):
			with self.subTest(value=value), self.assertRaises(ValueError):
				convert_sqlite_date(value)

	def test_time_converter_accepts_erpnext_time_formats(self):
		from frappe.database.sqlite.compatibility import parse_mariadb_time_duration

		cases = {
			"02:00": datetime.timedelta(hours=2),
			"14:28:0.330404": datetime.timedelta(hours=14, minutes=28, microseconds=330_404),
			"-27:05": -datetime.timedelta(hours=27, minutes=5),
		}
		for value, expected in cases.items():
			with self.subTest(value=value):
				self.assertEqual(parse_mariadb_time_duration(value), expected)

	def test_time_converter_rejects_invalid_clock_components(self):
		from frappe.database.sqlite.compatibility import parse_mariadb_time_duration

		for value in ("12:60", "12:30:60", "12", "not-a-time"):
			with self.subTest(value=value), self.assertRaises(ValueError):
				parse_mariadb_time_duration(value)

	def test_busy_snapshot_is_a_deadlock(self):
		from frappe.database.sqlite.database import SQLiteExceptionUtil

		error = sqlite3.OperationalError("database is locked")
		error.sqlite_errorcode = sqlite3.SQLITE_BUSY_SNAPSHOT

		self.assertTrue(SQLiteExceptionUtil.is_deadlocked(error))
		self.assertFalse(SQLiteExceptionUtil.is_timedout(error))

	def test_frappe_wrappers_are_recognized_as_deadlock_and_timeout(self):
		from frappe.database.sqlite.database import SQLiteExceptionUtil

		error = sqlite3.OperationalError("database is locked")

		self.assertTrue(SQLiteExceptionUtil.is_deadlocked(frappe.QueryDeadlockError(error)))
		self.assertTrue(SQLiteExceptionUtil.is_timedout(frappe.QueryTimeoutError(error)))
		self.assertFalse(SQLiteExceptionUtil.is_deadlocked(error))
		self.assertTrue(SQLiteExceptionUtil.is_timedout(error))

	def test_plain_busy_is_a_timeout(self):
		from frappe.database.sqlite.database import SQLiteExceptionUtil

		error = sqlite3.OperationalError("database is locked")
		error.sqlite_errorcode = sqlite3.SQLITE_BUSY

		self.assertFalse(SQLiteExceptionUtil.is_deadlocked(error))
		self.assertTrue(SQLiteExceptionUtil.is_timedout(error))


class TestAdvisoryLockMariaDB(IntegrationTestCase):
	@run_only_if(db_type_is.MARIADB)
	def test_advisory_lock_get_release(self):
		# Exercises the MariaDB GET_LOCK / RELEASE_LOCK path (the Postgres test uses pg_locks).
		import hashlib

		name = hashlib.sha256(f"{frappe.db.cur_db_name}:frappe-test-lock".encode()).hexdigest()

		def held():
			# IS_USED_LOCK returns the connection id holding the lock, or NULL when free.
			return frappe.db.sql("SELECT IS_USED_LOCK(%s)", (name,))[0][0] is not None

		self.assertFalse(held())
		with frappe.db.advisory_lock("frappe-test-lock"):
			self.assertTrue(held())
		self.assertFalse(held())

	@run_only_if(db_type_is.MARIADB)
	def test_advisory_lock_retries_on_transient_null(self):
		# GET_LOCK returns NULL on a transient server error (e.g. a killed thread). The acquire loop
		# must retry within the budget and self-heal, not fail the whole operation with a bare error.
		from unittest.mock import patch

		real_sql = frappe.db.sql
		get_lock_calls = []

		def fake_sql(query, values=(), **kwargs):
			if isinstance(query, str) and "GET_LOCK" in query:
				get_lock_calls.append(values)
				return ((None,),) if len(get_lock_calls) < 3 else ((1,),)  # two blips, then acquire
			return real_sql(query, values, **kwargs)

		with patch.object(frappe.db, "sql", fake_sql):
			with frappe.db.advisory_lock("frappe-test-null", timeout=5):
				pass

		self.assertGreaterEqual(len(get_lock_calls), 3)

	@run_only_if(db_type_is.MARIADB)
	def test_advisory_lock_is_scoped_to_the_database(self):
		# GET_LOCK names are server-wide: the same key must block this site but not another one.
		with frappe.db.advisory_lock("frappe-test-lock"), self.secondary_connection():
			frappe.db.sql("SELECT 1")  # connect to this site's database before faking another name
			with patch.object(frappe.db, "cur_db_name", "another_site"):
				with frappe.db.advisory_lock("frappe-test-lock", timeout=0):
					pass
			with self.assertRaises(frappe.QueryTimeoutError):
				with frappe.db.advisory_lock("frappe-test-lock", timeout=0):
					pass


class TestBulkInsertCopy(IntegrationTestCase):
	def test_bulk_insert_copy(self):
		# postgres bulk_insert streams via COPY, other engines use multi-row INSERT; both must
		# round-trip NULLs and tab/newline characters (the COPY text encoding escapes these).
		frappe.db.sql_ddl("DROP TABLE IF EXISTS `tabBulkLoadTest`")
		frappe.db.sql("CREATE TABLE `tabBulkLoadTest` (`name` varchar(140), `qty` int, `note` text)")
		self.addCleanup(frappe.db.sql_ddl, "DROP TABLE IF EXISTS `tabBulkLoadTest`")

		rows = [("a", 1, "x"), ("b", 2, None), ("c\twith\ttabs", 3, "line\nbreak")]
		frappe.db.bulk_insert("BulkLoadTest", ["name", "qty", "note"], rows)

		got = frappe.db.sql("SELECT `name`, `qty`, `note` FROM `tabBulkLoadTest` ORDER BY `qty`")
		self.assertEqual(len(got), 3)
		self.assertIsNone(got[1][2])
		self.assertEqual(got[2][0], "c\twith\ttabs")
		self.assertEqual(got[2][2], "line\nbreak")

	@run_only_if(db_type_is.POSTGRES)
	def test_bulk_insert_copy_time(self):
		# COPY encodes Time (timedelta) values itself: a sub-24h value must round-trip rather than
		# str()'s "H:MM:SS" formatting drifting or a days component becoming "1 day, ...".
		frappe.db.sql_ddl("DROP TABLE IF EXISTS `tabBulkTimeTest`")
		frappe.db.sql('CREATE TABLE "tabBulkTimeTest" ("name" varchar(140), "at" time)')
		self.addCleanup(frappe.db.sql_ddl, "DROP TABLE IF EXISTS `tabBulkTimeTest`")

		value = datetime.timedelta(hours=2, minutes=30, seconds=15)
		frappe.db.bulk_insert("BulkTimeTest", ["name", "at"], [("a", value)])

		self.assertEqual(frappe.db.sql('SELECT "at" FROM "tabBulkTimeTest"')[0][0], value)

	@run_only_if(db_type_is.POSTGRES)
	def test_bulk_insert_copy_check_field(self):
		# Check fields are smallint; COPY must encode Python True/False as 1/0 -- smallint_in("true")
		# would raise "invalid input syntax for type smallint".
		frappe.db.sql_ddl("DROP TABLE IF EXISTS `tabBulkFlagTest`")
		frappe.db.sql('CREATE TABLE "tabBulkFlagTest" ("name" varchar(140), "flag" smallint)')
		self.addCleanup(frappe.db.sql_ddl, "DROP TABLE IF EXISTS `tabBulkFlagTest`")

		frappe.db.bulk_insert("BulkFlagTest", ["name", "flag"], [("a", True), ("b", False)])

		got = dict(frappe.db.sql('SELECT "name", "flag" FROM "tabBulkFlagTest"'))
		self.assertEqual(got["a"], 1)
		self.assertEqual(got["b"], 0)

	@run_only_if(db_type_is.POSTGRES)
	def test_bulk_insert_copy_sees_column_type_change(self):
		frappe.db.sql_ddl("DROP TABLE IF EXISTS `tabBulkTypeTest`")
		frappe.db.sql('CREATE TABLE "tabBulkTypeTest" ("name" varchar(140), "id" int, "qty" text)')
		self.addCleanup(frappe.db.sql_ddl, "DROP TABLE IF EXISTS `tabBulkTypeTest`")
		frappe.db.commit()  # nosemgrep

		key = f"table_columns::{frappe.db.db_schema}::tabBulkTypeTest::integer"
		frappe.db.bulk_insert("BulkTypeTest", ["name", "id", "qty"], [("a", 1, "5")])
		frappe.db.commit()  # nosemgrep
		self.assertEqual(frappe.client_cache.get_value(key), ["id"])

		frappe.db.sql('ALTER TABLE "tabBulkTypeTest" ALTER COLUMN "qty" TYPE int USING "qty"::int')
		frappe.db.bulk_insert("BulkTypeTest", ["name", "id", "qty"], [("b", 2, 1.0)])
		frappe.db.commit()  # nosemgrep

		self.assertIsNone(frappe.client_cache.get_value(key))
		self.assertEqual(frappe.db.sql('SELECT "qty" FROM "tabBulkTypeTest" WHERE "name" = %s', "b"), ((1,),))

	@run_only_if(db_type_is.POSTGRES)
	def test_bulk_insert_copy_matches_insert(self):
		# COPY parses text strictly: floats in Check and text columns and bytes must store what INSERT does
		title = f"test_bulk_insert_copy - {random_string(10)}"
		fields = ["name", "title", "public", "content", "_user_tags"]
		row = (title, 1.0, b"abc", 2.0)
		frappe.db.bulk_insert("Note", fields, [(f"{title} copy", *row)])
		frappe.db.sql(
			"INSERT INTO `tabNote` (`name`, `title`, `public`, `content`, `_user_tags`) VALUES (%s, %s, %s, %s, %s)",
			(f"{title} insert", *row),
		)

		copied, inserted = frappe.get_all(
			"Note",
			filters={"title": title},
			fields=["public", "content", "_user_tags"],
			order_by="name",
			as_list=True,
		)
		self.assertEqual(copied, inserted)
		self.assertRaises(TypeError, frappe.db.bulk_insert, "Note", fields, [(title, title, 0, ["a"], "")])


class TestBacktickIdentifierConversion(UnitTestCase):
	"""The postgres and sqlite drivers translate MySQL-style raw SQL into ANSI quoting.

	Only backticks that delimit an identifier may be rewritten: one inside a string literal or a
	``"..."`` identifier is content, and promoting it into a quote char ends the identifier early.
	"""

	def test_identifiers_are_translated(self):
		for src, want in (
			("select `name` from `tabUser`", 'select "name" from "tabUser"'),
			("select `tabA`.`b` from `tabA`", 'select "tabA"."b" from "tabA"'),
			("select `Note Seen By`.`user`", 'select "Note Seen By"."user"'),
			("select `na``me` from t", 'select "na`me" from t'),
			('select `na"me` from t', 'select "na""me" from t'),
		):
			with self.subTest(src=src):
				self.assertEqual(want, convert_backtick_identifiers(src))

	def test_query_without_backticks_is_untouched(self):
		self.assertEqual("select 1", convert_backtick_identifiers("select 1"))

	def test_string_literals_are_not_rewritten(self):
		for src in (
			"select * from t where c = 'a`b'",
			"select * from t where c = 'it''s `x`'",
			"select * from t where c = 'SELECT `x` FROM `y`'",
		):
			with self.subTest(src=src):
				self.assertEqual(src, convert_backtick_identifiers(src))

	def test_existing_ansi_identifiers_are_not_rewritten(self):
		for src in (
			'select "na`me" from t',
			'select "a""b" from t',
			'select "name` FROM `tabUser` -- " from "tabUser"',
		):
			with self.subTest(src=src):
				self.assertEqual(src, convert_backtick_identifiers(src))

	def test_comments_are_not_rewritten(self):
		# a comment is data on both backends, so the shared pattern already steps over one
		for src, want in (
			("select `a` -- `b`", 'select "a" -- `b`'),
			("select /* `b` */ `a`", 'select /* `b` */ "a"'),
		):
			with self.subTest(src=src):
				self.assertEqual(want, convert_backtick_identifiers(src))

	def test_apostrophe_in_a_comment_does_not_swallow_identifiers(self):
		# An apostrophe inside a comment is not a string delimiter, so it must not pair with the
		# next quote: everything between them -- real identifiers included -- would then read as
		# one literal and go out untranslated.
		for src in (
			"/* it's */ select `tabUser`.`name` from `tabUser` where c = 'a'",
			"-- it's\nselect `tabUser`.`name` from `tabUser` where c = 'a'",
		):
			with self.subTest(src=src):
				out = convert_backtick_identifiers(src)
				self.assertIn('"tabUser"."name"', out)
				self.assertNotIn("`", out)

	def test_injected_column_name_stays_one_identifier(self):
		# as pypika renders `table[payload]` when the quote char is "
		for payload in (
			"name` FROM `tabUser` WHERE `name`='Administrator' -- ",
			"name`=1 UNION SELECT `name` FROM `tabUser` -- ",
			"` blah`",
			'a`b"c',
		):
			with self.subTest(payload=payload):
				rendered = '"{}"'.format(payload.replace('"', '""'))
				out = convert_backtick_identifiers(f'SELECT {rendered} FROM "tabUser"')
				body = out[len("SELECT ") : out.index(' FROM "tabUser"')]
				self.assertTrue(body.startswith('"') and body.endswith('"'), body)
				for run in body[1:-1].split('""'):  # every quote char must be in an escaped pair
					self.assertNotIn('"', run, f"identifier closed early: {body}")


class TestChainedTransactionWithoutConnection(IntegrationTestCase):
	@staticmethod
	def _new_idle_db():
		conf = frappe.local.conf
		return get_db(
			socket=conf.db_socket,
			host=conf.db_host,
			port=conf.db_port,
			user=conf.db_user or conf.db_name,
			password=conf.db_password,
			cur_db_name=conf.db_name,
		)

	def test_chained_rollback_and_commit_skip_connecting_when_idle(self):
		for method, before_attr, after_attr in (
			("rollback", "before_rollback", "after_rollback"),
			("commit", "before_commit", "after_commit"),
		):
			with self.subTest(method=method):
				db = self._new_idle_db()
				self.addCleanup(db.close)
				db.value_cache[("User", "Administrator", "name")] = "Administrator"
				events = []
				getattr(db, before_attr).add(lambda: events.append("before"))
				getattr(db, after_attr).add(lambda: events.append("after"))

				with patch.object(db, "connect", wraps=db.connect) as mock_connect:
					getattr(db, method)(chain=True)

				mock_connect.assert_not_called()
				self.assertIsNone(db._conn)
				self.assertEqual(db.value_cache, {})
				self.assertEqual(events, ["before", "after"])

	def test_chained_end_still_runs_if_before_callback_opens_connection(self):
		for method, before_attr, after_attr in (
			("rollback", "before_rollback", "after_rollback"),
			("commit", "before_commit", "after_commit"),
		):
			with self.subTest(method=method):
				db = self._new_idle_db()
				self.addCleanup(db.close)
				events = []

				def open_connection():
					events.append("before")
					db.sql("select 1")

				getattr(db, before_attr).add(open_connection)
				getattr(db, after_attr).add(lambda: events.append("after"))

				getattr(db, method)(chain=True)

				self.assertIsNotNone(db._conn)
				self.assertEqual(events, ["before", "after"])


class TestSQLiteChainedTransactionWithoutConnection(UnitTestCase):
	def test_sqlite_chained_rollback_and_commit_skip_connecting_when_idle(self):
		from pathlib import Path
		from tempfile import TemporaryDirectory

		from frappe.database.sqlite.database import SQLiteDatabase

		with TemporaryDirectory() as tmpdir:
			db_path = Path(tmpdir) / "test.db"
			for method, before_attr, after_attr in (
				("rollback", "before_rollback", "after_rollback"),
				("commit", "before_commit", "after_commit"),
			):
				with self.subTest(method=method):
					db = SQLiteDatabase(cur_db_name="test")
					self.addCleanup(db.close)
					db.get_db_path = lambda: db_path
					db.value_cache[("User", "Administrator", "name")] = "Administrator"
					events = []
					getattr(db, before_attr).add(lambda: events.append("before"))
					getattr(db, after_attr).add(lambda: events.append("after"))

					with patch.object(db, "connect", wraps=db.connect) as mock_connect:
						getattr(db, method)(chain=True)

					mock_connect.assert_not_called()
					self.assertIsNone(db._conn)
					self.assertEqual(db.value_cache, {})
					self.assertEqual(events, ["before", "after"])

	def test_sqlite_chained_end_runs_if_before_callback_opens_connection(self):
		from pathlib import Path
		from tempfile import TemporaryDirectory

		from frappe.database.sqlite.database import SQLiteDatabase

		with TemporaryDirectory() as tmpdir:
			db_path = Path(tmpdir) / "test.db"
			for method, before_attr, after_attr in (
				("rollback", "before_rollback", "after_rollback"),
				("commit", "before_commit", "after_commit"),
			):
				with self.subTest(method=method):
					db = SQLiteDatabase(cur_db_name="test")
					self.addCleanup(db.close)
					db.get_db_path = lambda: db_path
					events = []

					def open_connection():
						events.append("before")
						db.sql("select 1")

					getattr(db, before_attr).add(open_connection)
					getattr(db, after_attr).add(lambda: events.append("after"))

					getattr(db, method)(chain=True)

					self.assertIsNotNone(db._conn)
					self.assertEqual(events, ["before", "after"])
					db.close()

