# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import datetime
import re
import unicodedata
from typing import NamedTuple

import frappe
from frappe import _
from frappe.custom.doctype.customize_form.customize_form import CustomizeForm
from frappe.database.schema import column_type_changed, get_definition
from frappe.model import child_table_fields, default_fields
from frappe.model.document import RESERVED_KEYWORDS, Document
from frappe.model.naming import append_number_if_name_exists
from frappe.utils import cint, cstr, get_table_name
from frappe.utils.data import escape_html
from frappe.utils.html_utils import is_json

LAYOUT_FIELDTYPES = ("Section Break", "Column Break", "Page Break")
DOCTYPE_BREAK_FIELDTYPES = ("Section Break", "Column Break", "Tab Break")
BREAK_FIELDNAME_PREFIX = "web_form_break_"
# reqd is not synced: each Web Form enforces its own mandatory rows on submission
SYNCED_PROPERTIES = ("label", "fieldtype", "options", "default", "description", "precision")


def get_break_fieldname(row, saved_fieldname, used, existing):
	"""Stored on the row, so it is exported: an import gives the rows new names."""
	for fieldname in (saved_fieldname, row.fieldname, f"{BREAK_FIELDNAME_PREFIX}{row.name}".lower()):
		if (
			fieldname
			and fieldname.startswith(BREAK_FIELDNAME_PREFIX)
			and fieldname not in used
			and existing.get(fieldname, "Section Break") in DOCTYPE_BREAK_FIELDTYPES
		):
			return fieldname
	return f"{BREAK_FIELDNAME_PREFIX}{frappe.generate_hash(length=10)}"


def is_decimal(value):
	# decimal(21,9) holds 12 integer digits
	return bool(re.fullmatch(r"-?\d{1,12}(\.\d+)?", value))


def parses_as(parse, pattern):
	def check(value):
		try:
			parse(value)
		except ValueError:
			return False
		return bool(re.fullmatch(pattern, value))

	return check


# a default the column cannot store fails the ALTER or every insert
DEFAULT_CHECKS = {
	"Int": lambda value: bool(re.fullmatch(r"-?\d+", value)) and abs(int(value)) < 2**31,
	"Float": is_decimal,
	"Currency": is_decimal,
	"Percent": is_decimal,
	"Duration": is_decimal,
	"Rating": lambda value: is_decimal(value) and 0 <= float(value) <= 1,
	"Date": parses_as(datetime.date.fromisoformat, r"\d{4}-\d\d-\d\d"),
	"Datetime": parses_as(datetime.datetime.fromisoformat, r"\d{4}-\d\d-\d\d([ T][\d:.]+)?"),
	"Time": parses_as(datetime.time.fromisoformat, r"[\d:.]+"),
	"JSON": is_json,
}


def to_ascii(text):
	return unicodedata.normalize("NFKD", cstr(text)).encode("ascii", "ignore").decode()


def scrub_fieldname(text):
	fieldname = re.sub(r"[^a-z0-9]+", "_", to_ascii(text).lower()).strip("_")
	if fieldname[:1].isdigit():
		fieldname = f"field_{fieldname}"
	return fieldname[: frappe.db.MAX_COLUMN_LENGTH - 1].rstrip("_")


def field_signature(df):
	return tuple(df.get(key) or None for key in ("fieldname", "reqd", "length", *SYNCED_PROPERTIES))


class BreakPosition(NamedTuple):
	"""Identifies a break whose fieldname differs between the form and the DocType."""

	fieldtype: str
	label: str | None
	next_field: str | None


def get_break_positions(fields, form_rows):
	positions, following = [], None
	for df in reversed(fields):
		positions.append(BreakPosition(df.get("fieldtype"), df.get("label") or None, following))
		if df.get("fieldtype") not in DOCTYPE_BREAK_FIELDTYPES and df.get("fieldname") in form_rows:
			following = df.get("fieldname")
	return positions[::-1]


class CreatedDocTypeMixin:
	"""WebForm methods for the DocType a Web Form creates from its own fields."""

	def get_saved_created_new_doctype(self):
		"""Server-owned: from the saved form, or from a file or a restored deleted copy."""
		if before := self.get_doc_before_save():
			return before.created_new_doctype
		return self.created_new_doctype if frappe.flags.in_import or self.flags.from_restore else 0

	def is_created_doctype_deleted(self, refresh=False):
		if not (self.created_new_doctype and self.doc_type):
			return False
		if refresh or self.flags.created_doctype_deleted is None:
			self.flags.created_doctype_deleted = not frappe.db.exists("DocType", self.doc_type)
		return self.flags.created_doctype_deleted

	def has_live_created_doctype(self):
		return bool(self.created_new_doctype) and not self.is_created_doctype_deleted()

	def validate_fields_unchanged_while_doctype_deleted(self):
		before = self.get_doc_before_save()
		if not (before and self.is_created_doctype_deleted()):
			return

		def signatures(rows):
			return [field_signature(self.as_docfield(d)) for d in rows]

		if signatures(before.web_form_fields) != signatures(self.web_form_fields):
			frappe.throw(
				_(
					"DocType {0} was deleted. Recreate it before you change the fields of this Web Form."
				).format(frappe.bold(self.doc_type)),
				title=_("Recreate DocType First"),
			)

	def validate_standard_module(self):
		"""A standard form exports into its module's app. "Custom" is only a default here, and
		would put the form and the DocType it creates into the frappe app."""
		owns_doctype = not self.doc_type or self.created_new_doctype
		if owns_doctype and self.module in (None, "", "Custom"):
			frappe.throw(
				_("Select the module this standard Web Form belongs to."),
				frappe.MandatoryError,
				title=_("Module Required"),
			)

		if owns_doctype and self.module and frappe.db.get_value("Module Def", self.module, "custom"):
			frappe.throw(
				_("A standard Web Form needs a module that belongs to an app."),
				title=_("Invalid Module"),
			)

	def needs_new_doctype(self):
		return not self.doc_type and any(d.fieldtype not in LAYOUT_FIELDTYPES for d in self.web_form_fields)

	def create_new_doctype(self, keep_web_form=False, doctype_name=None):
		if not doctype_name:
			# leave room for the "-N" suffix
			slug = re.sub(r"[^\w -]+", "", to_ascii(self.name), flags=re.ASCII).strip(" -_")
			slug = slug or frappe.generate_hash(length=10)
			base = f"webform-{slug}"[: frappe.db.MAX_COLUMN_LENGTH - len("tab") - 4]
			doctype_name = append_number_if_name_exists("DocType", base)

		new_doctype = frappe.get_doc(
			{
				"doctype": "DocType",
				"name": doctype_name,
				"module": self.module,
				"custom": cint(not self.exports_created_doctype()),
				"autoname": "hash",
				"naming_rule": "Random",
				"fields": [self.as_docfield(d) for d in self.web_form_fields],
			}
		)
		committed = []
		frappe.db.savepoint("create_doctype")
		frappe.db.after_commit.add(lambda: committed.append(True))
		try:
			new_doctype.insert()
		except Exception:
			if committed:
				self.discard_half_created_doctype(doctype_name, keep_web_form)
			else:
				frappe.db.rollback(save_point="create_doctype")
			raise

		self.db_set({"doc_type": new_doctype.name, "created_new_doctype": 1}, update_modified=False)

	def discard_half_created_doctype(self, doctype_name, keep_web_form=False):
		"""Creating the table commits, so a failure after it leaves this Web Form and the DocType saved.
		Deletes only what this save created, so it skips permissions and commits."""
		frappe.db.rollback()
		if frappe.db.exists("DocType", doctype_name):
			frappe.delete_doc("DocType", doctype_name, force=True, ignore_permissions=True)
		if not keep_web_form and frappe.db.exists("Web Form", self.name):
			frappe.delete_doc("Web Form", self.name, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep

	def set_fieldnames(self):
		used = {*default_fields, *child_table_fields, *RESERVED_KEYWORDS, *dir(Document), "autoname"}
		existing = {}
		if self.has_live_created_doctype():
			existing = {df.fieldname: df.fieldtype for df in frappe.get_meta(self.doc_type).fields}
		saved_rows = self.get_doc_before_save().web_form_fields if self.get_doc_before_save() else []
		# a row changed between break and field gets a new fieldname, so it is named as new
		saved_breaks = {d.name: d.fieldname for d in saved_rows if d.fieldtype in LAYOUT_FIELDTYPES}
		saved = {d.name: d.fieldname for d in saved_rows if d.fieldname and d.name not in saved_breaks}
		needs_name, kept = [], set()
		# saved rows keep their fieldnames, so a new row cannot take one first
		for d in sorted(
			self.web_form_fields, key=lambda d: d.name not in saved and d.name not in saved_breaks
		):
			if d.fieldtype in LAYOUT_FIELDTYPES:
				d.fieldname = get_break_fieldname(d, saved_breaks.get(d.name), used, existing)
				used.add(d.fieldname)
				continue
			if d.name not in saved and (d.fieldname or "").startswith(BREAK_FIELDNAME_PREFIX):
				d.fieldname = ""
			d.label = d.label or d.fieldtype
			if d.name in saved and d.fieldname != saved[d.name]:
				frappe.throw(
					_(
						"Fieldname {0} of field {1} cannot be changed. A new field gets a new fieldname, and this one stays on the DocType with its data."
					).format(frappe.bold(saved[d.name]), frappe.bold(escape_html(d.label))),
					title=_("Fieldname Cannot Be Changed"),
				)
			valid = d.fieldname and (d.fieldname in existing or d.fieldname == scrub_fieldname(d.fieldname))
			# like Get Fields, a new row may reuse a DocType field only with its type. A file's rows
			# are not new: Desk may have changed a type since the export
			takes_over = (
				d.fieldname in existing
				and existing[d.fieldname] != d.fieldtype
				and d.name not in saved
				and not frappe.flags.in_import
			)
			if valid and not takes_over and d.fieldname not in used:
				used.add(d.fieldname)
				kept.add(d.fieldname)
			else:
				needs_name.append(d)

		# a new field must not take over a field added from Desk
		used.update(existing)
		if existing and needs_name:
			# a field deleted in Desk keeps its column and data
			used.update(frappe.db.get_table_columns(self.doc_type))
		max_length = frappe.db.MAX_COLUMN_LENGTH - 1
		already_on_doctype = []
		for d in needs_name:
			base = scrub_fieldname(d.fieldname or d.label) or scrub_fieldname(d.fieldtype)
			fieldname, suffix = base, 1
			while fieldname in used:
				suffix += 1
				fieldname = f"{base[: max_length - len(str(suffix)) - 1]}_{suffix}"

			d.fieldname = fieldname
			used.add(fieldname)
			if base in existing.keys() - kept:
				already_on_doctype.append(base)

		if already_on_doctype:
			frappe.msgprint(
				_(
					"DocType {0} already has {1}, so the new fields got other names. To use those fields and their data, add them with Get Fields instead."
				).format(
					frappe.bold(self.doc_type),
					", ".join(frappe.bold(fieldname) for fieldname in already_on_doctype),
				),
				title=_("Fields Already on the DocType"),
			)

	def validate_defaults(self):
		before = self.get_doc_before_save()
		saved = {d.name: d for d in before.web_form_fields} if before else {}
		meta = frappe.get_meta(self.doc_type) if self.has_live_created_doctype() else None
		for d in self.web_form_fields:
			old = saved.get(d.name)
			default_changed = not old or (d.default or None) != (old.default or None)
			if not default_changed and old.fieldtype == d.fieldtype:
				continue
			# an unchanged default stays on the DocField, and a restored field takes the row's
			df = meta.get_field(d.fieldname) if meta and not default_changed else None
			check = DEFAULT_CHECKS.get(d.fieldtype)
			for default in {d.default, df.default if df else None}:
				if not check or not default or default in frappe.db.DEFAULT_SHORTCUTS:
					continue
				if not check(cstr(default).strip()):
					frappe.throw(
						_("Default of {0} is not a valid {1} value.").format(
							frappe.bold(escape_html(d.label)), _(d.fieldtype)
						),
						title=_("Invalid Default"),
					)

	def as_docfield(self, web_form_field):
		fieldtype = web_form_field.fieldtype.replace("Page Break", "Tab Break")
		fieldname = web_form_field.fieldname
		values = {key: web_form_field.get(key) for key in SYNCED_PROPERTIES}
		return {**values, "fieldname": fieldname, "fieldtype": fieldtype, "length": web_form_field.max_length}

	def get_docfields(self, web_form_fields):
		"""Form rows as DocField values by fieldname. Custom Fields are not the form's to sync."""
		custom = {df.fieldname for df in frappe.get_meta(self.doc_type).get_custom_fields()}
		rows = [self.as_docfield(d) for d in web_form_fields]
		return {row["fieldname"]: row for row in rows if row["fieldname"] not in custom}

	def get_docfield_changes(self):
		"""The saved rows, the current rows, and the values this save changes in each row."""
		saved = self.get_docfields(self.get_doc_before_save().web_form_fields)
		rows = self.get_docfields(self.web_form_fields)
		changes = {}
		for fieldname, row in rows.items():
			old = saved.get(fieldname, {})
			changes[fieldname] = {k: v for k, v in row.items() if (v or None) != (old.get(k) or None)}
		return saved, rows, changes

	def sync_fields_to_doctype(self):
		"""Copies only what this save changed, so edits made from Desk stay, except the order:
		a layout change applies the form's order. A field removed from the form stays on the
		DocType, and a form field deleted from Desk is added back."""
		if not self.has_live_created_doctype():
			return

		saved, rows, changes = self.get_docfield_changes()
		optional = self.get_fieldnames_made_optional(saved.keys() - rows.keys())
		on_doctype = {df.fieldname for df in frappe.get_meta(self.doc_type).fields}
		unchanged = list(saved) == list(rows) and not any(changes.values()) and not optional
		if unchanged and rows.keys() <= on_doctype:
			return

		target_doctype = frappe.get_doc("DocType", self.doc_type, for_update=True)
		before = [field_signature(df) for df in target_doctype.fields]
		fields = target_doctype.fields

		missing = rows.keys() - {df.fieldname for df in fields}
		restore = any(rows[fieldname]["fieldtype"] not in DOCTYPE_BREAK_FIELDTYPES for fieldname in missing)
		if list(saved) != list(rows) or restore:
			own, desk = self.split_docfields(fields, list(rows.values()))
			fields = []
			for fieldname, row in rows.items():
				fields += desk.pop(fieldname, [])
				docfield = own.get(fieldname) or frappe._dict(row)
				docfield.fieldname = fieldname
				fields.append(docfield)
			fields += desk.pop(None, [])

		for df in fields:
			df.update(changes.get(df.fieldname, {}))
			if df.fieldname in optional:
				df.reqd = 0

		if [field_signature(df) for df in fields] == before:
			return

		if unchanged:
			target_doctype.flags.ignore_permissions = True
		elif not frappe.has_permission("DocType", "write", self.doc_type):
			frappe.throw(
				_("Only a user who can edit DocType {0} can change the fields of this Web Form.").format(
					frappe.bold(self.doc_type)
				),
				frappe.PermissionError,
				title=_("Fields Cannot Be Changed"),
			)

		target_doctype.set("fields", fields)
		for idx, df in enumerate(target_doctype.fields, 1):
			df.idx = idx
		target_doctype.save()

	def get_fieldnames_made_optional(self, removed):
		"""Fields this save removed or made optional. The DocType never gets a mandatory field
		from the form, so a form field is not blocked by another form's rule."""
		was_reqd = {d.fieldname: d.reqd for d in self.get_doc_before_save().web_form_fields}
		made_optional = {
			d.fieldname for d in self.web_form_fields if not d.reqd and was_reqd.get(d.fieldname, 1)
		}
		return removed | made_optional

	def split_docfields(self, docfields, rows):
		"""Form rows by fieldname, and Desk rows by the form row they precede (None: the last ones)."""
		form_rows = {row["fieldname"] for row in rows}
		synced = {df.fieldname for df in docfields}
		row_positions = zip(get_break_positions(rows, form_rows), rows, strict=True)
		claimable = {position: row for position, row in row_positions if row["fieldname"] not in synced}
		positions = get_break_positions(docfields, form_rows)
		removed_breaks = {
			self.as_docfield(d)["fieldname"] for d in self.get_doc_before_save().web_form_fields
		} - form_rows

		own, desk, pending = {}, {}, []
		for df, position in zip(docfields, positions, strict=True):
			is_break = df.fieldtype in DOCTYPE_BREAK_FIELDTYPES
			claimed = is_break and df.fieldname not in form_rows and claimable.pop(position, None)
			key = claimed["fieldname"] if claimed else df.fieldname

			if key in form_rows:
				own[key] = df
				desk[key] = pending
				pending = []
			elif is_break and df.fieldname in removed_breaks:
				continue
			else:
				pending.append(df)

		desk[None] = pending
		return own, desk

	def validate_fieldtype_changes(self):
		"""The DocType saves its fields before it alters the column, so this must run before the sync."""
		meta = frappe.get_meta(self.doc_type)
		_saved, rows, changes = self.get_docfield_changes()
		retyped = {
			fieldname: (df, changed["fieldtype"])
			for fieldname, changed in changes.items()
			if (df := meta.get_field(fieldname))
			and changed.get("fieldtype") not in (None, df.fieldtype, *DOCTYPE_BREAK_FIELDTYPES)
		}
		restores = any(not meta.get_field(fieldname) for fieldname in rows)
		if not (retyped or restores) or not frappe.db.exists(self.doc_type, {}):
			return

		for fieldname, (df, new_type) in retyped.items():
			label = rows[fieldname]["label"] or fieldname
			if CustomizeForm.allow_fieldtype_change(df.fieldtype, new_type):
				old_length = cint((frappe.db.type_map.get(df.fieldtype) or ("", ""))[1])
				new_length = cint((frappe.db.type_map.get(new_type) or ("", ""))[1])
				if new_length and (not old_length or old_length > new_length):
					customize_form = frappe.get_doc({"doctype": "Customize Form", "doc_type": self.doc_type})
					length = changes[fieldname].get("length", df.length)
					new_df = frappe._dict(df.as_dict(), fieldtype=new_type, label=label, length=length)
					customize_form.validate_fieldtype_length(new_df)
				continue

			frappe.throw(
				_(
					"Field {0} cannot be changed from {1} to {2}, because the form already has records."
				).format(frappe.bold(escape_html(label)), _(df.fieldtype), _(new_type)),
				title=_("Field Type Change Not Allowed"),
			)

		self.validate_restored_columns(meta, rows)

	def validate_restored_columns(self, meta, rows):
		"""Desk keeps the column of a deleted field. Records exist here, so altering it can fail."""
		restored = {fieldname: row for fieldname, row in rows.items() if not meta.get_field(fieldname)}
		for row in self.get_retyped_columns(restored):
			frappe.throw(
				_(
					"Field {0} was deleted from DocType {1}, and its column still has another type. Add the field back from the DocType, or remove it from this form."
				).format(
					frappe.bold(escape_html(row["label"] or row["fieldname"])), frappe.bold(self.doc_type)
				),
				title=_("Field Cannot Be Restored"),
			)

	def validate_recreated_columns(self):
		"""The kept table can hold columns that Desk changed before the DocType was deleted."""
		if not frappe.db.table_exists(self.doc_type, cached=False):
			return
		table = get_table_name(self.doc_type)
		if not frappe.db.sql(f"select 1 from `{table}` limit 1"):  # nosemgrep
			return

		rows = {row["fieldname"]: row for row in map(self.as_docfield, self.web_form_fields)}
		for row in self.get_retyped_columns(rows):
			frappe.throw(
				_(
					"The column of field {0} in DocType {1} has another type, and it holds records. Change the field to match the column, or remove it from this form."
				).format(
					frappe.bold(escape_html(row["label"] or row["fieldname"])), frappe.bold(self.doc_type)
				),
				title=_("DocType Cannot Be Recreated"),
			)

	def get_retyped_columns(self, rows):
		if not rows:
			return []

		columns = frappe.db.get_table_columns_description(get_table_name(self.doc_type))
		column_types = {column.name.lower(): column.type for column in columns}
		retyped = []
		for fieldname, row in rows.items():
			if fieldname not in column_types:
				continue
			definition = get_definition(
				row["fieldtype"],
				precision=row.get("precision"),
				length=row.get("length"),
				options=row.get("options"),
			)
			if definition and column_type_changed(column_types[fieldname], definition):
				retyped.append(row)
		return retyped

	def exports_created_doctype(self):
		return self.is_standard and frappe.conf.developer_mode

	def make_created_doctype_standard(self):
		if not (self.created_new_doctype and self.exports_created_doctype()):
			return

		if not frappe.db.get_value("DocType", self.doc_type, "custom"):
			return

		target_doctype = frappe.get_doc("DocType", self.doc_type)
		target_doctype.custom = 0
		target_doctype.module = self.module
		target_doctype.save()
