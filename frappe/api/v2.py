"""REST API v2

This file defines routes and implementation for REST API.

Note:
	- All functions in this file should be treated as "whitelisted" as they are exposed via routes
	- None of the functions present here should be called from python code, their location and
	  internal implementation can change without treating it as "breaking change".
"""

import json
import re
from functools import cached_property
from typing import Any

from werkzeug.routing import Rule

import frappe
import frappe.client
from frappe import _, cint, cstr, get_newargs, is_whitelisted
from frappe.api import discovery, skills
from frappe.core.doctype.server_script.server_script_utils import get_server_script_map
from frappe.database.utils import DefaultOrderBy
from frappe.handler import is_valid_http_method, resolve_method, run_server_script, upload_file
from frappe.mcp import handle as handle_mcp
from frappe.model.utils import is_virtual_doctype
from frappe.utils import sbool

PERMISSION_MAP = {
	"GET": "read",
	"POST": "write",
	"QUERY": "read",
}


def get_bulk_operation_async_threshold(doctype: str | None = None) -> int:
	conf = frappe.conf.get("bulk_operation_async_threshold", 20)

	if isinstance(conf, dict):
		value = conf.get(doctype, 20) if doctype else conf.get("*", 20)
	else:
		value = conf

	return cint(value)


class FrappeValueError(ValueError):
	http_status_code = 417


def handle_rpc_call(method: str, doctype: str | None = None):
	from frappe.modules.utils import load_doctype_module

	if doctype:
		# Expand to run actual method from doctype controller
		module = load_doctype_module(doctype)
		method = module.__name__ + "." + method

	method = frappe.override_whitelisted_method(method)

	# via server script
	server_script = get_server_script_map().get("_api", {}).get(method)
	if server_script:
		return run_server_script(server_script)

	method = resolve_method(method)

	is_whitelisted(method)
	is_valid_http_method(method)

	return frappe.call(method, **frappe.form_dict)


def login():
	"""Login happens implicitly, this function doesn't do anything."""
	pass


def logout():
	frappe.local.login_manager.logout()
	frappe.db.commit()


def read_doc(doctype: str, name: str):
	"""
	GET /api/v2/document/<doctype>/<name>?fields=[...]

	Query Parameters (accessible via frappe.form_dict):
		fields: JSON string of field names to return; a table field as
		        {"<table field>": ["<child field>", ...]}, as for the list. Default: all.
	"""
	fields: list | None = frappe.parse_json(frappe.form_dict.get("fields", None))
	if fields and not isinstance(fields, list):
		raise FrappeValueError("'fields' must be a list")

	doc = frappe.read_doc(doctype, name)
	_doc = doc.as_dict()

	for key in _doc:
		df = doc.meta.get_field(key)
		if df and df.fieldtype == "Link" and isinstance(_doc.get(key), int):
			_doc[key] = cstr(_doc.get(key))

	return select_fields(_doc, fields) if fields else _doc


def select_fields(doc: dict, fields: list) -> dict:
	"""Pick `fields` from a document dict. Like the list, fields the dict does not have are left out."""
	selected = dict(doc) if "*" in fields else {}
	for field in fields:
		if isinstance(field, dict):
			for fieldname, child_fields in field.items():
				if not isinstance(child_fields, list):
					raise FrappeValueError(f"Fields for '{fieldname}' must be a list")
				if isinstance(rows := doc.get(fieldname), list):
					selected[fieldname] = [select_fields(row, child_fields) for row in rows]
		elif not isinstance(field, str) or not (field == "*" or field.isidentifier()):
			raise FrappeValueError(f"Invalid field for a document: {field}")
		elif field in doc:
			selected[field] = doc[field]
	return selected


@frappe.read_only()
def document_list(doctype: str) -> list[dict[str, Any]]:
	"""
	GET /api/v2/document/<doctype>?fields=[...],filters={...},...

	REST API endpoint for fetching doctype records

	Args:
		doctype: DocType name

	Query Parameters (accessible via frappe.form_dict):
		fields: JSON string of field names to fetch
		filters: JSON string of filters to apply
		or_filters: JSON string of filters of which any one must match
		parent_doctype: Parent DocType, when listing a child table
		order_by: Order by field
		start: Starting offset for pagination (default: 0)
		limit: Maximum number of records to fetch (default: 20, 0 for all)
		group_by: Group by field
		distinct: Return unique rows only (default: False)
		as_dict: Return results as dictionary (default: True)
		with_comment_count: Add `_comment_count` to each row (default: False)
		with_link_titles: Send the titles of Link values as `_link_titles` (default: False)
		with_user_info: Send the name and image of users in `_assign` as `user_info` (default: False)

	Response:
		frappe.response["data"]: List of document records as dicts
		frappe.response["has_next_page"]: Indicates if more pages are available
		frappe.response["_link_titles"]: With `with_link_titles`, `{"<doctype>::<name>": title}`
		frappe.response["user_info"]: With `with_user_info`, user details keyed by user

	Controller Customization:
		Doctype controllers can customize queries by implementing a static get_list(query) method
		that receives a QueryBuilder object and returns a modified QueryBuilder.
		Virtual DocTypes are listed through their own get_list, as frappe.get_list does.

		Example:
			class Project(Document):
				@staticmethod
				def get_list(query):
					Project = frappe.qb.DocType("Project")
					if user_has_role("Project Owner"):
						query = query.where(Project.owner == frappe.session.user)
					else:
						query = query.where(Project.is_private == 0)
					return query
	"""
	from frappe.model.document import get_controller

	args = frappe.form_dict
	fields: list | None = frappe.parse_json(args.get("fields", None))
	filters: dict | None = frappe.parse_json(args.get("filters", None))
	or_filters: list | dict | None = frappe.parse_json(args.get("or_filters", None))
	parent_doctype: str | None = args.get("parent_doctype", None)
	order_by: str | None = args.get("order_by", DefaultOrderBy)
	start: int = cint(args.get("start", 0))
	limit: int = cint(args.get("limit", 20))
	group_by: str | None = args.get("group_by", None)
	debug: bool = bool(args.get("debug", False))
	distinct: bool = sbool(args.get("distinct", False))
	as_dict: bool = sbool(args.get("as_dict", True))
	extras = ListExtras(
		doctype,
		fields,
		comment_count=as_dict and sbool(args.get("with_comment_count", False)),
		link_titles=as_dict and sbool(args.get("with_link_titles", False)),
		user_info=as_dict and sbool(args.get("with_user_info", False)),
	)

	if fields and not isinstance(fields, list):
		raise FrappeValueError("'fields' must be a list")
	if filters and not isinstance(filters, (list, dict)):
		raise FrappeValueError("'filters' must be a list or dictionary")
	if or_filters and not isinstance(or_filters, (list, dict)):
		raise FrappeValueError("'or_filters' must be a list or dictionary")
	if parent_doctype and not isinstance(parent_doctype, str):
		raise FrappeValueError("'parent_doctype' must be a string")
	if order_by and not isinstance(order_by, str):
		raise FrappeValueError("'order_by' must be a string")
	if group_by and not isinstance(group_by, str):
		raise FrappeValueError("'group_by' must be a string")

	# one extra row tells whether there is a next page
	fetch_limit = limit + 1 if limit else 0

	if is_virtual_doctype(doctype):
		data = frappe.get_list(
			doctype,
			fields=fields,
			filters=filters,
			or_filters=or_filters,
			parent_doctype=parent_doctype,
			order_by=order_by,
			start=start,
			limit=fetch_limit,
			group_by=group_by,
			distinct=distinct,
			as_list=not as_dict,
		)
		extras.comment_count = False
		return extras.send(paginate(data, limit))

	query = frappe.qb.get_query(
		table=doctype,
		fields=fields,
		filters=filters,
		or_filters=or_filters,
		parent_doctype=parent_doctype,
		order_by=order_by,
		offset=start,
		limit=fetch_limit,
		group_by=group_by,
		distinct=distinct,
		ignore_permissions=False,
		db_query_compat=True,
	)

	# Check if the doctype controller has a static get_list method
	controller = get_controller(doctype)
	if hasattr(controller, "get_list"):
		try:
			return_value = controller.get_list(query)

			if return_value is not None:
				# Validate that the returned value has a run method (is a QueryBuilder-like object)
				if not hasattr(return_value, "run"):
					frappe.throw(
						_(
							"Custom get_list method for {0} must return a QueryBuilder object or None, got {1}"
						).format(doctype, type(return_value).__name__)
					)

				query = return_value

		except Exception as e:
			frappe.throw(_("Error in {0}.get_list: {1}").format(doctype, str(e) or type(e).__name__))

	if distinct and not getattr(query, "_selects_own_name", False):
		# a distinct row without the name can stand for several documents
		extras.comment_count = False
	elif extras.comment_count and not group_by and frappe.db.has_column(doctype, "_comments"):
		# selected after the permission check: `_comments` itself is never sent
		query = query.select(frappe.qb.DocType(doctype)._comments)

	data = query.run(as_dict=as_dict, debug=debug, as_list=not as_dict)
	return extras.send(paginate(data, limit))


class ListExtras:
	"""What desk list and report views need next to the rows, as `frappe.desk.reportview.get` sends it."""

	def __init__(
		self, doctype: str, fields: list | None, comment_count: bool, link_titles: bool, user_info: bool
	):
		self.doctype = doctype
		self.fields = fields
		self.comment_count = comment_count
		self.link_titles = link_titles
		self.user_info = user_info

	def send(self, rows: list) -> list:
		if self.comment_count:
			from frappe.model.qb_query import add_comment_count

			add_comment_count(rows)
		if self.user_info:
			self.send_user_info(rows)
		if self.link_titles and self.fields and rows:
			self.send_link_titles(rows)
		return rows

	def send_user_info(self, rows: list) -> None:
		from frappe.utils import add_user_info

		users = set()
		for row in rows:
			if assigned := row.get("_assign"):
				users.update(json.loads(assigned))
		user_info = {}
		add_user_info(users, user_info)
		frappe.response["user_info"] = user_info

	def send_link_titles(self, rows: list) -> None:
		from frappe.desk.link_title import get_report_link_titles, send_link_titles

		keys = list(rows[0])
		columns = [self.link_column(key) for key in keys]
		values = [[row.get(key) for key in keys] for row in rows]
		send_link_titles(get_report_link_titles(columns, values))

	def link_column(self, key: str) -> dict | None:
		from frappe.model.meta import get_default_df

		doctype, fieldname = self.source_of_key.get(key, (self.doctype, key))
		df = frappe.get_meta(doctype).get_field(fieldname) or get_default_df(fieldname)
		if df and df.fieldtype == "Link":
			return {
				"fieldname": key,
				"fieldtype": "Link",
				"options": df.options,
				"ignore_user_permissions": df.ignore_user_permissions,
			}

	@cached_property
	def source_of_key(self) -> dict[str, tuple[str, str]]:
		"""Doctype and fieldname behind each row key of a field requested with a table or an alias."""
		from frappe.database.query import FIELD_PARSE_REGEX

		sources = {}
		for field in self.fields:
			if not isinstance(field, str):
				continue
			source, *alias = re.split(r"\s+as\s+", field.strip(), maxsplit=1, flags=re.IGNORECASE)
			if match := FIELD_PARSE_REGEX.fullmatch(source):
				table, fieldname = match[2], match[4]
				key = alias[0].strip("`\"'") if alias else fieldname
				sources.setdefault(key, (table[3:] if table else self.doctype, fieldname))
		return sources


def paginate(data: list, limit: int) -> list:
	if not limit:
		frappe.response["has_next_page"] = False
		return data
	frappe.response["has_next_page"] = len(data) > limit
	return data[:limit]


def count(doctype: str) -> int:
	from frappe.desk.reportview import count_from_form_dict

	frappe.form_dict.doctype = doctype

	return count_from_form_dict()


def create_doc(doctype: str):
	data = frappe.form_dict
	data.pop("doctype", None)

	if frappe.is_table(doctype):
		_parent, doc = frappe.client.insert_child_doc({**data, "doctype": doctype})
		return doc.copy_with_fieldlevel_read_permissions().as_dict()

	doc = frappe.new_doc(doctype, **data)

	if (name := data.get("name")) and isinstance(name, str | int):
		doc.flags.name_set = True

	return doc.insert().copy_with_fieldlevel_read_permissions().as_dict()


def copy_doc(doctype: str, name: str, ignore_no_copy: bool = True):
	"""Return a clean copy of the given document that can be modified and posted as a new document."""
	doc = frappe.read_doc(doctype, name)

	copy = frappe.copy_doc(doc, ignore_no_copy=ignore_no_copy)

	return copy.as_dict(no_private_properties=True, no_nulls=True)


def update_doc(doctype: str, name: str):
	data = frappe.form_dict

	if frappe.is_table(doctype):
		_parent, doc = frappe.client.update_child_doc(doctype, name, data)
		return doc.copy_with_fieldlevel_read_permissions().as_dict()

	doc = frappe.get_doc(doctype, name, for_update=True)
	doc.check_permission("write")
	data.pop("flags", None)
	doc.update(data)
	doc.save()

	return doc.copy_with_fieldlevel_read_permissions().as_dict()


def delete_doc(doctype: str, name: str):
	frappe.client.delete_doc(doctype, name)
	frappe.response.http_status_code = 202
	return "ok"


def get_meta(doctype: str):
	frappe.only_for("All")
	return frappe.get_meta(doctype)


def replace_with_masked(result, doc, masked):
	"""Swap the document and its child rows in a method's result for those of its masked copy."""
	if masked is doc:
		return result

	masked_for = {id(doc): masked}
	for fieldname in doc._non_computed_table_fieldnames:
		masked_for.update(
			(id(row), m)
			for row, m in zip(doc.get(fieldname) or [], masked.get(fieldname) or [], strict=False)
		)

	def swap(value):
		if id(value) in masked_for:
			return masked_for[id(value)]
		if type(value) in (list, tuple):
			return type(value)(swap(v) for v in value)
		if type(value) in (dict, frappe._dict):
			return type(value)((k, swap(v)) for k, v in value.items())
		return value

	return swap(result)


def execute_doc_method(doctype: str, name: str, method: str | None = None):
	"""Get a document from DB and execute method on it.

	Use cases:
	- Submitting/cancelling document
	- Triggering some kind of update on a document
	"""
	method = method or frappe.form_dict.pop("run_method")
	doc = frappe.get_doc(doctype, name)
	doc.is_whitelisted(method)
	method_obj = getattr(doc, method)
	fn = getattr(method_obj, "__func__", method_obj)
	is_valid_http_method(fn)

	assert frappe.request.method in PERMISSION_MAP, (
		"execute_doc_method route is only mounted for GET/POST/QUERY"
	)
	doc.check_permission(PERMISSION_MAP[frappe.request.method])
	result = doc.run_method(method, **frappe.form_dict)
	masked = doc.copy_with_fieldlevel_read_permissions()
	frappe.response.docs.append(masked.as_dict())
	return replace_with_masked(result, doc, masked)


def bulk_delete_docs(doctype: str):
	"""Bulk delete multiple documents of the same doctype.

	Request body should contain:
		names: List of document names to delete

	Returns:
		deleted: List of successfully deleted document names
		failed: List of failed deletions with error messages
		total: Total number of documents attempted
		success_count: Number of successful deletions
		failure_count: Number of failed deletions
	"""
	names = frappe.form_dict.get("names")

	if not isinstance(names, list):
		raise FrappeValueError("'names' must be a list")

	if len(names) > get_bulk_operation_async_threshold(doctype):
		job = frappe.enqueue(
			"frappe.api.v2.execute_bulk_delete_docs",
			doctype=doctype,
			names=names,
		)
		frappe.response.http_status_code = 202
		return {"job_id": job.id}

	return execute_bulk_delete_docs(doctype, names)


def execute_bulk_delete_docs(doctype: str, names: list[str | int]):
	deleted = []
	failed = []

	for name in names:
		if not isinstance(name, str | int):
			failed.append({"name": name, "error": "'name' must be a string or integer"})
			continue

		if isinstance(name, int):
			name = str(name)

		savepoint = "bulk_delete_docs"
		frappe.db.savepoint(savepoint)

		try:
			frappe.client.delete_doc(doctype, name)
			deleted.append(name)
		except Exception as e:
			frappe.db.rollback(save_point=savepoint)
			failed.append({"name": name, "error": str(e)})

	assert len(deleted) + len(failed) == len(names), (
		"every name must be either deleted or failed exactly once"
	)
	return {
		"deleted": deleted,
		"failed": failed,
		"total": len(names),
		"success_count": len(deleted),
		"failure_count": len(failed),
	}


def bulk_delete():
	"""Bulk delete documents across multiple doctypes.

	Request body should contain:
		docs: List of {"doctype": str, "name": str} objects

	Returns:
		deleted: List of successfully deleted documents
		failed: List of failed deletions with error messages
		total: Total number of documents attempted
		success_count: Number of successful deletions
		failure_count: Number of failed deletions
	"""
	docs = frappe.form_dict.get("docs", [])

	if not isinstance(docs, list):
		raise FrappeValueError("'docs' must be a list")

	if len(docs) > get_bulk_operation_async_threshold():
		job = frappe.enqueue(
			"frappe.api.v2.execute_bulk_delete",
			docs=docs,
		)
		frappe.response.http_status_code = 202
		return {"job_id": job.id}

	return execute_bulk_delete(docs)


def execute_bulk_delete(docs: list):
	deleted = []
	failed = []

	for item in docs:
		doctype = None
		name = None
		savepoint = "bulk_delete"
		frappe.db.savepoint(savepoint)

		try:
			if not isinstance(item, dict):
				raise FrappeValueError("Each document must be a dictionary with 'doctype' and 'name' keys")

			doctype = item.get("doctype")
			name = item.get("name")

			if not isinstance(doctype, str):
				raise FrappeValueError("'doctype' must be a string")

			if not isinstance(name, str | int):
				raise FrappeValueError("'name' must be a string or integer")

			if isinstance(name, int):
				name = str(name)

			frappe.client.delete_doc(doctype, name)
			deleted.append({"doctype": doctype, "name": name})
		except Exception as e:
			frappe.db.rollback(save_point=savepoint)
			failed.append({"doctype": doctype, "name": name, "error": str(e)})

	assert len(deleted) + len(failed) == len(docs), "every doc must be either deleted or failed exactly once"
	return {
		"deleted": deleted,
		"failed": failed,
		"total": len(docs),
		"success_count": len(deleted),
		"failure_count": len(failed),
	}


def bulk_update_docs(doctype: str):
	"""Bulk update multiple documents of the same doctype.

	Request body should contain:
		docs: List of {"name": str, ...fields} objects where each object contains
		      the document name and the fields to update

	Returns:
		updated: List of successfully updated document names
		failed: List of failed updates with error messages
		total: Total number of documents attempted
		success_count: Number of successful updates
		failure_count: Number of failed updates
	"""
	docs = frappe.form_dict.get("docs")

	if not isinstance(docs, list):
		raise FrappeValueError("'docs' must be a list")

	if len(docs) > get_bulk_operation_async_threshold(doctype):
		job = frappe.enqueue(
			"frappe.api.v2.execute_bulk_update_docs",
			doctype=doctype,
			docs=docs,
		)
		frappe.response.http_status_code = 202
		return {"job_id": job.id}

	return execute_bulk_update_docs(doctype, docs)


def execute_bulk_update_docs(doctype: str, docs: list):
	updated = []
	failed = []

	for item in docs:
		name = None
		savepoint = "bulk_update_docs"
		frappe.db.savepoint(savepoint)

		try:
			if not isinstance(item, dict):
				raise FrappeValueError("Each update must be a dictionary with 'name' and field values")

			name = item.get("name")
			if not isinstance(name, str | int):
				raise FrappeValueError("'name' must be a string or integer")

			if isinstance(name, int):
				name = str(name)

			item_copy = item.copy()
			item_copy.pop("name")
			item_copy.pop("flags", None)

			if frappe.is_table(doctype):
				_parent, doc = frappe.client.update_child_doc(doctype, name, item_copy)
			else:
				doc = frappe.get_doc(doctype, name, for_update=True)
				doc.update(item_copy)
				doc.save()

			updated.append(name)
			frappe.response.docs.append(doc.copy_with_fieldlevel_read_permissions().as_dict())
		except Exception as e:
			frappe.db.rollback(save_point=savepoint)
			failed.append({"name": name, "error": str(e)})

	assert len(updated) + len(failed) == len(docs), "every doc must be either updated or failed exactly once"
	return {
		"updated": updated,
		"failed": failed,
		"total": len(docs),
		"success_count": len(updated),
		"failure_count": len(failed),
	}


def bulk_update():
	"""Bulk update documents across multiple doctypes.

	Request body should contain:
		docs: List of {"doctype": str, "name": str, ...fields} objects

	Returns:
		updated: List of successfully updated documents
		failed: List of failed updates with error messages
		total: Total number of documents attempted
		success_count: Number of successful updates
		failure_count: Number of failed updates
	"""
	docs = frappe.form_dict.get("docs")

	if not isinstance(docs, list):
		raise FrappeValueError("'docs' must be a list")

	if len(docs) > get_bulk_operation_async_threshold():
		job = frappe.enqueue(
			"frappe.api.v2.execute_bulk_update",
			docs=docs,
		)
		frappe.response.http_status_code = 202
		return {"job_id": job.id}

	return execute_bulk_update(docs)


def execute_bulk_update(docs: list):
	updated = []
	failed = []

	for item in docs:
		doctype = None
		name = None
		savepoint = "bulk_update"
		frappe.db.savepoint(savepoint)

		try:
			if not isinstance(item, dict):
				raise FrappeValueError(
					"Each document must be a dictionary with 'doctype', 'name', and field values"
				)

			doctype = item.get("doctype")
			name = item.get("name")

			if not isinstance(doctype, str):
				raise FrappeValueError("'doctype' must be a string")

			if not isinstance(name, str | int):
				raise FrappeValueError("'name' must be a string or integer")

			if isinstance(name, int):
				name = str(name)

			item_copy = item.copy()
			item_copy.pop("doctype")
			item_copy.pop("name")
			item_copy.pop("flags", None)

			if frappe.is_table(doctype):
				_parent, doc = frappe.client.update_child_doc(doctype, name, item_copy)
			else:
				doc = frappe.get_doc(doctype, name, for_update=True)
				doc.update(item_copy)
				doc.save()

			updated.append({"doctype": doctype, "name": name})
			frappe.response.docs.append(doc.copy_with_fieldlevel_read_permissions().as_dict())
		except Exception as e:
			frappe.db.rollback(save_point=savepoint)
			failed.append({"doctype": doctype, "name": name, "error": str(e)})

	assert len(updated) + len(failed) == len(docs), "every doc must be either updated or failed exactly once"
	return {
		"updated": updated,
		"failed": failed,
		"total": len(docs),
		"success_count": len(updated),
		"failure_count": len(failed),
	}


def run_doc_method(method: str, document: dict[str, Any] | str, kwargs=None):
	"""run a whitelisted controller method on in-memory document.


	This is useful for building clients that don't necessarily encode all the business logic but
	call server side function on object to validate and modify the doc.

	The doc CAN exists in DB too and can write to DB as well if method is POST.
	"""

	if isinstance(document, str):
		document = frappe.parse_json(document)

	if not isinstance(document, dict):
		raise FrappeValueError("'document' must be a dictionary")

	if kwargs is None:
		kwargs = {}

	assert frappe.request.method in PERMISSION_MAP, "run_doc_method route is only mounted for GET/POST/QUERY"
	doc = frappe.get_doc(document)
	ptype = PERMISSION_MAP[frappe.request.method]
	# unsaved docs need create, not write; `__islocal` comes from the client, so check the DB too
	# (a Single always exists, whatever name the client sends)
	stored = not doc.is_new() or bool(doc.meta.issingle or frappe.db.exists(doc.doctype, doc.name))
	if ptype == "write" and not stored:
		ptype = "create"
	if stored:
		frappe.has_permission(doc.doctype, ptype, doc.name, throw=True)
	else:
		doc.check_permission(ptype)
	doc._original_modified = doc.modified
	doc.check_if_latest()

	method_obj = getattr(doc, method)
	fn = getattr(method_obj, "__func__", method_obj)
	is_whitelisted(fn)
	is_valid_http_method(fn)

	new_kwargs = get_newargs(fn, kwargs)
	response = doc.run_method(method, **new_kwargs)
	masked = doc.copy_with_fieldlevel_read_permissions()
	frappe.response.docs.append(masked)  # send modified document and result both.
	return replace_with_masked(response, doc, masked)


url_rules = [
	Rule("/mcp", methods=["POST", "GET", "DELETE"], endpoint=handle_mcp),
	# Discovery APIs
	Rule("/discovery", methods=["GET"], endpoint=discovery.root),
	Rule(
		"/discovery/search",
		methods=["GET"],
		endpoint=lambda: discovery.search(frappe.form_dict.get("q")),
	),
	Rule("/discovery/method", methods=["GET"], endpoint=discovery.methods),
	Rule("/discovery/method/<method>", methods=["GET"], endpoint=discovery.method),
	Rule("/discovery/doctype/<doctype>", methods=["GET"], endpoint=discovery.doctype_methods),
	Rule(
		"/discovery/doctype/<doctype>/method/<method>",
		methods=["GET"],
		endpoint=discovery.doctype_method,
	),
	# Skill APIs
	Rule("/skill", methods=["GET"], endpoint=skills.list_skills),
	Rule(
		"/skill/<path:name>",
		methods=["GET"],
		endpoint=lambda name: skills.get_skill(name, frappe.form_dict.get("file")),
	),
	# RPC calls
	Rule("/method/login", endpoint=login),
	Rule("/method/logout", endpoint=logout, methods=["POST"]),
	Rule("/method/ping", endpoint=frappe.ping),
	Rule("/method/upload_file", endpoint=upload_file, methods=["POST"]),
	Rule("/method/bulk_delete", endpoint=bulk_delete, methods=["POST"]),
	Rule("/method/bulk_update", endpoint=bulk_update, methods=["POST"]),
	Rule("/method/<method>", endpoint=handle_rpc_call),
	Rule(
		"/method/run_doc_method",
		methods=["GET", "POST", "QUERY"],
		endpoint=lambda: frappe.call(run_doc_method, **frappe.form_dict),
	),
	Rule("/method/<doctype>/<method>", endpoint=handle_rpc_call),
	# Document level APIs
	Rule("/document/<doctype>", methods=["GET", "QUERY"], endpoint=document_list),
	Rule("/document/<doctype>", methods=["POST"], endpoint=create_doc),
	Rule("/document/<doctype>/bulk_delete", methods=["POST"], endpoint=bulk_delete_docs),
	Rule("/document/<doctype>/bulk_update", methods=["POST"], endpoint=bulk_update_docs),
	Rule("/document/<doctype>/<path:name>/", methods=["GET"], endpoint=read_doc),
	Rule("/document/<doctype>/<path:name>/copy", methods=["GET"], endpoint=copy_doc),
	Rule("/document/<doctype>/<path:name>/", methods=["PATCH", "PUT"], endpoint=update_doc),
	Rule("/document/<doctype>/<path:name>/", methods=["DELETE"], endpoint=delete_doc),
	Rule(
		"/document/<doctype>/<path:name>/method/<method>/",
		methods=["GET", "POST", "QUERY"],
		endpoint=execute_doc_method,
	),
	# Collection level APIs
	Rule("/doctype/<doctype>/meta", methods=["GET"], endpoint=get_meta),
	Rule("/doctype/<doctype>/count", methods=["GET", "QUERY"], endpoint=count),
]
