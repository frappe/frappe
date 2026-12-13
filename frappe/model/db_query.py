# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
"""build query for doclistview and return results"""

import copy
import datetime
import json
import re
import threading
from collections import Counter
from functools import lru_cache

import sqlparse
import sqlparse.engine.grouping
from sqlparse import tokens
from sqlparse.sql import Function, Parenthesis, Statement

import frappe
import frappe.defaults
import frappe.permissions
import frappe.share
from frappe import _
from frappe.core.doctype.server_script.server_script_utils import get_server_script_map
from frappe.database.utils import DefaultOrderBy, FallBackDateTimeStr, NestedSetHierarchy
from frappe.model import OPTIONAL_FIELDS, get_permitted_fields, optional_fields
from frappe.model.meta import get_table_columns
from frappe.model.utils import is_virtual_doctype
from frappe.model.utils.user_settings import get_user_settings, update_user_settings
from frappe.query_builder.utils import Column
from frappe.utils import (
	cint,
	cstr,
	flt,
	get_filter,
	get_time,
	get_timespan_date_range,
	make_filter_tuple,
)
from frappe.utils.data import convert_type_for_between_filters, sbool

_convert_type_for_between_filters = convert_type_for_between_filters  # bw compatibility


@lru_cache(maxsize=128)
def _parse_sql(field: str) -> Statement | None:
	"""
	Parse a given SQL statement using `sqlparse`.

	Args:
		field (str): The SQL statement string to parse.

	Returns:
		Statement | None: A `sqlparse.sql.Statement` object if parsing succeeds, otherwise `None`.
	"""
	if parsed := sqlparse.parse(field):
		return parsed[0]


LOCATE_PATTERN = re.compile(r"locate\([^,]+,\s*[`\"]?name[`\"]?\s*\)", flags=re.IGNORECASE)
LOCATE_CAST_PATTERN = re.compile(r"locate\(([^,]+),\s*([`\"]?name[`\"]?)\s*\)", flags=re.IGNORECASE)
FUNC_IFNULL_PATTERN = re.compile(r"(strpos|ifnull|coalesce)\(\s*[`\"]?name[`\"]?\s*,", flags=re.IGNORECASE)
CAST_VARCHAR_PATTERN = re.compile(r"([`\"]?tab[\w`\" -]+\.[`\"]?name[`\"]?)(?!\w)", flags=re.IGNORECASE)
ORDER_BY_PATTERN = re.compile(r"\ order\ by\ |\ asc|\ ASC|\ desc|\ DESC", flags=re.IGNORECASE)
SUB_QUERY_PATTERN = re.compile("^.*[,();@].*", flags=re.DOTALL)
IS_QUERY_PATTERN = re.compile(r"^(select|delete|update|drop|create)\s")
IS_QUERY_PREDICATE_PATTERN = re.compile(r"\s*[0-9a-zA-z]*\s*( from | group by | order by | where | join )")
FIELD_QUOTE_PATTERN = re.compile(r"[0-9a-zA-Z]+\s*'")
FIELD_COMMA_PATTERN = re.compile(r"[0-9a-zA-Z_`]+\s*,")
STRICT_FIELD_PATTERN = re.compile(r".*/\*.*")
STRICT_UNION_PATTERN = re.compile(r".*\s(union).*\s")
# MariaDB string literal: a backslash escapes any next character, and '' is an escaped quote
SQL_STRING_LITERAL_PATTERN = re.compile(r"'(?:[^'\\]|\\.|'')*'", flags=re.DOTALL)
ORDER_GROUP_PATTERN = re.compile(r".*[^a-z0-9-_ ,`'\"\.\(\)].*")
# Matches a SQL function call and captures its name, e.g. `field(` -> "field".
FUNCTION_CALL_PATTERN = re.compile(r"\b(\w+)\s*\(")
ALLOWED_ORDER_BY_FUNCTIONS = frozenset(
	(
		"sum",
		"count",
		"avg",
		"min",
		"max",
		"abs",
		"round",
		"floor",
		"ceil",
		"ceiling",
		"mod",
		"pow",
		"power",
		"sqrt",
		"truncate",
		"sign",
		"exp",
		"ln",
		"log",
		"log2",
		"log10",
		"pi",
		"timestamp",
		"date",
		"year",
		"month",
		"day",
		"dayofmonth",
		"dayofweek",
		"dayofyear",
		"dayname",
		"monthname",
		"week",
		"weekday",
		"weekofyear",
		"quarter",
		"hour",
		"minute",
		"second",
		"microsecond",
		"datediff",
		"timediff",
		"timestampdiff",
		"to_days",
		"to_seconds",
		"unix_timestamp",
		"last_day",
		"extract",
		# type/null handling
		"cast",
		"convert",
		"coalesce",
		"ifnull",
		"nullif",
	)
)

ALLOWED_SQL_FUNCTIONS = ALLOWED_ORDER_BY_FUNCTIONS | frozenset(
	(
		# type / null handling
		"isnull",
		"least",
		# current date / time
		"now",
		"curdate",
		"curtime",
		"current_date",
		"current_time",
		"current_timestamp",
		"utc_date",
		"utc_time",
		"utc_timestamp",
		# date / time manipulation
		"from_unixtime",
		"from_days",
		"str_to_date",
		"date_format",
		"time_format",
		"date_add",
		"date_sub",
		"adddate",
		"subdate",
		"addtime",
		"subtime",
		"makedate",
		"maketime",
		"period_add",
		"period_diff",
		"sec_to_time",
		"time_to_sec",
		"yearweek",
		# string / search helpers
		"upper",
		"lower",
		"ucase",
		"length",
		"locate",
		"char_length",
		"character_length",
		"octet_length",
		"trim",
		"ltrim",
		"rtrim",
	)
)
SPECIAL_FIELD_CHARS = frozenset(("(", "`", ".", "'", '"', "*"))

# Set operations that must never appear in a generated list query.
SET_OPERATION_KEYWORDS = frozenset(("union", "intersect", "except", "minus"))


def _query_has_subquery(node) -> bool:
	"""Return True if any parenthesised group contains a DML keyword (i.e. a subquery)."""
	for token in node.tokens:
		if isinstance(token, Parenthesis) and any(t.ttype is tokens.DML for t in token.flatten()):
			return True
		if token.is_group and _query_has_subquery(token):
			return True
	return False


def _find_disallowed_function(node) -> str | None:
	"""Return the name of the first function call not in `ALLOWED_SQL_FUNCTIONS`, else None."""
	for token in node.tokens:
		if isinstance(token, Function):
			name = token.get_name()
			if name and name.lower() not in ALLOWED_SQL_FUNCTIONS:
				return name
		if token.is_group:
			if disallowed := _find_disallowed_function(token):
				return disallowed
	return None


_PARSE_FULL_QUERY_LOCK = threading.Lock()


def _parse_full_query(query: str):
	# Lift sqlparse's 10k-token DoS cap for our own generated query (a large but legitimate
	# `IN (...)` list can exceed it). Lock keeps the save-restore of the global atomic across
	# threads, else a concurrent parse can capture None as "original" and leave the cap off.
	with _PARSE_FULL_QUERY_LOCK:
		original_limit = sqlparse.engine.grouping.MAX_GROUPING_TOKENS
		sqlparse.engine.grouping.MAX_GROUPING_TOKENS = None
		try:
			return sqlparse.parse(query)
		finally:
			sqlparse.engine.grouping.MAX_GROUPING_TOKENS = original_limit


@lru_cache(maxsize=1024)
def validate_generated_query(query: str) -> None:
	"""Parse a finally generated query and reject constructs a list query must never contain.

	Checks:
	1. Exactly one statement (no stacked/`;`-separated queries).
	2. The statement is a plain SELECT.
	3. No SQL comments (also defeats keyword obfuscation like `un/**/ion`).
	4. No set operations (UNION / INTERSECT / EXCEPT / MINUS).
	5. No `SELECT ... INTO` (blocks OUTFILE/DUMPFILE file writes).
	6. No secondary DML/DDL statements.
	7. No subqueries.
	8. Only functions in `ALLOWED_SQL_FUNCTIONS` are used.
	"""
	query = SQL_STRING_LITERAL_PATTERN.sub("''", query)
	statements = [s for s in _parse_full_query(query) if s.token_first(skip_cm=True) is not None]

	# stacked queries
	if len(statements) != 1:
		_raise_illegal_query()

	statement = statements[0]

	# only plain SELECT allowed
	if statement.get_type() != "SELECT":
		_raise_illegal_query()

	for token in statement.flatten():
		ttype, value = token.ttype, token.value.lower()

		# comments have no place in a generated query and can hide obfuscated keywords
		if ttype in tokens.Comment:
			_raise_illegal_query()

		if ttype in tokens.Keyword:
			# `union`, `union all`, `intersect`, ... -> match on the leading word
			if value.split(" ", 1)[0] in SET_OPERATION_KEYWORDS:
				_raise_illegal_query()

			# `select ... into outfile/dumpfile ...`
			if value == "into":
				_raise_illegal_query()

		# secondary statements sneaking in as extra DML (insert/update/delete/replace)
		# or DDL (drop/create/alter/truncate)
		if (ttype is tokens.DML and value != "select") or ttype in tokens.DDL:
			_raise_illegal_query()

	if _query_has_subquery(statement):
		frappe.throw(_("Subqueries are not allowed in this query."), frappe.DataError)

	if disallowed_function := _find_disallowed_function(statement):
		frappe.throw(
			_("Function {0} is not allowed in this query.").format(disallowed_function), frappe.DataError
		)


def _raise_illegal_query():
	frappe.throw(_("Illegal SQL Query"), frappe.DataError)


class DatabaseQuery:
	def __init__(self, doctype, user=None):
		self.doctype = doctype
		self.tables = []
		self.link_tables = []
		self.linked_table_aliases = {}
		self.linked_table_counter = Counter()
		self.conditions = []
		self.or_conditions = []
		self.fields = None
		self.user = user or frappe.session.user
		self.ignore_ifnull = False
		self.flags = frappe._dict()
		self.reference_doctype = None
		self.parent_doctype = None
		self.permission_map = {}
		self.shared = []
		self._fetch_shared_documents = False

	@property
	def doctype_meta(self):
		if not hasattr(self, "_doctype_meta"):
			self._doctype_meta = frappe.get_meta(self.doctype)
		return self._doctype_meta

	@property
	def query_tables(self):
		return self.tables + [d.table_alias for d in self.link_tables]

	def execute(
		self,
		fields=None,
		filters=None,
		or_filters=None,
		docstatus=None,
		group_by=None,
		order_by=DefaultOrderBy,
		limit_start=False,
		limit_page_length=None,
		as_list=False,
		with_childnames=False,
		debug=False,
		ignore_permissions=False,
		user=None,
		with_comment_count=False,
		join="left join",
		distinct=False,
		start=None,
		page_length=None,
		limit=None,
		ignore_ifnull=False,
		save_user_settings=False,
		save_user_settings_fields=False,
		update=None,
		add_total_row=None,
		user_settings=None,
		reference_doctype=None,
		run=True,
		strict=True,
		pluck=None,
		ignore_ddl=False,
		*,
		parent_doctype=None,
	) -> list:
		if not ignore_permissions:
			self.check_read_permission(self.doctype, parent_doctype=parent_doctype)

		# filters and fields swappable
		# its hard to remember what comes first
		if isinstance(fields, dict) or (fields and isinstance(fields, list) and isinstance(fields[0], list)):
			# if fields is given as dict/list of list, its probably filters
			filters, fields = fields, filters

		elif fields and isinstance(filters, list) and len(filters) > 1 and isinstance(filters[0], str):
			# if `filters` is a list of strings, its probably fields
			filters, fields = fields, filters

		if fields:
			self.fields = fields
		else:
			self.fields = [f"`tab{self.doctype}`.`{pluck or 'name'}`"]

		if start:
			limit_start = start
		if page_length:
			limit_page_length = page_length
		if limit:
			limit_page_length = limit

		self.filters = filters or []
		self.or_filters = or_filters or []
		self.docstatus = docstatus or []
		self.group_by = group_by
		self.order_by = order_by
		self.limit_start = cint(limit_start)
		self.limit_page_length = cint(limit_page_length) if limit_page_length else None
		self.with_childnames = with_childnames
		self.debug = debug
		self.join = join
		self.distinct = distinct
		self.as_list = as_list
		self.ignore_ifnull = ignore_ifnull
		self.flags.ignore_permissions = ignore_permissions
		self.user = user or frappe.session.user
		self.update = update
		self.user_settings_fields = copy.deepcopy(self.fields)
		self.run = run
		self.strict = strict
		self.ignore_ddl = ignore_ddl
		self.parent_doctype = parent_doctype

		# for contextual user permission check
		# to determine which user permission is applicable on link field of specific doctype
		self.reference_doctype = reference_doctype or self.doctype

		if user_settings:
			self.user_settings = json.loads(user_settings)

		if is_virtual_doctype(self.doctype):
			from frappe.model.document import get_controller

			controller = get_controller(self.doctype)
			if not hasattr(controller, "get_list"):
				return []

			self.parse_args()
			kwargs = {
				"as_list": as_list,
				"with_comment_count": with_comment_count,
				"save_user_settings": save_user_settings,
				"save_user_settings_fields": save_user_settings_fields,
				"pluck": pluck,
				"parent_doctype": parent_doctype,
			} | self.__dict__
			return controller.get_list(kwargs)

		self.with_comment_count = sbool(with_comment_count) and not as_list and bool(self.doctype)
		self.columns = self.get_table_columns()

		# no table & ignore_ddl, return
		if not self.columns:
			return []

		result = self.build_and_run()

		if self.with_comment_count:
			self.add_comment_count(result)

		if save_user_settings:
			self.save_user_settings_fields = save_user_settings_fields
			self.update_user_settings()

		if pluck:
			return [d[pluck] for d in result]

		return result

	def build_and_run(self):
		args = self.prepare_args()
		args.limit = self.add_limit()

		if not args.fields:
			# apply_fieldlevel_read_permissions has likely removed ALL the fields that user asked for
			return []

		if args.conditions:
			args.conditions = "where " + args.conditions

		if self.distinct:
			args.fields = "distinct " + args.fields
			if frappe.db.db_type == "postgres":
				# PostgreSQL requires ORDER BY expressions to appear in SELECT list when using DISTINCT
				args.order_by = ""

		# Postgres requires any field that appears in the select clause to also
		# appear in the order by and group by clause
		if frappe.db.db_type == "postgres" and args.order_by and args.group_by:
			args = self.prepare_select_args(args)

		query = """select {fields}
from {tables}
{conditions}
{group_by}
{order_by}
{limit}""".format(**args)

		# Defense-in-depth: parse the finally generated query and reject anything a
		# safe list query should never contain (subqueries, set operations, comments,
		# stacked statements, etc). Skipped only for explicit `strict=False` callers.
		if self.strict is not False:
			self.validate_generated_query(args)

		return frappe.db.sql(
			query,
			as_dict=not self.as_list,
			debug=self.debug,
			update=self.update,
			ignore_ddl=self.ignore_ddl,
			run=self.run,
		)

	def validate_generated_query(self, args):
		"""Validate the finally generated query as a last line of defense.

		Reconstructs the query from user-controllable parts only (fields, joined tables,
		user filter conditions, order/group by) and rejects it if it contains constructs
		a plain list query should never have. Trusted permission/hook conditions are
		excluded because they may legitimately contain subqueries.
		"""
		user_conditions = self._user_conditions
		query = "select {fields} from {tables} {conditions} {group_by} {order_by}".format(
			fields=args.fields,
			tables=self._user_tables,
			conditions=f"where {user_conditions}" if user_conditions else "",
			group_by=args.group_by or "",
			order_by=args.order_by or "",
		)
		validate_generated_query(query)

	def prepare_args(self):
		self.parse_args()
		self.sanitize_fields()
		self.extract_tables()
		self.set_optional_columns()
		self.build_conditions()
		self.apply_fieldlevel_read_permissions()
		# read now: table prefixes and postgres casts below rewrite the fields
		self.has_own_name = self.selects_own_name()
		if self.with_comment_count and self.distinct and not self.has_own_name:
			# a distinct row without the document's name can stand for several documents
			self.with_comment_count = False
		# selected after the permission check: never user-requestable, popped in add_comment_count
		if self.with_comment_count and not self.group_by and "_comments" in self.columns:
			self.fields.append(f"`tab{self.doctype}`.`_comments`")

		args = frappe._dict()

		if self.with_childnames:
			for t in self.tables:
				if t != f"`tab{self.doctype}`":
					self.fields.append(f"{t}.name as '{t[4:-1]}:name'")

		# query dict
		args.tables = self.tables[0]

		self._user_tables = self.tables[0]

		# left join parent, child tables
		for child in self.tables[1:]:
			parent_name = cast_name(f"{self.tables[0]}.name")
			child_join = f" {self.join} {child} on ({child}.parenttype = {frappe.db.escape(self.doctype)} and {child}.parent = {parent_name})"
			args.tables += child_join
			self._user_tables += child_join

		# left join link tables
		for link in self.link_tables:
			base_on = f"{link.table_alias}.`name` = {self.tables[0]}.`{link.fieldname}`"
			self._user_tables += f" {self.join} {link.table_name} {link.table_alias} on ({base_on})"

			on_clause = base_on
			if link.get("join_conditions"):
				on_clause += f" and {link.join_conditions}"
			args.tables += f" {self.join} {link.table_name} {link.table_alias} on ({on_clause})"

		grouped_or_clause = (
			[f"({' or '.join(self.grouped_or_conditions)})"] if self.grouped_or_conditions else []
		)

		def _join_conditions(parts: list) -> str:
			conditions = " and ".join(parts)
			if self.or_conditions:
				conditions += (" or " if conditions else "") + " or ".join(self.or_conditions)
			return conditions

		# Full conditions (used to run the query): user conditions + trusted permission
		# conditions. Ordering is preserved: filters, permission conditions, grouped or.
		args.conditions = _join_conditions(self.conditions + self.permission_conditions + grouped_or_clause)

		# User-controllable conditions only (used to validate the generated query). Trusted
		# permission/hook conditions are excluded so their subqueries don't trip validation.
		self._user_conditions = _join_conditions(self.conditions + grouped_or_clause)

		self.set_field_tables()
		self.cast_name_fields()

		fields = []

		# Wrapping fields with grave quotes to allow support for sql keywords
		# TODO: Add support for wrapping fields with sql functions and distinct keyword
		for field in self.fields:
			if field is None:
				fields.append("NULL")
				continue

			stripped_field = field.strip().lower()

			if (
				stripped_field[0] in {"`", "*", '"', "'"}
				or "(" in stripped_field
				or "distinct" in stripped_field
			):
				fields.append(field)
			elif "as" in stripped_field.split(" "):
				col, _, new = field.split()
				fields.append(f"{quote_field(col)} as {new}")
			else:
				fields.append(quote_field(field))

		args.fields = ", ".join(fields)

		self.set_order_by(args)

		self.validate_order_by_and_group_by(args.order_by)
		self.validate_fieldlevel_permissions_for_sort(args.order_by)
		args.order_by = (args.order_by and (" order by " + args.order_by)) or ""

		self.validate_order_by_and_group_by(self.group_by)
		self.validate_fieldlevel_permissions_for_sort(self.group_by)
		args.group_by = (self.group_by and (" group by " + self.group_by)) or ""

		return args

	def prepare_select_args(self, args):
		order_field = ORDER_BY_PATTERN.sub("", args.order_by)

		if order_field not in args.fields:
			extracted_column = order_column = order_field.replace("`", "")
			if "." in extracted_column:
				extracted_column = extracted_column.split(".")[1]

			args.fields += f", MAX({extracted_column}) as `{order_column}`"
			args.order_by = args.order_by.replace(order_field, f"`{order_column}`")

		return args

	def parse_args(self):
		"""Convert fields and filters from strings to list, dicts"""
		if isinstance(self.fields, str):
			if self.fields == "*":
				self.fields = ["*"]
			else:
				try:
					self.fields = json.loads(self.fields)
				except ValueError:
					self.fields = [f.strip() for f in self.fields.split(",")]

		# remove empty strings / nulls in fields
		self.fields = [f for f in self.fields if f]

		# convert child_table.fieldname to `tabChild DocType`.`fieldname`
		for field in self.fields:
			if "." in field:
				original_field = field
				alias = None
				if " as " in field:
					field, alias = field.split(" as ", 1)
				linked_fieldname, fieldname = field.split(".", 1)
				linked_field = frappe.get_meta(self.doctype).get_field(linked_fieldname)
				# this is not a link field
				if not linked_field:
					continue
				linked_doctype = linked_field.options
				if linked_field.fieldtype == "Link":
					linked_table = self.append_link_table(linked_doctype, linked_fieldname)
					field = f"{linked_table.table_alias}.`{fieldname}`"
				else:
					field = f"`tab{linked_doctype}`.`{fieldname}`"
				if alias:
					field = f"{field} as {alias}"
				self.fields[self.fields.index(original_field)] = field

		for filter_name in ["filters", "or_filters"]:
			filters = getattr(self, filter_name)
			if isinstance(filters, str):
				filters = json.loads(filters)

			if isinstance(filters, dict):
				fdict = filters
				filters = [make_filter_tuple(self.doctype, key, value) for key, value in fdict.items()]
			setattr(self, filter_name, filters)

	def sanitize_fields(self):
		"""
		regex : ^.*[,();].*
		purpose : The regex will look for malicious patterns like `,`, '(', ')', '@', ;' in each
		                field which may leads to sql injection.
		example :
		        field = "`DocType`.`issingle`, version()"
		As field contains `,` and mysql function `version()`, with the help of regex
		the system will filter out this field.
		"""
		blacklisted_keywords = ["select", "create", "insert", "delete", "drop", "update", "case", "show"]
		blacklisted_functions = [
			"concat",
			"concat_ws",
			"if",
			"coalesce",
			"connection_id",
			"current_user",
			"database",
			"last_insert_id",
			"session_user",
			"system_user",
			"user",
			"version",
			"global",
			"sleep",
		]

		def _find_subqueries(parsed: Statement) -> list:
			"""
			Recursively find all subqueries in a parsed SQL statement.
			"""
			subqueries = []

			for token in parsed.tokens:
				if isinstance(token, Parenthesis):
					# Check for DML token for subquery check
					is_subquery = False
					for sub_token in token.tokens:
						if sub_token.ttype is tokens.DML:
							is_subquery = True
							break
					if is_subquery:
						subqueries.append(token)
					# Recursively check for nested subqueries
					subqueries.extend(_find_subqueries(token))
				elif token.is_group:
					subqueries.extend(_find_subqueries(token))

			return subqueries

		def _check_sql_token(statement: Statement) -> None:
			"""
			Checks the output of `sqlparse.parse()` to detect blocked functions and subqueries.
			"""
			if _find_subqueries(statement):
				_raise_exception()

			for token in statement.tokens:
				if isinstance(token, Function):
					if (name := (token.get_name())) and name.lower() in blacklisted_functions:
						_raise_exception()

				if token.ttype in tokens.Keyword:
					if any(re.search(rf"\b{kw}\b", token.value.lower()) for kw in blacklisted_keywords):
						_raise_exception()

				if token.ttype in tokens.Name and not re.match(r"^`\w.*`$", token.value.strip()):
					if any(re.search(rf"\b{kw}\b", token.value.lower()) for kw in blacklisted_keywords):
						_raise_exception()

				if token.is_group:
					_check_sql_token(token)

		def _raise_exception():
			frappe.throw(_("Use of sub-query or function is restricted"), frappe.DataError)

		def _is_query(field):
			if IS_QUERY_PATTERN.match(field):
				_raise_exception()

			elif IS_QUERY_PREDICATE_PATTERN.match(field):
				_raise_exception()

		for field in self.fields:
			lower_field = field.lower().strip()

			if SUB_QUERY_PATTERN.match(field):
				# Check all tokens for subquery detection
				_check_sql_token(_parse_sql(field))

				if "@" in lower_field:
					# prevent access to global variables
					_raise_exception()

			if FIELD_QUOTE_PATTERN.match(lower_field):
				_raise_exception()

			if FIELD_COMMA_PATTERN.match(lower_field):
				_raise_exception()

			_is_query(field)

			if self.strict:
				if STRICT_FIELD_PATTERN.match(field):
					frappe.throw(_("Illegal SQL Query"))

				if STRICT_UNION_PATTERN.match(lower_field):
					frappe.throw(_("Illegal SQL Query"))

	def extract_tables(self):
		"""extract tables from fields"""
		self.tables = [f"`tab{self.doctype}`"]
		sql_functions = [
			"dayofyear(",
			"extract(",
			"locate(",
			"strpos(",
			"count(",
			"sum(",
			"avg(",
		]
		# add tables from fields
		if self.fields:
			for field in self.fields:
				if not ("tab" in field and "." in field) or any(x for x in sql_functions if x in field):
					continue

				table_name = field.split(".", 1)[0]

				# Check if table_name is a linked_table alias
				for linked_table in self.link_tables:
					if linked_table.table_alias == table_name:
						table_name = linked_table.table_name
						break

				if table_name.lower().startswith("group_concat("):
					table_name = table_name[13:]
				if table_name.lower().startswith("distinct"):
					table_name = table_name[8:].strip()
				if table_name[0] != "`":
					table_name = f"`{table_name}`"
				if (
					table_name not in self.query_tables
					and table_name not in self.linked_table_aliases.values()
				):
					self.append_table(table_name)

	def append_table(self, table_name):
		self.tables.append(table_name)
		doctype = table_name[4:-1]
		self.check_read_permission(doctype)

	def append_link_table(self, doctype, fieldname):
		for linked_table in self.link_tables:
			if linked_table.doctype == doctype and linked_table.fieldname == fieldname:
				return linked_table

		self.check_read_permission(doctype)
		self.linked_table_counter.update((doctype,))
		linked_table = frappe._dict(
			doctype=doctype,
			fieldname=fieldname,
			table_name=f"`tab{doctype}`",
			table_alias=f"`tab{doctype}_{self.linked_table_counter[doctype]}`",
		)
		self.linked_table_aliases[linked_table.table_alias.replace("`", "")] = linked_table.table_name

		if not self.flags.ignore_permissions:
			linked_table.join_conditions = self._build_linked_join_conditions(
				doctype, linked_table.table_alias
			)

		self.link_tables.append(linked_table)
		return linked_table

	def _build_linked_join_conditions(self, doctype, table_alias):
		"""Row-level access conditions for a linked doctype, injected into the JOIN ON clause.

		Enforces if_owner constraints and user permissions that would normally restrict
		direct list queries on the linked doctype, preventing dot-notation field bypass.
		"""
		conditions = []
		role_permissions = frappe.permissions.get_role_permissions(doctype, user=self.user)

		# skip user perm check if owner constraint is required
		if requires_owner_constraint(role_permissions):
			conditions.append(f"{table_alias}.`owner` = {frappe.db.escape(self.user, percent=False)}")
		elif role_permissions.get("read") or role_permissions.get("select"):
			user_permissions = frappe.permissions.get_user_permissions(self.user)
			allowed_docs = [
				p.get("doc")
				for p in user_permissions.get(doctype, [])
				if not p.get("applicable_for") or p.get("applicable_for") == self.doctype
			]
			if allowed_docs:
				values = ", ".join(frappe.db.escape(d, percent=False) for d in allowed_docs)
				conditions.append(f"{table_alias}.`name` in ({values})")

		has_role_read = bool(role_permissions.get("read") or role_permissions.get("select"))
		if conditions or not has_role_read:
			shared = frappe.share.get_shared(doctype, self.user)
			if shared:
				share_values = ", ".join(frappe.db.escape(s, percent=False) for s in shared)
				share_cond = f"{table_alias}.`name` in ({share_values})"
				if conditions:
					conditions = [f"({' and '.join(conditions)} or {share_cond})"]
				else:
					conditions.append(share_cond)

		# apply permission_query_conditions for the linked doctype (hooks + server scripts),
		# replacing the default table reference with the aliased name used in this JOIN
		hooks = frappe.get_hooks("permission_query_conditions", {})
		for method in hooks.get(doctype, []) + hooks.get("*", []):
			if hook_cond := frappe.call(frappe.get_attr(method), self.user, doctype=doctype):
				# replace only field-level references (`tabDoctype`.field or `tabDoctype`.`field`)
				# with the alias, not bare table names inside subqueries (`from `tabDoctype``)
				conditions.append("(" + hook_cond.replace(f"`tab{doctype}`.", f"{table_alias}.") + ")")

		if script_name := get_server_script_map().get("permission_query", {}).get(doctype):
			script = frappe.get_doc("Server Script", script_name)
			if script_cond := script.get_permission_query_conditions(self.user):
				conditions.append("(" + script_cond.replace(f"`tab{doctype}`.", f"{table_alias}.") + ")")

		return " and ".join(conditions)

	def check_read_permission(self, doctype: str, parent_doctype: str | None = None):
		if self.flags.ignore_permissions:
			return

		self.join = "left join"

		if doctype not in self.permission_map:
			self._set_permission_map(doctype, parent_doctype)

		return self.permission_map[doctype]

	def _set_permission_map(self, doctype: str, parent_doctype: str | None = None):
		ptype = "select" if frappe.only_has_select_perm(doctype) else "read"
		frappe.has_permission(
			doctype,
			ptype=ptype,
			parent_doctype=parent_doctype or self.doctype,
			throw=True,
			user=self.user,
		)
		self.permission_map[doctype] = ptype

	def set_field_tables(self):
		"""If there are more than one table, the fieldname must not be ambiguous.
		If the fieldname is not explicitly mentioned, set the default table"""

		def _in_standard_sql_methods(field):
			methods = ("count(", "avg(", "sum(", "extract(", "dayofyear(")
			return field.lower().startswith(methods)

		if len(self.tables) > 1 or len(self.link_tables) > 0:
			for idx, field in enumerate(self.fields):
				if field is not None and "." not in field and not _in_standard_sql_methods(field):
					self.fields[idx] = f"{self.tables[0]}.{field}"

	def cast_name_fields(self):
		for i, field in enumerate(self.fields):
			if field is not None:
				self.fields[i] = cast_name(field)

	def get_table_columns(self):
		try:
			return get_table_columns(self.doctype)
		except frappe.db.TableMissingError:
			if self.ignore_ddl:
				return None
			else:
				raise

	def set_optional_columns(self):
		"""Removes optional columns like `_user_tags`, `_comments` etc. if not in table"""
		# remove from fields
		to_remove = []
		for fld in self.fields:
			to_remove.extend(fld for f in optional_fields if f in fld and f not in self.columns)
		for fld in to_remove:
			del self.fields[self.fields.index(fld)]

		# remove from filters
		to_remove = []
		for each in self.filters:
			if isinstance(each, str):
				each = [each]

			to_remove.extend(
				each for element in each if element in optional_fields and element not in self.columns
			)
		for each in to_remove:
			if isinstance(self.filters, dict):
				del self.filters[each]
			else:
				self.filters.remove(each)

	def build_conditions(self):
		self.conditions = []
		self.grouped_or_conditions = []
		# Permission/hook conditions are trusted (server-generated) and may legitimately
		# contain subqueries (e.g. `... in (select ...)`), so they are tracked separately
		# and exempted from the final-query validation in `validate_generated_query`.
		self.permission_conditions = []
		self.validate_fieldlevel_permissions_for_filters()
		self.build_filter_conditions(self.filters, self.conditions)
		self.build_filter_conditions(self.or_filters, self.grouped_or_conditions)

		# match conditions
		if not self.flags.ignore_permissions:
			match_conditions = self.build_match_conditions()
			if match_conditions:
				self.permission_conditions.append(f"({match_conditions})")

	def validate_fieldlevel_permissions_for_filters(self):
		"""Block filtering by a field the user can't read at its permlevel."""
		if self.flags.ignore_permissions or not (self.filters or self.or_filters):
			return

		from frappe.boot import get_additional_filters_from_hooks

		additional_filters_config = get_additional_filters_from_hooks()

		for f in (*self.filters, *self.or_filters):
			f = get_filter(self.doctype, f, additional_filters_config)
			if not self.can_read_field(f.doctype, f.fieldname):
				raise frappe.PermissionError(
					_("Not permitted to filter by {0}").format(frappe.bold(f.fieldname))
				)

	def can_read_field(self, doctype: str, fieldname: str) -> bool:
		# user_query filters every User link search by user_type; it is not sensitive
		if doctype == "User" and fieldname == "user_type":
			return True

		# Only real docfields with permlevel > 0 are gated, like in order by / group by
		meta = frappe.get_meta(doctype)
		df = meta.get_field(fieldname)
		if not df or not df.permlevel:
			return True

		parenttype = self.doctype if meta.istable and doctype != self.doctype else self.parent_doctype
		return fieldname in get_permitted_fields(
			doctype=doctype,
			parenttype=parenttype,
			permission_type=self.permission_map.get(doctype),
			user=self.user,
		)

	def build_filter_conditions(self, filters, conditions: list, ignore_permissions=None):
		"""build conditions from user filters"""
		if ignore_permissions is not None:
			self.flags.ignore_permissions = ignore_permissions

		if isinstance(filters, dict):
			filters = [filters]

		for f in filters:
			conditions.append(self.prepare_filter_condition(f))

	def remove_field(self, idx: int):
		if self.as_list:
			self.fields[idx] = None
		else:
			self.fields.pop(idx)

	def apply_fieldlevel_read_permissions(self):
		"""Apply fieldlevel read permissions to the query

		Note: Does not apply to `frappe.model.core_doctype_list`

		Remove fields that user is not allowed to read. If `fields=["*"]` is passed, only permitted fields will
		be returned.

		Example:
		        - User has read permission only on `title` for DocType `Note`
		        - Query: fields=["*"]
		        - Result: fields=["title", ...] // will also include Frappe's meta field like `name`, `owner`, etc.
		"""
		from frappe.desk.reportview import extract_fieldnames

		if self.flags.ignore_permissions:
			return

		permitted_fields = set(
			get_permitted_fields(
				doctype=self.doctype,
				parenttype=self.parent_doctype,
				permission_type=self.permission_map.get(self.doctype),
				ignore_virtual=True,
			)
		)
		permitted_child_table_fields = {}

		# Create a copy of the fields list and reverse it to avoid index issues when removing fields
		fields_to_check = list(enumerate(self.fields))[::-1]

		for i, field in fields_to_check:
			# field: 'count(distinct `tabPhoto`.name) as total_count'
			# column: 'tabPhoto.name'
			# field: 'count(`tabPhoto`.name) as total_count'
			# column: 'tabPhoto.name'
			columns = extract_fieldnames(field)
			if not columns:
				continue

			# `_comments` is a cache column, unreadable even inside an expression with permitted fields
			if frappe.session.user != "Administrator" and any(
				c.rsplit(".", 1)[-1].strip("`") == "_comments" for c in columns
			):
				self.remove_field(i)
				continue

			column = columns[0]
			# handle * fields
			if column == "*" and "*" in field:
				if not in_function("*", field):
					self.fields[i : i + 1] = permitted_fields
				continue

			if not all(
				self.is_permitted_column(column, permitted_fields, permitted_child_table_fields)
				for column in columns
			):
				self.remove_field(i)

	def is_permitted_column(self, column, permitted_fields, permitted_child_table_fields):
		# pseudo columns, labels and `count(*)`
		if not column or column == "*" or column.isnumeric() or column[0] in {"'", '"'}:
			return True

		if "." in column:
			table, column = column.split(".", 1)
			doctype = self.linked_table_aliases.get(table, table).replace("`", "").removeprefix("tab")

			if doctype != self.doctype:
				if wrap_grave_quotes(table) not in self.query_tables:
					raise frappe.PermissionError(doctype)

				if doctype not in permitted_child_table_fields:
					permitted_child_table_fields[doctype] = set(
						get_permitted_fields(doctype=doctype, parenttype=self.doctype, ignore_virtual=True)
					)

				return column in OPTIONAL_FIELDS or column in permitted_child_table_fields[doctype]

		return column in OPTIONAL_FIELDS or column in permitted_fields

	def prepare_filter_condition(self, f):
		"""Returns a filter condition in the format:
		ifnull(`tabDocType`.`fieldname`, fallback) operator "value"
		"""

		# TODO: refactor

		from frappe.boot import get_additional_filters_from_hooks

		additional_filters_config = get_additional_filters_from_hooks()
		f = get_filter(self.doctype, f, additional_filters_config)

		# `_comments` is a cache column, never a filterable field
		if (
			f.fieldname == "_comments"
			and not self.flags.ignore_permissions
			and frappe.session.user != "Administrator"
		):
			raise frappe.PermissionError(f.fieldname)

		tname = "`tab" + f.doctype + "`"
		if tname not in self.tables:
			self.append_table(tname)

		column_name = cast_name(f.fieldname if "ifnull(" in f.fieldname else f"{tname}.`{f.fieldname}`")

		if f.operator.lower() in additional_filters_config:
			f.update(get_additional_filter_field(additional_filters_config, f, f.value))

		meta = frappe.get_meta(f.doctype)

		# primary key is never nullable, modified is usually indexed by default and always present
		can_be_null = f.fieldname not in ("name", "modified", "creation")

		# prepare in condition
		if f.operator.lower() in NestedSetHierarchy:
			values = f.value or ""

			# TODO: handle list and tuple
			# if not isinstance(values, (list, tuple)):
			# 	values = values.split(",")
			field = meta.get_field(f.fieldname)
			ref_doctype = field.options if field else f.doctype
			lft, rgt = "", ""
			if f.value:
				lft, rgt = frappe.db.get_value(ref_doctype, f.value, ["lft", "rgt"]) or (0, 0)

			# Get descendants elements of a DocType with a tree structure
			if f.operator.lower() in (
				"descendants of",
				"not descendants of",
				"descendants of (inclusive)",
			):
				nodes = frappe.get_all(
					ref_doctype,
					filters={"lft": [">", lft], "rgt": ["<", rgt]},
					order_by="`lft` ASC",
					pluck="name",
				)
				if f.operator.lower() == "descendants of (inclusive)":
					nodes += [f.value]
			else:
				# Get ancestor elements of a DocType with a tree structure
				nodes = frappe.get_all(
					ref_doctype,
					filters={"lft": ["<", lft], "rgt": [">", rgt]},
					order_by="`lft` DESC",
					pluck="name",
				)

			fallback = "''"
			value = [frappe.db.escape((cstr(v)).strip(), percent=False) for v in nodes]
			if len(value):
				value = f"({', '.join(value)})"
			else:
				value = "('')"

			# changing operator to IN as the above code fetches all the parent / child values and convert into tuple
			# which can be directly used with IN operator to query.
			f.operator = (
				"not in" if f.operator.lower() in ("not ancestors of", "not descendants of") else "in"
			)

		elif f.operator.lower() in ("in", "not in"):
			# if values contain '' or falsy values then only coalesce column
			# for `in` query this is only required if values contain '' or values are empty.
			# for `not in` queries we can't be sure as column values might contain null.
			if f.operator.lower() == "in":
				can_be_null &= not f.value or any(v is None or v == "" for v in f.value)

			values = f.value or ""
			if isinstance(values, str):
				try:
					parsed = json.loads(values)
					values = parsed if isinstance(parsed, list) else [parsed]
				except ValueError:
					values = values.split(",")

			fallback = "''"
			value = [frappe.db.escape((cstr(v) or "").strip(), percent=False) for v in values]
			if len(value):
				value = f"({', '.join(value)})"
			else:
				value = "('')"

		else:
			escape = True
			df = meta.get("fields", {"fieldname": f.fieldname})
			df = df[0] if df else None

			if df and df.fieldtype in ("Check", "Float", "Int", "Currency", "Percent"):
				can_be_null = False

			if f.operator.lower() in ("previous", "next", "timespan"):
				date_range = get_date_range(f.operator.lower(), f.value)
				f.operator = "between"
				f.value = date_range
				fallback = f"'{FallBackDateTimeStr}'"

			if f.operator.lower() in (">", ">=") and (
				f.fieldname in ("creation", "modified")
				or (df and (df.fieldtype == "Date" or df.fieldtype == "Datetime"))
			):
				# Null values can never be greater than any non-null value
				can_be_null = False

			if f.operator in (">", "<", ">=", "<=") and (f.fieldname in ("creation", "modified")):
				value = cstr(f.value)
				can_be_null = False
				fallback = f"'{FallBackDateTimeStr}'"

			elif f.operator.lower() in ("between") and (
				f.fieldname in ("creation", "modified")
				or (df and (df.fieldtype == "Date" or df.fieldtype == "Datetime"))
			):
				escape = False
				# Between operator never needs to check for null
				# Explanation: Consider SQL -> `COLUMN between X and Y`
				# Actual computation:
				#     for row in rows:
				#     if Y > row.COLUMN > X:
				#         yield row

				# Since Y and X can't be null, null value in column will never match filter, so
				# coalesce is extra cost that prevents index usage
				can_be_null = False

				value = get_between_date_filter(f.value, df)
				fallback = f"'{FallBackDateTimeStr}'"

			elif f.operator.lower() == "is":
				fallback = "''"
				if f.value == "set":
					f.operator = "!="
					can_be_null = False
				elif f.value == "not set":
					f.operator = "="

				f.value = value = ""

			elif df and df.fieldtype == "Date":
				value = frappe.db.format_date(f.value)
				fallback = "'0001-01-01'"

			elif (df and df.fieldtype == "Datetime") or isinstance(f.value, datetime.datetime):
				value = frappe.db.format_datetime(f.value)
				fallback = f"'{FallBackDateTimeStr}'"

			elif df and df.fieldtype == "Time":
				value = get_time(f.value).strftime("%H:%M:%S.%f")
				fallback = "'00:00:00'"

			elif f.operator.lower() in ("like", "not like") or (
				isinstance(f.value, str)
				and (not df or df.fieldtype not in ["Float", "Int", "Currency", "Percent", "Check"])
			):
				value = "" if f.value is None else f.value
				fallback = "''"

				if f.operator.lower() in ("like", "not like") and isinstance(value, str):
					# because "like" uses backslash (\) for escaping
					value = value.replace("\\", "\\\\").replace("%", "%%")

			elif f.operator == "=" and df and df.fieldtype in ("Link", "Data", "Dynamic Link"):
				value = cstr(f.value)
				fallback = "''"

			elif f.fieldname == "name":
				value = f.value if f.value is not None else ""
				fallback = "''"

			elif (
				df
				and (db_type := cstr(frappe.db.type_map.get(df.fieldtype, " ")[0]))
				and db_type in ("varchar", "text", "longtext", "smalltext", "json")
			) or f.fieldname in ("owner", "modified_by", "parent", "parentfield", "parenttype"):
				value = cstr(f.value)
				fallback = "''"

			else:
				value = flt(f.value)
				fallback = 0

			if isinstance(f.value, Column):
				can_be_null = False  # added to avoid the ifnull/coalesce addition
				quote = '"' if frappe.conf.db_type == "postgres" else "`"
				value = f"{tname}.{quote}{f.value.name}{quote}"

			# escape value
			elif escape and isinstance(value, str):
				value = f"{frappe.db.escape(value, percent=False)}"

		if (
			self.ignore_ifnull
			or not can_be_null
			or (f.value and f.operator.lower() in ("=", "like"))
			or "ifnull(" in column_name.lower()
		):
			if f.operator.lower() == "like" and frappe.conf.get("db_type") == "postgres":
				f.operator = "ilike"
			condition = f"{column_name} {f.operator} {value}"
		else:
			# PERF: try to transform ifnull into two conditions, this way query plan can use index
			# intersection instead of full table scans.
			if fallback == value and f.operator == "=":
				condition = f"( {column_name} is NULL OR {column_name} {f.operator} {value} )"
			elif fallback == value and f.operator == "!=":
				# NULL != anything is always NULL, so won't match
				condition = f"{column_name} {f.operator} {value}"
			else:
				condition = f"ifnull({column_name}, {fallback}) {f.operator} {value}"

		return condition

	def build_match_conditions(self, as_condition=True) -> str | list:
		"""add match conditions if applicable"""
		self.match_filters = []
		self.match_conditions = []
		only_if_shared = False
		if not self.user:
			self.user = frappe.session.user

		if not self.tables:
			self.extract_tables()

		role_permissions = frappe.permissions.get_role_permissions(self.doctype_meta, user=self.user)
		if (
			not self.doctype_meta.istable
			and not (role_permissions.get("select") or role_permissions.get("read"))
			and not self.flags.ignore_permissions
			and not has_any_user_permission_for_doctype(self.doctype, self.user, self.reference_doctype)
		):
			only_if_shared = True
			self.shared = frappe.share.get_shared(self.doctype, self.user)
			if not self.shared:
				frappe.throw(_("No permission to read {0}").format(_(self.doctype)), frappe.PermissionError)
			else:
				self.conditions.append(self.get_share_condition())

		else:
			# skip user perm check if owner constraint is required
			if requires_owner_constraint(role_permissions):
				self._fetch_shared_documents = True
				self.match_conditions.append(
					f"`tab{self.doctype}`.`owner` = {frappe.db.escape(self.user, percent=False)}"
				)

			# add user permission only if role has read perm
			elif role_permissions.get("read") or role_permissions.get("select"):
				if frappe.flags.get("ignore_user_permissions_for_doctype") != self.doctype:
					# get user permissions
					user_permissions = frappe.permissions.get_user_permissions(self.user)
					self.add_user_permissions(user_permissions)

			# Only when full read access is not present fetch shared docuemnts.
			# This is done to avoid extra query.
			# Only following cases can require explicit addition of shared documents.
			#    1. DocType has if_owner constraint and hence can't see shared documents
			#    2. DocType has user permissions and hence can't see shared documents
			if self._fetch_shared_documents:
				self.shared = frappe.share.get_shared(self.doctype, self.user)

		if as_condition:
			conditions = ""
			if self.match_conditions:
				# will turn out like ((blog_post in (..) and blogger in (...)) or (blog_category in (...)))
				conditions = "((" + ") or (".join(self.match_conditions) + "))"

			doctype_conditions = self.get_permission_query_conditions()
			if doctype_conditions:
				conditions += (" and " + doctype_conditions) if conditions else doctype_conditions

			# share is an OR condition, if there is a role permission
			if not only_if_shared and self.shared and conditions:
				conditions = f"(({conditions}) or ({self.get_share_condition()}))"

			if self.doctype_meta.istable and self.parent_doctype:
				parent_condition = self.get_parent_row_permission_condition()
				if parent_condition:
					conditions += (" and " + parent_condition) if conditions else parent_condition

			return conditions

		else:
			return self.match_filters

	def get_parent_row_permission_condition(self) -> str:
		"""Restrict child rows to parents the user has row-level (not just doctype-level) access to.

		check_read_permission() only checks doctype-level read on parent_doctype; this folds
		in the parent's own row-level conditions (User Permission/owner/share) as a subquery.
		"""
		if self.flags.ignore_permissions:
			return ""

		parent_meta = frappe.get_meta(self.parent_doctype)
		if parent_meta.issingle:
			return ""

		parent_query = DatabaseQuery(self.parent_doctype, user=self.user)
		# thread through reference_doctype: applicable_for-scoped User Permissions on the
		# parent's own "name" field are matched against it (see build_match_conditions),
		# and a bare DatabaseQuery() otherwise leaves it unset
		parent_query.reference_doctype = self.reference_doctype
		parent_condition = parent_query.build_match_conditions()
		if not parent_condition:
			return ""

		return (
			f"`tab{self.doctype}`.`parent` in "
			f"(select `name` from `tab{self.parent_doctype}` where {parent_condition})"
		)

	def get_share_condition(self):
		return (
			cast_name(f"`tab{self.doctype}`.name")
			+ f" in ({', '.join(frappe.db.escape(s, percent=False) for s in self.shared)})"
		)

	def add_user_permissions(self, user_permissions):
		doctype_link_fields = []
		doctype_link_fields = self.doctype_meta.get_link_fields()

		# append current doctype with fieldname as 'name' as first link field
		doctype_link_fields.append(
			dict(
				options=self.doctype,
				fieldname="name",
			)
		)

		match_filters = {}
		match_conditions = []
		for df in doctype_link_fields:
			if df.get("ignore_user_permissions"):
				continue

			user_permission_values = user_permissions.get(df.get("options"), {})

			if user_permission_values:
				docs = []
				if frappe.get_system_settings("apply_strict_user_permissions"):
					condition = ""
				else:
					empty_value_condition = cast_name(
						f"ifnull(`tab{self.doctype}`.`{df.get('fieldname')}`, '')=''"
					)
					condition = empty_value_condition + " or "

				for permission in user_permission_values:
					if not permission.get("applicable_for"):
						docs.append(permission.get("doc"))

					# append docs based on user permission applicable on reference doctype
					# this is useful when getting list of docs from a link field
					# in this case parent doctype of the link
					# will be the reference doctype

					elif df.get("fieldname") == "name" and self.reference_doctype:
						if permission.get("applicable_for") == self.reference_doctype:
							docs.append(permission.get("doc"))

					elif permission.get("applicable_for") == self.doctype:
						docs.append(permission.get("doc"))

				if docs:
					values = ", ".join(frappe.db.escape(doc, percent=False) for doc in docs)
					condition += cast_name(f"`tab{self.doctype}`.`{df.get('fieldname')}`") + f" in ({values})"
					match_conditions.append(f"({condition})")
					match_filters[df.get("options")] = docs

		if match_conditions:
			self._fetch_shared_documents = True
			self.match_conditions.append(" and ".join(match_conditions))

		if match_filters:
			self._fetch_shared_documents = True
			self.match_filters.append(match_filters)

	def get_permission_query_conditions(self) -> str:
		conditions = []
		hooks = frappe.get_hooks("permission_query_conditions", {})
		condition_methods = hooks.get(self.doctype, []) + hooks.get("*", [])
		for method in condition_methods:
			if c := frappe.call(frappe.get_attr(method), self.user, doctype=self.doctype):
				conditions.append(c)

		if permission_script_name := get_server_script_map().get("permission_query", {}).get(self.doctype):
			script = frappe.get_doc("Server Script", permission_script_name)
			if condition := script.get_permission_query_conditions(self.user):
				conditions.append(condition)

		return " and ".join(conditions) if conditions else ""

	def set_order_by(self, args):
		if self.order_by and self.order_by != "KEEP_DEFAULT_ORDERING":
			args.order_by = self.order_by
		else:
			args.order_by = ""

			# don't add order by from meta if a mysql group function is used without group by clause
			group_function_without_group_by = (
				len(self.fields) == 1
				and (
					self.fields[0].lower().startswith("count(")
					or self.fields[0].lower().startswith("min(")
					or self.fields[0].lower().startswith("max(")
					or self.fields[0].lower().startswith("sum(")
					or self.fields[0].lower().startswith("avg(")
				)
				and not self.group_by
			)

			if not group_function_without_group_by:
				sort_field = sort_order = None
				if self.doctype_meta.sort_field and "," in self.doctype_meta.sort_field:
					# multiple sort given in doctype definition
					# Example:
					# `idx desc, modified desc`
					# will covert to
					# `tabItem`.`idx` desc, `tabItem`.`modified` desc
					args.order_by = ", ".join(
						f"`tab{self.doctype}`.`{f_split[0].strip()}` {f_split[1].strip()}"
						for f in self.doctype_meta.sort_field.split(",")
						if (f_split := f.split(maxsplit=2))
					)
				else:
					sort_field = self.doctype_meta.sort_field or "modified"
					sort_order = (self.doctype_meta.sort_field and self.doctype_meta.sort_order) or "desc"
					if self.order_by:
						args.order_by = (
							f"`tab{self.doctype}`.`{sort_field or 'modified'}` {sort_order or 'desc'}"
						)

	def validate_order_by_and_group_by(self, parameters: str):
		"""Check order by, group by so that atleast one column is selected and does not have subquery"""
		if not parameters:
			return

		_lower = parameters.lower()

		if ORDER_GROUP_PATTERN.match(_lower):
			frappe.throw(_("Illegal SQL Query"))

		subquery_indicators = {
			r"union",
			r"intersect",
			r"select\b.*\bfrom",
		}

		# Replace doctype names with a hardcoded string "doc"
		# This is to avoid false positives based on doctype name
		sanitized = re.sub(r"`tab[^`]*`", " doc ", _lower)

		# Run the subquery checks against the sanitized string
		if any(re.search(r"\b" + pattern + r"\b", sanitized) for pattern in subquery_indicators):
			frappe.throw(_("Cannot use sub-query here."))

		blacklisted_operators = {"if", "regexp", "rlike", "like"}
		if any(re.search(r"\b" + op + r"\b", sanitized) for op in blacklisted_operators):
			frappe.throw(_("Illegal SQL Query"))

		for field in parameters.split(","):
			field = field.strip()
			full_field_name = "." in field and field.startswith("`tab")

			if full_field_name:
				tbl = field.split(".", 1)[0]
				if tbl not in self.tables:
					if tbl.startswith("`"):
						tbl = tbl[4:-1]
					frappe.throw(_("Please select atleast 1 column from {0} to sort/group").format(tbl))

			for func in FUNCTION_CALL_PATTERN.findall(field.lower()):
				if func not in ALLOWED_ORDER_BY_FUNCTIONS:
					frappe.throw(_("Cannot use {0} in order/group by").format(field))

	def validate_fieldlevel_permissions_for_sort(self, parameters: str):
		"""Block sorting/grouping by a field the user can't read at its permlevel."""
		if not parameters or self.flags.ignore_permissions:
			return

		from frappe.desk.reportview import extract_fieldnames

		for column in extract_fieldnames(parameters):
			if not column or column == "*" or column[0] in {"'", '"'} or column.isnumeric():
				continue

			doctype = self.doctype
			fieldname = column
			if "." in column:
				table, fieldname = column.split(".", 1)
				doctype = self.linked_table_aliases.get(table, table)
				doctype = doctype.replace("`", "").removeprefix("tab")

			# Only real docfields with permlevel > 0 are gated. Standard/meta fields,
			# aliases and pseudo-columns (get_field returns None) and permlevel-0 fields
			# are always readable
			df = frappe.get_meta(doctype).get_field(fieldname)
			if not df or not df.permlevel:
				continue

			permitted = get_permitted_fields(
				doctype=doctype,
				parenttype=self.parent_doctype,
				permission_type=self.permission_map.get(doctype),
			)
			if fieldname not in permitted:
				raise frappe.PermissionError(
					_("Not permitted to sort or group by {0}").format(frappe.bold(fieldname))
				)

	def add_limit(self):
		if self.limit_page_length:
			return f"limit {self.limit_page_length} offset {self.limit_start}"
		else:
			return ""

	def add_comment_count(self, result):
		for r in result:
			comments = r.pop("_comments", None)
			# the own name under any alias, like `name as id`, makes every row one document
			if not (self.has_own_name or r.name):
				continue

			# perf: Avoid parsing _comments, this is just a "UX feature"
			r._comment_count = comments.count('"name"') if comments else 0

	def selects_own_name(self) -> bool:
		"""Distinct rows stay one per document only when they carry the document's own name."""
		table = f"`tab{self.doctype}`"
		own = {"*", "name", "`name`", f"{table}.*", f"{table}.`name`", f"{table}.name"}
		return any(
			re.split(r"\s+as\s+", f, maxsplit=1, flags=re.IGNORECASE)[0].strip() in own for f in self.fields
		)

	def update_user_settings(self):
		# update user settings if new search
		if not self.save_user_settings_fields and not getattr(self, "user_settings", None):
			# Nothing has changed or needs to be changed
			return

		user_settings = json.loads(get_user_settings(self.doctype))

		if hasattr(self, "user_settings"):
			user_settings.update(self.user_settings)

		if self.save_user_settings_fields:
			user_settings["fields"] = self.user_settings_fields

		update_user_settings(self.doctype, user_settings)


def cast_name(column: str) -> str:
	"""Casts name field to varchar for postgres

	Handles majorly 4 cases:
	1. locate
	2. strpos
	3. ifnull
	4. coalesce

	Uses regex substitution.

	Example:
	input - "ifnull(`tabBlog Post`.`name`, '')=''"
	output - "ifnull(cast(`tabBlog Post`.`name` as varchar), '')=''" """

	if frappe.db.db_type == "mariadb":
		return column

	kwargs = {"string": column}
	if "cast(" not in column.lower() and "::" not in column:
		if LOCATE_PATTERN.search(**kwargs):
			return LOCATE_CAST_PATTERN.sub(r"locate(\1, cast(\2 as varchar))", **kwargs)

		elif match := FUNC_IFNULL_PATTERN.search(**kwargs):
			func = match.groups()[0]
			return re.sub(rf"{func}\(\s*([`\"]?name[`\"]?)\s*,", rf"{func}(cast(\1 as varchar),", **kwargs)

		return CAST_VARCHAR_PATTERN.sub(r"cast(\1 as varchar)", **kwargs)

	return column


def check_parent_permission(parent, child_doctype):
	if parent:
		# User may pass fake parent and get the information from the child table
		if child_doctype and not (
			frappe.db.exists("DocField", {"parent": parent, "options": child_doctype})
			or frappe.db.exists("Custom Field", {"dt": parent, "options": child_doctype})
		):
			raise frappe.PermissionError

		if frappe.permissions.has_permission(parent):
			return

	# Either parent not passed or the user doesn't have permission on parent doctype of child table!
	raise frappe.PermissionError


def get_order_by(doctype, meta):
	order_by = ""

	sort_field = sort_order = None
	if meta.sort_field and "," in meta.sort_field:
		# multiple sort given in doctype definition
		# Example:
		# `idx desc, modified desc`
		# will covert to
		# `tabItem`.`idx` desc, `tabItem`.`modified` desc
		order_by = ", ".join(
			f"`tab{doctype}`.`{f_split[0].strip()}` {f_split[1].strip()}"
			for f in meta.sort_field.split(",")
			if (f_split := f.split(maxsplit=2))
		)

	else:
		sort_field = meta.sort_field or "modified"
		sort_order = (meta.sort_field and meta.sort_order) or "desc"
		order_by = f"`tab{doctype}`.`{sort_field or 'modified'}` {sort_order or 'desc'}"

	# draft docs always on top
	if meta.is_submittable:
		order_by = f"`tab{doctype}`.docstatus asc, {order_by}"

	return order_by


def has_any_user_permission_for_doctype(doctype, user, applicable_for):
	user_permissions = frappe.permissions.get_user_permissions(user=user)
	doctype_user_permissions = user_permissions.get(doctype, [])

	for permission in doctype_user_permissions:
		if not permission.applicable_for or permission.applicable_for == applicable_for:
			return True

	return False


def get_between_date_filter(value, df=None):
	"""Handle datetime filter bounds for between filter values.

	If date is passed but fieldtype is datetime then
	        from part is converted to start of day and to part is converted to end of day.
	If any of filter part (to or from) are missing then:
	        start or end of current day is assumed as fallback.
	If fieldtypes match with filter values then:
	        no change is applied.
	"""

	fieldtype = (df and df.fieldtype) or "Datetime"

	from_date = frappe.utils.nowdate()
	to_date = frappe.utils.nowdate()

	if value and isinstance(value, list | tuple):
		if len(value) >= 1:
			from_date = value[0]
		if len(value) >= 2:
			to_date = value[1]

	# if filter value is date but fieldtype is datetime:
	if fieldtype == "Datetime":
		from_date = convert_type_for_between_filters(from_date, set_time=datetime.time())
		to_date = convert_type_for_between_filters(to_date, set_time=datetime.time(23, 59, 59, 999999))

	# If filter value is already datetime, do nothing.
	if fieldtype == "Datetime":
		cond = f"'{frappe.db.format_datetime(from_date)}' AND '{frappe.db.format_datetime(to_date)}'"
	else:
		cond = f"'{frappe.db.format_date(from_date)}' AND '{frappe.db.format_date(to_date)}'"

	return cond


def get_additional_filter_field(additional_filters_config, f, value):
	additional_filter = additional_filters_config[f.operator.lower()]
	f = frappe._dict(frappe.get_attr(additional_filter["get_field"])())
	if f.query_value:
		for option in f.options:
			option = frappe._dict(option)
			if option.value == value:
				f.value = option.query_value
	return f


def get_date_range(operator: str, value: str):
	timespan_map = {
		"1 week": "week",
		"1 month": "month",
		"3 months": "quarter",
		"6 months": "6 months",
		"1 year": "year",
	}
	period_map = {
		"previous": "last",
		"next": "next",
	}

	if operator != "timespan":
		timespan = f"{period_map[operator]} {timespan_map[value]}"
	else:
		timespan = value

	return get_timespan_date_range(timespan)


def requires_owner_constraint(role_permissions):
	"""Returns True if "select" or "read" isn't available without being creator."""

	if not role_permissions.get("has_if_owner_enabled"):
		return

	if_owner_perms = role_permissions.get("if_owner")
	if not if_owner_perms:
		return

	# has select or read without if owner, no need for constraint
	for perm_type in ("select", "read"):
		if role_permissions.get(perm_type) and perm_type not in if_owner_perms:
			return

	# not checking if either select or read if present in if_owner_perms
	# because either of those is required to perform a query
	return True


def quote_field(field: str) -> str:
	if "`" in field:
		frappe.throw(_("Use of sub-query or function is restricted"), frappe.DataError)
	return f"`{field}`"


def wrap_grave_quotes(table: str) -> str:
	if table[0] != "`":
		table = f"`{table}`"
	return table


def is_plain_field(field: str) -> bool:
	for char in field:
		if char in SPECIAL_FIELD_CHARS:
			return False
	return True


def in_function(substr: str, field: str) -> bool:
	try:
		return substr in field and field.index("(") < field.index(substr) < field.index(")")
	except ValueError:
		return False


def strip_alias(field: str) -> str:
	# Note: Currently only supports aliases that use the " AS " syntax
	if " as " in field.lower():
		return field.split(" as ", 1)[0]
	return field
