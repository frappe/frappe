import click
from pypika.terms import CustomFunction

import frappe
from frappe import _
from frappe.database.schema import DbColumn, DBTable, get_definition
from frappe.query_builder.functions import Cast, Count, Length, Max, Round, Trim
from frappe.utils import cstr, escape_html
from frappe.utils.defaults import get_not_null_defaults

INTEGER_VALUE = r"^[[:space:]]*[-+]?[0-9]+[[:space:]]*$"
DECIMAL_VALUE = r"^[[:space:]]*[-+]?([0-9]+[.]?[0-9]*|[.][0-9]+)([eE][-+]?[0-9]+)?[[:space:]]*$"
CharLength = CustomFunction("CHAR_LENGTH", ["value"])
RTrim = CustomFunction("RTRIM", ["value"])
JsonValid = CustomFunction("JSON_VALID", ["value"])
DEFAULT_FORMATS = {
	"Date": ("Today", "YYYY-MM-DD"),
	"Datetime": ("Now", "YYYY-MM-DD HH:MM:SS"),
	"Time": ("Now", "HH:MM:SS"),
}


class MariaDBTable(DBTable):
	def create(self):
		if not frappe.flags.in_migrate:
			# CREATE and the autoincrement sequence commit the DocType first, so refuse bad defaults before them
			self.validate_defaults(self.columns.values())

		additional_definitions = []
		engine = self.meta.get("engine") or "InnoDB"
		varchar_len = frappe.db.VARCHAR_LEN
		name_column = f"name varchar({varchar_len}) primary key"

		# columns
		column_defs = self.get_column_definitions()
		if column_defs:
			additional_definitions += column_defs

		# index
		index_defs = self.get_index_definitions()
		if index_defs:
			additional_definitions += index_defs

		# child table columns
		if self.meta.get("istable", default=0):
			additional_definitions += [
				f"parent varchar({varchar_len})",
				f"parentfield varchar({varchar_len})",
				f"parenttype varchar({varchar_len})",
				"index parent(parent)",
			]
		else:
			# parent types
			additional_definitions.append("index creation(creation)")
			if self.meta.sort_field == "modified":
				# Support old doctype default by indexing it, also 2nd popular choice.
				additional_definitions.append("index modified(modified)")

		# creating sequence(s)
		if not self.meta.issingle and self.meta.autoname == "autoincrement":
			frappe.db.create_sequence(self.doctype, check_not_exists=True)

			# NOTE: not used nextval func as default as the ability to restore
			# database with sequences has bugs in mariadb and gives a scary error.
			# issue link: https://jira.mariadb.org/browse/MDEV-20070
			name_column = "name bigint primary key"

		elif not self.meta.issingle and self.meta.autoname == "UUID":
			name_column = "name uuid primary key"

		additional_definitions = ",\n".join(additional_definitions)

		# create table
		query = f"""create table `{self.table_name}` (
			{name_column},
			creation datetime(6),
			modified datetime(6),
			modified_by varchar({varchar_len}),
			owner varchar({varchar_len}),
			docstatus tinyint not null default '0',
			idx int not null default '0',
			{additional_definitions})
			ENGINE={engine}
			ROW_FORMAT={(self.meta.get("row_format") or "Dynamic").upper()}
			CHARACTER SET=utf8mb4
			COLLATE=utf8mb4_unicode_ci"""

		frappe.db.sql_ddl(query)

	def alter(self):
		for col in self.columns.values():
			col.build_for_alter_table(self.current_columns.get(col.fieldname.lower()))

		if not frappe.flags.in_migrate:
			# ALTER commits the save first, so refuse what it would reject before running it
			self.validate_defaults(
				{*self.add_column, *self.change_type, *self.set_default, *self.change_nullability}
			)
			self.validate_type_changes()

		add_column_query = [f"ADD COLUMN `{col.fieldname}` {col.get_definition()}" for col in self.add_column]
		columns_to_modify = set(self.change_type + self.set_default + self.change_nullability)
		modify_column_query = [
			f"MODIFY `{col.fieldname}` {col.get_definition(for_modification=True)}"
			for col in columns_to_modify
		]
		if alter_pk := self.alter_primary_key():
			modify_column_query.append(alter_pk)

		add_index_query = [
			f"ADD INDEX `{col.fieldname}_index`(`{col.fieldname}`)"
			for col in self.add_index
			if not frappe.db.get_column_index(self.table_name, col.fieldname, unique=False)
		]

		if self.meta.sort_field == "modified" and not frappe.db.get_column_index(
			self.table_name, "modified", unique=False
		):
			add_index_query.append("ADD INDEX `modified`(`modified`)")

		# logic to drop unique constraint for fields deleted from a doctype
		meta_columns = set(self.columns.keys())
		db_columns = set(self.current_columns.keys())

		for col in db_columns:
			if (
				col not in meta_columns
				and col not in frappe.db.DEFAULT_COLUMNS
				and col not in frappe.db.OPTIONAL_COLUMNS
				# docfields never get generated columns, so the controller owns these
				and not self.current_columns[col].is_generated
			):
				has_unique = frappe.db.get_column_index(self.table_name, col, unique=True)

				if not has_unique:
					continue

				current_col = self.current_columns.get(col)

				deleted_col = DbColumn(
					table=self,
					fieldname=current_col.name,
					fieldtype=current_col.type,
					length=None,
					default=None,
					set_index=current_col.index,
					options=None,
					unique=False,
					precision=None,
					not_nullable=current_col.not_nullable,
				)
				self.drop_unique.append(deleted_col)

		drop_index_query = []

		for col in {*self.drop_index, *self.drop_unique}:
			if col.fieldname == "name":
				continue

			current_column = self.current_columns.get(col.fieldname.lower())
			unique_constraint_changed = current_column.unique != col.unique
			if unique_constraint_changed and not col.unique:
				if unique_index := frappe.db.get_column_index(self.table_name, col.fieldname, unique=True):
					drop_index_query.append(f"DROP INDEX `{unique_index.Key_name}`")

			index_constraint_changed = current_column.index != col.set_index
			if index_constraint_changed and not col.set_index:
				if index_record := frappe.db.get_column_index(self.table_name, col.fieldname, unique=False):
					drop_index_query.append(f"DROP INDEX `{index_record.Key_name}`")

		# drop each index only once
		drop_index_query = list(dict.fromkeys(drop_index_query))

		plain_indexes = {}
		if self.add_unique:
			statistics = frappe.qb.Schema("information_schema").statistics
			plain_indexes = {
				name.lower(): name
				for name in frappe.qb.from_(statistics)
				.select(statistics.index_name)
				.distinct()
				.where(
					(statistics.table_schema == frappe.db.cur_db_name)
					& (statistics.table_name == self.table_name)
					& (statistics.non_unique == 1)
				)
				.run(pluck=True)
			}

		for col in self.add_unique:
			name_clash = plain_indexes.get(col.fieldname.lower())
			drop_name_clash = f"DROP INDEX `{name_clash}`"
			if name_clash and drop_name_clash not in drop_index_query:
				if (
					frappe.flags.in_migrate
					and col.fieldname.lower() in self.current_columns
					and self.has_duplicate_values(col.fieldname)
				):
					click.secho(
						f"Kept plain index {name_clash} on {self.table_name}: {col.fieldname} has duplicate values, so it cannot be set as unique",
						fg="yellow",
					)
					continue
				modify_column_query.append(
					f"{drop_name_clash}, ADD UNIQUE INDEX `{col.fieldname}` (`{col.fieldname}`)"
				)
			else:
				modify_column_query.append(
					f"ADD UNIQUE INDEX IF NOT EXISTS `{col.fieldname}` (`{col.fieldname}`)"
				)

		for col in self.columns_to_fill_nulls():
			try:
				table = frappe.qb.DocType(self.doctype)
				frappe.qb.update(table).set(
					col.fieldname, col.default or get_not_null_defaults(col.fieldtype)
				).where(table[col.fieldname].isnull()).run()
			except Exception:
				print(f"Failed to update data in {self.table_name} for {col.fieldname}")
				raise

		self.run_alter(add_column_query)
		self.run_alter(drop_index_query)
		self.run_alter(modify_column_query)
		self.run_alter(add_index_query)

	def run_alter(self, query_parts: list[str], coerce_blanks: bool = True):
		if not query_parts:
			return

		query = f"ALTER TABLE `{self.table_name}` {', '.join(query_parts)}"

		try:
			# nosemgrep
			frappe.db.sql_ddl(query)

		except Exception as e:
			print(f"Failed to alter schema using query: {query}")

			if frappe.db.is_duplicate_entry(e):
				fieldname = str(e).split("'")[-2]
				frappe.throw(
					_(
						"{0} field cannot be set as unique in {1}, as there are non-unique existing values"
					).format(fieldname, self.table_name)
				)

			if frappe.db.is_data_truncated(e):
				if frappe.flags.in_migrate and coerce_blanks and self.set_blank_values_to_default():
					self.run_alter(query_parts, coerce_blanks=False)
					return

				frappe.throw(
					_(
						"Cannot change field type in {0}: some existing values cannot be converted to the new type"
					).format(self.doctype),
					title=_("Incompatible Values"),
				)

			raise

	def has_duplicate_values(self, fieldname: str) -> bool:
		table = frappe.qb.DocType(self.doctype)
		field = table[fieldname]
		return bool(
			frappe.qb.from_(table)
			.select(field)
			.where(field.isnotnull())
			.groupby(field)
			.having(Count("*") > 1)
			.limit(1)
			.run()
		)

	def validate_defaults(self, columns):
		for col in columns:
			column_type = get_definition(col.fieldtype, col.precision, col.length, options=col.options) or ""
			if not column_type.startswith(("date", "time", "json", "uuid")):
				continue

			label = frappe.bold(self.meta.get_field(col.fieldname).label or col.fieldname)
			if col.not_nullable and (not col.default or col.has_dynamic_default):
				frappe.throw(
					_("Not Nullable field {0} must have a fixed default value").format(label),
					title=_("Invalid Default"),
				)

			if col.fieldtype in DEFAULT_FORMATS and col.default and not col.has_dynamic_default:
				# strict mode refuses any value that converts with a warning
				converts = frappe.qb.select(Cast(col.default, column_type).isnotnull()).run()[0][0]
				if not converts or frappe.db.sql("show count(*) warnings")[0][0]:
					shortcut, date_format = DEFAULT_FORMATS[col.fieldtype]
					frappe.throw(
						_("Default value for {0} must be {1} or in {2} format").format(
							label, shortcut, date_format
						),
						title=_("Invalid Default"),
					)

	def validate_type_changes(self):
		for col in self.change_type:
			count, example = self.get_unconvertible_values(col)
			if not count:
				continue

			label = self.meta.get_field(col.fieldname).label or col.fieldname
			frappe.throw(
				_(
					"Cannot change {0} to {1}, as {2} record(s) have values that cannot be converted, like {3}"
				).format(
					frappe.bold(label),
					_(col.fieldtype),
					count,
					frappe.bold(escape_html(example[:50]) or '""'),
				),
				title=_("Incompatible Values"),
			)

	def get_unconvertible_values(self, col: DbColumn) -> tuple[int, str]:
		from frappe.database.sqlite.mariadb_dump import Column

		current_type = self.current_columns[col.fieldname.lower()].type
		from_text = "char" in current_type or "text" in current_type
		new_type = get_definition(col.fieldtype, col.precision, col.length, options=col.options)
		column = Column(col.fieldname, new_type)
		table = frappe.qb.DocType(self.doctype)
		field = table[col.fieldname]
		if bounds := column.numeric_range:
			lowest, highest = bounds
			# MariaDB rounds to the column's scale before it checks the range
			cannot_convert = Round(Cast(field, "DECIMAL(65,30)"), column.scale)[lowest:highest].negate()
			if from_text:
				number = DECIMAL_VALUE if column.base_type == "decimal" else INTEGER_VALUE
				cannot_convert |= field.regexp(number).negate()
		elif column.is_temporal or column.base_type == "uuid":
			cannot_convert = Cast(field, new_type).isnull()
		elif column.base_type == "json":
			cannot_convert = JsonValid(field) == 0
		elif not from_text:
			return 0, ""
		elif column.max_length:
			cannot_convert = CharLength(RTrim(field)) > column.max_length
		elif column.max_bytes:
			cannot_convert = Length(field) > column.max_bytes
		else:
			return 0, ""

		count, example = (
			frappe.qb.from_(table)
			.select(Count("*"), Max(field))
			.where(field.isnotnull() & cannot_convert)
			.run()[0]
		)
		return count, cstr(example)

	def set_blank_values_to_default(self) -> bool:
		"""Blank out values that only fail to cast because they are empty, so the conversion
		can be retried. Returns whether any row was actually updated."""
		updated = False

		for col in self.change_type:
			if col.fieldtype not in frappe.model.numeric_fieldtypes:
				continue

			current_column = self.current_columns.get(col.fieldname.lower())
			if not current_column or not current_column.type.startswith(("varchar", "char", "text")):
				continue

			table = frappe.qb.DocType(self.doctype)
			field = table[col.fieldname]
			is_blank = Trim(field) == ""

			if not frappe.qb.from_(table).select(field).where(is_blank).limit(1).run():
				continue

			frappe.qb.update(table).set(
				col.fieldname, col.default or get_not_null_defaults(col.fieldtype)
			).where(is_blank).run()
			updated = True

		return updated

	def alter_primary_key(self) -> str | None:
		# If there are no values in table allow migrating to UUID from varchar
		autoname = self.meta.autoname
		if autoname == "UUID" and frappe.db.get_column_type(self.doctype, "name") != "uuid":
			if not frappe.db.get_value(self.doctype, {}, order_by=None):
				return "modify name uuid"
			else:
				frappe.throw(
					_("Primary key of doctype {0} can not be changed as there are existing values.").format(
						self.doctype
					)
				)

		# Reverting from UUID to VARCHAR
		if autoname != "UUID" and frappe.db.get_column_type(self.doctype, "name") == "uuid":
			return f"modify name varchar({frappe.db.VARCHAR_LEN})"
