# Copyright (c) 2017, Frappe Technologies and contributors
# License: MIT. See LICENSE

import re
from datetime import datetime, timedelta

import frappe
import frappe.utils
from frappe import _
from frappe.custom.doctype.property_setter.property_setter import delete_property_setter
from frappe.model.document import Document
from frappe.printing.layout import iter_fields, iter_nodes, iter_zones
from frappe.utils import create_batch
from frappe.utils.jinja import validate_template

#: The fields the builder may hold in `draft_data`. Everything the builder can edit
#: belongs here — a field left out stays live, so a margin would apply instantly
#: while the layout waited for Save & Apply.
BUILDER_DRAFT_FIELDS = (
	"format_data",
	"font",
	"font_size",
	"page_number",
	"show_label_colon",
	"margin_top",
	"margin_bottom",
	"margin_left",
	"margin_right",
	"label_color",
	"value_color",
	"css",
	# written once when a classic format is converted on open
	"classic_format_data",
	"print_format_builder",
	"print_format_builder_beta",
	"pdf_generator",
	"pdf_standard",
	"roles",
)


class PrintFormat(Document):
	_DOCTYPE_NAME = "Print Format"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.core.doctype.has_role.has_role import HasRole
		from frappe.printing.doctype.print_format_copy.print_format_copy import PrintFormatCopy
		from frappe.types import DF

		absolute_value: DF.Check
		align_labels_right: DF.Check
		classic_format_data: DF.Code | None
		converted_from: DF.Data | None
		copies: DF.Table[PrintFormatCopy]
		css: DF.Code | None
		custom_format: DF.Check
		default_print_language: DF.Link | None
		disabled: DF.Check
		doc_type: DF.Link | None
		draft_data: DF.Code | None
		font: DF.Data | None
		font_size: DF.Int
		format_data: DF.Code | None
		html: DF.Code | None
		label_color: DF.Color | None
		line_breaks: DF.Check
		margin_bottom: DF.Float
		margin_left: DF.Float
		margin_right: DF.Float
		margin_top: DF.Float
		module: DF.Link | None
		page_number: DF.Literal[
			"Hide", "Top Left", "Top Center", "Top Right", "Bottom Left", "Bottom Center", "Bottom Right"
		]
		paper_height: DF.Float
		paper_size: DF.Literal[
			"", "A4", "A5", "A3", "Letter", "Legal", "Receipt 80 mm", "Receipt 58 mm", "Custom"
		]
		paper_width: DF.Float
		pdf_generator: DF.Literal["chrome", "PlutoPrint", "Typst"]
		pdf_standard: DF.Literal["", "PDF/A-2b", "PDF/A-3b"]
		print_format_builder: DF.Check
		print_format_builder_beta: DF.Check
		print_format_for: DF.Literal["DocType", "Report"]
		print_format_type: DF.Literal["Jinja", "JS"]
		published_by: DF.Link | None
		published_on: DF.Datetime | None
		raw_commands: DF.Code | None
		raw_printing: DF.Check
		report: DF.Link | None
		roles: DF.TableMultiSelect[HasRole]
		save_pdf_on_submit: DF.Check
		show_label_colon: DF.Check
		show_section_headings: DF.Check
		standard: DF.Literal["No", "Yes"]
		value_color: DF.Color | None
	# end: auto-generated types

	def onload(self):
		templates = frappe.get_all(
			"Print Format Field Template",
			fields=["template", "field", "name"],
			or_filters=[
				["document_type", "=", self.doc_type],
				["document_type", "is", "not set"],
			],
			order_by="document_type desc",
		)
		self.set_onload("print_templates", templates)

		from frappe.printing.doctype.print_format.classic_converter import renders_from_file

		self.set_onload("renders_from_file", renders_from_file(self))

	def before_save(self):
		if self.print_format_for == "Report":
			self.custom_format = 1

		# standard formats render from their app's .html template and Print Designer
		# formats from their own renderer — the beta renderer can read neither
		if (
			self.is_new()
			and not self.custom_format
			and self.standard != "Yes"
			and not self.get("print_designer")
		):
			self.print_format_builder_beta = 1

		self.published_on = self.modified
		self.published_by = self.modified_by

	def get_html(self, docname, letterhead=None):
		from frappe.utils.print_format_generator import get_html

		return get_html(self.doc_type, docname, self.name, letterhead)

	def download_pdf(self, docname, letterhead=None):
		from frappe.utils.print_format_generator import download_pdf

		return download_pdf(self.doc_type, docname, self.name, letterhead)

	def validate(self):
		from frappe.utils.print_utils import get_pdf_generators, resolve_pdf_generator

		if (
			self.standard == "Yes"
			and not frappe.local.conf.get("developer_mode")
			and not frappe.flags.in_migrate
			and not frappe.flags.in_install
			and not frappe.in_test
		):
			self.validate_standard_format_changes()
		else:
			known = get_pdf_generators()
			if not self.pdf_generator:
				generator = resolve_pdf_generator(self)
				if generator in known:
					self.pdf_generator = generator
			elif self.pdf_generator not in known:
				self.pdf_generator = "chrome"

		# old_doc_type is required for clearing item cache
		self.old_doc_type = frappe.db.get_value("Print Format", self.name, "doc_type")

		if not self.module:
			doc_type = "DocType" if self.print_format_for == "DocType" else "Report"
			document_name = self.doc_type if self.print_format_for == "DocType" else self.report
			self.module = frappe.db.get_value(doc_type, document_name, "module")

		if self.html and self.print_format_type != "JS":
			validate_template(self.html)

		self.validate_paper_size()
		self.validate_copies()

		if self.custom_format and self.raw_printing and not self.raw_commands:
			frappe.throw(_("{0} are required").format(frappe.bold(_("Raw Commands"))), frappe.MandatoryError)

		if self.custom_format and not self.html and not self.raw_printing:
			frappe.throw(_("{0} is required").format(frappe.bold(_("HTML"))), frappe.MandatoryError)

		if self.print_format_for == "DocType" and not self.doc_type:
			frappe.throw(_("{0} is required").format(frappe.bold(_("DocType"))), frappe.MandatoryError)

		if self.print_format_for == "Report" and not self.report:
			frappe.throw(_("{0} is required").format(frappe.bold(_("Report"))), frappe.MandatoryError)

		self.validate_colors()
		self.validate_conditions()
		if self.has_value_changed("format_data"):
			self.validate_templates()
		self.validate_typst_renderer()
		self.validate_plutoprint_renderer()
		self.validate_save_pdf_on_submit()

	def validate_save_pdf_on_submit(self):
		if not self.get("save_pdf_on_submit") or self.disabled:
			return

		label = frappe.bold(self.meta.get_translated_label("save_pdf_on_submit"))
		if self.print_format_for == "Report" or self.raw_printing or self.print_format_type == "JS":
			message = _("Clear {0}. Report, raw printing and JS formats have no PDF to save.").format(label)
		elif (meta := frappe.get_meta(self.doc_type)) and (not meta.is_submittable or meta.is_virtual):
			message = _(
				"Clear {0}. Only documents that can be submitted and are not virtual save a PDF."
			).format(label)
		elif self.roles:
			message = _(
				"Clear {0} or remove the roles. Anyone who can read the document could open the saved PDF."
			).format(label)
		else:
			return
		frappe.throw(message, title=_("PDF cannot be saved on submit"))

	def validate_standard_format_changes(self):
		from frappe.modules.import_file import ignore_values

		def app_values(doc):
			values = doc.as_dict(
				no_default_fields=True,
				convert_dates_to_str=True,
				no_child_table_fields=True,
				no_private_properties=True,
			)
			for fieldname in ignore_values.get(self.doctype, ()):
				values.pop(fieldname, None)
			return values

		before = self.get_doc_before_save()
		if not before or app_values(self) != app_values(before):
			frappe.throw(_("Standard Print Format cannot be updated"))

		self.modified = frappe.utils.get_datetime(before.modified) + timedelta(microseconds=1)

	def validate_paper_size(self):
		if self.paper_size != "Custom" or self.print_format_builder_beta or self.raw_printing:
			return
		if frappe.utils.flt(self.paper_width) <= 0 or frappe.utils.flt(self.paper_height) <= 0:
			frappe.throw(
				_("Enter a Paper Width and Paper Height above 0 for a Custom paper size."),
				title=_("Invalid Paper Size"),
			)

	def validate_copies(self):
		if self.pdf_generator == "Typst" and self.pdf_standard and len(get_copy_labels(self)) > 1:
			throw_pdf_standard_with_copies()

	def validate_plutoprint_renderer(self):
		from frappe.utils.pdf_generator.pluto import plutoprint_blockers

		if self.pdf_generator != "PlutoPrint" or not (blockers := plutoprint_blockers(self)):
			return
		if self.is_new():
			self.pdf_generator = "chrome"
			frappe.msgprint(_("PDF Generator set to Chromium: {0}").format(", ".join(blockers)), alert=True)
			return
		frappe.throw(
			_("This format cannot use the PlutoPrint renderer: {0}").format(", ".join(blockers)),
			title=_("PlutoPrint renderer unavailable"),
		)

	def validate_typst_renderer(self):
		"""Refuse to save a Typst-flagged format that Typst cannot render — the
		blockers name exactly what to remove, at edit time instead of print time."""
		from frappe.utils.typst_emitter import has_typst_blocks, typst_blockers

		try:
			layout = frappe.parse_json(self.format_data) if self.format_data else {}
		except Exception:
			layout = {}
		if not isinstance(layout, dict):
			layout = {}

		if self.pdf_generator != "Typst":
			# the mirror gate: raw Typst markup can't render anywhere else
			if has_typst_blocks(layout):
				frappe.throw(
					_("This format uses a Typst block, so its PDF Renderer must be Typst."),
					title=_("Typst block requires the Typst renderer"),
				)
			return
		blockers = typst_blockers(self, layout)
		if blockers:
			frappe.throw(
				_("This format cannot use the Typst renderer: {0}").format(", ".join(blockers)),
				title=_("Typst renderer unavailable"),
			)
		self._validate_typst_block_markup(layout)

	def _validate_typst_block_markup(self, layout):
		"""Compile each raw Typst block on save so a typo fails here, with the
		block named, instead of breaking every print later."""
		from frappe.utils.jinja import get_jenv
		from frappe.utils.typst_emitter import (
			compile_typst_source,
			has_jinja,
			has_typst_blocks,
			render_typst_template,
		)

		if not has_typst_blocks(layout):
			return
		try:
			import typst
		except ImportError:
			return
		sample_doc = None
		sample_loaded = False
		for where, df in iter_nodes(layout):
			markup = (df.get("typst") or "").strip() if df.get("fieldtype") == "Typst" else ""
			if not markup:
				continue
			sources = [markup]
			if has_jinja(markup):
				if not sample_loaded:
					sample_doc = self._typst_sample_doc()
					sample_loaded = True
				try:
					if sample_doc is None:
						# no document to render against — check the template alone
						get_jenv().parse(markup)
						continue
					sources = [
						render_typst_template(markup, {"doc": sample_doc, "copy_label": label})
						for label in get_copy_labels(self) or [""]
					]
				except Exception as e:
					frappe.throw(
						_("The Typst block in {0} has a template error: {1}").format(where, str(e)[:300]),
						title=_("Invalid Typst markup"),
					)
			try:
				for source in sources:
					compile_typst_source(source)
			except Exception as e:
				frappe.throw(
					_("The Typst block in {0} does not compile: {1}").format(where, str(e)[:300]),
					title=_("Invalid Typst markup"),
				)

	def _typst_sample_doc(self):
		if not self.doc_type:
			return None
		if frappe.get_meta(self.doc_type).issingle:
			return frappe.get_doc(self.doc_type)
		name = frappe.db.get_value(self.doc_type, {}, "name", order_by="modified desc")
		return frappe.get_doc(self.doc_type, name) if name else None

	def validate_conditions(self):
		"""Reject a layout whose visibility conditions cannot compile.

		A condition that fails at render time is treated as "show", so a typo is
		invisible unless it is caught here."""
		try:
			layout = frappe.parse_json(self.format_data) if self.format_data else None
		except Exception:
			return
		if not isinstance(layout, dict):
			return

		for where, condition in _iter_conditions(layout):
			try:
				compile(condition, "<condition>", "eval")
			except SyntaxError as e:
				frappe.throw(
					_("{0} is not a valid condition: {1}").format(
						frappe.bold(frappe.utils.escape_html(where)), e.msg
					),
					title=_("Invalid Condition"),
				)

	def validate_templates(self):
		"""Refuse a layout whose Jinja cannot compile, since every print would fail."""
		from jinja2 import TemplateSyntaxError

		from frappe.utils.jinja import get_jenv

		try:
			layout = frappe.parse_json(self.format_data) if self.format_data else None
		except ValueError:
			return
		if not isinstance(layout, dict):
			return

		jenv = get_jenv()
		for where, template in _iter_templates(layout):
			try:
				jenv.from_string(template)
			except TemplateSyntaxError as e:
				frappe.throw(
					_("{0} has a mistake on line {1}: {2}").format(
						frappe.bold(frappe.utils.escape_html(where)),
						e.lineno,
						frappe.utils.escape_html(e.message),
					),
					title=_("Invalid Template"),
				)

	def validate_colors(self):
		for fieldname in ("label_color", "value_color"):
			value = self.get(fieldname)
			if value and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
				frappe.throw(
					_("{0} must be a hex color code like #1a5fb4").format(
						frappe.bold(self.meta.get_translated_label(fieldname))
					)
				)

	def on_update(self):
		if hasattr(self, "old_doc_type") and self.old_doc_type:
			frappe.clear_cache(doctype=self.old_doc_type)
		if self.doc_type:
			frappe.clear_cache(doctype=self.doc_type)

		before = self.get_doc_before_save()
		if self.get("save_pdf_on_submit") and (not before or before.get("save_pdf_on_submit")):
			self.end_stored_prints(keep_doctype=self.doc_type)
		else:
			self.end_stored_prints()

		self.export_doc()
		self.clear_default_print_format_if_disabled()

	def end_stored_prints(self, keep_doctype: str | None = None) -> None:
		# a site that is not migrated yet has no table
		if not frappe.db.table_exists("Stored Print"):
			return
		filters = {"print_format": self.name}
		if keep_doctype:
			filters["reference_doctype"] = ("!=", keep_doctype)
		names = frappe.get_all("Stored Print", filters, pluck="name")
		for batch in create_batch(names, 1000):
			frappe.db.set_value("Stored Print", {"name": ("in", batch)}, "print_format", "")

	def clear_default_print_format_if_disabled(self):
		"""If this format is disabled while set as its DocType's default, unset it as default."""
		if not (self.disabled and self.doc_type and self.clear_default_print_format()):
			return

		frappe.msgprint(
			_(
				"{0} was the default print format for {1}. Since it is now disabled, it has been removed as the default."
			).format(frappe.bold(self.name), frappe.bold(self.doc_type)),
			indicator="orange",
			alert=True,
		)

	def clear_default_print_format(self) -> bool:
		if frappe.get_meta(self.doc_type).default_print_format != self.name:
			return False

		clear_default_print_format(self.doc_type)
		return True

	def before_rename(self, old: str, new: str, merge: bool = False) -> None:
		if merge:
			self.end_stored_prints()

	def after_rename(self, old: str, new: str, *args, **kwargs):
		if self.doc_type:
			frappe.clear_cache(doctype=self.doc_type)

		frappe.db.set_value(
			"Property Setter",
			{
				"doctype_or_field": "DocType",
				"doc_type": self.doc_type,
				"property": "default_print_format",
				"value": old,
			},
			"value",
			new,
		)
		frappe.db.set_value(
			"Print Format", {"converted_from": old}, "converted_from", new, update_modified=False
		)

	def export_doc(self):
		from frappe.modules.utils import export_module_json

		return export_module_json(self, self.standard == "Yes", self.module, create_init=False)

	def on_trash(self):
		if self.doc_type:
			frappe.clear_cache(doctype=self.doc_type)
			if frappe.db.exists("DocType", self.doc_type):
				self.clear_default_print_format()
		self.end_stored_prints()


def _iter_conditions(layout):
	"""Yield (label, expression) for every condition in a beta layout."""
	for where, zone in iter_zones(layout):
		yield from _condition(zone, where, "visible_if")
		for df in iter_fields(zone):
			label = df.get("label") or df.get("fieldname") or _("Field")
			yield from _condition(df, label, "visible_if")
			yield from _condition(df, label, "row_condition")
			table_columns = df.get("table_columns")
			for col in table_columns if isinstance(table_columns, list) else []:
				if isinstance(col, dict):
					yield from _condition(col, col.get("label") or label, "column_condition")


def _iter_templates(layout):
	"""Yield (label, template) for the Jinja that a beta layout renders."""
	global_variables = layout.get("global_variables")
	if isinstance(global_variables, str):
		yield _("Global variables"), global_variables
	for where, df in iter_nodes(layout):
		template = None
		if df.get("fieldtype") == "HTML":
			template = df.get("html")
		elif df.get("fieldtype") == "Field Template" and df.get("field_template"):
			template = frappe.db.get_value(
				"Print Format Field Template", {"name": df["field_template"], "standard": 0}, "template"
			)
		if isinstance(template, str):
			label = df.get("label") or df.get("fieldname") or _("Field")
			yield _("{0} in {1}").format(label, where), template


def _condition(holder, label, key):
	"""Yield (label, expression) only when the value is actually an expression."""
	condition = holder.get(key)
	if isinstance(condition, str) and condition.strip():
		yield label, condition


COPIED_PRINT_OPTIONS = (
	"show_section_headings",
	"line_breaks",
	"align_labels_right",
	"show_label_colon",
	"margin_top",
	"margin_bottom",
	"margin_left",
	"margin_right",
	"font",
	"font_size",
	"label_color",
	"value_color",
	"page_number",
	"absolute_value",
	"css",
	"default_print_language",
)


@frappe.whitelist(methods=["POST"])
def create_custom_format(doctype: str, name: str | int, based_on: str = "Standard"):
	doc = frappe.new_doc("Print Format")
	doc.doc_type = doctype
	doc.name = name
	doc.print_format_builder_beta = 1
	from frappe.printing.doctype.print_format.classic_converter import (
		create_standard_copy_layout,
		renders_from_file,
	)

	source = None
	if based_on and based_on != "Standard":
		source = frappe.read_doc("Print Format", based_on)
		if renders_from_file(source):
			# "Based On" is fixed to the selected format in the print view, so a
			# refusal here would be a dead end
			frappe.msgprint(
				_("{0} is rendered from an HTML file, so this format starts from the standard layout").format(
					source.name
				),
				alert=True,
			)
			source = None
	if source:
		doc.format_data = source.format_data
		for fieldname in COPIED_PRINT_OPTIONS:
			doc.set(fieldname, source.get(fieldname))
		doc.set("copies", [{"label": label} for label in get_copy_labels(source)])
	else:
		# seed the layout so the format prints something before its first Save & Apply
		doc.format_data = frappe.as_json(create_standard_copy_layout(frappe.get_meta(doctype)))
	doc.insert()
	return doc


def _draft_payload(data: str | dict | None) -> dict:
	"""Keep only the fields the builder is allowed to hold in a draft."""
	data = frappe.parse_json(data) if data else {}
	if not isinstance(data, dict):
		frappe.throw(_("Draft data must be an object"))
	return {key: value for key, value in data.items() if key in BUILDER_DRAFT_FIELDS}


def _writable_format(name: str, modified: str | datetime):
	"""The format, refusing the write if the caller's copy is behind the database.

	`db_set` skips the timestamp check `save()` would run, so a second editor — or
	an autosave still in flight when Save & Apply lands — would otherwise overwrite
	a newer draft, or bring a discarded one back. `modified` is required for the
	same reason `client.save` sends one: a caller without it cannot be checked.
	"""
	doc = frappe.get_doc("Print Format", name)
	doc.check_permission("write")
	# lock the row for the rest of the transaction, so the check and the write that
	# follows it can't interleave with another request doing the same
	current = frappe.db.get_value("Print Format", name, "modified", for_update=True)
	if frappe.utils.cstr(current) != frappe.utils.cstr(modified):
		frappe.throw(
			_("{0} has changed since you opened it. Refresh to get the latest version.").format(
				frappe.bold(name)
			),
			frappe.TimestampMismatchError,
		)
	return doc


@frappe.whitelist(methods=["POST"])
def save_draft(name: str, data: str | dict, modified: str | datetime):
	"""Store the builder's in-progress changes without touching what prints."""
	doc = _writable_format(name, modified)
	payload = _draft_payload(data)
	_check_draft(doc, payload)
	doc.db_set("draft_data", frappe.as_json(payload))
	return doc.modified


#: What `edit_draft` may change besides the layout.
DRAFT_SETTINGS = tuple(
	field
	for field in BUILDER_DRAFT_FIELDS
	if field
	not in (
		"format_data",
		"classic_format_data",
		"print_format_builder",
		"print_format_builder_beta",
		"roles",
	)
)

UNBOUND_FIELDTYPES = frozenset(
	(
		"Barcode",
		"Divider",
		"Field Template",
		"HTML",
		"Image",
		"Linked Field",
		"Spacer",
		"Static Text",
		"Typst",
	)
)


@frappe.whitelist(methods=["POST"])
def edit_draft(name: str, edits: list | str):
	"""Change the draft in steps, for a caller that holds no copy of it. Each edit names a
	`path` such as `layout.sections.0.columns.1.fields.2.font_size` or `margin_top`, with a
	`value` to set, an `insert` to put before that place in a list, or `remove`. All of them
	apply or none. Answers with the layout's fields the DocType does not have."""
	edits = frappe.parse_json(edits)
	if not isinstance(edits, list) or not edits:
		frappe.throw(_("Edits must be a list"))
	doc = frappe.get_doc("Print Format", name)
	doc.check_permission("write")
	current = frappe.db.get_value("Print Format", name, "draft_data", for_update=True)
	draft = _draft_payload(current)
	layout = frappe.parse_json(draft.get("format_data") or doc.format_data)
	edited = {field: draft.get(field, doc.get(field)) for field in DRAFT_SETTINGS}
	edited["layout"] = _fill_layout(layout, doc.doc_type) if isinstance(layout, dict) else {}
	for edit in edits:
		_apply_edit(edited, edit)
	layout = edited.pop("layout")
	_check_layout(layout)
	payload = {**draft, **edited, "format_data": frappe.as_json(layout)}
	_check_draft(doc, payload)
	_check_settings(doc)
	doc.db_set("draft_data", frappe.as_json(payload))
	return {"changed": True, "unknown_fields": _unknown_fields(layout, doc.doc_type)}


def _fill_layout(layout: dict, doctype: str) -> dict:
	"""Add the empty zones and default table columns that the editor shows for a layout without them."""
	for zone in ("header", "footer"):
		layout[zone] = layout.get(zone) or {"columns": [{"label": "", "fields": []}]}
	for _where, zone in iter_zones(layout):
		for df in iter_fields(zone):
			if df.get("fieldtype") != "Table" or isinstance(df.get("table_columns"), list):
				continue
			field = frappe.get_meta(doctype).get_field(df.get("fieldname"))
			df["options"] = df.get("options") or (field and field.options)
			if df["options"]:
				df["table_columns"] = _default_table_columns(df["options"])
	return layout


def _default_table_columns(child_doctype: str) -> list[dict]:
	fields = [
		df
		for df in frappe.get_meta(child_doctype).fields
		if df.fieldtype not in ("Section Break", "Column Break") and not df.print_hide
	]
	fields = [df for df in fields if df.in_list_view] or fields
	columns, total = [], 0
	for df in fields:
		if total >= 100:
			break
		width = 20 if df.width else 10
		total += width
		columns.append(
			{
				"label": df.label,
				"fieldname": df.fieldname,
				"fieldtype": df.fieldtype,
				"options": df.options,
				"width": width,
			}
		)
	return columns


def _apply_edit(edited: dict, edit: dict):
	path = str(edit.get("path") or "") if isinstance(edit, dict) else ""
	*keys, last = path.split(".")
	target = edited
	for key in keys:
		if isinstance(target, list):
			target = target[int(key)] if key.isdigit() and int(key) < len(target) else None
		else:
			target = target.get(key)
		if not isinstance(target, dict | list):
			frappe.throw(_("{0} does not exist").format(path))
	if target is edited and last not in edited:
		frappe.throw(_("{0} can't be changed. Use one of: {1}").format(path, ", ".join(edited)))

	adds = "insert" in edit or edit.get("value") is not None
	if isinstance(target, list):
		if not last.isdigit() or int(last) >= len(target) + adds:
			frappe.throw(_("{0} does not exist").format(path))
		last = int(last)

	if "insert" in edit:
		if not isinstance(target, list):
			frappe.throw(_("{0} is not a place in a list, so nothing can go before it").format(path))
		target.insert(last, frappe.parse_json(edit["insert"]))
	elif edit.get("remove") or ("value" in edit and edit["value"] is None):
		if target is edited:
			frappe.throw(_("{0} can't be removed").format(path))
		if isinstance(target, list):
			del target[last]
		else:
			target.pop(last, None)
	elif "value" in edit:
		value = frappe.parse_json(edit["value"]) if path == "layout" else edit["value"]
		if isinstance(target, list) and last == len(target):
			target.append(value)
		else:
			target[last] = value
	else:
		frappe.throw(_("The edit of {0} needs value, insert or remove").format(path))


def _check_settings(doc):
	doc._validate_selects()
	for field in DRAFT_SETTINGS:
		df = doc.meta.get_field(field)
		if df.fieldtype not in ("Int", "Float") or not doc.get(field):
			continue
		try:
			float(doc.get(field))
		except (TypeError, ValueError):
			frappe.throw(_("{0} must be a number").format(_(df.label)))


def _check_layout(layout):
	if not isinstance(layout, dict) or not isinstance(layout.get("sections"), list):
		frappe.throw(_("layout.sections must be a list"))
	if not all(isinstance(section, dict) for section in layout["sections"]):
		frappe.throw(_("Every section must be an object, not text"))
	for _where, zone in iter_zones(layout):
		if not zone:
			continue
		if not isinstance(zone.get("columns"), list):
			frappe.throw(_("Every section needs a columns list"))
		for column in zone["columns"]:
			if not isinstance(column, dict) or not isinstance(column.get("fields"), list):
				frappe.throw(_("Every column needs a fields list"))
			for df in column["fields"]:
				if not isinstance(df, dict) or not df.get("fieldtype") or not df.get("fieldname"):
					frappe.throw(_("Every block needs a fieldtype and a fieldname"))


def _unknown_fields(layout: dict, doctype: str) -> list[str]:
	missing = []

	def check(parent, names):
		meta = frappe.get_meta(parent)
		for fieldname in names:
			if fieldname and fieldname not in frappe.model.default_fields and not meta.has_field(fieldname):
				missing.append(f"{parent}: {fieldname}")

	for _where, zone in iter_zones(layout):
		for df in iter_fields(zone):
			if df.get("fieldtype") == "Repeater":
				check(doctype, [df.get("source")])
			elif df.get("fieldtype") not in UNBOUND_FIELDTYPES:
				check(doctype, [df.get("fieldname")])
			if df.get("fieldtype") != "Table":
				continue
			child = df.get("options") or getattr(
				frappe.get_meta(doctype).get_field(df["fieldname"]), "options", None
			)
			if not child:
				continue
			cells = [
				cell
				for column in df.get("table_columns") or []
				if isinstance(column, dict) and column.get("fieldtype") != "Blank"
				for cell in (column, *(column.get("merged_fields") or []))
			]
			check(child, [cell.get("fieldname") for cell in cells])
	return missing


def _check_draft(doc, payload):
	"""The cheap validations, so a bad colour or condition is reported while editing."""
	for field, value in payload.items():
		doc.set(field, value)
	doc.validate_colors()
	doc.validate_conditions()


@frappe.whitelist(methods=["POST"])
def apply_draft(name: str, modified: str | datetime, data: str | dict | None = None):
	"""Copy the draft onto the fields that print, then clear it."""
	doc = _writable_format(name, modified)
	payload = _draft_payload(data if data is not None else doc.draft_data)
	for row in payload.get("roles") or []:
		row.pop("name", None)
	for field, value in payload.items():
		doc.set(field, value)
	doc.draft_data = None
	doc.save()
	_record_version(doc, "Save & Apply", {field: doc.get(field) for field in BUILDER_DRAFT_FIELDS})
	return doc.as_dict()


VERSION_KEY = "print_format_version"


def _record_version(doc, snapshot_type: str, fields: dict, label: str | None = None):
	comment = _("saved version {0}").format(frappe.bold(label)) if label else _("applied the editor draft")
	frappe.get_doc(
		{
			"doctype": "Version",
			"ref_doctype": doc.doctype,
			"docname": doc.name,
			"data": frappe.as_json(
				{
					"comment": comment,
					VERSION_KEY: {"type": snapshot_type, "label": label, "fields": fields},
				},
				indent=None,
			),
		}
	).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def save_version(name: str, label: str, data: str | dict, modified: str | datetime):
	"""Keep a named copy of the builder draft that can be restored later."""
	_require_str(name=name, label=label)
	doc = _writable_format(name, modified)
	label = label.strip()
	if not label:
		frappe.throw(_("Give the version a name"))
	_record_version(doc, "Manual", _draft_payload(data), label)


def _require_str(**values):
	for key, value in values.items():
		if not isinstance(value, str):
			frappe.throw(_("{0} must be text").format(key), frappe.ValidationError)


@frappe.whitelist(methods=["POST"])
def delete_version(name: str, version: str):
	"""Remove a recorded version; the format itself is untouched."""
	_require_str(name=name, version=version)
	frappe.has_permission("Print Format", "write", doc=name, throw=True)
	_version_snapshot(name, version)
	frappe.delete_doc("Version", version, ignore_permissions=True)


@frappe.whitelist(methods=["GET", "POST"])
def get_versions(name: str):
	"""Versions recorded by the builder, newest first."""
	_require_str(name=name)
	frappe.has_permission("Print Format", "read", doc=name, throw=True)
	out = []
	for row in frappe.get_all(
		"Version",
		filters={
			"ref_doctype": "Print Format",
			"docname": name,
			"data": ("like", f'%"{VERSION_KEY}"%'),
		},
		fields=["name", "owner", "creation", "data"],
		order_by="creation desc",
		limit_page_length=50,
	):
		snapshot = (frappe.parse_json(row.data) or {}).get(VERSION_KEY)
		if snapshot:
			out.append(
				{
					"name": row.name,
					"owner": row.owner,
					"creation": row.creation,
					"type": snapshot.get("type"),
					"label": snapshot.get("label"),
				}
			)
	return out


@frappe.whitelist(methods=["GET", "POST"])
def get_version_fields(name: str, version: str):
	"""The builder fields a recorded version holds, for previewing it."""
	_require_str(name=name, version=version)
	frappe.has_permission("Print Format", "read", doc=name, throw=True)
	return _version_snapshot(name, version).get("fields")


def _version_snapshot(name: str, version: str) -> dict:
	row = frappe.db.get_value("Version", version, ["docname", "data"], as_dict=True)
	snapshot = row and row.docname == name and (frappe.parse_json(row.data) or {}).get(VERSION_KEY)
	if not snapshot:
		frappe.throw(_("This version does not belong to {0}").format(frappe.bold(name)))
	return snapshot


@frappe.whitelist(methods=["POST"])
def restore_version(name: str, version: str, modified: str | datetime):
	"""Load a recorded version into the draft; what prints waits for Save & Apply."""
	_require_str(name=name, version=version)
	doc = _writable_format(name, modified)
	snapshot = _version_snapshot(name, version)
	doc.db_set("draft_data", frappe.as_json(_draft_payload(snapshot.get("fields"))))
	return doc.modified


@frappe.whitelist(methods=["POST"])
def discard_draft(name: str, modified: str | datetime):
	"""Throw away the draft; what prints is untouched either way."""
	doc = _writable_format(name, modified)
	doc.db_set("draft_data", None)
	return doc.modified


def clear_default_print_format(doctype: str) -> None:
	if frappe.get_meta(doctype).custom:
		frappe.db.set_value("DocType", doctype, "default_print_format", "")
	delete_property_setter(doctype, "default_print_format")

	frappe.clear_cache(doctype=doctype)


@frappe.whitelist(methods=["POST"])
def make_default(name: str, doctype: str | None = None):
	"""Set print format as default. "Standard" clears the default of `doctype`."""
	if name == "Standard" and doctype:
		customized_in = "DocType" if frappe.get_meta(doctype).custom else "Customize Form"
		frappe.has_permission(customized_in, "write", throw=True, ignore_share_permissions=True)
		clear_default_print_format(doctype)
		frappe.msgprint(
			_("{0} is now default print format for {1} doctype").format(
				frappe.bold(_("Standard")), frappe.bold(_(doctype))
			)
		)
		return

	print_format = frappe.get_doc("Print Format", name)
	print_format.check_permission("write")
	if print_format.disabled:
		frappe.throw(_("Enable {0} before you make it the default.").format(frappe.bold(name)))

	doctype = frappe.get_doc("DocType", print_format.doc_type)
	if doctype.custom:
		delete_property_setter(doctype.name, "default_print_format")
		doctype.default_print_format = name
		doctype.save()
	else:
		# "Customize form"
		frappe.make_property_setter(
			{
				"doctype_or_field": "DocType",
				"doctype": print_format.doc_type,
				"property": "default_print_format",
				"value": name,
			}
		)

	frappe.msgprint(
		frappe._("{0} is now default print format for {1} doctype").format(
			frappe.bold(name), frappe.bold(print_format.doc_type)
		)
	)


def printable_sample(doctype: str) -> str | None:
	"""Most recent document the user can read AND print. Submittable doctypes only
	reliably print submitted docs (draft/cancelled hit the printview guards), so
	restrict to those; otherwise any latest doc works."""
	filters = {"docstatus": 1} if frappe.get_meta(doctype).is_submittable else {}
	sample = frappe.get_list(doctype, filters=filters, limit=1, order_by="modified desc", pluck="name")
	return sample[0] if sample else None


def can_print_with(print_format: "PrintFormat") -> bool:
	roles = {row.role for row in print_format.get("roles") or []}
	return not roles or bool(roles.intersection(frappe.get_roles()))


def throw_pdf_standard_with_copies() -> None:
	frappe.throw(
		_("A PDF/A file cannot hold several copies. Remove the Copies or clear the PDF Standard."),
		title=_("PDF Standard"),
	)


def get_copy_labels(print_format: "PrintFormat") -> list[str]:
	if print_format.get("raw_printing") or print_format.get("print_format_for") == "Report":
		return []
	return [row.label for row in print_format.get("copies") or []]


def check_print_format_roles(print_format: "PrintFormat") -> None:
	if not can_print_with(print_format):
		frappe.throw(
			_("You are not allowed to print with {0}").format(frappe.bold(print_format.name)),
			frappe.PermissionError,
			title=_("Not Permitted"),
		)
