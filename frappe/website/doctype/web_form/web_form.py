# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import datetime
import json
import os
import re
import unicodedata
from typing import TYPE_CHECKING

import frappe
from frappe import _, scrub
from frappe.core.api.file import get_max_file_size
from frappe.core.doctype.doctype.doctype import HiddenAndMandatoryWithoutDefaultError
from frappe.core.doctype.file.utils import remove_file_by_url
from frappe.custom.doctype.customize_form.customize_form import CustomizeForm
from frappe.database.schema import get_definition
from frappe.desk.form.meta import get_code_files_via_hooks
from frappe.model import child_table_fields, default_fields
from frappe.model.document import RESERVED_KEYWORDS, Document
from frappe.model.naming import append_number_if_name_exists
from frappe.modules.utils import export_module_json, get_doc_module
from frappe.permissions import check_doctype_permission, get_allowed_docs_for_doctype, get_user_permissions
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, cstr, dict_with_keys, get_table_name, now_datetime, strip_html
from frappe.utils.caching import redis_cache
from frappe.utils.data import escape_html
from frappe.website.doctype.web_form_request.web_form_request import (
	get_web_form_request,
	get_web_form_request_query,
)
from frappe.website.utils import (
	abs_url,
	get_boot_data,
	get_comment_list,
	get_sidebar_items,
	validate_breadcrumbs,
)
from frappe.website.website_generator import WebsiteGenerator

if TYPE_CHECKING:
	from frappe.website.doctype.web_form_request.web_form_request import WebFormRequest

LAYOUT_FIELDTYPES = ("Section Break", "Column Break", "Page Break")
DOCTYPE_BREAK_FIELDTYPES = ("Section Break", "Column Break", "Tab Break")
BREAK_FIELDNAME_PREFIX = "web_form_break_"
# reqd is not synced: each Web Form enforces its own mandatory rows on submission
SYNCED_PROPERTIES = ("label", "fieldtype", "options", "default", "description")


def is_decimal(value):
	# decimal(21,9) holds 12 integer digits
	return bool(re.fullmatch(r"-?\d{1,12}(\.\d+)?", value))


def is_json(value):
	try:
		json.loads(value)
	except ValueError:
		return False
	return True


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


class WebForm(WebsiteGenerator):
	_DOCTYPE_NAME = "Web Form"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF
		from frappe.website.doctype.web_form_field.web_form_field import WebFormField
		from frappe.website.doctype.web_form_list_column.web_form_list_column import WebFormListColumn

		allow_comments: DF.Check
		allow_delete: DF.Check
		allow_edit: DF.Check
		allow_incomplete: DF.Check
		allow_multiple: DF.Check
		allow_print: DF.Check
		allowed_embedding_domains: DF.SmallText | None
		anonymous: DF.Check
		apply_document_permissions: DF.Check
		banner_image: DF.AttachImage | None
		breadcrumbs: DF.Code | None
		button_label: DF.Data | None
		client_script: DF.Code | None
		condition_json: DF.JSON | None
		created_new_doctype: DF.Check
		custom_css: DF.Code | None
		doc_type: DF.Link | None
		dynamic_filters_json: DF.JSON | None
		hide_footer: DF.Check
		hide_navbar: DF.Check
		introduction_text: DF.TextEditor | None
		is_standard: DF.Check
		key_required: DF.Check
		list_columns: DF.Table[WebFormListColumn]
		list_title: DF.Data | None
		login_required: DF.Check
		max_attachment_size: DF.Int
		meta_description: DF.SmallText | None
		meta_image: DF.AttachImage | None
		meta_title: DF.Data | None
		module: DF.Link | None
		print_format: DF.Link | None
		published: DF.Check
		route: DF.Data | None
		show_attachments: DF.Check
		show_list: DF.Check
		show_sidebar: DF.Check
		success_message: DF.Text | None
		success_title: DF.Data | None
		success_url: DF.Data | None
		title: DF.Data
		web_form_fields: DF.Table[WebFormField]
		website_sidebar: DF.Link | None
	# end: auto-generated types

	website = frappe._dict(no_cache=1)

	def validate(self):
		if not self.doc_type and not frappe.has_permission("DocType", "create"):
			frappe.throw(
				_("Select an existing DocType, or ask a System Manager to create this Web Form."),
				frappe.PermissionError,
				title=_("Not Permitted to Create DocType"),
			)

		if before := self.get_doc_before_save():
			self.created_new_doctype = before.created_new_doctype
		elif not frappe.flags.in_import:
			self.created_new_doctype = 0
		self.created_doctype_deleted(refresh=True)
		if self.created_new_doctype and before and self.has_value_changed("doc_type"):
			frappe.throw(
				_("This Web Form created DocType {0}, so its DocType cannot be changed.").format(
					frappe.bold(before.doc_type)
				),
				title=_("DocType Cannot Be Changed"),
			)
		self.validate_fields_unchanged_while_doctype_deleted()

		if not self.doc_type or self.created_new_doctype:
			self.set_fieldnames()
			self.validate_defaults()

		if not self.doc_type and (before := self.get_doc_before_save()) and before.doc_type:
			frappe.throw(_("Select a DocType"), frappe.MandatoryError)

		if self.published and not self.doc_type and not self.needs_new_doctype():
			frappe.throw(_("Add a field before you publish this Web Form."), title=_("No Fields"))

		super().validate()

		if self.is_standard:
			self.validate_standard_module()

		if not self.module:
			self.module = (
				frappe.db.get_value("DocType", self.doc_type, "module") if self.doc_type else "Custom"
			)

		in_user_env = not (
			frappe.flags.in_install or frappe.flags.in_patch or frappe.in_test or frappe.flags.in_fixtures
		)
		if in_user_env and self.is_standard and not frappe.conf.developer_mode:
			# only published can be changed for standard web forms
			if self.has_value_changed("published"):
				published_value = self.published
				self.reload()
				self.published = published_value
			else:
				frappe.throw(_("You need to be in developer mode to edit a Standard Web Form"))

		self.set_access_flags()

		if self.success_url:
			self.success_url = abs_url(self.success_url)

		if not frappe.flags.in_import:
			self.validate_fields()
			self.warn_about_empty_pages()
			validate_breadcrumbs(self.breadcrumbs)

		self.validate_hidden_and_mandatory()
		self.validate_guest_key_link_fields()

	def after_insert(self):
		# DocType DDL commits, so it waits until the Web Form itself is valid
		if self.needs_new_doctype():
			self.create_new_doctype()

	def onload(self):
		super().onload()
		self.set_onload("created_doctype_deleted", self.created_doctype_deleted(refresh=True))

	def created_doctype_deleted(self, refresh=False):
		if not (self.created_new_doctype and self.doc_type):
			return False
		if refresh or self.flags.created_doctype_deleted is None:
			self.flags.created_doctype_deleted = not frappe.db.exists("DocType", self.doc_type)
		return self.flags.created_doctype_deleted

	def get_invalid_links(self, is_submittable=False, link_value_cache=None):
		deleted_doctype = self.created_doctype_deleted(refresh=True) and self.doc_type
		invalid_links, cancelled_links = super().get_invalid_links(is_submittable, link_value_cache)
		if deleted_doctype:
			# doc_type is locked and Recreate needs it, so it must not block the other settings
			self.doc_type = deleted_doctype
			invalid_links = [link for link in invalid_links if link[0] != "doc_type"]
		return invalid_links, cancelled_links

	def validate_fields_unchanged_while_doctype_deleted(self):
		before = self.get_doc_before_save()
		if not (before and self.created_doctype_deleted()):
			return

		def signature(rows):
			return [{k: v or None for k, v in self.as_docfield(d).items()} for d in rows]

		if signature(before.web_form_fields) != signature(self.web_form_fields):
			frappe.throw(
				_(
					"DocType {0} was deleted. Recreate it before you change the fields of this Web Form."
				).format(frappe.bold(self.doc_type)),
				title=_("Recreate DocType First"),
			)

	@frappe.whitelist()
	def recreate_doctype(self):
		"""Deleting a DocType keeps its table, so the old records come back."""
		self.check_permission("write")
		frappe.has_permission("DocType", "create", throw=True)
		if self.created_doctype_deleted(refresh=True):
			self.create_new_doctype(keep_web_form=True, doctype_name=self.doc_type)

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

		if self.module and frappe.db.get_value("Module Def", self.module, "custom"):
			frappe.throw(
				_("A standard Web Form needs a module that belongs to an app."),
				title=_("Invalid Module"),
			)

	def needs_new_doctype(self):
		return not self.doc_type and any(d.fieldtype not in LAYOUT_FIELDTYPES for d in self.web_form_fields)

	def set_access_flags(self):
		if not (self.login_required or self.key_required):
			self.allow_multiple = self.allow_edit = self.allow_delete = self.show_list = 0
		if self.allow_multiple:
			self.show_list = 1
		else:
			self.allow_delete = 0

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
		"""Creating the table commits, so a failure after it leaves this Web Form and the DocType saved."""
		frappe.db.rollback()
		if frappe.db.exists("DocType", doctype_name):
			frappe.delete_doc("DocType", doctype_name, force=True, ignore_permissions=True)
		if not keep_web_form and frappe.db.exists("Web Form", self.name):
			frappe.delete_doc("Web Form", self.name, force=True, ignore_permissions=True)
		frappe.db.commit()  # nosemgrep

	def set_fieldnames(self):
		taken = {*default_fields, *child_table_fields, *RESERVED_KEYWORDS, *dir(Document), "autoname"}
		existing = {}
		if self.created_new_doctype and not self.created_doctype_deleted():
			existing = {df.fieldname: df.fieldtype for df in frappe.get_meta(self.doc_type).fields}
		before = self.get_doc_before_save()
		saved = {d.name: d.fieldname for d in before.web_form_fields if d.fieldname} if before else {}
		unnamed, named = [], set()
		# saved rows keep their fieldnames, so a new row cannot take one first
		for d in sorted(self.web_form_fields, key=lambda d: d.name not in saved):
			if d.fieldtype in LAYOUT_FIELDTYPES:
				continue
			d.label = d.label or d.fieldtype
			if d.name in saved and d.fieldname != saved[d.name]:
				frappe.throw(
					_(
						"Fieldname {0} of field {1} cannot be changed. A new field gets a new fieldname, and this one stays on the DocType with its data."
					).format(frappe.bold(saved[d.name]), frappe.bold(escape_html(d.label))),
					title=_("Fieldname Cannot Be Changed"),
				)
			valid = d.fieldname and (d.fieldname in existing or d.fieldname == scrub_fieldname(d.fieldname))
			# like Get Fields, a new row may reuse a DocType field only with its type
			takes_over = (
				d.fieldname in existing and existing[d.fieldname] != d.fieldtype and d.name not in saved
			)
			if valid and not takes_over and d.fieldname not in taken:
				taken.add(d.fieldname)
				named.add(d.fieldname)
			else:
				unnamed.append(d)

		# a new field must not take over a field added from Desk
		taken.update(existing)
		if existing and unnamed:
			# a field deleted in Desk keeps its column and data
			taken.update(frappe.db.get_table_columns(self.doc_type))
		max_length = frappe.db.MAX_COLUMN_LENGTH - 1
		kept_on_doctype = []
		for d in unnamed:
			base = scrub_fieldname(d.fieldname or d.label) or scrub_fieldname(d.fieldtype)
			fieldname, suffix = base, 1
			while fieldname in taken:
				suffix += 1
				fieldname = f"{base[: max_length - len(str(suffix)) - 1]}_{suffix}"

			d.fieldname = fieldname
			taken.add(fieldname)
			if base in existing.keys() - named:
				kept_on_doctype.append(base)

		if kept_on_doctype:
			frappe.msgprint(
				_(
					"DocType {0} already has {1}, so the new fields got other names. To use those fields and their data, add them with Get Fields instead."
				).format(
					frappe.bold(self.doc_type),
					", ".join(frappe.bold(fieldname) for fieldname in kept_on_doctype),
				),
				title=_("Fields Already on the DocType"),
			)

	def validate_defaults(self):
		before = self.get_doc_before_save()
		saved = {d.name: d for d in before.web_form_fields} if before else {}
		meta = (
			self.created_new_doctype and not self.created_doctype_deleted() and frappe.get_meta(self.doc_type)
		)
		for d in self.web_form_fields:
			old = saved.get(d.name)
			default_changed = not old or (d.default or None) != (old.default or None)
			if not default_changed and old.fieldtype == d.fieldtype:
				continue
			# an unchanged default stays on the DocField, and a restored field takes the row's
			df = not default_changed and meta and meta.get_field(d.fieldname)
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
		if fieldtype in DOCTYPE_BREAK_FIELDTYPES:
			# the row name is stable, the builder clears a break's fieldname
			fieldname = f"{BREAK_FIELDNAME_PREFIX}{web_form_field.name}".lower()
		values = {key: web_form_field.get(key) for key in SYNCED_PROPERTIES}
		return {**values, "fieldname": fieldname, "fieldtype": fieldtype}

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
		if not self.created_new_doctype or self.created_doctype_deleted():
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
			# a Desk break that Get Fields brought into the form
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

	def validate_guest_key_link_fields(self):
		if not is_guest_key_web_form(self):
			return

		for field in self.web_form_fields:
			if field.fieldtype != "Link" or not field.options:
				continue

			if not frappe.has_permission(field.options, "read", user="Guest"):
				frappe.throw(
					_("{0}: Link field cannot reference DocType {1} without Guest read permission").format(
						field.label, field.options
					)
				)

	def validate_fields(self):
		"""Validate all fields are present"""
		from frappe.model import no_value_fields

		if self.created_new_doctype:
			if not self.created_doctype_deleted():
				self.validate_fieldtype_changes()
			return

		# a new DocType is made from these fields after save
		if not self.doc_type:
			return

		meta = frappe.get_meta(self.doc_type)
		missing = [
			df.fieldname
			for df in self.web_form_fields
			if df.fieldname and (df.fieldtype not in no_value_fields and not meta.has_field(df.fieldname))
		]

		if missing:
			frappe.throw(_("Following fields are missing:") + "<br>" + "<br>".join(missing))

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
					new_df = frappe._dict(df.as_dict(), fieldtype=new_type, label=label)
					customize_form.validate_fieldtype_length(new_df)
				continue

			frappe.throw(
				_(
					"Field {0} cannot be changed from {1} to {2}, because the form already has records."
				).format(frappe.bold(escape_html(label)), df.fieldtype, new_type),
				title=_("Field Type Change Not Allowed"),
			)

		self.validate_restored_columns(meta, rows)

	def validate_restored_columns(self, meta, rows):
		"""Desk keeps the column of a deleted field. Records exist here, so altering it can fail."""
		restored = {fieldname: row for fieldname, row in rows.items() if not meta.get_field(fieldname)}
		if not restored:
			return

		columns = frappe.db.get_table_columns_description(get_table_name(self.doc_type))
		column_types = {column.name.lower(): column.type for column in columns}
		for fieldname, row in restored.items():
			if fieldname not in column_types:
				continue
			definition = get_definition(
				row["fieldtype"],
				precision=row.get("precision"),
				length=row.get("length"),
				options=row.get("options"),
			)
			if not definition or definition == column_types[fieldname]:
				continue
			if (
				definition == "json"
				and column_types[fieldname] == "longtext"
				and frappe.db.db_type == "mariadb"
			):
				continue
			frappe.throw(
				_(
					"Field {0} was deleted from DocType {1}, and its column still has another type. Add the field back from the DocType, or remove it from this form."
				).format(frappe.bold(escape_html(row["label"] or fieldname)), frappe.bold(self.doc_type)),
				title=_("Field Cannot Be Restored"),
			)

	def warn_about_empty_pages(self):
		"""The portal skips a page with no visible fields and shows the rest of the form.
		An empty page only surprises the author, so report it and do not block the save."""
		if empty_pages := self.get_empty_pages():
			frappe.msgprint(
				_("The web form skips these pages, because they have no visible fields: {0}").format(
					", ".join(frappe.bold(escape_html(label)) for label in empty_pages)
				)
				+ "<br>"
				# an orange dialog on save reads as a failure unless it says otherwise
				+ _("The rest of the form is saved."),
				title=_("Empty Page"),
				indicator="orange",
			)

	def get_empty_pages(self):
		"""Labels of the empty pages. The first page always shows, so it is not checked."""
		pages = []
		# row 1 is page 1's own Page Break or one of its fields
		for df in self.web_form_fields[1:]:
			if df.fieldtype == "Page Break":
				pages.append({"label": df.label, "has_fields": False})
			elif pages and not df.hidden and df.fieldtype not in ("Section Break", "Column Break"):
				pages[-1]["has_fields"] = True

		return [
			page["label"] or _("Page {0}").format(i + 2)
			for i, page in enumerate(pages)
			if not page["has_fields"]
		]

	def validate_hidden_and_mandatory(self):
		if self.allow_incomplete:
			return
		for d in self.web_form_fields:
			if (d.hidden and d.reqd) and not (d.default or frappe.flags.in_migrate):
				frappe.throw(
					_("{0}: Field {1} in row {2} cannot be hidden and mandatory without default").format(
						self.name, d.label, d.idx
					),
					HiddenAndMandatoryWithoutDefaultError,
				)

	def raise_if_unpublished(self):
		"""Unpublishing is the only control that takes a web form offline, so it must
		hold for direct API calls too, not just for the rendered page."""
		if not self.published:
			frappe.throw(_("Not permitted"), frappe.PermissionError)

	def reset_field_parent(self):
		"""Convert link fields to select with names as options."""
		for df in self.web_form_fields:
			df.parent = self.doc_type

	# export
	def on_update(self):
		"""In developer mode, export a standard Web Form's JSON and create its .js and .py stubs."""
		if not (frappe.flags.in_import or self.flags.in_insert):
			if self.needs_new_doctype():
				self.create_new_doctype(keep_web_form=True)
			else:
				self.make_created_doctype_standard()
				self.sync_fields_to_doctype()

		path = export_module_json(self, self.is_standard, self.module)

		if path:
			# js
			if not os.path.exists(path + ".js"):
				with open(path + ".js", "w") as f:
					f.write(
						"""frappe.ready(function () {
	// bind events here
});
"""
					)

			# py
			if not os.path.exists(path + ".py"):
				with open(path + ".py", "w") as f:
					f.write(
						"""import frappe


def get_context(context):
	# do your magic here
	pass
"""
					)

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

	def clear_cache(self):
		frappe.cache.delete_key("bootinfo")
		frappe.db.after_commit.add(lambda: frappe.cache.delete_key("bootinfo"))
		frappe.db.after_rollback.add(lambda: frappe.cache.delete_key("bootinfo"))
		return super().clear_cache()

	def get_context(self, context):
		"""Build context to render the `web_form.html` template"""
		context.is_new = False
		context.in_edit_mode = False
		context.in_view_mode = False

		if frappe.form_dict.is_list:
			context.template = "website/doctype/web_form/templates/web_list.html"
		else:
			context.template = "website/doctype/web_form/templates/web_form.html"

		# By default, assume no delete permissions
		context.has_delete_permission = False
		web_form_request = self.get_web_form_request(
			frappe.form_dict.web_form_request_key,
			docname=frappe.form_dict.name,
			allow_used=bool(frappe.form_dict.name)
			or bool(self.allow_multiple)
			or bool(frappe.form_dict.is_list),
		)

		# check permissions
		if frappe.form_dict.name:
			assert isinstance(frappe.form_dict.name, str | int)

			if frappe.session.user == "Guest" and (not web_form_request or self.login_required):
				frappe.throw(
					_("You need to be logged in to access this {0}.").format(self.doc_type),
					frappe.PermissionError,
				)

			if not frappe.db.exists(self.doc_type, frappe.form_dict.name):
				check_doctype_permission(self.doc_type)
				raise frappe.PageDoesNotExistError()

			if not web_form_request and not self.has_web_form_permission(
				self.doc_type, frappe.form_dict.name
			):
				check_doctype_permission(self.doc_type)
				frappe.throw(
					_("You don't have the permissions to access this document"), frappe.PermissionError
				)

			context.has_delete_permission = self.allow_delete and (
				bool(web_form_request)
				or frappe.has_permission(self.doc_type, "delete", frappe.form_dict.name)
			)

		if frappe.local.path == self.route:
			path = f"/{self.route}/list" if self.show_list else f"/{self.route}/new"
			self.redirect_to(path)

		if frappe.form_dict.is_list and not self.show_list:
			self.redirect_to(f"/{self.route}/new")

		if frappe.form_dict.is_edit and not self.allow_edit:
			context.in_view_mode = True
			self.redirect_to(f"/{self.route}/{frappe.form_dict.name}")

		if frappe.form_dict.is_edit:
			context.in_edit_mode = True

		if frappe.form_dict.is_read:
			context.in_view_mode = True

		context.allows_public_access = not (self.login_required or self.key_required)

		if (
			not frappe.form_dict.is_edit
			and not frappe.form_dict.is_read
			and self.allow_edit
			and frappe.form_dict.name
		):
			context.in_edit_mode = True
			self.redirect_to(f"/{frappe.local.path}/edit")

		if (
			frappe.session.user != "Guest"
			and self.login_required
			and not self.allow_multiple
			and not frappe.form_dict.name
			and not frappe.form_dict.is_list
			and not web_form_request
		):
			if name := self.get_user_response():
				context.in_view_mode = True
				self.redirect_to(f"/{self.route}/{name}")

		# Show new form when
		# - User is Guest
		# - Login not required
		# Key holders with a valid web_form_request are allowed to view, edit,
		# or list their bound document(s); don't bounce them back to /new.
		route_to_new = frappe.session.user == "Guest" or not self.login_required
		if not frappe.form_dict.is_new and route_to_new and not web_form_request:
			self.redirect_to(f"/{self.route}/new")

		self.reset_field_parent()

		# add keys from form_dict to context
		context.update(dict_with_keys(frappe.form_dict, ["is_list", "is_new", "is_edit", "is_read"]))

		for df in self.web_form_fields:
			if df.fieldtype == "Column Break":
				context.has_column_break = True
				break

		# load web form doc
		context.web_form_doc = self.as_dict(no_nulls=True)
		context.web_form_doc.update(
			dict_with_keys(context, ["is_list", "is_new", "in_edit_mode", "in_view_mode"])
		)

		if web_form_request:
			context.is_web_form_request = True
			context.web_form_request_key = web_form_request.key
			context.web_form_doc.is_web_form_request = True
			context.web_form_doc.web_form_request_key = web_form_request.key

		if self.show_sidebar and self.website_sidebar:
			context.sidebar_items = get_sidebar_items(self.website_sidebar)

		if frappe.form_dict.is_list:
			self.load_list_data(context)
		else:
			self.load_form_data(context, web_form_request)

		self.add_custom_context_and_script(context)
		self.load_translations(context)
		self.add_metatags(context)

		context.boot = get_boot_data()
		context.boot["link_title_doctypes"] = frappe.boot.get_link_title_doctypes()

		context.webform_banner_image = context.get("banner_image") or self.banner_image
		context.pop("banner_image", None)

	def add_metatags(self, context):
		description = self.meta_description

		if not description and self.introduction_text:
			description = self.introduction_text[:140]

		context.metatags = {
			"title": self.meta_title or self.title,
			"description": description,
			"image": self.meta_image,
		}

	def load_translations(self, context):
		messages = [
			"{0} if you are not redirected within {1} seconds",
			"← Back to upload files",
			"Are you sure you want to delete this record?",
			"Are you sure you want to discard the changes?",
			"Attach a web link",
			"Attach",
			"Attachments",
			"Camera",
			"Cancel",
			"Capture",
			"Click here",
			"Comments",
			("Confirm", "Title of confirmation dialog"),
			"Couldn't save, please check the data you have entered",
			"Create a new {0}",
			("Delete", "Button in web form"),
			"Deleted!",
			("Discard", "Button in web form"),
			"Discard?",
			"Drag and drop files here or upload from",
			"Drop files here",
			("Edit your response", "Button in web form"),
			("Edit", "Button in web form"),
			("Error", "Title of error message in web form"),
			"Following fields have missing values:",
			("Invalid values for fields", "Error message in web form"),
			"Link",
			"Link",
			"Load More",
			"Message",
			"Missing Values Required",
			"My Device",
			"New",
			"Next",
			"No {0} found",
			"No comments yet.",
			"No Images",
			("No", "Dismiss confirmation dialog"),
			"Not Saved",
			"Optimize",
			"Page {0} of {1}",
			"Preview",
			"Previous",
			"Private",
			"Public",
			("See previous responses", "Button in web form"),
			"Set all private",
			"Set all public",
			"Sr",
			"Start a new discussion",
			("Submit another response", "Button in web form"),
			("Submit", "Button in web form"),
			"Submitted",
			"Take Photo",
			"Thank you for spending your valuable time to fill this form",
			"Total Images",
			"Updated",
			"Upload",
			"Validation Error",
			("View your response", "Button in web form"),
			("Yes", "Approve confirmation dialog"),
			"Your form has been successfully updated",
			self.title,
			self.introduction_text,
			self.success_title,
			self.success_message,
			self.list_title,
			self.button_label,
			self.meta_title,
			self.meta_description,
		]

		for field in self.web_form_fields:
			messages.extend([field.label, field.description])
			if field.fieldtype == "Select" and field.options:
				messages.extend(field.options.split("\n"))

		for field in context.web_form_doc.get("web_form_fields", []):
			messages.extend(df.get("label") for df in field.get("fields") or [])

		# When at least one field in self.web_form_fields has fieldtype "Table" then add "No data" to messages
		if any(field.fieldtype == "Table" for field in self.web_form_fields):
			messages.extend(
				(
					"Move",
					"Insert Above",
					"Insert Below",
					"Duplicate",
					"Shortcuts",
					"Ctrl + Up",
					"Ctrl + Down",
					"ESC",
					"Editing Row",
					"Add / Remove Columns",
					"Fieldname",
					"Column Width",
					"Configure Columns",
					"Select Fields",
					"Select All",
					"Update",
					"Reset to default",
					"No Data",
					"Delete",
					"Delete All",
					"Add row",
					"Add Multiple",
					"Download",
					"of",
					"Upload",
					"Last",
					"First",
					"No.",
				)
			)
		# Phone Picker
		if any(field.fieldtype == "Phone" for field in self.web_form_fields):
			messages.append("Search for countries...")

		# Dates
		if any(field.fieldtype == "Date" for field in self.web_form_fields):
			messages.extend(("Now", "Today", "Date {0} must be in format: {1}", "{0} to {1}"))
		# Time
		if any(field.fieldtype == "Time" for field in self.web_form_fields):
			messages.append("Now")

		messages.extend(col.get("label") if col else "" for col in self.list_columns)

		translation_dict = {}
		for key in messages:
			if not key:
				continue

			if isinstance(key, tuple):
				msg, ctx = key
				# Use the original tuple as the key for backward compatibility
				translation_dict[f"{msg}:{ctx}"] = _(msg, context=ctx)
			else:
				translation_dict[key] = _(key)

		context.translated_messages = frappe.as_json(translation_dict)

	def load_list_data(self, context):
		if not self.list_columns:
			self.list_columns = get_in_list_view_fields(
				self.doc_type,
				self.name,
				web_form_request_key=context.get("web_form_request_key"),
			)
			context.web_form_doc.list_columns = self.list_columns

	def redirect_to(self, path: str):
		frappe.redirect(path + get_web_form_request_query())

	def get_user_response(self) -> str | None:
		condition_json = json.loads(self.condition_json) if self.condition_json else []
		condition_json.append(["owner", "=", frappe.session.user])
		names = frappe.get_all(self.doc_type, filters=condition_json, pluck="name", limit=1)
		return names[0] if names else None

	def get_web_form_request(
		self,
		key: str | None,
		*,
		docname: str | int | None = None,
		for_update=False,
		allow_used=False,
	) -> "WebFormRequest | None":
		if key and not getattr(self, "key_required", False):
			return None
		web_form_request = get_web_form_request(
			self.name,
			key,
			for_update=for_update,
			required=getattr(self, "key_required", False),
			allow_used=allow_used,
		)
		if web_form_request and docname and not web_form_request.has_reference(docname):
			# Reject docname-based access for documents not bound to this request.
			# For single-response forms the binding is pre-seeded or set on first
			# submission; for multi-response forms a row is appended per submission.
			# Without this check, a key holder could read, edit, or delete arbitrary
			# documents of the Web Form's DocType by supplying any docname.
			frappe.throw(_("Invalid Web Form Request"), frappe.PermissionError)
		return web_form_request

	def load_form_data(self, context, web_form_request=None):
		"""Load document `doc` and `layout` properties for template"""
		context.parents = []
		if self.show_list:
			list_route = f"{self.route}/list"
			if web_form_request:
				list_route += get_web_form_request_query(web_form_request.key)
			context.parents.append(
				{
					"label": _(self.title),
					"route": list_route,
				}
			)

		context.parents = self.get_parents(context)

		if self.breadcrumbs:
			context.parents = frappe.safe_eval(self.breadcrumbs, {"_": _})

		if self.show_list and frappe.form_dict.is_new:
			context.title = _("New {0}").format(_(context.title))

		context.has_header = (frappe.form_dict.name or frappe.form_dict.is_new) and (
			frappe.session.user != "Guest" or not self.login_required or context.is_web_form_request
		)

		if context.success_message:
			context.success_message = escape_html(context.success_message).replace("\n", "<br>")

		if not context.max_attachment_size:
			context.max_attachment_size = get_max_file_size() / 1024 / 1024

		web_form_request_key = web_form_request.key if web_form_request else None
		docname = frappe.form_dict.name

		# For Table fields, server-side processing for meta
		for field in context.web_form_doc.web_form_fields:
			if field.fieldtype == "Table":
				field.fields = get_in_list_view_fields(
					field.options,
					self.name,
					web_form_request_key,
					docname,
					allow_read_on_all_link_options=field.allow_read_on_all_link_options,
					apply_user_permissions=field.apply_user_permissions,
				)

			if field.fieldtype == "Table MultiSelect":
				field.fields = get_table_multiselect_fields(
					field.options,
					self.name,
					web_form_request_key,
					docname,
					field.allow_read_on_all_link_options,
					apply_user_permissions=field.apply_user_permissions,
				)

			if field.fieldtype == "Link":
				process_link_field(
					field,
					self.name,
					web_form_request_key,
					docname,
					allow_read_on_all_link_options=field.allow_read_on_all_link_options,
					apply_user_permissions=field.apply_user_permissions,
				)

		context.reference_doc = {}
		if web_form_request and frappe.form_dict.is_new:
			context.reference_doc.update(web_form_request.get_web_form_values())

		# load reference doc
		if frappe.form_dict.name:
			context.doc_name = frappe.form_dict.name
			reference_doc = frappe.get_doc(self.doc_type, context.doc_name)
			context.web_form_title = context.title
			context.title = (
				strip_html(frappe.cstr(reference_doc.get(reference_doc.meta.get_title_field())))
				or context.doc_name
			)
			reference_doc.add_seen()
			context.reference_doctype = reference_doc.doctype
			context.reference_name = reference_doc.name

			if self.show_attachments:
				context.attachments = self.get_webform_attachments(context)

			if self.allow_comments:
				context.comment_list = get_comment_list(reference_doc.doctype, reference_doc.name)

			doc_dict = reference_doc.copy_with_fieldlevel_read_permissions().as_dict(no_nulls=True)
			# A request key authorises access to the bound document without any
			# document permission check, so its holder must only ever see the
			# fields the Web Form itself exposes.
			if frappe.session.user == "Guest" or web_form_request:
				allowed_fields = {"name", "doctype", *(field.fieldname for field in self.web_form_fields)}
				context.reference_doc = {
					fieldname: doc_dict[fieldname] for fieldname in allowed_fields if fieldname in doc_dict
				}
			else:
				context.reference_doc = doc_dict

	def add_custom_context_and_script(self, context):
		"""Update context from module if standard and append script"""
		if self.is_standard:
			web_form_module = get_web_form_module(self)
			new_context = web_form_module.get_context(context)

			if new_context:
				context.update(new_context)

			js_path = os.path.join(os.path.dirname(web_form_module.__file__), scrub(self.name) + ".js")
			if os.path.exists(js_path):
				script = frappe.render_template(open(js_path).read(), context)

				for path in get_code_files_via_hooks(
					"webform_include_js", context.doc_type
				) + get_code_files_via_hooks("webform_include_js", "*"):
					custom_js = frappe.render_template(open(path).read(), context)
					script = "\n\n".join([script, custom_js])

				context.script = script

			css_path = os.path.join(os.path.dirname(web_form_module.__file__), scrub(self.name) + ".css")
			if os.path.exists(css_path):
				style = open(css_path).read()

				for path in get_code_files_via_hooks("webform_include_css", context.doc_type):
					custom_css = open(path).read()
					style = "\n\n".join([style, custom_css])

				context.style = style

	def get_parents(self, context):
		parents = None

		if context.is_list and not context.parents:
			parents = [{"title": _("My Account"), "name": "me"}]
		elif context.parents:
			parents = context.parents

		return parents

	def validate_submission(self, doc, uploaded_fields=None):
		"""Check the submitted values against the rules set on the Web Form itself.

		`reqd` and Data `options` on a Web Form Field row belong to the Web Form, not
		to the target DocType, so `doc.insert()` never looks at them. Without this the
		browser is the only thing enforcing them, which anyone can walk past by posting
		straight to `accept` -- guests included, since the endpoint allows them.
		"""
		if self.created_new_doctype:
			self.validate_fields_on_doctype(doc.meta)

		if not self.allow_incomplete:
			self.validate_mandatory(doc, uploaded_fields)

		self.validate_data_field_options(doc)
		self.validate_user_permitted_links(doc)

	def validate_fields_on_doctype(self, meta):
		"""A field deleted from Desk comes back on the next Web Form save. Until then, its
		answers would be dropped without an error."""
		from frappe.model import display_fieldtypes

		missing = [
			escape_html(d.label or d.fieldname)
			for d in self.web_form_fields
			if d.fieldname
			and d.fieldtype not in (*display_fieldtypes, *LAYOUT_FIELDTYPES)
			and not meta.has_field(d.fieldname)
		]
		if missing:
			frappe.throw(_("Following fields are missing:") + "<br>" + "<br>".join(missing))

	def validate_user_permitted_links(self, doc):
		meta = frappe.get_meta(self.doc_type)

		for field in self.web_form_fields:
			if not field.apply_user_permissions:
				continue

			if field.fieldtype == "Link":
				df = meta.get_field(field.fieldname)
				self.check_permitted_link(
					field.options, field.fieldname, df and df.ignore_user_permissions, [doc]
				)

			elif field.fieldtype in ("Table", "Table MultiSelect"):
				rows = doc.get(field.fieldname) or []
				for df in frappe.get_meta(field.options).get_link_fields():
					self.check_permitted_link(df.options, df.fieldname, df.ignore_user_permissions, rows)

	def check_permitted_link(self, link_doctype, fieldname, ignore_user_permissions, rows):
		if ignore_user_permissions or not (allowed := set(get_permitted_link_values(self, link_doctype))):
			return

		for row in rows:
			value = row.get(fieldname)
			if value and value not in allowed:
				frappe.throw(
					_("You are not allowed to select {0} {1}").format(_(link_doctype), frappe.bold(value)),
					frappe.PermissionError,
					title=_("Not Permitted"),
				)

	def validate_mandatory(self, doc, uploaded_fields=None):
		"""Validate mandatory web form fields.

		`uploaded_fields` are attach fields whose file is still being written, so the
		document does not carry their value yet.
		"""
		uploaded_fields = uploaded_fields or set()
		missing = [
			f
			for f in self.web_form_fields
			if f.reqd and f.fieldname not in uploaded_fields and doc.get(f.fieldname) in (None, [], "")
		]
		if missing:
			frappe.throw(
				_("Mandatory Information missing:")
				+ "<br><br>"
				+ "<br>".join(f"{d.label} ({d.fieldtype})" for d in missing)
			)

	def validate_data_field_options(self, doc):
		"""Validate fields the Web Form types as a phone number, Email, Name or URL.

		A Web Form row can carry a type its DocType field does not: the `Phone`
		fieldtype, or `Data` with `options`. `Document._validate_data_fields` reads the
		DocType's own meta, so it never sees either, and nothing checks these values
		unless we do it here.

		Types the DocType field already carries are left alone, so the document reports
		them itself and the message stays the same. The two spellings of a phone number
		get the check their DocType counterpart would get, not one merged check.
		"""
		from frappe.utils import (
			has_unsafe_url_scheme,
			split_emails,
			validate_email_address,
			validate_name,
			validate_phone_number,
			validate_phone_number_with_country_code,
			validate_url,
		)

		meta = frappe.get_meta(self.doc_type)

		for field in self.web_form_fields:
			value = doc.get(field.fieldname)
			if not value:
				continue

			df = meta.get_field(field.fieldname)

			if field.fieldtype == "Phone":
				if not (df and df.fieldtype == "Phone"):
					validate_phone_number_with_country_code(value, field.fieldname, _(field.label))
				continue

			if field.fieldtype != "Data" or not field.options:
				continue

			if df and df.fieldtype == "Data" and df.options == field.options:
				continue

			if field.options == "Email":
				for email_address in split_emails(value):
					validate_email_address(email_address, throw=True)

			elif field.options == "Name":
				validate_name(value, throw=True)

			elif field.options == "Phone":
				validate_phone_number(value, throw=True)

			elif field.options == "URL":
				validate_url(value, throw=True)
				if has_unsafe_url_scheme(value):
					frappe.throw(
						_("'{0}' is not a valid URL").format(frappe.bold(value)), title=_("Invalid URL")
					)

	def has_web_form_permission(self, doctype, name, ptype="read"):
		if frappe.session.user == "Guest":
			return False

		if self.apply_document_permissions:
			return frappe.get_lazy_doc(doctype, name).has_permission(permtype=ptype)

		# owner matches
		elif frappe.db.get_value(doctype, name, "owner") == frappe.session.user:
			return True

		elif frappe.has_website_permission(name, ptype=ptype, doctype=doctype):
			return True

		elif check_webform_perm(doctype, name):
			return True

		else:
			return False

	def get_webform_attachments(self, context):
		"""
		Returns permitted attachments for the webform.
		NOTE: At this point, `self.login_required` is True.
		"""
		from frappe.core.doctype.file.file import has_permission as has_file_permission

		def _add_attachment(attachment):
			"""Add attachment to the list."""
			return {
				"file_name": attachment.file_name,
				"file_url": attachment.file_url,
				"file_size": attachment.file_size,
			}

		attachments = frappe.get_all(
			"File",
			filters={
				"attached_to_name": context.reference_name,
				"attached_to_doctype": context.reference_doctype,
			},
			fields=[
				"is_private",
				"file_name",
				"file_url",
				"file_size",
				"owner",
				"attached_to_doctype",
				"attached_to_name",
			],
		)

		permitted_attachments = []
		for attachment in attachments:
			if not attachment.is_private:
				# Public attachments are always permitted
				permitted_attachments.append(_add_attachment(attachment))
				continue

			# Attachment is private. Check for file permission
			if has_file_permission(attachment, "read"):
				permitted_attachments.append(_add_attachment(attachment))

		return permitted_attachments


def process_link_field(
	field,
	web_form_name,
	web_form_request_key=None,
	docname=None,
	allow_read_on_all_link_options=False,
	apply_user_permissions=False,
):
	link_filters = field.get("link_filters")
	ignore_user_permissions = field.get("ignore_user_permissions")
	if field.get("doctype") == "Web Form Field":
		web_form_doctype = frappe.get_cached_doc("Web Form", web_form_name).doc_type
		docfield = frappe.get_meta(web_form_doctype).get_field(field.fieldname)
		link_filters = docfield.link_filters if docfield else None
		ignore_user_permissions = docfield.ignore_user_permissions if docfield else None

	field.fieldtype = "Autocomplete"
	field.options = get_link_options(
		web_form_name,
		field.options,
		allow_read_on_all_link_options,
		web_form_request_key=web_form_request_key,
		docname=docname,
		link_filters=link_filters,
		apply_user_permissions=apply_user_permissions,
		ignore_user_permissions=ignore_user_permissions,
	)
	return field


def get_web_form_module(doc):
	if doc.is_standard:
		return get_doc_module(doc.module, doc.doctype, doc.name)


def to_ascii(text):
	return unicodedata.normalize("NFKD", cstr(text)).encode("ascii", "ignore").decode()


def scrub_fieldname(text):
	fieldname = re.sub(r"[^a-z0-9]+", "_", to_ascii(text).lower()).strip("_")
	if fieldname[:1].isdigit():
		fieldname = f"field_{fieldname}"
	return fieldname[: frappe.db.MAX_COLUMN_LENGTH - 1].rstrip("_")


def field_signature(df):
	return tuple(df.get(key) or None for key in ("fieldname", "reqd", *SYNCED_PROPERTIES))


def get_break_positions(fields, form_rows):
	"""For each field, its type, label and the next form field, which identify a break."""
	positions, following = [], None
	for df in reversed(fields):
		positions.append((df.get("fieldtype"), df.get("label") or None, following))
		if df.get("fieldtype") not in DOCTYPE_BREAK_FIELDTYPES and df.get("fieldname") in form_rows:
			following = df.get("fieldname")
	return positions[::-1]


@frappe.whitelist(methods=["POST", "PUT"], allow_guest=True)
@rate_limit(key="web_form", limit=10, seconds=60)
def accept(web_form: str, data: str | dict, web_form_request_key: str | None = None):
	"""Save the web form"""
	data = frappe._dict(frappe.parse_json(data))

	files = []
	files_to_delete = []

	web_form = frappe.get_lazy_doc("Web Form", web_form)
	web_form.raise_if_unpublished()
	doctype = web_form.doc_type
	user = frappe.session.user
	web_form_request = web_form.get_web_form_request(
		web_form_request_key,
		docname=data.name,
		for_update=True,
		allow_used=bool(data.name) or bool(web_form.allow_multiple),
	)

	if web_form.login_required and frappe.session.user == "Guest":
		frappe.throw(_("You must login to use this form"))

	if web_form.anonymous and frappe.session.user != "Guest":
		frappe.session.user = "Guest"

	if data.name and not web_form.allow_edit:
		frappe.throw(_("You are not allowed to update this Web Form Document"))

	frappe.flags.in_web_form = True
	meta = frappe.get_meta(doctype)

	if data.name:
		# update
		doc = frappe.get_doc(doctype, data.name)
	else:
		# insert
		if (
			web_form.login_required
			and not web_form.anonymous
			and not web_form.allow_multiple
			and not web_form_request
			and web_form.get_user_response()
		):
			frappe.throw(_("You have already submitted a response to this form"))
		doc = frappe.new_doc(doctype)

	doc.flags.uploaded_by = user

	# Set ignore_mandatory flag if allow_incomplete is enabled
	if web_form.allow_incomplete:
		doc.flags.ignore_mandatory = True

	# set values
	for field in web_form.web_form_fields:
		fieldname = field.fieldname
		df = meta.get_field(fieldname)
		value = data.get(fieldname, "")

		if df and df.fieldtype in ("Attach", "Attach Image"):
			if value and "data:" in value and "base64" in value:
				files.append((fieldname, value))
				if not doc.name:
					doc.set(fieldname, "")
				continue

			elif not value and doc.get(fieldname):
				files_to_delete.append(doc.get(fieldname))

		doc.set(fieldname, value)

	if web_form_request:
		for fieldname, value in web_form_request.get_doc_values().items():
			if meta.has_field(fieldname):
				doc.set(fieldname, value)

	web_form.validate_submission(doc, uploaded_fields={fieldname for fieldname, _ in files})

	if doc.name:
		if web_form_request:
			# Access was granted by the request key (often as Guest), not by
			# Role Permissions on the target DocType. allow_edit is enforced
			# above when data.name is set.
			doc.save(ignore_permissions=True)
			if not web_form_request.first_used_on:
				web_form_request.first_used_on = now_datetime()
				web_form_request.save(ignore_permissions=True)
		elif web_form.has_web_form_permission(doctype, doc.name, "write"):
			# has_web_form_permission uses web-form rules (owner, website
			# permission, hooks) that are separate from Role Permissions.
			doc.save(ignore_permissions=True)
		else:
			# Standard DocType write permission applies.
			doc.save()

	else:
		# insert
		ignore_mandatory = True if (files or web_form.allow_incomplete) else False

		# login_required, key_required + valid web_form_request (for_update),
		# and allow_edit (updates) are enforced above; open forms allow Guest create.
		doc.insert(ignore_permissions=True, ignore_mandatory=ignore_mandatory)
		if web_form_request:
			web_form_request.append("references", {"link_doctype": doctype, "link_name": doc.name})
			if not web_form_request.first_used_on:
				web_form_request.first_used_on = now_datetime()
			# Request key validated above; Guest holders cannot save Web Form Request otherwise.
			web_form_request.save(ignore_permissions=True)

	# add files
	if files:
		for f in files:
			fieldname, filedata = f

			# remove earlier attached file (if exists)
			if doc.get(fieldname):
				remove_file_by_url(doc.get(fieldname), doctype=doctype, name=doc.name)

			# save new file
			filename, dataurl = filedata.split(",", 1)
			_file = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": filename,
					"attached_to_doctype": doctype,
					"attached_to_name": doc.name,
					"content": dataurl,
					"decode": True,
				}
			)
			_file.save()

			# update values
			doc.set(fieldname, _file.file_url)

		# Persist attachment field URLs on a document already authorized above.
		doc.save(ignore_permissions=True)

	if files_to_delete:
		for f in files_to_delete:
			if f:
				remove_file_by_url(f, doctype=doctype, name=doc.name)

	if web_form.anonymous and frappe.session.user == "Guest" and user:
		frappe.session.user = user

	frappe.flags.web_form_doc = doc
	return doc.copy_with_fieldlevel_read_permissions()


@frappe.whitelist(methods=["POST", "DELETE"], allow_guest=True)
@rate_limit(key="web_form_name", limit=999, seconds=60)
def delete(web_form_name: str, docname: str | int, web_form_request_key: str | None = None):
	web_form: WebForm = frappe.get_lazy_doc("Web Form", web_form_name)
	web_form.raise_if_unpublished()
	web_form_request: "WebFormRequest | None" = web_form.get_web_form_request(
		web_form_request_key,
		docname=docname,
		for_update=True,
		allow_used=True,
	)

	if (
		not web_form.allow_delete
		or (frappe.session.user == "Guest" and web_form.login_required)
		or (frappe.session.user == "Guest" and not web_form_request)
	):
		frappe.throw(_("Not Allowed"), frappe.PermissionError)

	owner = frappe.db.get_value(web_form.doc_type, docname, "owner")
	if web_form_request or frappe.session.user == owner:
		if web_form_request:
			# Drop the matching reference row before deleting the bound document
			# so Frappe's link-integrity check doesn't block the cascade. If
			# delete_doc fails, the framework rolls back the transaction.
			web_form_request.remove(web_form_request.find_reference(docname))
			if not web_form_request.first_used_on:
				web_form_request.first_used_on = now_datetime()
			# Key binding to docname verified above; update references before cascade delete.
			web_form_request.save(ignore_permissions=True)

		# allow_delete, guest/login/key gating, and owner or key binding checked above.
		frappe.delete_doc(web_form.doc_type, docname, ignore_permissions=True)
	else:
		frappe.throw(_("Not Allowed"), frappe.PermissionError)


@frappe.whitelist(methods=["POST", "DELETE"])
@rate_limit(key="web_form_name", limit=999, seconds=60)
def delete_multiple(web_form_name: str, docnames: str | list):
	web_form = frappe.get_lazy_doc("Web Form", web_form_name)
	web_form.raise_if_unpublished()

	docnames = frappe.parse_json(docnames)

	allowed_docnames = []
	restricted_docnames = []

	for docname in docnames:
		assert isinstance(docname, str | int)

		owner = frappe.db.get_value(web_form.doc_type, docname, "owner")
		if frappe.session.user == owner and web_form.allow_delete:
			allowed_docnames.append(docname)
		else:
			restricted_docnames.append(docname)

	for docname in allowed_docnames:
		# Only owner-owned docnames with allow_delete enabled reach this loop.
		frappe.delete_doc(web_form.doc_type, docname, ignore_permissions=True)

	if restricted_docnames:
		raise frappe.PermissionError(
			"You do not have permisssion to delete " + ", ".join(restricted_docnames)
		)


def check_webform_perm(doctype, name):
	doc = frappe.get_lazy_doc(doctype, name)
	if hasattr(doc, "has_webform_permission"):
		if doc.has_webform_permission():
			return True


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"], rate_limit=None)  # nosemgrep: guest-whitelisted-method  # fmt: skip
@frappe.read_only()
def get_web_form_filters(web_form_name: str):
	web_form = frappe.get_doc("Web Form", web_form_name)
	web_form.raise_if_unpublished()
	return [field for field in web_form.web_form_fields if field.show_in_filter]


@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method
@rate_limit(key="web_form", limit=10, seconds=60)
@frappe.read_only()
def get_web_form_list(
	web_form: str,
	web_form_request_key: str,
	limit_start: int = 0,
	limit: int = 20,
	**kwargs,
) -> list[dict]:
	"""Return documents bound to a Web Form Request key for the list view.

	The key authorises read access to exactly the documents recorded in its
	``references`` child table — no more, no less.
	"""
	web_form_doc: WebForm = frappe.get_lazy_doc("Web Form", web_form)
	web_form_doc.raise_if_unpublished()
	if web_form_doc.login_required and frappe.session.user == "Guest":
		frappe.throw(_("You must login to use this form"), frappe.PermissionError)

	if not web_form_doc.show_list:
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	web_form_request: "WebFormRequest | None" = web_form_doc.get_web_form_request(
		web_form_request_key,
		allow_used=True,
	)
	if not web_form_request:
		frappe.throw(_("Invalid Web Form Request"), frappe.PermissionError)

	reference_names = [row.link_name for row in web_form_request.references]
	if not reference_names:
		return []

	meta = frappe.get_meta(web_form_doc.doc_type)
	filters = {}
	for fieldname, raw_value in kwargs.items():
		if not meta.has_field(fieldname):
			continue
		try:
			filters[fieldname] = json.loads(raw_value)
		except (TypeError, ValueError):
			filters[fieldname] = raw_value

	filters["name"] = ["in", reference_names]

	fields = get_web_form_list_fields(web_form_doc, web_form_request_key)

	return frappe.get_list(
		web_form_doc.doc_type,
		fields=fields,
		filters=filters,
		limit_start=cint(limit_start),
		limit_page_length=min(cint(limit), 100),
		# Valid key + show_list verified above; filters restrict to request references.
		ignore_permissions=True,
		order_by="creation desc",
		distinct=True,
	)


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(key="web_form_name", limit=30, seconds=60)
@frappe.read_only()
def get_form_data(
	doctype: str,
	docname: str | None = None,
	web_form_name: str | None = None,
	web_form_request_key: str | None = None,
):
	web_form = frappe.get_doc("Web Form", web_form_name)
	web_form.raise_if_unpublished()

	if doctype != web_form.doc_type:
		frappe.throw(_("Not Permitted"), frappe.PermissionError)

	if web_form.login_required and frappe.session.user == "Guest":
		frappe.throw(_("Not Permitted"), frappe.PermissionError)

	if getattr(web_form, "key_required", False):
		web_form.get_web_form_request(
			web_form_request_key,
			docname=docname,
			allow_used=True,
		)

	out = frappe._dict()
	out.web_form = web_form

	if frappe.session.user != "Guest" and not docname and not web_form.allow_multiple:
		docname = frappe.db.get_value(doctype, {"owner": frappe.session.user}, "name")

	if docname:
		if not frappe.db.exists(doctype, docname) or not web_form.has_web_form_permission(
			doctype, docname, ptype="read"
		):
			frappe.throw(_("Not permitted"), frappe.PermissionError)

		out.doc = frappe.get_doc(doctype, docname).copy_with_fieldlevel_read_permissions()

	# For Table fields, server-side processing for meta
	for field in out.web_form.web_form_fields:
		if field.fieldtype == "Table":
			field.fields = get_in_list_view_fields(
				field.options,
				web_form_name,
				web_form_request_key,
				docname,
				allow_read_on_all_link_options=field.allow_read_on_all_link_options,
				apply_user_permissions=field.apply_user_permissions,
			)
			out.update({field.fieldname: field.fields})

		if field.fieldtype == "Table MultiSelect":
			field.fields = get_table_multiselect_fields(
				field.options,
				web_form_name,
				web_form_request_key,
				docname,
				field.allow_read_on_all_link_options,
				apply_user_permissions=field.apply_user_permissions,
			)

		if field.fieldtype == "Link":
			process_link_field(
				field,
				web_form_name,
				web_form_request_key,
				docname,
				allow_read_on_all_link_options=field.allow_read_on_all_link_options,
				apply_user_permissions=field.apply_user_permissions,
			)

	return out


def get_web_form_list_fields(web_form_doc: "WebForm", web_form_request_key: str | None = None) -> list[str]:
	if web_form_doc.list_columns:
		fields = [col.fieldname for col in web_form_doc.list_columns]
	else:
		fields = [
			col["fieldname"]
			for col in get_in_list_view_fields(web_form_doc.doc_type, web_form_doc.name, web_form_request_key)
		]

	if "name" not in fields:
		fields.insert(0, "name")

	return fields


def get_in_list_view_fields(
	doctype,
	web_form_name=None,
	web_form_request_key=None,
	docname=None,
	allow_read_on_all_link_options=False,
	apply_user_permissions=False,
):
	meta = frappe.get_meta(doctype)
	fields = []

	if meta.title_field:
		fields.append(meta.title_field)
	else:
		fields.append("name")

	if meta.has_field("status"):
		fields.append("status")

	fields += [df.fieldname for df in meta.fields if df.in_list_view and df.fieldname not in fields]

	def get_field_df(fieldname):
		if fieldname == "name":
			# these dfs also back the editable Table child-row grids, where name is not user-settable
			return {"label": "Name", "fieldname": "name", "fieldtype": "Data", "hidden": 1}

		df = meta.get_field(fieldname).as_dict()
		if df.get("options") and df.get("fieldtype") == "Link":
			process_link_field(
				df,
				web_form_name,
				web_form_request_key,
				docname,
				allow_read_on_all_link_options=allow_read_on_all_link_options,
				apply_user_permissions=apply_user_permissions,
			)
		return df

	return [get_field_df(f) for f in fields]


def get_table_multiselect_fields(
	child_doctype,
	web_form_name=None,
	web_form_request_key=None,
	docname=None,
	allow_read_on_all=False,
	apply_user_permissions=False,
):
	"""Not get_in_list_view_fields(): it drops non-list-view fields and turns Link into
	Autocomplete, but the control needs the raw Link.
	"""
	try:
		meta = frappe.get_meta(child_doctype)
	except frappe.DoesNotExistError:
		# a stale field whose child table was deleted must not take the whole form down
		return []

	link_field = next((df for df in meta.fields if df.fieldtype == "Link"), None)
	if not link_field:
		return []

	df = link_field.as_dict()
	if web_form_name:
		df.link_options = get_link_options(
			web_form_name,
			df.options,
			allow_read_on_all,
			web_form_request_key,
			docname,
			apply_user_permissions=apply_user_permissions,
			ignore_user_permissions=df.ignore_user_permissions,
		)
	return [df]


def is_guest_key_web_form(web_form):
	return cint(web_form.key_required) and not cint(web_form.login_required)


def ensure_guest_key_link_doctype_allowed(web_form, link_doctype):
	if not is_guest_key_web_form(web_form):
		return

	if not frappe.has_permission(link_doctype, "read", user="Guest"):
		frappe.throw(
			_("You don't have permission to access the {0} DocType.").format(link_doctype),
			frappe.PermissionError,
		)


def has_link_option(fields, doctype):
	for f in fields:
		if f.options == doctype:
			return True
		if f.fieldtype in ("Table", "Table MultiSelect") and f.options:
			child_doctype = f.options
			if not isinstance(child_doctype, str) or not child_doctype.strip():
				continue
			try:
				child_table_fields = frappe.get_meta(child_doctype).fields
			except Exception:
				continue
			for child_field in child_table_fields:
				if getattr(child_field, "options", None) == doctype:
					return True
	return False


def get_link_options(
	web_form_name,
	doctype,
	allow_read_on_all_link_options=False,
	web_form_request_key=None,
	docname=None,
	link_filters=None,
	apply_user_permissions=False,
	ignore_user_permissions=False,
):
	web_form: WebForm = frappe.get_cached_doc("Web Form", web_form_name)

	if web_form.login_required and frappe.session.user == "Guest":
		frappe.throw(_("You must be logged in to use this form."), frappe.PermissionError)
	if getattr(web_form, "key_required", False):
		get_web_form_request(
			web_form.name,
			web_form_request_key,
			required=True,
			allow_used=True,
		)

	ensure_guest_key_link_doctype_allowed(web_form, doctype)

	if not web_form.published or not has_link_option(web_form.web_form_fields, doctype):
		frappe.throw(
			_("You don't have permission to access the {0} DocType.").format(doctype),
			frappe.PermissionError,
		)

	# a web form field can link a different doctype than the docfield whose filters it inherits
	filters = [
		link_filter
		for link_filter in json.loads(link_filters or "[]")
		if link_filter[0] == doctype and not frappe.cstr(link_filter[3]).startswith("eval:")
	]
	if web_form.login_required and not allow_read_on_all_link_options:
		filters.append(["owner", "=", frappe.session.user])
	if (
		apply_user_permissions
		and not ignore_user_permissions
		and (allowed_docs := get_permitted_link_values(web_form, doctype))
	):
		filters.append(["name", "in", allowed_docs])

	fields = ["name as value"]

	meta = frappe.get_meta(doctype)
	show_title_field = meta.title_field and meta.show_title_field_in_link

	if show_title_field:
		fields.append(f"{meta.title_field} as label")

	link_options = frappe.get_all(doctype, filters=filters, fields=fields)

	# the portal matches with `value.toLowerCase()`, which throws on an autoincrement name or
	# a numeric title field. cstr, not str, so a missing title stays ""
	for row in link_options:
		row.value = cstr(row.value)
		if show_title_field:
			row.label = cstr(row.label)

	if show_title_field:
		if meta.translated_doctype:
			# Translate the labels if "Translate Link Fields" is enabled
			link_options = [{"value": row.value, "label": _(row.label)} for row in link_options]

		return json.dumps(link_options, default=str)
	else:
		if meta.translated_doctype:
			# Add `label` as the translated name if "Translate Link Fields" is enabled
			return [{"value": row.value, "label": _(row.value)} for row in link_options]

		# Use the actual names as options without labels
		return "\n".join([doc.value for doc in link_options])


def get_permitted_link_values(web_form, link_doctype):
	"""Names of `link_doctype` the session user's User Permissions allow on this web form.

	Empty when none apply, which means no restriction."""
	return get_allowed_docs_for_doctype(
		get_user_permissions(frappe.session.user).get(link_doctype, []), web_form.doc_type
	)


@redis_cache(ttl=60 * 60)
def get_published_web_forms() -> list[dict]:
	return frappe.get_all(
		"Web Form",
		["name", "title", "route", "modified", "module", "doc_type", "key_required", "allow_edit"],
		{"published": 1},
	)
