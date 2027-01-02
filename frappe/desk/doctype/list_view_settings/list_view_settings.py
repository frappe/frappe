# Copyright (c) 2020, Frappe Technologies and contributors
# License: MIT. See LICENSE

from typing import Any

import frappe
from frappe import _
from frappe.custom.doctype.property_setter.property_setter import delete_property_setter
from frappe.model import core_doctypes_list, no_value_fields
from frappe.model.document import Document
from frappe.utils import cint


class ListViewSettings(Document):
	_DOCTYPE_NAME = "List View Settings"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		allow_edit: DF.Check
		disable_auto_refresh: DF.Check
		disable_automatic_recency_filters: DF.Check
		disable_comment_count: DF.Check
		disable_count: DF.Check
		disable_scrolling: DF.Check
		fields: DF.Code | None
		layout_order: DF.JSON | None
		show_tags: DF.Check
	# end: auto-generated types

	pass


@frappe.whitelist(methods=["POST"])
def save_listview_settings(
	doctype: str, listview_settings: str | dict[str, Any], removed_listview_fields: str | list[str]
):
	listview_settings = frappe.parse_json(listview_settings)
	removed_listview_fields = frappe.parse_json(removed_listview_fields)

	if frappe.get_all("List View Settings", filters={"name": doctype}):
		doc = frappe.get_doc("List View Settings", doctype)
		doc.update(listview_settings)
		doc.save()
	else:
		doc = frappe.new_doc("List View Settings")
		doc.name = doctype
		doc.update(listview_settings)
		doc.insert()

	set_listview_fields(doctype, listview_settings.get("fields"), removed_listview_fields)

	return {"meta": frappe.get_meta(doctype, False), "listview_settings": doc}


def set_listview_fields(doctype, listview_fields, removed_listview_fields):
	meta = frappe.get_meta(doctype)

	listview_fields = [f.get("fieldname") for f in frappe.parse_json(listview_fields) if f.get("fieldname")]

	for field in removed_listview_fields:
		set_in_list_view_property(doctype, meta.get_field(field), "0")

	for field in listview_fields:
		set_in_list_view_property(doctype, meta.get_field(field), "1")


@frappe.whitelist(methods=["POST"])
def update_quick_filters(doctype: str, added: str | list[str], removed: str | list[str]):
	"""Show or hide fields as quick filters in this DocType's list, for every user."""
	frappe.only_for("System Manager")
	if doctype in core_doctypes_list:
		frappe.throw(_("Core DocTypes cannot be customized."))

	meta = frappe.get_meta(doctype)
	for fieldname in frappe.parse_json(added):
		field = meta.get_field(fieldname)
		if field and can_be_quick_filter(field):
			set_quick_filter(meta, field, 1)

	for fieldname in frappe.parse_json(removed):
		if field := meta.get_field(fieldname):
			set_quick_filter(meta, field, 0)

	frappe.clear_cache(doctype=doctype)


def can_be_quick_filter(field) -> bool:
	return not field.get("is_virtual") and field.fieldtype not in (*no_value_fields, "Password")


def set_quick_filter(meta, field, value: int):
	"""Leave the same records as Customize Form, or as the DocType's own form for a custom DocType."""
	source = "Custom Field" if field.get("is_custom_field") else "DocField"
	is_editable = meta.custom if source == "DocField" else not field.get("is_system_generated")

	delete_property_setter(meta.name, "in_standard_filter", field.fieldname)
	if is_editable:
		frappe.db.set_value(source, field.name, "in_standard_filter", value)
	elif cint(frappe.db.get_value(source, field.name, "in_standard_filter")) != value:
		frappe.make_property_setter(
			{
				"doctype": meta.name,
				"doctype_or_field": "DocField",
				"fieldname": field.fieldname,
				"property": "in_standard_filter",
				"value": value,
				"property_type": "Check",
			},
			is_system_generated=False,
		)


def set_in_list_view_property(doctype, field, value):
	if not field or field.fieldname == "status_field":
		return

	property_setter = frappe.db.get_value(
		"Property Setter",
		{"doc_type": doctype, "field_name": field.fieldname, "property": "in_list_view"},
	)
	if property_setter:
		doc = frappe.get_doc("Property Setter", property_setter)
		doc.value = value
		doc.save()
	else:
		frappe.make_property_setter(
			{
				"doctype": doctype,
				"doctype_or_field": "DocField",
				"fieldname": field.fieldname,
				"property": "in_list_view",
				"value": value,
				"property_type": "Check",
			},
			ignore_validate=True,
		)


@frappe.whitelist(methods=["GET", "POST"])
def get_default_listview_fields(doctype: str):
	meta = frappe.get_meta(doctype)
	path = frappe.get_module_path(
		frappe.scrub(meta.module), "doctype", frappe.scrub(meta.name), frappe.scrub(meta.name) + ".json"
	)
	doctype_json = frappe.get_file_json(path)

	fields = [f.get("fieldname") for f in doctype_json.get("fields") if f.get("in_list_view")]

	if meta.title_field:
		if meta.title_field.strip() not in fields:
			fields.append(meta.title_field.strip())

	return fields
