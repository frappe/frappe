# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import json

import frappe
from frappe import _
from frappe.handler import is_valid_http_method, resolve_method
from frappe.model import child_table_fields, default_fields, table_fields
from frappe.model.document import Document
from frappe.utils import cstr


@frappe.whitelist(methods=["GET", "POST"])
def make_mapped_doc(
	method: str,
	source_name: str,
	selected_children: str | list | dict | None = None,
	args: str | dict | None = None,
):
	"""Return the mapped document calling the given mapper method.
	Set `selected_children` as flags for the `get_mapped_doc` method.

	Called from `open_mapped_doc` from create_new.js"""
	resolved_method_path = frappe.override_whitelisted_method(method)
	method = resolve_method(resolved_method_path)

	frappe.is_whitelisted(method)
	is_valid_http_method(method)

	if selected_children:
		selected_children = frappe.parse_json(selected_children)

	if args:
		frappe.flags.args = frappe._dict(frappe.parse_json(args))

	frappe.flags.selected_children = selected_children or None

	return method(source_name)


@frappe.whitelist(methods=["GET", "POST"])
def map_docs(
	method: str, source_names: str | list, target_doc: Document | dict | str, args: str | dict | None = None
):
	"""Return the mapped document calling the given mapper method with each of the given source docs on the target doc.

	:param args: Args as string to pass to the mapper method

	e.g. args: "{ 'supplier': 'XYZ' }"
	"""
	resolved_method_path = frappe.override_whitelisted_method(method)
	method = resolve_method(resolved_method_path)

	frappe.is_whitelisted(method)
	is_valid_http_method(method)

	for src in frappe.parse_json(source_names):
		_args = (src, target_doc, frappe.parse_json(args)) if args else (src, target_doc)
		target_doc = method(*_args)
	return target_doc


def get_mapped_doc(
	from_doctype,
	from_docname,
	table_maps,
	target_doc=None,
	postprocess=None,
	ignore_permissions=False,
	ignore_child_tables=False,
	cached=False,
):
	apply_strict_user_permissions = frappe.get_system_settings("apply_strict_user_permissions")

	# main
	if not target_doc:
		target_doctype = table_maps[from_doctype]["doctype"]
		if table_maps[from_doctype].get("on_parent"):
			target_parent = table_maps[from_doctype].get("on_parent")
			if isinstance(target_parent, str):
				target_parent = frappe.get_doc(json.loads(target_parent))
			elif isinstance(target_parent, dict):
				target_parent = frappe.get_doc(target_parent)
			target_parentfield = target_parent.get_parentfield_of_doctype(target_doctype)
			target_doc = frappe.new_doc(
				target_doctype, parent_doc=target_parent, parentfield=target_parentfield
			)
			target_parent.append(target_parentfield, target_doc)
			ret_doc = target_parent
		else:
			target_doc = frappe.new_doc(target_doctype)
			ret_doc = target_doc
	elif isinstance(target_doc, str):
		target_doc = frappe.get_doc(json.loads(target_doc))
		ret_doc = target_doc
	elif isinstance(target_doc, dict):
		target_doc = frappe.get_doc(target_doc)
		ret_doc = target_doc
	else:
		ret_doc = target_doc

	assert ret_doc is not None, "ret_doc must be assigned in every branch above"

	if not apply_strict_user_permissions and not ignore_permissions:
		target_doc.check_permission("create")

	if cached:
		source_doc = frappe.get_cached_doc(from_doctype, from_docname)
	else:
		source_doc = frappe.get_doc(from_doctype, from_docname)

	if not ignore_permissions:
		source_doc.check_permission("read")

	ret_doc.run_method("before_mapping", source_doc, table_maps)

	map_doc(source_doc, target_doc, table_maps[source_doc.doctype])

	row_exists_for_parentfield = {}

	# children
	if not ignore_child_tables:
		for df in source_doc.meta.get_table_fields():
			source_child_doctype = df.options
			table_map = table_maps.get(source_child_doctype)

			# if table_map isn't explicitly specified check if both source and target have the same fieldname and same table options and both of them don't have no_copy
			if not table_map:
				target_df = target_doc.meta.get_field(df.fieldname)
				if target_df:
					target_child_doctype = target_df.options
					if (
						target_df
						and target_child_doctype == source_child_doctype
						and not df.no_copy
						and not target_df.no_copy
					):
						table_map = {"doctype": target_child_doctype}

			if table_map:
				target_child_doctype = table_map["doctype"]
				target_parentfield = target_doc.get_parentfield_of_doctype(target_child_doctype)

				if table_map.get("reset_value"):
					setattr(target_doc, target_parentfield, [])

				for source_d in source_doc.get(df.fieldname):
					if "condition" in table_map:
						if not table_map["condition"](source_d):
							continue

					# if children are selected (checked from UI) for this table type,
					# and this record is not in the selected children, then continue
					if (
						frappe.flags.selected_children
						and (df.fieldname in frappe.flags.selected_children)
						and source_d.name not in frappe.flags.selected_children[df.fieldname]
					):
						continue

					# does row exist for a parentfield?
					if target_parentfield not in row_exists_for_parentfield:
						row_exists_for_parentfield[target_parentfield] = (
							True if target_doc.get(target_parentfield) else False
						)

					if table_map.get("ignore"):
						continue

					if table_map.get("add_if_empty") and row_exists_for_parentfield.get(target_parentfield):
						continue

					if table_map.get("filter") and table_map.get("filter")(source_d):
						continue

					map_child_doc(source_d, target_doc, table_map, source_doc)

	if postprocess:
		postprocess(source_doc, target_doc)

	ret_doc.run_method("after_mapping", source_doc)
	ret_doc.set_onload("load_after_mapping", True)

	if apply_strict_user_permissions and not ignore_permissions:
		ret_doc.check_permission("create")

	return ret_doc


def map_doc(source_doc, target_doc, table_map, source_parent=None):
	if table_map.get("validation"):
		for key, condition in table_map["validation"].items():
			if condition[0] == "=" and source_doc.get(key) != condition[1]:
				frappe.throw(
					_("Cannot map because following condition fails:") + f" {key}={cstr(condition[1])}"
				)

	map_fields(source_doc, target_doc, table_map, source_parent)

	if "postprocess" in table_map:
		table_map["postprocess"](source_doc, target_doc, source_parent)


def map_fields(source_doc, target_doc, table_map, source_parent):
	no_copy_fields = set(
		[
			d.fieldname
			for d in source_doc.meta.get("fields")
			if (d.no_copy == 1 or d.fieldtype in table_fields)
		]
		+ [d.fieldname for d in target_doc.meta.get("fields") if (d.fieldtype in table_fields)]
		+ list(default_fields)
		+ list(child_table_fields)
		+ list(table_map.get("field_no_map", []))
	)

	for df in target_doc.meta.get("fields"):
		if df.fieldname not in no_copy_fields:
			# map same fields
			val = source_doc.get(df.fieldname)
			if val not in (None, ""):
				target_doc.set(df.fieldname, val)

			elif df.fieldtype == "Link":
				if not target_doc.get(df.fieldname):
					# map link fields having options == source doctype
					if df.options == source_doc.doctype:
						target_doc.set(df.fieldname, source_doc.name)

					elif source_parent and df.options == source_parent.doctype:
						target_doc.set(df.fieldname, source_parent.name)

	# map other fields
	field_map = table_map.get("field_map")

	if field_map:
		if isinstance(field_map, dict):
			for source_key, target_key in field_map.items():
				val = source_doc.get(source_key)
				if val not in (None, ""):
					target_doc.set(target_key, val)
		else:
			for fmap in field_map:
				val = source_doc.get(fmap[0])
				if val not in (None, ""):
					target_doc.set(fmap[1], val)

	# map idx
	if source_doc.idx:
		target_doc.idx = source_doc.idx

	# add fetch
	for df in target_doc.meta.get("fields", {"fieldtype": "Link"}):
		if target_doc.get(df.fieldname):
			map_fetch_fields(target_doc, df, no_copy_fields)


def map_fetch_fields(target_doc, df, no_copy_fields):
	linked_doc = None

	# options should be like "link_fieldname.fieldname_in_liked_doc"
	for fetch_df in target_doc.meta.get("fields", {"fetch_from": f"^{df.fieldname}."}):
		if (
			not target_doc.get(fetch_df.fieldname) or fetch_df.fieldtype == "Read Only"
		) and fetch_df.fieldname not in no_copy_fields:
			assert "." in fetch_df.fetch_from, "fetch_from selected by '<field>.' pattern must contain a dot"
			source_fieldname = fetch_df.fetch_from.split(".")[1]

			if not linked_doc:
				try:
					# Lazy: fetch_from fields rarely need the child tables
					linked_doc = frappe.get_lazy_doc(df.options, target_doc.get(df.fieldname))
				except Exception:
					return

			val = linked_doc.get(source_fieldname)

			if val not in (None, ""):
				target_doc.set(fetch_df.fieldname, val)


def map_child_doc(source_d, target_parent, table_map, source_parent=None):
	assert "doctype" in table_map, "table_map must define a target 'doctype'"
	target_child_doctype = table_map["doctype"]
	target_parentfield = target_parent.get_parentfield_of_doctype(target_child_doctype)
	target_d = frappe.new_doc(target_child_doctype, parent_doc=target_parent, parentfield=target_parentfield)

	map_doc(source_d, target_d, table_map, source_parent)

	target_d.idx = None
	target_parent.append(target_parentfield, target_d)
	return target_d
