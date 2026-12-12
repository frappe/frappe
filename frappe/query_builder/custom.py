from typing import Any

from pypika.functions import DistinctOptionFunction
from pypika.terms import Function, Term
from pypika.utils import builder, format_alias_sql, format_quotes

import frappe
from frappe.query_builder.terms import SQLiteParameterizedValueWrapper


class GROUP_CONCAT(DistinctOptionFunction):
	def __init__(self, column: str, separator: str = ",", alias: str | None = None):
		"""[ Implements the group concat function read more about it at https://www.geeksforgeeks.org/mysql-group_concat-function ]
		Args:
		        column (str): [ name of the column you want to concat]
		        separator (str, optional): [ separator to be used ]. Defaults to ",". The argument
		            order mirrors STRING_AGG so the db-aware ``GroupConcat`` mapper can pass a custom
		            separator portably; ``.separator()`` chaining still works for back-compat.
		        alias (Optional[str], optional): [ is this an alias? ]. Defaults to None.
		"""
		super().__init__("GROUP_CONCAT", column, alias=alias)
		self._separator = separator

	@builder
	def separator(self, separator: str = ","):
		"""Adds a separator to the GROUP_CONCAT function.
		Args:
				separator (str, optional): [separator to be used]. Defaults to ",".
		"""
		self._separator = separator

	def get_sql(self, **kwargs):
		# SEPARATOR goes inside the closing paren, so render without the alias and re-attach it
		# below rather than let Function.get_sql place it before the clause exists.
		query_alias = self.alias
		self.alias = None
		try:
			sql = super().get_sql(**kwargs)
		finally:
			self.alias = query_alias
		# an explicit "" is a real request for no delimiter, not "use the default": dropping the
		# clause would silently fall back to MariaDB's comma while STRING_AGG concatenates bare.
		if self._separator is not None:
			assert sql.endswith(")"), "GROUP_CONCAT SQL must end with ')' before injecting SEPARATOR"
			sql = f"{sql[:-1]} SEPARATOR {frappe.db.escape(self._separator)})"

		# Re-attach through format_alias_sql, the same path every other term uses: it escapes the
		# quote char in the alias, and honours `with_alias` so the alias is emitted in the SELECT
		# clause only. Hand-rolling it quoted the alias raw -- disagreeing with the escaped alias
		# pypika renders for the same term in GROUP BY / ORDER BY -- and appended it in operand
		# position too, where `GROUP_CONCAT(...) `a` LIKE ...` is a syntax error.
		if kwargs.get("with_alias"):
			return format_alias_sql(sql, query_alias, **kwargs)
		return sql


class STRING_AGG(DistinctOptionFunction):
	def __init__(self, column: str, separator: str = ",", alias: str | None = None):
		"""[ Implements the group concat function read more about it at https://docs.microsoft.com/en-us/sql/t-sql/functions/string-agg-transact-sql?view=sql-server-ver15 ]

		Args:
		        column (str): [ name of the column you want to concat ]
		        separator (str, optional): [separator to be used]. Defaults to ",".
		        alias (Optional[str], optional): [description]. Defaults to None.
		"""
		super().__init__("STRING_AGG", column, separator, alias=alias)

	@builder
	def separator(self, separator: str = ","):
		"""Mirror GROUP_CONCAT.separator() so GroupConcat(...).separator(...) chaining works on
		postgres too. STRING_AGG takes the separator as its second argument."""
		self.args = [self.args[0], self.wrap_constant(separator)]


class SQLITE_GROUP_CONCAT(STRING_AGG):
	def __init__(self, column: str, separator: str = ",", alias: str | None = None):
		super().__init__(column, separator, alias=alias)
		self.name = "GROUP_CONCAT"

	def get_function_sql(self, **kwargs):
		if not self._distinct:
			return super().get_function_sql(**kwargs)

		# SQLite only permits one argument when DISTINCT is used. The omitted separator has
		# the same comma default requested by STRING_AGG, so no behavior is lost in this case.
		separator = self.args[1]
		if getattr(separator, "value", None) != ",":
			raise NotImplementedError("SQLite GROUP_CONCAT cannot use DISTINCT with a custom separator")

		column = self.args[0]
		column_sql = (
			column.get_sql(with_alias=False, subquery=True, **kwargs)
			if hasattr(column, "get_sql")
			else self.get_arg_sql(column, **kwargs)
		)
		return f"{self.name}(DISTINCT {column_sql})"


class MATCH(DistinctOptionFunction):
	def __init__(self, column: str, *args, **kwargs):
		"""[ Implementation of Match Against read more about it https://dev.mysql.com/doc/refman/8.0/en/fulltext-search.html#function_match ]

		Args:
		        column (str):[ column to search in ]
		"""
		alias = kwargs.get("alias")
		super().__init__(" MATCH", column, *args, alias=alias)
		self._Against = False

	def get_function_sql(self, **kwargs):
		s = super(DistinctOptionFunction, self).get_function_sql(**kwargs)

		if self._Against:
			return f"{s} AGAINST ({frappe.db.escape(f'+{self._Against}*')} IN BOOLEAN MODE)"
		raise Exception("Chain the `Against()` method with match to complete the query")

	@builder
	def Against(self, text: str):
		"""[ Text that has to be searched against ]

		Args:
		        text (str): [ the text string that we match it against ]
		"""
		self._Against = text


class TO_TSVECTOR(DistinctOptionFunction):
	def __init__(self, column: str, *args, **kwargs):
		"""[ Implementation of TO_TSVECTOR read more about it https://www.postgresql.org/docs/9.1/textsearch-controls.html]

		Args:
		        column (str): [ column to search in ]
		"""
		alias = kwargs.get("alias")
		# Pin the 'english' regconfig: it makes to_tsvector immutable so a GIN index can back it
		# (the 1-arg form depends on a session GUC and can't be indexed); to_tsquery uses the
		# same config so the index over to_tsvector('english', content) is actually used.
		super().__init__("TO_TSVECTOR", "english", column, *args, alias=alias)
		self._against = False

	def get_function_sql(self, **kwargs):
		s = super(DistinctOptionFunction, self).get_function_sql(**kwargs)
		if self._against:
			return f"{s} @@ {prefix_tsquery_sql(self._against)}"
		return s

	@builder
	def Against(self, text: str):
		"""[ Text that has to be searched against ]

		Args:
		        text (str): [ the text string that we match it against ]
		"""
		self._against = text


def prefix_tsquery_sql(search_text: str) -> str:
	"""The `english` prefix tsquery, or the `simple` one when every word is a stop word, like `over`."""
	query = frappe.db.escape(prefix_tsquery(search_text))
	english = f"TO_TSQUERY('english', {query})"
	return f"CASE WHEN NUMNODE({english}) > 0 THEN {english} ELSE TO_TSQUERY('simple', {query}) END"


def prefix_tsquery(search_text: str) -> str:
	"""Match every word as a prefix, like the `word*` MariaDB boolean search."""
	return " & ".join(f"'{escape_tsquery_word(word)}':*" for word in search_text.split())


def escape_tsquery_word(word: str) -> str:
	return word.replace("\\", "\\\\").replace("'", "''")


def build_fts5_prefix_query(search_text: str) -> str:
	"""Return an escaped FTS5 phrase whose final token supports prefix matching."""
	escaped_search_text = search_text.replace('"', '""')
	return f'"{escaped_search_text}"*'


class SQLiteFullTextMatch(Function):
	"""Render FTS5 filtering in WHERE clauses and FTS5 ranking in SELECT clauses."""

	def __init__(self, column: str | Term, *args, **kwargs):
		super().__init__("MATCH", column, *args, alias=kwargs.get("alias"))
		self._search_text = None

	@builder
	def Against(self, search_text: str):
		self._search_text = search_text

	def get_sql(self, **kwargs):
		if self._search_text is None:
			raise ValueError("Chain Against(search_text) after Match(column)")

		kwargs = dict(kwargs)
		with_alias = kwargs.pop("with_alias", False)
		kwargs.pop("subquery", None)
		quote_char = kwargs.pop("quote_char", None)
		column = self.args[0]
		column_sql = column.get_sql(with_alias=False, subquery=True, quote_char=quote_char, **kwargs)

		if with_alias:
			table = getattr(column, "table", None)
			if table is None:
				raise ValueError("SQLite full-text ranking requires a column associated with an FTS5 table")
			table_sql = table.get_sql(quote_char=quote_char)
			# FTS5 gives better matches smaller, usually negative, BM25 values.
			# Negating the result preserves Frappe's existing ORDER BY rank DESC behavior.
			return format_alias_sql(f"-BM25({table_sql})", self.alias, quote_char=quote_char, **kwargs)

		search_parameter = SQLiteParameterizedValueWrapper(build_fts5_prefix_query(self._search_text))
		search_sql = search_parameter.get_sql(quote_char=quote_char, **kwargs)
		return f"{column_sql} MATCH {search_sql}"


class ConstantColumn(Term):
	alias = None

	def __init__(self, value: str) -> None:
		"""Return a pseudo column with the given constant `value` in all the rows."""
		self.value = value

	def get_sql(self, quote_char: str | None = None, **kwargs: Any) -> str:
		return format_alias_sql(
			format_quotes(self.value, kwargs.get("secondary_quote_char") or ""),
			self.alias or self.value,
			quote_char=quote_char,
			**kwargs,
		)


# MariaDB, PostgreSQL, and SQLite expose different functions for these date parts.
def _is_postgres() -> bool:
	return getattr(frappe.conf, "db_type", None) == "postgres"


def _is_sqlite() -> bool:
	return getattr(frappe.conf, "db_type", None) == "sqlite"


SQLITE_MONTH_NAME_CASES = " ".join(
	f"WHEN '{number:02}' THEN '{name}'"
	for number, name in enumerate(
		(
			"January",
			"February",
			"March",
			"April",
			"May",
			"June",
			"July",
			"August",
			"September",
			"October",
			"November",
			"December",
		),
		start=1,
	)
)


class _IntegerDatePart:
	"""Return numeric date parts as integers on every database."""

	def get_sql(self, **kwargs):
		if not (self._postgres or self._sqlite):
			return super().get_sql(**kwargs)
		with_alias = kwargs.pop("with_alias", False)
		date_part_sql = super().get_sql(**kwargs)
		if self._sqlite and self._date_part == "quarter":
			sql = f"CAST((CAST({date_part_sql} AS INTEGER) + 2) / 3 AS INTEGER)"
		else:
			sql = f"CAST({date_part_sql} AS INTEGER)"
		if with_alias:
			return format_alias_sql(sql, self.alias, **kwargs)
		return sql


class MonthName(Function):
	def __init__(self, field, alias=None):
		self._sqlite = _is_sqlite()
		if _is_postgres():
			super().__init__("to_char", field, "FMMonth", alias=alias)
		elif self._sqlite:
			super().__init__("STRFTIME", field, alias=alias)
		else:
			super().__init__("MONTHNAME", field, alias=alias)

	def get_function_sql(self, **kwargs):
		if not self._sqlite:
			return super().get_function_sql(**kwargs)
		field_sql = self.args[0].get_sql(with_alias=False, subquery=True, **kwargs)
		return f"CASE STRFTIME('%m', {field_sql}) {SQLITE_MONTH_NAME_CASES} END"


class Quarter(_IntegerDatePart, Function):
	def __init__(self, field, alias=None):
		self._postgres = _is_postgres()
		self._sqlite = _is_sqlite()
		self._date_part = "quarter"
		if self._postgres:
			super().__init__("date_part", "quarter", field, alias=alias)
		elif self._sqlite:
			super().__init__("STRFTIME", "%m", field, alias=alias)
		else:
			super().__init__("QUARTER", field, alias=alias)


class Month(_IntegerDatePart, Function):
	def __init__(self, field, alias=None):
		self._postgres = _is_postgres()
		self._sqlite = _is_sqlite()
		self._date_part = "month"
		if self._postgres:
			super().__init__("date_part", "month", field, alias=alias)
		elif self._sqlite:
			super().__init__("STRFTIME", "%m", field, alias=alias)
		else:
			super().__init__("MONTH", field, alias=alias)


class Year(_IntegerDatePart, Function):
	def __init__(self, field, alias=None):
		self._postgres = _is_postgres()
		self._sqlite = _is_sqlite()
		self._date_part = "year"
		if self._postgres:
			super().__init__("date_part", "year", field, alias=alias)
		elif self._sqlite:
			super().__init__("STRFTIME", "%Y", field, alias=alias)
		else:
			super().__init__("YEAR", field, alias=alias)
