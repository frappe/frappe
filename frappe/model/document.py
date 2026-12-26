# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import copy
import datetime
import functools
import hashlib
import inspect
import itertools
import json
import re
import time
import warnings
import weakref
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from functools import cached_property, wraps
from types import MappingProxyType
from typing import (
	TYPE_CHECKING,
	Any,
	ClassVar,
	Literal,
	Optional,
	Self,
	TypeAlias,
	TypeVar,
	Union,
	overload,
	override,
)

from werkzeug.exceptions import NotFound

import frappe
from frappe import _, _dict, is_whitelisted, msgprint
from frappe.automation_engine.dispatch import run_automations
from frappe.core.doctype.file.utils import relink_mismatched_files
from frappe.core.doctype.server_script.server_script_utils import run_server_script_for_doc_event
from frappe.database.utils import commit_after_response
from frappe.desk.form.document_follow import _follow_document
from frappe.integrations.doctype.webhook import run_webhooks
from frappe.model import (
	child_table_fields,
	datetime_fields,
	default_fields,
	display_fieldtypes,
	float_like_fields,
	get_permitted_fields,
	numeric_fieldtypes,
	optional_fields,
	table_fields,
)
from frappe.model.docstatus import DocStatus
from frappe.model.dynamic_links import invalidate_distinct_link_doctypes
from frappe.model.naming import set_new_name, validate_name
from frappe.model.utils import is_virtual_doctype, simple_singledispatch
from frappe.model.utils.link_count import notify_link_count
from frappe.modules import load_doctype_module
from frappe.types import DF
from frappe.types.filter import FilterSignature
from frappe.utils import (
	cast_fieldtype,
	cint,
	compare,
	cstr,
	date_diff,
	file_lock,
	flt,
	get_table_name,
	is_a_property,
	now,
	sanitize_html,
	strip_html,
)
from frappe.utils.data import get_absolute_url, get_datetime, get_timedelta, getdate
from frappe.utils.defaults import get_not_null_defaults
from frappe.utils.html_utils import escape_unfinished_tags, has_html_tags, unescape_html

if TYPE_CHECKING:
	from typing import Self

	from frappe.core.doctype.docfield.docfield import DocField


D = TypeVar("D", bound="Document")
DatetimeTypes = datetime.date | datetime.datetime | datetime.time | datetime.timedelta


max_positive_value = {"smallint": 2**15 - 1, "int": 2**31 - 1, "bigint": 2**63 - 1}

# Sentinel object for cache miss detection in bulk link validation
# Used to distinguish between "not in cache" and "cached as None (does not exist)"
_NOT_IN_CACHE = object()


def _fetch_link_values(doctype: str, docname: str, fields: tuple, meta) -> dict | None:
	"""Fetch link field values from database with fallback logic.

	This helper encapsulates the repeated DB query pattern:
	1. Try get_value with cache=True
	2. If not found, retry without cache (handles negative caching)
	3. For virtual doctypes, use frappe.get_doc instead

	Args:
	    doctype: Target DocType
	    docname: Document name to fetch
	    fields: Tuple of field names to fetch
	    meta: Meta object for the doctype

	Returns:
	    Dict of field values or None if document doesn't exist
	"""
	if not meta.get("is_virtual"):
		values = frappe.db.get_value(doctype, docname, fields, as_dict=True, cache=True, order_by=None)
		if not values:
			values = frappe.db.get_value(doctype, docname, fields, as_dict=True, order_by=None)
	else:
		try:
			values = frappe.get_doc(doctype, docname).as_dict()
		except frappe.DoesNotExistError:
			values = None
	return values


DOCTYPE_TABLE_FIELDS = [
	_dict(fieldname="fields", options="DocField"),
	_dict(fieldname="permissions", options="DocPerm"),
	_dict(fieldname="actions", options="DocType Action"),
	_dict(fieldname="links", options="DocType Link"),
	_dict(fieldname="states", options="DocType State"),
]

TABLE_DOCTYPES_FOR_DOCTYPE = MappingProxyType({df["fieldname"]: df["options"] for df in DOCTYPE_TABLE_FIELDS})

# child tables cannot have child tables
TABLE_DOCTYPES_FOR_CHILD_TABLES = MappingProxyType({})

DOCTYPES_FOR_DOCTYPE = {"DocType", *TABLE_DOCTYPES_FOR_DOCTYPE.values()}


def _reduce_extended_instance(doc):
	"""Make extended class instances pickle-able.

	Stores __bases__ for reconstructing the extended class during unpickling.
	Respects the __getstate__ method for proper state handling.
	"""
	return (_reconstruct_extended_instance, (type(doc).__bases__,), doc.__getstate__())


def _reconstruct_extended_instance(bases):
	"""Reconstruct an extended class instance during unpickling."""
	extended_class = _create_extended_class(bases)
	return extended_class.__new__(extended_class)


def get_controller(doctype):
	"""Return the locally cached **class** object of the given DocType.

	For `custom` type, return `frappe.model.document.Document`.

	:param doctype: DocType name as string.
	"""

	site_controllers = frappe.controllers.setdefault(frappe.local.site, {})
	if doctype not in site_controllers:
		site_controllers[doctype] = import_controller(doctype)

	return site_controllers[doctype]


def import_controller(doctype):
	from frappe.utils.nestedset import NestedSet

	module_name = "Core"
	if doctype not in DOCTYPES_FOR_DOCTYPE:
		doctype_info = frappe.db.get_value("DocType", doctype, ("module", "custom", "is_tree"), as_dict=True)
		if doctype_info:
			if doctype_info.custom:
				return NestedSet if doctype_info.is_tree else Document
			module_name = doctype_info.module

	module_path = None
	class_overrides = frappe.get_hooks("override_doctype_class")

	module = load_doctype_module(doctype, module_name)
	classname = doctype.replace(" ", "").replace("-", "")
	class_ = getattr(module, classname, None)

	if class_overrides and class_overrides.get(doctype):
		import_path = class_overrides[doctype][-1]
		module_path, custom_classname = import_path.rsplit(".", 1)
		custom_module = frappe.get_module(module_path)
		custom_class_ = getattr(custom_module, custom_classname, None)
		if not issubclass(custom_class_, class_):
			original_class_path = frappe.bold(f"{class_.__module__}.{class_.__name__}")
			frappe.throw(
				f"{doctype}: {frappe.bold(import_path)} must be a subclass of {original_class_path}",
				title=_("Invalid Override"),
			)
		class_ = custom_class_

	if class_ is None:
		raise ImportError(
			doctype
			if module_path is None
			else f"{doctype}: {classname} does not exist in module {module_path}"
		)

	if not issubclass(class_, Document):
		raise ImportError(f"{doctype}: {classname} is not a subclass of Document")

	class_ = _resolve_controller(class_)
	class_ = _get_extended_class(class_, doctype)
	return _update_computed_ct_props(class_, doctype)


def _resolve_controller(class_):
	"""Let a controller pick its concrete class per site via `resolve_controller`.

	The result is cached per site by `get_controller`."""
	if resolve := getattr(class_, "resolve_controller", None):
		resolved = resolve()
		if not (isinstance(resolved, type) and issubclass(resolved, class_)):
			raise ImportError(
				f"{class_.__name__}.resolve_controller returned {resolved!r}, "
				f"which is not a subclass of {class_.__name__}"
			)
		return resolved
	return class_


def _update_computed_ct_props(class_, doctype):
	if doctype in DOCTYPES_FOR_DOCTYPE or getattr(class_, "_computed_ct_props_updated", False):
		return class_

	meta = frappe.get_meta(doctype)
	for df in meta.get_table_fields(include_computed=True):
		if df.is_virtual:
			_update_computed_ct_prop(class_, df)

	class_._computed_ct_props_updated = True
	return class_


def _update_computed_ct_prop(class_, df):
	fieldname = df.fieldname
	original_prop = getattr(class_, fieldname, None)

	def computed_ct_prop(self):
		if original_prop and is_a_property(original_prop):
			value = original_prop.__get__(self, type(self))

		elif options := getattr(df, "options", None):
			value = self._evaluate_virtual_field_options(options)

		else:
			# no property or options found
			# to compare, default value is None for non-child table virtual fields
			value = []

		# converting to document objects + caching
		self.set(fieldname, value)
		return self.__dict__[fieldname]

	setattr(class_, fieldname, property(computed_ct_prop))


def _get_extended_class(base_class, doctype):
	"""Create an extended class by mixing extension classes with the base class.

	Args:
		base_class: The base document class
		doctype: The doctype name

	Returns:
		Extended class that combines all extension classes with the base class
	"""

	extensions = frappe.get_hooks("extend_doctype_class", {}).get(doctype)
	if not extensions:
		return base_class

	# Get extension classes in reverse order using frappe.get_attr
	extension_classes = []
	for extension_path in reversed(extensions):
		try:
			extension_class = frappe.get_attr(extension_path)
		except Exception as e:
			raise ImportError(
				"Error retrieving extension class from path:\n{0}".format(extension_path)
			) from e

		extension_classes.append(extension_class)

	# Create the extended class by combining extension classes with base class
	# Extension classes come first in MRO, then base class
	return _create_extended_class((*extension_classes, base_class))


# cached to avoid recreating the same class multiple times during unpickling
# safe to cache, classes on file don't change at runtime
@functools.cache
def _create_extended_class(bases):
	"""Create an extended class from base classes.

	Args:
		bases: Tuple of base classes (extension classes first, then the controller class)

	Returns:
		Extended class combining all bases with pickle support
	"""
	base_class = bases[-1]
	return type(
		f"Extended{base_class.__name__}",
		bases,
		{
			"__reduce__": _reduce_extended_instance,
			"__module__": base_class.__module__,
		},
	)


DOCUMENT_LOCK_EXPIRY = 3 * 60 * 60  # All locks expire in 3 hours automatically
DOCUMENT_LOCK_SOFT_EXPIRY = 30 * 60  # Let users force-unlock after 30 minutes
_POSITIONAL_PARAM_KINDS = frozenset(
	(inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
)


@functools.cache
def _accepts_method_argument(f: Callable) -> bool:
	"""Return True if the doc event handler expects the `method` argument."""
	signature = inspect.signature(f)
	kinds = [p.kind for p in signature.parameters.values()]
	if any(kind == inspect.Parameter.VAR_POSITIONAL for kind in kinds):
		return True

	if sum(1 for kind in kinds if kind in _POSITIONAL_PARAM_KINDS) > 1:
		return True

	return False


type _SingleDocument = "Document"
type _NewDocument = "Document"


@overload
def get_doc(document: "Document", /) -> "Document":
	pass


@overload
def get_doc(doctype: str, /) -> _SingleDocument:
	"""Retrieve Single DocType from DB, doctype must be positional argument."""
	pass


@overload
def get_doc(
	doctype: str, name: str, /, *, for_update: bool | None = None, check_permission: str | bool | None = None
) -> "Document":
	"""Retrieve DocType from DB, doctype and name must be positional argument."""
	pass


@overload
def get_doc(**kwargs: dict) -> "_NewDocument":
	"""Initialize document from kwargs.
	Not recommended. Use `frappe.new_doc` instead."""
	pass


@overload
def get_doc(documentdict: dict) -> "_NewDocument":
	"""Create document from dict.
	Not recommended. Use `frappe.new_doc` instead."""
	pass


@simple_singledispatch
def get_doc(*args, **kwargs) -> "Document":
	"""Return a `frappe.model.Document` object.

	:param arg1: Document dict or DocType name.
	:param arg2: [optional] document name.
	:param for_update: [optional] select document for update.

	There are multiple ways to call `get_doc`

	        # will fetch the latest user object (with child table) from the database
	        user = get_doc("User", "test@example.com")

	        # create a new object
	        user = get_doc({
	                "doctype":"User"
	                "email_id": "test@example.com",
	                "roles: [
	                        {"role": "System Manager"}
	                ]
	        })

	        # create new object with keyword arguments
	        user = get_doc(doctype='User', email_id='test@example.com')

	        # select a document for update
	        user = get_doc("User", "test@example.com", for_update=True)
	"""
	if not args and kwargs:
		return get_doc_from_dict(kwargs)
	else:
		raise ValueError("First non keyword argument must be a string or dict")


@get_doc.register(str)
def get_doc_str(doctype: str, name: str | None = None, **kwargs) -> "Document":
	# if no name: it's a single
	if controller := get_controller(doctype):
		doc = controller(doctype, name, **kwargs)
		return get_doc_permission_check(doc, kwargs.get("check_permission"))

	raise ImportError(doctype)


@get_doc.register(MappingProxyType)  # global test record
def get_doc_from_mapping_proxy(data: MappingProxyType, **kwargs) -> "Document":
	return get_doc_from_dict(dict(data), **kwargs)


@get_doc.register(dict)
def get_doc_from_dict(data: dict[str, Any], **kwargs) -> "Document":
	if "doctype" not in data:
		raise ValueError('"doctype" is a required key')
	if controller := get_controller(data["doctype"]):
		doc = controller(**data)
		return get_doc_permission_check(doc, kwargs.get("check_permission"))
	raise ImportError(data["doctype"])


def read_doc(doctype: str, name: str | int | dict | None = None, /) -> "Document":
	"""Return a document as the current user is allowed to see it.

	Raises `frappe.PermissionError` without read permission, then removes the fields the user can't
	read and masks masked fields. Use it for documents sent to the user. The returned document can't
	be saved; use `frappe.get_doc` for documents you change.

	:param doctype: DocType of the document.
	:param name: Name of the document, or filters to find it. Omit it for a Single DocType.
	"""
	doc = get_doc(doctype) if name is None else get_doc(doctype, name)
	doc.check_permission("read")
	doc.apply_fieldlevel_read_permissions()
	return doc


def _get_cached_link_value(doctype: str, name, field_tuple: tuple) -> dict | None:
	"""Row an earlier link validation or `get_value(cache=True)` cached in this transaction."""
	if not isinstance(name, str):
		return None
	rows = frappe.db.value_cache[doctype][name].get(field_tuple)
	# get_value caches tuples too, under the same key
	if rows and isinstance(rows[0], dict):
		return rows[0]


def get_lazy_doc(
	doctype: str, name: str, *, for_update=None, check_permission: str | bool | None = None
) -> "Document":
	if doctype == "DocType":
		warnings.warn("DocType doesn't support lazy loading", stacklevel=1)
		return get_doc(doctype, name, check_permission=check_permission)

	if controller := get_lazy_controller(doctype):
		doc = controller(doctype, name, for_update=for_update)
		return get_doc_permission_check(doc, check_permission)
	raise ImportError(doctype)


def get_docs(
	doctype: str,
	filters: dict | None = None,
	*,
	chunk_size: int = 1000,
	limit: int | None = None,
	limit_start: int = 0,
	order_by: str = "creation asc",
	as_iterator: bool = False,
	for_update: bool = False,
	distinct: bool = False,
) -> list["Document"] | Generator["Document"]:
	"""Fetch fully instantiated Document objects from the database.

	Returns a list of Documents by default. Pass `as_iterator=True` to get
	a chunked generator that yields a list of Documents per chunk to reduce memory usage.

	:param doctype: DocType of the records to fetch.
	:param filters: Dict or list of filters to apply.
	:param chunk_size: Number of records to fetch in each chunk if using `as_iterator`.
	:param limit: Maximum total number of records to fetch.
	:param limit_start: Start results at record #. Default 0.
	:param order_by: Order By string, e.g. `creation desc`.
	:param as_iterator: If True, returns a iterator yielding Documents.
	:param for_update: If True, locks the fetched rows for update.
	:param distinct: If True, return distinct rows.


	Note: Chunk size controls memory usage vs # of queries tradeoff. Using chunk size larger than
	10,000 is not advisable.
	"""
	if is_virtual_doctype(doctype):
		frappe.throw(_("Virtual DocType {0} cannot be fetched in bulk.").format(doctype))

	meta = frappe.get_meta(doctype)

	if meta.issingle:
		frappe.throw(_("Single DocType {0} cannot be fetched in bulk.").format(doctype))

	if limit_start and limit is None:
		frappe.throw(_("limit cannot be None when limit_start is used"))

	if not order_by:
		# Sort order is mandatory for iterator logic
		order_by = "name asc"

	child_tables = [
		(df.fieldname, df.options) for df in meta.get_table_fields() if not is_virtual_doctype(df.options)
	]
	controller = get_controller(doctype)
	lock_rows = for_update and frappe.db.db_type != "sqlite"

	iterator = _get_docs_generator(
		doctype,
		controller,
		child_tables,
		filters=filters,
		chunk_size=chunk_size,
		limit_start=limit_start,
		order_by=order_by,
		for_update=for_update,
		lock_rows=lock_rows,
		distinct=distinct,
	)

	iterator = itertools.islice(iterator, limit)

	if as_iterator:
		return iterator
	return list(iterator)


def _get_docs_generator(
	doctype,
	controller,
	child_tables,
	*,
	filters,
	chunk_size,
	limit_start,
	order_by,
	for_update,
	lock_rows,
	distinct,
) -> Generator["Document"]:
	offset = limit_start

	while True:
		chunk_data = _fetch_rows(
			doctype,
			filters=filters,
			order_by=order_by,
			limit=chunk_size,
			offset=offset,
			for_update=lock_rows,
			child_tables=child_tables,
			distinct=distinct,
		)
		if not chunk_data:
			break
		yield from _build_document_objects(controller, chunk_data, for_update)
		offset += chunk_size


def _fetch_rows(doctype, *, filters, order_by, limit, offset, for_update, child_tables, distinct=False):
	kwargs = {}
	if limit is not None:
		kwargs["limit"] = limit
	if offset:
		kwargs["offset"] = offset

	data = frappe.qb.get_query(
		table=doctype,
		filters=filters or {},
		fields=["*"],
		order_by=order_by,
		for_update=for_update,
		distinct=distinct,
		**kwargs,
	).run(as_dict=True)

	if not data:
		return []

	for row in data:
		row["doctype"] = doctype

	fetched_docs_by_name = {row.name: row for row in data}
	parent_names = list(fetched_docs_by_name.keys())

	for fieldname, child_doctype in child_tables:
		child_table_data = frappe.qb.get_query(
			table=child_doctype,
			filters={"parent": ("in", parent_names), "parenttype": doctype, "parentfield": fieldname},
			fields=["*"],
			order_by="idx asc",
			for_update=for_update,
		).run(as_dict=True)

		for child in child_table_data:
			child["doctype"] = child_doctype

		for parent_doc in fetched_docs_by_name.values():
			parent_doc[fieldname] = []

		for child in child_table_data:
			if child.parent in fetched_docs_by_name:
				fetched_docs_by_name[child.parent][fieldname].append(child)

	return list(fetched_docs_by_name.values())


def _build_document_objects(controller, data: list, for_update: bool):
	for row in data:
		doc = controller(row)
		if for_update:
			doc.flags.for_update = True
		yield doc


def get_doc_permission_check(doc: "Document", check_permission: str | bool | None = None) -> "Document":
	"""
	Checks permissions for the given document, if specified.

	:param doc: The document to check permissions for.
	:param check_permission: The permission to check for, default is "read" if truthy.
	:return: The document with permissions checked.
	"""
	if check_permission:
		if isinstance(check_permission, str):
			doc.check_permission(check_permission)
		else:
			doc.check_permission("read")
	return doc


class DocsCollection[T]:
	"""APIs to manage collections of documents."""

	__slots__ = ("_owner_cls",)

	def __set_name__(self, owner: type, name: str) -> None:
		self._owner_cls = owner

	def __get__(self, instance, owner: type | None = None) -> "DocsCollection[T]":
		if instance is not None:
			raise AttributeError(
				f"`docs` isn't accessible via {type(instance).__name__} instances; use the class instead."
			)
		# Bind the actual accessing class so subclasses report their own doctype.
		bound = DocsCollection.__new__(DocsCollection)
		bound._owner_cls = owner or self._owner_cls
		return bound

	@property
	def _doctype(self) -> str:
		doctype = getattr(self._owner_cls, "_DOCTYPE_NAME", None)
		if not doctype:
			raise AttributeError(
				f"{self._owner_cls.__name__} does not define `_DOCTYPE_NAME`; "
				"controller class must declare its DocType name to use `docs`."
			)
		return doctype

	def get(
		self,
		name: str | int | None = None,
		*,
		cached: bool = False,
		lazy: bool = False,
		for_update: bool = False,
		check_permission: str | bool | None = None,  # TODO: Default to true?
	) -> T:
		"""Fetch a single document of this DocType by name (or filter dict)."""
		if cached and lazy:
			raise ValueError("`cached` and `lazy` are mutually exclusive")

		if not isinstance(name, str | int | None):
			raise ValueError("`name` has to be a string or integer or None.")

		if lazy:
			return get_lazy_doc(self._doctype, name, for_update=for_update, check_permission=check_permission)
		if cached:
			return get_cached_doc(self._doctype, name)
		return get_doc(self._doctype, name, for_update=for_update, check_permission=check_permission)

	def last(
		self,
		filters: FilterSignature | None = None,
		order_by: str = "creation desc",
		*,
		for_update: bool = False,
	) -> T:
		"""Return the most recently created document, optionally filtered."""
		return get_last_doc(self._doctype, filters=filters, order_by=order_by, for_update=for_update)

	def filter(
		self,
		filters: dict | None = None,
		*,
		chunk_size: int = 1000,
		limit: int | None = None,
		limit_start: int = 0,
		order_by: str = "creation asc",
		as_iterator: bool = False,
		for_update: bool = False,
		distinct: bool = False,
	) -> list[T] | Generator[T]:
		"""Return all documents matching `filters`."""
		return get_docs(
			self._doctype,
			filters=filters,
			chunk_size=chunk_size,
			limit=limit,
			limit_start=limit_start,
			order_by=order_by,
			as_iterator=as_iterator,
			for_update=for_update,
			distinct=distinct,
		)

	def new(self, **kwargs) -> T:
		"""Create a new (unsaved) document with the given field values."""
		return new_doc(self._doctype, **kwargs)


# Keeps `super(Document, self).__init__(d)` working in controllers written before `Document.init_from_dict`.
class _DocumentBase:
	def __init__(self, d):
		from frappe.deprecation_dumpster import deprecation_warning

		deprecation_warning(
			"2026-10-19",
			"v17",
			"`super(Document, self).__init__(d)` is deprecated, use `self.init_from_dict(d)` instead.",
		)
		self.init_from_dict(d)


class Document(_DocumentBase):
	"""All controllers inherit from `Document`."""

	_DOCTYPE_NAME: ClassVar[str | None] = None
	insert_in_bulk: ClassVar[bool] = False
	docs: "DocsCollection[Self]" = DocsCollection()

	doctype: DF.Data
	name: DF.Data | None
	flags: frappe._dict[str, Any]
	owner: DF.Link
	creation: DF.Datetime
	modified: DF.Datetime
	modified_by: DF.Link
	idx: DF.Int

	def __init__(self, *args, **kwargs):
		"""Constructor.

		:param arg1: DocType name as string, document **dict**, or DocRef object
		:param arg2: Document name, if `arg1` is DocType name.

		If DocType name and document name are passed, the object will load
		all values (including child documents) from the database.
		"""
		self.doctype = None
		self.name = None
		self.flags = frappe._dict()
		if args:
			first_arg = args[0]
			if isinstance(first_arg, str):
				self.doctype = first_arg
				self.name = first_arg if len(args) == 1 else args[1]

				# for_update is set in flags to avoid changing load_from_db signature
				# since it is used in virtual doctypes and inherited in child classes
				self.flags.for_update = kwargs.get("for_update", False)
				self.load_from_db()
				return

			if isinstance(first_arg, dict):
				kwargs = first_arg

		if kwargs:
			self.init_from_dict(kwargs)
			self.init_child_tables()
			self.init_valid_columns()
			return

		raise ValueError("Illegal arguments")

	def init_from_dict(self, d: dict) -> None:
		"""Set values from `d` on this document without loading anything from the database."""
		if d.get("doctype"):
			self.doctype = d["doctype"]

		self.update(d)
		self.dont_update_if_missing = []

		if hasattr(self, "__setup__"):
			self.__setup__()

	@property
	def is_locked(self):
		signature = self.get_signature()
		if not file_lock.lock_exists(signature):
			return False

		if file_lock.lock_age(signature) > DOCUMENT_LOCK_EXPIRY:
			return False

		return True

	def load_from_db(self) -> "Self":
		"""Load document and children from database and create properties
		from fields"""

		is_doctype = self.doctype == "DocType"

		self.flags.ignore_children = True
		if not is_doctype and self.meta.issingle:
			single_doc = frappe.db.get_singles_dict(self.doctype, for_update=self.flags.for_update)
			if not single_doc:
				single_doc = frappe.new_doc(self.doctype, as_dict=True)
				del single_doc["__islocal"]
			single_doc["name"] = self.doctype

			self.init_from_dict(single_doc)
			self.init_valid_columns()
			self._fix_numeric_types()

		else:
			if not is_doctype and isinstance(self.name, str | int):
				for_update = ""
				if self.flags.for_update and frappe.db.db_type != "sqlite":
					for_update = "FOR UPDATE"
				# Fast path - use raw SQL to avoid QB/ORM overheads.
				d = frappe.db.sql(
					"SELECT * FROM {table_name} WHERE `name` = %s {for_update}".format(
						table_name=get_table_name(self.doctype, wrap_in_backticks=True),
						for_update=for_update,
					),
					(self.name),
					as_dict=True,
				)
				d = d[0] if d else d
			else:
				d = frappe.db.get_value(
					doctype=self.doctype,
					filters=self.name,
					fieldname="*",
					for_update=self.flags.for_update,
					as_dict=True,
				)

			if not d:
				frappe.throw(
					_("{0} {1} not found").format(_(self.doctype), self.name),
					frappe.DoesNotExistError(doctype=self.doctype),
				)

			self.init_from_dict(d)
		self.flags.pop("ignore_children", None)
		self.flags.pop("read_permissions_applied", None)

		assert self.name, "document must have a name after loading from db"

		self.load_children_from_db()

		# sometimes __setup__ can depend on child values, hence calling again at the end
		if hasattr(self, "__setup__"):
			self.__setup__()

		return self

	def mask_fields(self):
		from frappe.model.utils.mask import mask_field_value

		mask_fields = frappe.get_meta(self.doctype).get_masked_fields()

		if mask_fields:
			# Flag masked fields so get_valid_dict() does not cast the XXXXXXXX placeholder
			# back to 0 for numeric fieldtypes when serializing the response.
			self.flags.masked_fieldnames = {field.fieldname for field in mask_fields}

		for field in mask_fields:
			val = self.get(field.fieldname)
			self.set(field.fieldname, mask_field_value(field, val))

		for table_field in self.meta.get_table_fields():
			child_mask_fields = frappe.get_meta(table_field.options).get_masked_fields(
				parenttype=self.doctype
			)
			if not child_mask_fields:
				continue

			masked_fieldnames = {field.fieldname for field in child_mask_fields}
			for row in self.get(table_field.fieldname) or []:
				row.flags.masked_fieldnames = masked_fieldnames
				for field in child_mask_fields:
					row.set(field.fieldname, mask_field_value(field, row.get(field.fieldname)))

	def load_children_from_db(self):
		is_doctype = self.doctype == "DocType"

		for fieldname, child_doctype in self._table_fieldnames.items():
			# Make sure not to query the DB for a child table, if it is a virtual one.
			if not is_doctype and is_virtual_doctype(child_doctype):
				# Remove cache so that the virtual field loads again
				self.__dict__.pop(fieldname, None)
				continue

			if is_doctype:
				# This special handling is required because of bootstrapping code that doesn't
				# handle failures correctly.
				children = frappe.db.get_values(
					child_doctype,
					{"parent": self.name, "parenttype": self.doctype, "parentfield": fieldname},
					"*",
					as_dict=True,
					order_by="idx asc",
					for_update=self.flags.for_update,
				)
			else:
				children = self._load_child_table_from_db(fieldname, child_doctype)

			if children is None:
				children = []

			self.set(fieldname, children)

		return self

	def _load_child_table_from_db(self, fieldname, child_doctype):
		for_update = ""
		if self.flags.for_update and frappe.db.db_type != "sqlite":
			for_update = "FOR UPDATE"
		# Fast pass for all other doctypes - using raw SQL
		return frappe.db.sql(
			"""SELECT * FROM {table_name}
			WHERE `parent`= %(parent)s
				AND `parenttype`= %(parenttype)s
				AND `parentfield`= %(parentfield)s
			ORDER BY `idx` ASC {for_update}""".format(
				table_name=get_table_name(child_doctype, wrap_in_backticks=True),
				for_update=for_update,
			),
			{"parent": str(self.name), "parenttype": self.doctype, "parentfield": fieldname},
			as_dict=True,
		)

	def reload(self) -> "Self":
		"""Reload document from database"""
		return self.load_from_db()

	def get_latest(self):
		if not getattr(self, "_doc_before_save", None):
			self.load_doc_before_save()

		return self._doc_before_save

	def check_permission(self, permtype="read", permlevel=None):
		"""Raise `frappe.PermissionError` if not permitted"""
		if not self.has_permission(permtype):
			self._handle_permission_failure(permtype)

	def has_permission(self, permtype="read", *, debug=False, user=None) -> bool:
		"""
		Call `frappe.permissions.has_permission` if `ignore_permissions` flag isn't truthy

		:param permtype: `read`, `write`, `submit`, `cancel`, `delete`, etc.
		"""

		if self.flags.ignore_permissions:
			return True

		import frappe.permissions

		return frappe.permissions.has_permission(self.doctype, permtype, self, debug=debug, user=user)

	def _handle_permission_failure(self, perm_type):
		from frappe.permissions import check_doctype_permission

		parent_doctype = self.get("parenttype") if self.meta.istable else None
		check_doctype_permission(parent_doctype or self.doctype, perm_type)
		self.raise_no_permission_to(perm_type)

	def raise_no_permission_to(self, perm_type):
		"""Raise `frappe.PermissionError`."""
		doctype, name = self.doctype, self.name
		if self.meta.istable and self.get("parenttype"):
			doctype, name = self.parenttype, self.parent

		frappe.flags.error_message = _(
			"You need the '{0}' permission on {1} {2} to perform this action."
		).format(
			_(perm_type),
			frappe.bold(_(doctype)),
			name or "",
		)
		raise frappe.PermissionError

	def insert(
		self,
		ignore_permissions=None,
		ignore_links=None,
		ignore_if_duplicate=False,
		ignore_mandatory=None,
		set_name=None,
		set_child_names=True,
	) -> "Self":
		"""Insert the document in the database (as a new document).
		This will check for user permissions and execute `before_insert`,
		`validate`, `on_update`, `after_insert` methods if they are written.

		:param ignore_permissions: Do not check permissions if True.
		:param ignore_links: Do not check validity of links if True.
		:param ignore_if_duplicate: Do not raise error if a duplicate entry exists.
		:param ignore_mandatory: Do not check missing mandatory fields if True.
		:param set_name: Name to set for the document, if valid.
		:param set_child_names: Whether to set names for the child documents.
		"""
		if self.flags.in_print:
			return self

		self.flags.notifications_executed = []

		if ignore_permissions is not None:
			self.flags.ignore_permissions = ignore_permissions

		if ignore_links is not None:
			self.flags.ignore_links = ignore_links

		if ignore_mandatory is not None:
			self.flags.ignore_mandatory = ignore_mandatory

		self.set("__islocal", True)

		self._set_defaults()
		self.set_user_and_timestamp()
		self.set_docstatus()
		self.check_permission("create")
		self.check_if_latest()
		self._validate_links()
		self.run_method("before_insert")
		self.set_new_name(set_name=set_name, set_child_names=set_child_names)
		self.set_parent_in_children()
		self.validate_higher_perm_levels()

		self.flags.in_insert = True
		self.run_before_save_methods()
		self._validate()
		self.set_docstatus()
		self.flags.in_insert = False

		# run validate, on update etc.

		# parent
		if getattr(self.meta, "issingle", 0):
			self.update_single(self.get_valid_dict(ignore_virtual=True))
		else:
			self.db_insert(ignore_if_duplicate=ignore_if_duplicate)

		# children
		if not getattr(self.meta, "is_virtual", False):
			db_insert_children(self)

		self.reset_computed_child_tables()
		self.run_method("after_insert")
		self.flags.in_insert = True

		if self.get("amended_from"):
			self.validate_amended_from()
			self.copy_attachments_from_amended_from()

		relink_mismatched_files(self)
		self.run_post_save_methods()
		self.flags.in_insert = False

		# delete __islocal
		if hasattr(self, "__islocal"):
			delattr(self, "__islocal")

		# clear unsaved flag
		if hasattr(self, "__unsaved"):
			delattr(self, "__unsaved")

		if not (frappe.flags.in_migrate or frappe.local.flags.in_install or frappe.flags.in_setup_wizard):
			if frappe.get_cached_value("User", frappe.session.user, "follow_created_documents"):
				_follow_document(self.doctype, self.name, frappe.session.user)
		return self

	def check_if_locked(self):
		if not self.creation or not self.is_locked:
			return

		# Allow unlocking if created more than 60 minutes ago
		primary_action = None
		if file_lock.lock_age(self.get_signature()) > DOCUMENT_LOCK_SOFT_EXPIRY:
			primary_action = {
				"label": "Force Unlock",
				"server_action": "frappe.model.document.unlock_document",
				"hide_on_success": True,
				"args": {
					"doctype": self.doctype,
					"name": self.name,
				},
			}

		frappe.throw(
			_(
				"This document is currently locked and queued for execution. Please try again after some time."
			),
			title=_("Document Queued"),
			primary_action=primary_action,
			exc=frappe.DocumentLockedError,
		)

	def save(self, *args, **kwargs) -> "Self":
		"""Wrapper for _save"""
		return self._save(*args, **kwargs)

	def _save(self, ignore_permissions=None, ignore_version=None) -> "Self":
		"""Save the current document in the database in the **DocType**'s table or
		`tabSingles` (for single types).

		This will check for user permissions and execute
		`validate` before updating, `on_update` after updating triggers.

		:param ignore_permissions: Do not check permissions if True.
		:param ignore_version: Do not save version if True."""
		if self.flags.in_print:
			return self

		self.flags.notifications_executed = []

		if ignore_permissions is not None:
			self.flags.ignore_permissions = ignore_permissions

		self.flags.ignore_version = frappe.in_test if ignore_version is None else ignore_version

		if self.get("__islocal") or not self.get("name"):
			return self.insert()

		if self.flags.read_permissions_applied:
			frappe.throw(
				_("{0} {1} has fields removed for reading and can't be saved.").format(
					_(self.doctype), self.name
				),
				title=_("Not Allowed"),
			)

		self.check_if_locked()
		self._set_defaults()
		self._restore_masked_fields_from_db()
		self.check_permission("write", "save")

		self.set_user_and_timestamp()
		self.set_docstatus()
		self.check_if_latest()
		self.set_unknown_children_as_new()
		self.set_parent_in_children()
		self.set_name_in_children()

		self.validate_higher_perm_levels()
		self._validate_links()
		self.run_before_save_methods()

		if self._action != "cancel":
			self._validate()
		else:
			self.set_workflow_state_on_cancel()

		if self._action == "update_after_submit":
			self.validate_update_after_submit()

		self.set_docstatus()

		# parent
		if self.meta.issingle:
			self.update_single(self.get_valid_dict(ignore_virtual=True))
		else:
			self.db_update()

		self.update_children()
		self.reset_computed_child_tables()
		self.run_post_save_methods()

		# clear unsaved flag
		if hasattr(self, "__unsaved"):
			delattr(self, "__unsaved")

		return self

	def validate_amended_from(self):
		if frappe.db.get_value(self.doctype, self.get("amended_from"), "docstatus") != 2:
			message = _(
				"{0} cannot be amended because it is not cancelled. Please cancel the document before creating an amendment."
			).format(frappe.utils.get_link_to_form(self.doctype, self.get("amended_from")))
			frappe.throw(message, title=_("Amendment Not Allowed"))

	def copy_attachments_from_amended_from(self):
		"""Copy attachments from `amended_from`"""
		from frappe.desk.form.load import get_attachments

		# loop through attachments
		for attach_item in get_attachments(self.doctype, self.amended_from):
			# save attachments to new doc
			_file = frappe.get_doc(
				{
					"doctype": "File",
					"file_url": attach_item.file_url,
					"file_name": attach_item.file_name,
					"attached_to_name": self.name,
					"attached_to_doctype": self.doctype,
					"attached_to_field": attach_item.attached_to_field,
					"folder": attach_item.folder or "Home/Attachments",
					"is_private": attach_item.is_private,
				}
			)
			_file.save()

	def update_children(self):
		"""update child tables"""
		if getattr(self.meta, "is_virtual", False):
			# Virtual doctypes manage their own children
			return

		for df in self.meta.get_table_fields():
			self.update_child_table(df.fieldname, df)

	def update_child_table(self, fieldname: str, df: "DocField" | None = None):
		"""sync child table for given fieldname"""
		df: DocField = df or self.meta.get_field(fieldname)
		if df.is_virtual:
			return
		all_rows = self.get(df.fieldname)

		# delete rows that do not match the ones in the document
		# if the doctype isn't in ignore_children_type flag and isn't virtual
		if not (
			df.options in (self.flags.ignore_children_type or ())
			or frappe.get_meta(df.options).is_virtual == 1
		):
			existing_row_names = [row.name for row in all_rows if row.name and not row.is_new()]

			from frappe.utils.password import delete_child_row_passwords

			removed_rows = {"parent": str(self.name), "parenttype": self.doctype, "parentfield": fieldname}
			if existing_row_names:
				removed_rows["name"] = ("not in", existing_row_names)

			delete_child_row_passwords(df.options, removed_rows)
			frappe.db.delete(df.options, removed_rows)

		# update / insert
		for d in all_rows:
			d: Document
			d.db_update()

	def reset_computed_child_tables(self):
		"""Reset computed child tables so that they are reloaded next time"""
		for df in self.meta.get_table_fields(include_computed=True):
			if df.is_virtual:
				self.__dict__.pop(df.fieldname, None)

	def get_doc_before_save(self) -> "Self":
		return getattr(self, "_doc_before_save", None)

	def has_value_changed(self, fieldname):
		"""Return True if value has changed before and after saving."""
		from datetime import date, datetime, timedelta

		previous = self.get_doc_before_save()

		if not previous:
			return True

		previous_value = previous.get(fieldname)
		current_value = self.get(fieldname)

		if isinstance(previous_value, datetime):
			current_value = get_datetime(current_value)
		elif isinstance(previous_value, date):
			current_value = getdate(current_value)
		elif isinstance(previous_value, timedelta):
			current_value = get_timedelta(current_value)

		return previous_value != current_value

	def get_value_before_save(self, fieldname):
		"""Returns value of a field before saving

		Note: This function only works in save context like doc.save, doc.submit.
		"""
		previous = self.get_doc_before_save()
		if not previous:
			return
		return previous.get(fieldname)

	def set_new_name(self, force=False, set_name=None, set_child_names=True):
		"""Calls `frappe.naming.set_new_name` for parent and child docs."""

		if self.flags.name_set and not force:
			if set_child_names:
				self.set_name_in_children()
			return

		autoname = self.meta.autoname or ""

		# If autoname has set as Prompt (name)
		if self.get("__newname") and autoname.lower() == "prompt":
			self.name = validate_name(self.doctype, self.get("__newname"))
		elif set_name:
			self.name = validate_name(self.doctype, set_name)
		else:
			set_new_name(self)

		if set_child_names:
			# set name for children
			for d in self.get_all_children():
				set_new_name(d)

		self.flags.name_set = True
		assert self.name, "document name must be set after set_new_name"

	def get_title(self):
		"""Get the document title based on title_field or `title` or `name`"""
		return self.get(self.meta.get_title_field()) or ""

	def set_title_field(self):
		"""Set title field based on template"""

		def get_values():
			values = self.as_dict()
			# format values
			for key, value in values.items():
				if value is None:
					values[key] = ""
			return values

		if self.meta.get("title_field") == "title":
			df = self.meta.get_field(self.meta.title_field)

			if df.options:
				self.set(df.fieldname, df.options.format(**get_values()))
			elif self.is_new() and not self.get(df.fieldname) and df.default:
				# set default title for new transactions (if default)
				self.set(df.fieldname, df.default.format(**get_values()))

	def update_single(self, d):
		"""Updates values for Single type Document in `tabSingles`."""
		if self.meta.is_virtual:
			return

		frappe.db.delete("Singles", {"doctype": self.doctype})
		for field, value in d.items():
			if field != "doctype":
				frappe.db.sql(
					"""insert into `tabSingles` (doctype, field, value)
					values (%s, %s, %s)""",
					(self.doctype, field, value),
				)

		if self.doctype in frappe.db.value_cache:
			frappe.db.value_cache.pop(self.doctype, None)

	def set_user_and_timestamp(self):
		self._original_modified = self.modified
		keep = self.flags.keep_user_and_timestamp
		if not (keep and self.modified):
			self.modified = now()
			self.modified_by = frappe.session.user

		# We'd probably want the creation and owner to be set via API
		# or Data import at some point, that'd have to be handled here
		if self.is_new() and not (
			frappe.flags.in_install
			or frappe.flags.in_patch
			or frappe.flags.in_migrate
			or (keep and self.creation)
		):
			self.creation = self.modified
			self.owner = self.modified_by

		for d in self.get_all_children():
			d.modified = self.modified
			d.modified_by = self.modified_by
			if not d.owner:
				d.owner = self.owner
			if not d.creation:
				d.creation = self.creation

		frappe.flags.currently_saving.append((self.doctype, self.name))

	def set_docstatus(self):
		# docstatus property automatically sets a docstatus if not set
		docstatus = self.docstatus

		for d in self.get_all_children():
			d.set("docstatus", docstatus)

	def _validate(self):
		self._validate_mandatory()
		self._validate_data_fields()
		self._validate_selects()
		self._validate_non_negative()
		self._validate_min_max_value()
		self._fix_rating_value()
		self._validate_code_fields()
		self._sync_autoname_field()
		self._extract_images_from_text_editor()
		self._sanitize_content()
		self._save_passwords()
		self.validate_workflow()
		self._validate_length()

		for d in self.get_all_children():
			d._validate_data_fields()
			d._validate_selects()
			d._validate_non_negative()
			d._validate_min_max_value()
			d._fix_rating_value()
			d._validate_code_fields()
			d._sync_autoname_field()
			d._extract_images_from_text_editor()
			d._sanitize_content(getattr(self, "_action", None))
			d._save_passwords()
			d._validate_length()
		if self.is_new():
			# don't set fields like _assign, _comments for new doc
			for fieldname in optional_fields:
				self.set(fieldname, None)
		else:
			self.validate_set_only_once()

	def _validate_non_negative(self):
		def get_msg(df):
			if self.get("parentfield"):
				return "{} {} #{}: {} {}".format(
					frappe.bold(_(self.doctype)),
					_("Row"),
					self.idx,
					_("Value cannot be negative for"),
					frappe.bold(_(df.label, context=df.parent)),
				)
			else:
				return _("Value cannot be negative for {0}: {1}").format(
					_(df.parent), frappe.bold(_(df.label, context=df.parent))
				)

		for df in self.meta.get(
			"fields", {"non_negative": ("=", 1), "fieldtype": ("in", ["Int", "Float", "Currency", "Percent"])}
		):
			if flt(self.get(df.fieldname)) < 0:
				msg = get_msg(df)
				frappe.throw(msg, frappe.NonNegativeError, title=_("Negative Value"))

	def _validate_min_max_value(self):
		def get_msg(df, constraint):
			if self.get("parentfield"):
				return "{} {} #{}: {} {}".format(
					frappe.bold(_(self.doctype)),
					_("Row"),
					self.idx,
					constraint,
					frappe.bold(_(df.label, context=df.parent)),
				)
			else:
				return "{} {}: {}".format(
					constraint, _(df.parent), frappe.bold(_(df.label, context=df.parent))
				)

		for df in self.meta.get("fields", {"fieldtype": ("in", ["Int", "Float", "Currency", "Percent"])}):
			min_value = flt(df.get("min_value"))
			max_value = flt(df.get("max_value"))

			if df.fieldtype == "Int":
				min_value, max_value = cint(min_value), cint(max_value)

			if not (min_value or max_value):
				continue

			value = self.get(df.fieldname)
			if value in (None, ""):
				continue

			value = flt(value)

			if min_value and value < min_value:
				msg = get_msg(df, _("Value cannot be less than {0} for").format(frappe.bold(min_value)))
				frappe.throw(msg, title=_("Value is too small"))

			if max_value and value > max_value:
				msg = get_msg(df, _("Value cannot be more than {0} for").format(frappe.bold(max_value)))
				frappe.throw(msg, title=_("Value is too large"))

	def _fix_rating_value(self):
		for field in self.meta.get("fields", {"fieldtype": "Rating"}):
			value = self.get(field.fieldname)
			if not isinstance(value, float):
				value = flt(value)

			# Make sure rating is between 0 and 1
			self.set(field.fieldname, max(0, min(value, 1)))

	def validate_workflow(self):
		"""Validate if the workflow transition is valid"""
		from frappe.model.workflow import set_workflow_state_on_action, validate_workflow

		if frappe.flags.in_install == "frappe":
			return
		workflow = self.meta.get_workflow(self)
		if workflow:
			validate_workflow(self)
			if self._action != "save":
				set_workflow_state_on_action(self, workflow, self._action)

	def set_workflow_state_on_cancel(self):
		from frappe.model.workflow import set_workflow_state_on_action, validate_docstatus_change

		if workflow := self.meta.get_workflow(self):
			workflow_doc = frappe.get_cached_doc("Workflow", workflow)
			state_field = workflow_doc.workflow_state_field
			if self.get(state_field) == self._doc_before_save.get(state_field):
				validate_docstatus_change(self, workflow_doc)
			set_workflow_state_on_action(self, workflow, "cancel")

	def validate_set_only_once(self):
		"""Validate that fields are not changed if not in insert"""
		set_only_once_fields = self.meta.get_set_only_once_fields()

		if set_only_once_fields and self._doc_before_save:
			# document exists before saving
			for field in set_only_once_fields:
				fail = False
				value = self.get(field.fieldname)
				original_value = self._doc_before_save.get(field.fieldname)

				if field.fieldtype in table_fields:
					fail = not self.is_child_table_same(field.fieldname)
				elif field.fieldtype == "Datetime" and value and original_value:
					fail = get_datetime(value) != get_datetime(original_value)
				elif field.fieldtype in ("Date", "Datetime", "Time"):
					fail = str(value) != str(original_value)
				else:
					fail = value != original_value

				if fail:
					frappe.throw(
						_("Value cannot be changed for {0}").format(
							frappe.bold(self.meta.get_translated_label(field.fieldname))
						),
						exc=frappe.CannotChangeConstantError,
					)

		return False

	def is_child_table_same(self, fieldname):
		"""Validate child table is same as original table before saving"""

		if self.is_new():
			return False

		same = True
		value = self.get(fieldname)
		original_value = self._doc_before_save.get(fieldname)

		if len(original_value) != len(value):
			same = False
		else:
			# check all child entries
			for i, d in enumerate(original_value):
				new_child = value[i].as_dict(convert_dates_to_str=True)
				original_child = d.as_dict(convert_dates_to_str=True)

				# all fields must be same other than modified and modified_by
				for key in ("modified", "modified_by", "creation"):
					del new_child[key]
					del original_child[key]

				if original_child != new_child:
					same = False
					break

		return same

	def apply_fieldlevel_read_permissions(self):
		"""Remove values the user is not allowed to read, and mask fields per mask permissions."""
		if frappe.session.user == "Administrator":
			return

		self.flags.read_permissions_applied = True
		all_fields = self.meta.fields.copy()
		for table_field in self.meta.get_table_fields(include_computed=True):
			all_fields += frappe.get_meta(table_field.options).fields or []

		if all(df.permlevel == 0 for df in all_fields):
			self.mask_fields()
			return

		has_access_to = self.get_permlevel_access("read")

		for df in self.meta.fields:
			if df.permlevel and hasattr(self, df.fieldname) and df.permlevel not in has_access_to:
				try:
					delattr(self, df.fieldname)
				except AttributeError:
					# hasattr might return True for class attribute which can't be delattr-ed.
					continue

		for table_field in self.meta.get_table_fields(include_computed=True):
			for df in frappe.get_meta(table_field.options).fields or []:
				if df.permlevel and df.permlevel not in has_access_to:
					for child in self.get(table_field.fieldname) or []:
						if hasattr(child, df.fieldname):
							delattr(child, df.fieldname)

		self.mask_fields()

	def copy_with_fieldlevel_read_permissions(self) -> "Document":
		"""Return a copy without the values the user is not allowed to read, so that this document stays
		whole for what is queued on it, such as webhooks and background jobs."""
		if frappe.session.user == "Administrator" or not self._has_fieldlevel_read_restrictions():
			return self

		doc = get_doc(copy.deepcopy(self.as_dict()))
		doc.apply_fieldlevel_read_permissions()
		return doc

	def _has_fieldlevel_read_restrictions(self) -> bool:
		"""Whether `apply_fieldlevel_read_permissions` would remove or mask any value for this user."""
		if self.meta.get_masked_fields():
			return True

		permlevels = {df.permlevel for df in self.meta.fields if df.permlevel}
		for table_field in self.meta.get_table_fields(include_computed=True):
			child_meta = frappe.get_meta(table_field.options)
			permlevels.update(df.permlevel for df in child_meta.fields if df.permlevel)
			if child_meta.get_masked_fields(parenttype=self.doctype):
				return True

		return bool(permlevels - set(self.get_permlevel_access("read")))

	def _restore_masked_fields_from_db(self):
		"""Restore masked field values from DB so that link-field user-permission checks
		are not tripped by the XXXXXXXX placeholder sent from the client."""
		if frappe.flags.in_install or frappe.session.user == "Administrator" or self.is_new():
			return

		mask_fields = self.meta.get_masked_fields()
		child_mask_fields = {
			table_field.fieldname: masked
			for table_field in self.meta.get_table_fields()
			if (masked := frappe.get_meta(table_field.options).get_masked_fields(parenttype=self.doctype))
		}
		if not mask_fields and not child_mask_fields:
			return

		# frappe.db.get_value() goes through the query builder which re-masks results for
		# non-admin users, returning XXXXXXXX. frappe.get_doc() uses load_from_db() which
		# queries the DB directly and always returns the actual stored value.
		db_doc = frappe.get_doc(self.doctype, self.name)
		for df in mask_fields:
			self.set(df.fieldname, db_doc.get(df.fieldname))

		for fieldname, masked in child_mask_fields.items():
			db_rows = {row.name: row for row in db_doc.get(fieldname)}
			for row in self.get(fieldname) or []:
				db_row = db_rows.get(row.name)
				# new rows have no DB counterpart — nothing to restore
				if not db_row:
					continue
				for df in masked:
					row.set(df.fieldname, db_row.get(df.fieldname))

	def validate_higher_perm_levels(self):
		"""If the user does not have permissions at permlevel > 0, then reset the values to original / default"""
		if self.flags.ignore_permissions or frappe.flags.in_install:
			return

		if frappe.session.user == "Administrator":
			return

		has_access_to = self.get_permlevel_access()
		high_permlevel_fields = self.meta.get_high_permlevel_fields()

		if high_permlevel_fields:
			self.reset_values_if_no_permlevel_access(has_access_to, high_permlevel_fields)

		# check for child tables
		for df in self.meta.get_table_fields():
			high_permlevel_fields = frappe.get_meta(df.options).get_high_permlevel_fields()
			if high_permlevel_fields:
				for d in self.get(df.fieldname):
					d.reset_values_if_no_permlevel_access(has_access_to, high_permlevel_fields)

	def get_permlevel_access(self, permission_type="write"):
		allowed_permlevels = []
		roles = frappe.get_roles()

		for perm in self.get_permissions():
			if perm.role in roles and perm.get(permission_type) and perm.permlevel not in allowed_permlevels:
				allowed_permlevels.append(perm.permlevel)

		return allowed_permlevels

	def has_permlevel_access_to(self, fieldname, df=None, permission_type="read"):
		if not df:
			df = self.meta.get_field(fieldname)

		return df.permlevel in self.get_permlevel_access(permission_type)

	def get_permissions(self):
		if self.meta.istable:
			# use parent permissions
			permissions = frappe.get_meta(self.parenttype).permissions
		else:
			permissions = self.meta.permissions

		return permissions

	def _set_defaults(self):
		if frappe.flags.in_import:
			return

		if self.is_new():
			new_doc = frappe.new_doc(self.doctype, as_dict=True)
			self.update_if_missing(new_doc)

		# children
		for df in self.meta.get_table_fields():
			new_doc = frappe.new_doc(df.options, parent_doc=self, parentfield=df.fieldname, as_dict=True)
			value = self.get(df.fieldname)
			if isinstance(value, list):
				for d in value:
					if d.is_new():
						d.update_if_missing(new_doc)

	def check_if_latest(self):
		"""Checks if `modified` timestamp provided by document being updated is same as the
		`modified` timestamp in the database. If there is a different, the document has been
		updated in the database after the current copy was read. Will throw an error if
		timestamps don't match.

		Will also validate document transitions (Save > Submit > Cancel) calling
		`self.check_docstatus_transition`."""

		self.load_doc_before_save(raise_exception=True)

		if not hasattr(self, "_action"):
			self._action = "save"

		previous = self._doc_before_save
		# previous is None for new document insert
		if not previous and self._action != "discard":
			self.check_docstatus_transition(0)
			return

		previous_modified = get_datetime(previous.modified) if previous.modified else None
		original_modified = get_datetime(self._original_modified) if self._original_modified else None
		if previous_modified != original_modified:
			frappe.msgprint(
				_(
					"Error: {0} ({1}) has been modified after you have opened it. Please refresh to get the latest document."
				).format(self.name, self.doctype),
				raise_exception=frappe.TimestampMismatchError,
			)

		if not self.meta.issingle and self._action != "discard":
			self.check_docstatus_transition(previous.docstatus)

	def check_docstatus_transition(self, from_docstatus):
		"""Ensures valid `docstatus` transition.
		Valid transitions are (number in brackets is `docstatus`):

		- Save (0) > Save (0)
		- Save (0) > Submit (1)
		- Submit (1) > Submit (1)
		- Submit (1) > Cancel (2)

		"""
		assert from_docstatus in (
			DocStatus.DRAFT,
			DocStatus.SUBMITTED,
			DocStatus.CANCELLED,
		), "from_docstatus must be a valid docstatus (0, 1, or 2)"

		if self.flags.skip_docstatus_validation:
			return

		to_docstatus = self.docstatus
		if from_docstatus == DocStatus.DRAFT:
			if to_docstatus.is_draft():
				self._action = "save"
			elif to_docstatus.is_submitted():
				if not getattr(self.meta, "is_submittable", False):
					frappe.throw(
						_("Cannot change docstatus of non submittable doctype {0}").format(self.doctype),
						frappe.DocstatusTransitionError,
					)
				self._action = "submit"
				self._check_transition_permission("submit")
			elif to_docstatus.is_cancelled():
				raise frappe.DocstatusTransitionError(
					_("Cannot change docstatus from 0 (Draft) to 2 (Cancelled)")
				)
			else:
				raise frappe.ValidationError(_("Invalid docstatus"), to_docstatus)

		elif from_docstatus == DocStatus.SUBMITTED:
			if to_docstatus.is_submitted():
				self._action = "update_after_submit"
				self._check_transition_permission("submit")
			elif to_docstatus.is_cancelled():
				self._action = "cancel"
				self._check_transition_permission("cancel")
			elif to_docstatus.is_draft():
				raise frappe.DocstatusTransitionError(
					_("Cannot change docstatus from 1 (Submitted) to 0 (Draft)")
				)
			else:
				raise frappe.ValidationError(_("Invalid docstatus"), to_docstatus)

		elif from_docstatus == DocStatus.CANCELLED:
			raise frappe.ValidationError(_("Cannot edit cancelled document"))

	def _check_transition_permission(self, permtype):
		self.check_permission(permtype)
		if (doc_before_save := self.get_doc_before_save()) and not self.flags.ignore_permissions:
			frappe.has_permission(self.doctype, permtype, doc_before_save, throw=True)

	def set_parent_in_children(self):
		"""Updates `parent` and `parenttype` property in all children."""
		for d in self.get_all_children():
			d.parent = self.name
			d.parenttype = self.doctype

	def set_unknown_children_as_new(self):
		"""A child row keeps its name only when it is a row of the same table of this document in the
		database. Any other row is inserted as a new row with a new name."""
		previous = self.get_doc_before_save()
		if not previous or getattr(self.meta, "is_virtual", False):
			return

		converted = False
		for fieldname, child_doctype in self._non_computed_table_fieldnames.items():
			if is_virtual_doctype(child_doctype):
				continue

			names = {str(d.name) for d in previous.get(fieldname) or ()}
			for d in self.get(fieldname) or ():
				if not d.is_new() and str(d.name) not in names:
					d.set("__islocal", 1)
					d.name = None
					converted = True

		if converted:
			# defaults were set before these rows became new
			self._set_defaults()

	def set_name_in_children(self):
		# Set name for any new children
		for d in self.get_all_children():
			if not d.name:
				set_new_name(d)

	def validate_update_after_submit(self):
		if self.flags.ignore_validate_update_after_submit:
			return

		self._validate_update_after_submit()
		for d in self.get_all_children():
			if d.is_new() and self.meta.get_field(d.parentfield).allow_on_submit:
				# in case of a new row, don't validate allow on submit, if table is allow on submit
				continue

			d._validate_update_after_submit()

		# TODO check only allowed values are updated

	def _validate_mandatory(self):
		if self.flags.ignore_mandatory:
			return

		missing = self._get_missing_mandatory_fields()
		for d in self.get_all_children():
			missing.extend(d._get_missing_mandatory_fields())

		if not missing:
			return

		for idx, msg in missing:  # noqa: B007
			msgprint(msg)

		if frappe.flags.print_messages:
			print(self.as_json().encode("utf-8"))

		raise frappe.MandatoryError(
			"[{doctype}, {name}]: {fields}".format(
				fields=", ".join(each[0] for each in missing), doctype=self.doctype, name=self.name
			)
		)

	def _prefetch_link_values(self):
		"""Pre-fetch all link values including fetch_from fields for bulk validation.

		This optimization collects all Link/Dynamic Link values from the doc tree,
		then bulk-fetches them by doctype to eliminate N+1 queries.
		"""
		if self.flags.ignore_links or self._action == "cancel":
			return

		from collections import defaultdict

		def _chunk(iterable, size):
			"""Split iterable into chunks of given size."""
			lst = list(iterable)
			for i in range(0, len(lst), size):
				yield lst[i : i + size]

		self._link_value_cache = {}
		docs_to_validate = [self, *self.get_all_children()]

		# Collect: {doctype: {'names': set(), 'fields': set()}}
		prefetch_map = defaultdict(lambda: {"names": set(), "fields": {"name"}})

		for doc in docs_to_validate:
			is_submittable = self.meta.is_submittable
			link_fields = doc.meta.get_link_fields() + doc.meta.get_dynamic_link_fields()

			for df in link_fields:
				docname = doc.get(df.fieldname)
				if not docname:
					continue

				# Skip invalid docname types - let get_invalid_links handle the assertion
				if not isinstance(docname, str | int):
					continue

				# Resolve target doctype
				if df.fieldtype == "Link":
					doctype = df.options
					if not doctype:
						continue
				else:  # Dynamic Link
					doctype = doc.get(df.options)
					if not doctype:
						continue

				prefetch_map[doctype]["names"].add(docname)

				# Collect fetch_from fields - fetch ALL, let get_invalid_links handle fetch_if_empty
				for fetch_df in doc.meta.get_fields_to_fetch(df.fieldname):
					if fetch_df.get("fetch_from"):
						source_field = fetch_df.fetch_from.split(".")[-1]
						prefetch_map[doctype]["fields"].add(source_field)

				# Add docstatus if needed
				target_meta = frappe.get_meta(doctype)
				if is_submittable and target_meta.is_submittable:
					prefetch_map[doctype]["fields"].add("docstatus")

		# Bulk fetch with chunking
		for doctype, data in prefetch_map.items():
			meta = frappe.get_meta(doctype)
			names = list(data["names"])
			fields = sorted(data["fields"])  # Sorted for deterministic cache key matching

			# Skip if no names to fetch for this doctype
			if not names:
				continue

			if meta.get("is_virtual"):
				# Virtual doctypes: fetch individually
				for name in names:
					try:
						values = frappe.get_doc(doctype, name).as_dict()
					except frappe.DoesNotExistError:
						values = None
					self._link_value_cache.setdefault(doctype, {})[name] = values

			elif getattr(meta, "issingle", 0):
				# Single doctypes
				values = frappe.db.get_singles_dict(doctype)
				values["name"] = doctype
				for name in names:
					self._link_value_cache.setdefault(doctype, {})[name] = frappe._dict(values)

			else:
				# Regular doctypes: bulk fetch with chunking
				result_dict = {}
				field_tuple = tuple(fields)
				uncached_names = []
				for name in names:
					if row := _get_cached_link_value(doctype, name, field_tuple):
						result_dict[name] = row
					else:
						uncached_names.append(name)

				for name_chunk in _chunk(uncached_names, 1000):
					results = frappe.db.get_all(
						doctype,
						filters={"name": ("in", name_chunk)},
						fields=fields,
					)
					for row in results:
						result_dict[row.name] = row
						# Link fields may carry "123" (text) while autoincrement doctypes return 123 (int);
						# adding str(name) avoids false cache misses that surface as invalid-link errors.
						result_dict[str(row.name)] = row
						# Case-insensitive key for MariaDB compatibility (strings only)
						if frappe.db.db_type == "mariadb" and isinstance(row.name, str):
							result_dict[row.name.casefold()] = row

				# Store results in both caches
				for name in names:
					if frappe.db.db_type == "mariadb" and isinstance(name, str):
						cached_value = (
							result_dict.get(name)
							or result_dict.get(str(name))
							or result_dict.get(name.casefold())
						)
					else:
						cached_value = result_dict.get(name) or result_dict.get(str(name))

					# Store in local document cache
					self._link_value_cache.setdefault(doctype, {})[name] = cached_value

					# Also populate global db.value_cache for cross-document caching
					# Only for string names (matching get_values behavior at line 632)
					if cached_value is not None and isinstance(name, str):
						frappe.db.value_cache[doctype][name][field_tuple] = [cached_value]

	def _validate_links(self):
		if self.flags.ignore_links or self._action == "cancel":
			return

		# Pre-fetch all link values in bulk
		self._prefetch_link_values()
		link_cache = getattr(self, "_link_value_cache", None)

		invalid_links, cancelled_links = self.get_invalid_links(link_value_cache=link_cache)

		for d in self.get_all_children():
			result = d.get_invalid_links(is_submittable=self.meta.is_submittable, link_value_cache=link_cache)
			invalid_links.extend(result[0])
			cancelled_links.extend(result[1])

		if invalid_links:
			msg = ", ".join(each[2] for each in invalid_links)
			frappe.throw(_("Could not find {0}").format(msg), frappe.LinkValidationError)

		if cancelled_links:
			msg = ", ".join(each[2] for each in cancelled_links)
			frappe.throw(_("Cannot link cancelled document: {0}").format(msg), frappe.CancelledLinkError)

	def get_all_children(self, parenttype=None, *, include_computed=False) -> list["Document"]:
		"""
		Return all child documents from **Table** type fields in a list.
		Excludes computed tables by default, unless `include_computed` is set to True.
		"""

		children = []
		table_fieldnames = self._table_fieldnames if include_computed else self._non_computed_table_fieldnames

		for fieldname, child_doctype in table_fieldnames.items():
			if parenttype and child_doctype != parenttype:
				continue

			if value := self.get(fieldname):
				children.extend(value)

		return children

	def run_method(self, method: str, *args, **kwargs):
		"""run standard triggers, plus those in hooks"""

		if method.startswith("_"):
			raise Exception("Run method is for hooks, avoid usage on internal methods")

		def fn(self, *args, **kwargs):
			method_object = getattr(self, method, None)

			# Cannot have a field with same name as method
			# If method found in __dict__, expect it to be callable
			if method in self.__dict__ or callable(method_object):
				return method_object(*args, **kwargs)

		fn.__name__ = str(method)
		out = Document.hook(fn)(self, *args, **kwargs)

		self.run_notifications(method)
		run_webhooks(self, method)
		run_server_script_for_doc_event(self, method)
		run_automations(self, method)

		return out

	def run_trigger(self, method, *args, **kwargs):
		return self.run_method(method, *args, **kwargs)

	def run_notifications(self, method):
		"""Run notifications for this method"""
		if (
			method == "onload"
			or (frappe.flags.in_import and frappe.flags.mute_emails)
			or frappe.flags.in_patch
			or frappe.flags.in_install
		):
			return

		if self.flags.notifications_executed is None:
			self.flags.notifications_executed = []

		from frappe.email.doctype.notification.notification import evaluate_alert

		def _get_notifications():
			"""Return enabled notifications for the current doctype."""
			from frappe.app_state import get_disabled_modules

			filters = {"enabled": 1, "document_type": self.doctype}
			if disabled_modules := get_disabled_modules():
				filters["module"] = ["not in", list(disabled_modules)]

			return frappe.get_all(
				"Notification",
				fields=["name", "event", "method"],
				filters=filters,
			)

		notifications = frappe.client_cache.get_value(
			f"notifications::{self.doctype}", generator=_get_notifications
		)

		if not notifications:
			return

		def _evaluate_alert(alert):
			if alert.name in self.flags.notifications_executed:
				return

			evaluate_alert(self, alert.name, alert.event)
			self.flags.notifications_executed.append(alert.name)

		event_map = {
			"on_update": "Save",
			"after_insert": "New",
			"on_submit": "Submit",
			"on_cancel": "Cancel",
		}

		if not self.flags.in_insert and not self.flags.in_delete:
			# value change is not applicable in insert
			event_map["on_change"] = "Value Change"

		for alert in notifications:
			event = event_map.get(method, None)
			if event and alert.event == event:
				_evaluate_alert(alert)
			elif alert.event == "Method" and method == alert.method:
				_evaluate_alert(alert)

	def _submit(self):
		"""Submit the document. Sets `docstatus` = 1, then saves."""
		self.docstatus = DocStatus.SUBMITTED
		return self.save()

	def _cancel(self):
		"""Cancel the document. Sets `docstatus` = 2, then saves."""
		self.docstatus = DocStatus.CANCELLED
		return self.save()

	def _rename(
		self, name: str | int, merge: bool = False, force: bool = False, validate_rename: bool = True
	):
		"""Rename the document. Triggers frappe.rename_doc, then reloads."""
		from frappe.model.rename_doc import rename_doc

		self.name = rename_doc(doc=self, new=name, merge=merge, force=force, validate=validate_rename)
		self.reload()

	@frappe.whitelist(methods=["POST"], allow_website_user=True)
	def submit(self):
		"""Submit the document. Sets `docstatus` = 1, then saves."""
		return self._submit()

	@frappe.whitelist(methods=["POST"], allow_website_user=True)
	def cancel(self):
		"""Cancel the document. Sets `docstatus` = 2, then saves."""
		return self._cancel()

	@frappe.whitelist(methods=["POST"], allow_website_user=True)
	def discard(self):
		"""Discard the draft document. Sets `docstatus` = 2 with db_set."""
		self._action = "discard"

		self.check_if_locked()
		self.set_user_and_timestamp()
		self.check_if_latest()

		if not self.docstatus.is_draft():
			raise frappe.ValidationError(_("Only draft documents can be discarded"), self.docstatus)

		if not self.flags.ignore_permissions:
			frappe.has_permission(self.doctype, "write", self.name, throw=True)

		self.run_method("before_discard")
		self.db_set("docstatus", DocStatus.CANCELLED)
		delattr(self, "_action")
		self.run_method("on_discard")

	@frappe.whitelist(methods=["POST"])
	def rename(self, name: str | int, merge: bool = False, force: bool = False, validate_rename: bool = True):
		"""Rename the document to `name`. This transforms the current object."""
		if not self.flags.ignore_permissions:
			frappe.has_permission(self.doctype, "write", self.name, throw=True)
		return self._rename(name=name, merge=merge, force=force)

	def delete(self, ignore_permissions=False, force=False, *, delete_permanently=False):
		"""Delete document."""
		return frappe.delete_doc(
			self.doctype,
			self.name,
			ignore_permissions=ignore_permissions,
			flags=self.flags,
			force=force,
			delete_permanently=delete_permanently,
		)

	def run_before_save_methods(self):
		"""Run standard methods before	`INSERT` or `UPDATE`. Standard Methods are:

		- `validate`, `before_save` for **Save**.
		- `validate`, `before_submit` for **Submit**.
		- `before_cancel` for **Cancel**
		- `before_update_after_submit` for **Update after Submit**

		Will also update title_field if set"""

		self.reset_seen()

		# before_validate method should be executed before ignoring validations
		if self._action in ("save", "submit"):
			self.run_method("before_validate")

		if self.flags.ignore_validate:
			return

		if self._action == "save":
			self.run_method("validate")
			self.run_method("before_save")
		elif self._action == "submit":
			self.run_method("validate")
			self.run_method("before_submit")
		elif self._action == "cancel":
			self.run_method("before_cancel")
		elif self._action == "update_after_submit":
			self.run_method("before_update_after_submit")

		self.set_title_field()

	def load_doc_before_save(self, *, raise_exception: bool = False):
		"""load existing document from db before saving"""

		self._doc_before_save: "Self | None" = None

		if self.is_new():
			return

		try:
			self._doc_before_save = frappe.get_doc(self.doctype, self.name, for_update=True)
		except frappe.DoesNotExistError:
			if raise_exception:
				raise

			return frappe.clear_last_message()

		for fieldname in self._non_computed_table_fieldnames:
			for row in self.get(fieldname) or []:
				row._doc_before_save = next(
					(d for d in (self._doc_before_save.get(fieldname) or []) if d.name == row.name), None
				)

	def run_post_save_methods(self):
		"""Run standard methods after `INSERT` or `UPDATE`. Standard Methods are:

		- `on_update` for **Save**.
		- `on_update`, `on_submit` for **Submit**.
		- `on_cancel` for **Cancel**
		- `update_after_submit` for **Update after Submit**"""

		if self._action == "save":
			self.run_method("on_update")
		elif self._action == "submit":
			self.run_method("on_update")
			self.run_method("on_submit")
		elif self._action == "cancel":
			self.run_method("on_cancel")
			self.check_no_back_links_exist()
		elif self._action == "update_after_submit":
			self.run_method("on_update_after_submit")

		if not (frappe.flags.in_import and self.is_new()):
			self.clear_cache()

		if self.flags.get("notify_update", True):
			self.notify_update()

		from frappe.utils.global_search import update_global_search

		update_global_search(self)

		self.save_version()

		self.run_method("on_change")

		if (self.doctype, self.name) in frappe.flags.currently_saving:
			frappe.flags.currently_saving.remove((self.doctype, self.name))

	def clear_cache(self):
		frappe.clear_document_cache(self.doctype, self.name)

	def reset_seen(self):
		"""Clear _seen property and set current user as seen"""
		if (
			getattr(self.meta, "track_seen", False)
			and not getattr(self.meta, "issingle", False)
			and not self.is_new()
		):
			frappe.db.set_value(
				self.doctype, self.name, "_seen", json.dumps([frappe.session.user]), update_modified=False
			)

	def notify_update(self):
		"""Publish realtime that the current document is modified"""
		if (
			frappe.flags.in_import
			or frappe.flags.in_patch
			or frappe.flags.in_migrate
			or frappe.flags.in_install
		):
			return

		frappe.publish_realtime(
			"doc_update",
			{"modified": self.modified, "doctype": self.doctype, "name": self.name},
			doctype=self.doctype,
			docname=self.name,
			after_commit=True,
		)

		if not self.meta.get("read_only") and not self.meta.get("issingle") and not self.meta.get("istable"):
			data = {"doctype": self.doctype, "name": self.name, "user": frappe.session.user}
			frappe.publish_realtime("list_update", data, after_commit=True)

	def db_set(self, fieldname, value=None, update_modified=True, notify=False, commit=False):
		"""Set a value in the document object, update the timestamp and update the database.

		WARNING: This method does not trigger controller validations and should
		be used very carefully.

		:param fieldname: fieldname of the property to be updated, or a {"field":"value"} dictionary
		:param value: value of the property to be updated
		:param update_modified: default True. updates the `modified` and `modified_by` properties
		:param notify: default False. run doc.notify_update() to send updates via socketio
		:param commit: default False. run frappe.db.commit()
		"""
		if isinstance(fieldname, dict):
			self.update(fieldname)
		else:
			self.set(fieldname, value)

		if update_modified and (self.doctype, self.name) not in frappe.flags.currently_saving:
			# don't update modified timestamp if called from post save methods
			# like on_update or on_submit
			self.set("modified", now())
			self.set("modified_by", frappe.session.user)

		# load but do not reload doc_before_save because before_change or on_change might expect it
		if not self.get_doc_before_save() and not self.meta.istable:
			self.load_doc_before_save()

		# to trigger notification on value change
		self.run_method("before_change")

		if self.name is None:
			return

		if self.meta.issingle:
			frappe.db.set_single_value(
				self.doctype,
				fieldname,
				value,
				modified=self.modified,
				modified_by=self.modified_by,
				update_modified=update_modified,
			)
		else:
			frappe.db.set_value(
				self.doctype,
				self.name,
				fieldname,
				value,
				self.modified,
				self.modified_by,
				update_modified=update_modified,
			)

		self.run_method("on_change")

		if notify:
			self.notify_update()

		if commit:
			frappe.db.commit()

	def db_get(self, fieldname):
		"""get database value for this fieldname"""
		return frappe.db.get_value(self.doctype, self.name, fieldname)

	def check_no_back_links_exist(self):
		"""Check if document links to any active document before Cancel."""
		from frappe.model.delete_doc import check_if_doc_is_dynamically_linked, check_if_doc_is_linked

		if not self.flags.ignore_links:
			check_if_doc_is_linked(self, method="Cancel")
			check_if_doc_is_dynamically_linked(self, method="Cancel")

	def save_version(self):
		"""Save version info"""

		# don't track version under following conditions
		if (
			not getattr(self.meta, "track_changes", False)
			or self.doctype == "Version"
			or self.flags.ignore_version
			or frappe.flags.in_install
			or (not self._doc_before_save and frappe.flags.in_patch)
		):
			return

		doc_to_compare = self._doc_before_save
		if not doc_to_compare and (amended_from := self.get("amended_from")):
			doc_to_compare = frappe.get_doc(self.doctype, amended_from)

		from frappe.core.doctype.version.version import has_agent

		version = frappe.new_doc("Version")

		if not doc_to_compare and not (self.flags.updater_reference or has_agent()):
			return

		if version.update_version_info(doc_to_compare, self):
			version.insert(ignore_permissions=True)

	@staticmethod
	def hook(f):
		"""Decorator: Make method `hookable` (i.e. extensible by another app).

		Note: If each hooked method returns a value (dict), then all returns are
		collated in one dict and returned. Ideally, don't return values in hookable
		methods, set properties in the document."""

		def add_to_return_value(self, new_return_value):
			if new_return_value is None:
				self._return_value = self.get("_return_value")
				return

			if isinstance(new_return_value, dict):
				if not self.get("_return_value"):
					self._return_value = {}
				self._return_value.update(new_return_value)
			else:
				self._return_value = new_return_value

		def compose(fn, *hooks):
			def runner(self, method, *args, **kwargs):
				add_to_return_value(self, fn(self, *args, **kwargs))
				for f in hooks:
					try:
						frappe.db._disable_transaction_control += 1
						# Allow handlers to be defined without method arg, e.g. `handler(doc)`
						if not args and not _accepts_method_argument(f):
							add_to_return_value(self, f(self, **kwargs))
						else:
							add_to_return_value(self, f(self, method, *args, **kwargs))
					finally:
						frappe.db._disable_transaction_control -= 1

				return self.__dict__.pop("_return_value", None)

			return runner

		def composer(self, *args, **kwargs):
			hooks = []
			method = f.__name__
			doc_events = frappe.get_doc_hooks()
			for handler in doc_events.get(self.doctype, {}).get(method, []) + doc_events.get("*", {}).get(
				method, []
			):
				hooks.append(frappe.get_attr(handler))

			composed = compose(f, *hooks)
			return composed(self, method, *args, **kwargs)

		return composer

	def is_whitelisted(self, method_name):
		method = getattr(self, method_name, None)
		if not method:
			raise NotFound(f"Method {method_name} not found")

		is_whitelisted(getattr(method, "__func__", method))

	def validate_value(self, fieldname, condition, val2, doc=None, raise_exception=None):
		"""Check that value of fieldname should be 'condition' val2
		else throw Exception."""
		if not doc:
			doc = self

		val1 = doc.get_value(fieldname)

		df = doc.meta.get_field(fieldname)
		val2 = doc.cast(val2, df)

		if not compare(val1, condition, val2):
			label = doc.meta.get_translated_label(fieldname)
			if doc.get("parentfield"):
				msg = _("Incorrect value in row {0}:").format(doc.idx)
			else:
				msg = _("Incorrect value:")

			if condition == "in":
				msg += _("{0} must be one of {1}").format(label, val2)
			elif condition == "not in":
				msg += _("{0} must be none of {1}").format(label, val2)
			elif condition == "^":
				msg += _("{0} must be beginning with '{1}'").format(label, val2)
			elif condition == "=":
				msg += _("{0} must be equal to '{1}'").format(label, val2)
			else:
				msg += _("{0} must be {1} {2}").format(label, condition, val2)

			# raise passed exception or True
			msgprint(msg, raise_exception=raise_exception or True)

	def validate_table_has_rows(self, parentfield, raise_exception=None):
		"""Raise exception if Table field is empty."""
		if not (isinstance(self.get(parentfield), list) and len(self.get(parentfield)) > 0):
			label = self.meta.get_translated_label(parentfield)
			frappe.throw(
				_("Table {0} cannot be empty").format(label), raise_exception or frappe.EmptyTableError
			)

	def round_floats_in(self, doc, fieldnames=None, do_not_round_fields=None):
		"""Round floats for all `Currency`, `Float`, `Percent` fields for the given doc.

		:param doc: Document whose numeric properties are to be rounded.
		:param fieldnames: [Optional] List of fields to be rounded."""
		if not fieldnames:
			fieldnames = (
				df.fieldname
				for df in doc.meta.get("fields", {"fieldtype": ["in", ["Currency", "Float", "Percent"]]})
			)

		# PERF: flt internally has to resolve this if we don't specify it.
		rounding_method = frappe.get_system_settings("rounding_method")
		for fieldname in fieldnames:
			if do_not_round_fields and fieldname in do_not_round_fields:
				continue

			doc.set(
				fieldname,
				flt(
					doc.get(fieldname),
					self.precision(fieldname, doc.get("parentfield")),
					rounding_method=rounding_method,
				),
			)

	def get_url(self):
		"""Return Desk URL for this document."""
		return get_absolute_url(self.doctype, self.name)

	@frappe.whitelist(methods=["POST"])
	def add_comment(
		self,
		comment_type: str = "Comment",
		text: str | None = None,
		comment_email: str | None = None,
		comment_by: str | None = None,
	):
		"""Add a comment to this document.

		:param comment_type: e.g. `Comment`. See Communication for more info."""

		return frappe.get_doc(
			{
				"doctype": "Comment",
				"comment_type": comment_type,
				"comment_email": comment_email,
				"comment_by": comment_by,
				"reference_doctype": self.doctype,
				"reference_name": self.name,
				"content": text or comment_type,
			}
		).insert(ignore_permissions=True)

	def add_seen(self, user=None):
		"""add the given/current user to list of users who have seen this document (_seen)"""
		if not user:
			user = frappe.session.user

		if self.meta.track_seen and not frappe.flags.read_only and not self.meta.issingle:
			_seen = self.get("_seen") or []
			_seen = frappe.parse_json(_seen)

			if user not in _seen:
				_seen.append(user)
				commit_after_response(
					lambda: frappe.db.set_value(
						self.doctype, self.name, "_seen", json.dumps(_seen), update_modified=False
					)
				)

	def add_viewed(self, user=None, force=False, unique_views=False):
		"""Add a view log for the current document"""

		if not (getattr(self.meta, "track_views", False) or force):
			return

		user = user or frappe.session.user

		if unique_views and frappe.db.exists(
			"View Log", {"reference_doctype": self.doctype, "reference_name": self.name, "viewed_by": user}
		):
			return

		view_log = frappe.get_doc(
			{
				"doctype": "View Log",
				"viewed_by": user,
				"reference_doctype": self.doctype,
				"reference_name": self.name,
			}
		)
		if frappe.flags.read_only:
			view_log.deferred_insert()
		else:
			commit_after_response(lambda: view_log.insert(ignore_permissions=True))

		return view_log

	def log_error(self, title=None, message=None, *, defer_insert=False):
		"""Helper function to create an Error Log"""
		return frappe.log_error(
			message=message,
			title=title,
			reference_doctype=self.doctype,
			reference_name=self.name,
			defer_insert=defer_insert,
		)

	def get_signature(self):
		"""Return signature (hash) for private URL."""
		return hashlib.sha224(f"{self.doctype}:{self.name}".encode(), usedforsecurity=False).hexdigest()

	def get_document_share_key(self, expires_on=None, no_expiry=False):
		if no_expiry:
			expires_on = None

		existing_key = frappe.db.exists(
			"Document Share Key",
			{
				"reference_doctype": self.doctype,
				"reference_docname": self.name,
				"expires_on": expires_on,
			},
		)
		if existing_key:
			doc = frappe.get_doc("Document Share Key", existing_key)
		else:
			doc = frappe.new_doc("Document Share Key")
			doc.reference_doctype = self.doctype
			doc.reference_docname = self.name
			doc.expires_on = expires_on
			doc.flags.no_expiry = no_expiry
			doc.insert(ignore_permissions=True)

		return doc.key

	def get_liked_by(self):
		liked_by = getattr(self, "_liked_by", None)
		if liked_by:
			return json.loads(liked_by)
		else:
			return []

	@property
	def __onload(self):
		onload = self.get("__onload")
		if onload is None:
			onload = frappe._dict()
			self.set("__onload", onload)

		return onload

	def set_onload(self, key, value):
		self.__onload[key] = value

	def get_onload(self, key=None):
		return self.__onload[key] if key else self.__onload

	def queue_action(self, action, **kwargs):
		"""Run an action in background. If the action has an inner function,
		like _submit for submit, it will call that instead"""
		# call _submit instead of submit, so you can override submit to call
		# run_delayed based on some action
		# See: Stock Reconciliation
		from frappe.utils.background_jobs import enqueue

		if hasattr(self, f"_{action}"):
			action = f"_{action}"

		self.check_if_locked()
		self.lock()

		enqueue_after_commit = kwargs.pop("enqueue_after_commit", None)
		if enqueue_after_commit is None:
			enqueue_after_commit = True
		if enqueue_after_commit:
			frappe.db.after_rollback.add(self.unlock)

		return enqueue(
			"frappe.model.document.execute_action",
			__doctype=self.doctype,
			__name=self.name,
			__action=action,
			enqueue_after_commit=enqueue_after_commit,
			**kwargs,
		)

	def lock(self, timeout=None):
		"""Creates a lock file for the given document. If timeout is set,
		it will retry every 1 second for acquiring the lock again

		:param timeout: Timeout in seconds, default 0"""
		signature = self.get_signature()
		if file_lock.lock_exists(signature):
			lock_exists = True
			if file_lock.lock_age(signature) > DOCUMENT_LOCK_EXPIRY:
				file_lock.delete_lock(signature)
				lock_exists = False
			if timeout:
				for _ in range(timeout):
					time.sleep(1)
					if not file_lock.lock_exists(signature):
						lock_exists = False
						break
			if lock_exists:
				raise frappe.DocumentLockedError
		file_lock.create_lock(signature)
		frappe.local.locked_documents.append(self)

	def unlock(self):
		"""Delete the lock file for this document"""
		file_lock.delete_lock(self.get_signature())
		if self in frappe.local.locked_documents:
			frappe.local.locked_documents.remove(self)

	def validate_from_to_dates(self, from_date_field: str, to_date_field: str) -> None:
		"""Validate that the value of `from_date_field` is not later than the value of `to_date_field`."""
		from_date = self.get(from_date_field)
		to_date = self.get(to_date_field)
		if not (from_date and to_date):
			return

		if date_diff(to_date, from_date) < 0:
			table_row = ""
			if self.meta.istable:
				table_row = (
					_("{0} row #{1}:").format(
						_(frappe.unscrub(self.parentfield)),
						self.idx,
					)
					+ " "
				)

			frappe.throw(
				table_row
				+ _("{0} must be after {1}").format(
					frappe.bold(self.meta.get_translated_label(to_date_field)),
					frappe.bold(self.meta.get_translated_label(from_date_field)),
				),
				frappe.exceptions.InvalidDates,
			)

	def get_assigned_users(self):
		assigned_users = frappe.get_all(
			"ToDo",
			fields=["allocated_to"],
			filters={
				"reference_type": self.doctype,
				"reference_name": self.name,
				"status": ("!=", "Cancelled"),
			},
			pluck="allocated_to",
		)

		return set(assigned_users)

	def add_tag(self, tag, color: str | None = None, app: str | None = None):
		"""Add a Tag to this document, for `app`, else the app this DocType belongs to"""
		from frappe.desk.doctype.tag.tag import DocTags

		if not app:
			app = frappe.get_cached_value("Module Def", frappe.get_meta(self.doctype).module, "app_name")
		DocTags(self.doctype).add(self.name, tag, app=app, color=color)

	def remove_tag(self, tag):
		"""Remove a Tag to this document"""
		from frappe.desk.doctype.tag.tag import DocTags

		DocTags(self.doctype).remove(self.name, tag)

	def get_tags(self):
		"""Return a list of Tags attached to this document"""
		from frappe.desk.doctype.tag.tag import DocTags

		tags = DocTags(self.doctype).get_tags(self.name)

		return [tag for tag in tags.split(",") if tag]

	def deferred_insert(self) -> None:
		"""Push the document to redis temporarily and insert later.

		WARN: This doesn't guarantee insertion as redis can be restarted
		before data is flushed to database.
		"""

		from frappe.deferred_insert import deferred_insert

		creation, owner = self.creation, self.owner
		self.set_user_and_timestamp()
		self.creation = creation or self.modified
		self.owner = owner or self.modified_by

		doc = self.get_valid_dict(convert_dates_to_str=True, ignore_virtual=True)
		deferred_insert(doctype=self.doctype, records=doc)

	def __str__(self):
		return f"{self.doctype} ({self.name or 'unsaved'})"

	def __repr__(self):
		doctype = f"doctype={self.doctype}"
		name = self.name or "unsaved"
		docstatus = f" docstatus={self.docstatus}" if self.docstatus else ""
		parent = f" parent={self.parent}" if getattr(self, "parent", None) else ""

		return f"<{self.__class__.__name__}: {doctype} {name}{docstatus}{parent}>"

	def __json__(self):
		return self.as_dict(no_nulls=True)

	@cached_property
	def meta(self):
		return frappe.get_meta(self.doctype)

	@cached_property
	def permitted_fieldnames(self) -> set[str]:
		return set(get_permitted_fields(doctype=self.doctype, parenttype=getattr(self, "parenttype", None)))

	@cached_property
	def _weakref(self):
		return weakref.ref(self)

	def __getstate__(self):
		"""Return a copy of `__dict__` excluding unpicklable values like `meta`.

		Called when pickling.
		More info: https://docs.python.org/3/library/pickle.html#handling-stateful-objects
		"""

		# Always use the dict.copy() method to avoid modifying the original state
		state = self.__dict__.copy()
		self.remove_unpicklable_values(state)

		return state

	def remove_unpicklable_values(self, state):
		"""Remove unpicklable values before pickling"""

		for key in UNPICKLABLE_KEYS:
			if key in state:
				del state[key]

	def update(self, d):
		"""Update multiple fields of a doctype using a dictionary of key-value pairs.

		Example:
		        doc.update({
		                "user": "admin",
		                "balance": 42000
		        })

		Developer Note: Logic in the set method is re-implemented here for perf
		"""

		if isinstance(d, dict) and d.keys().isdisjoint(RESERVED_KEYWORDS):
			self.__dict__.update(d)
		else:
			self.__dict__.update(key_val for key_val in d.items() if key_val[0] not in RESERVED_KEYWORDS)
		if not self._table_fieldnames or self.flags.get("ignore_children", False):
			return self

		__dict = self.__dict__
		for key in self._table_fieldnames:
			if key not in __dict:
				continue

			value = __dict[key]
			__dict[key] = []

			if value:
				self.extend(key, value)

		return self

	def update_if_missing(self, d):
		"""Set default values for fields without existing values"""
		if isinstance(d, Document):
			d = d.get_valid_dict()

		for key, value in d.items():
			if (
				value is not None
				and self.get(key) is None
				# dont_update_if_missing is a list of fieldnames
				# for which you don't want to set default value
				and key not in self.dont_update_if_missing
			):
				self.set(key, value)

	def get_db_value(self, key):
		return frappe.db.get_value(self.doctype, self.name, key)

	def get(self, key, filters=None, limit=None, default=None):
		if isinstance(key, dict):
			return _filter(self.get_all_children(), key, limit=limit)

		if filters:
			if isinstance(filters, dict):
				return _filter(self.__dict__.get(key, []), filters, limit=limit)

			# perhaps you wanted to set a default instead
			default = filters

		value = self.__dict__.get(key, default)

		if limit and isinstance(value, list | tuple) and len(value) > limit:
			value = value[:limit]

		return value

	def getone(self, key, filters=None):
		return self.get(key, filters=filters, limit=1)[0]

	def set(self, key, value, as_value=False):
		if key in RESERVED_KEYWORDS:
			return

		if not as_value and key in self._table_fieldnames:
			self.__dict__[key] = []

			# if value is falsy, just init to an empty list
			if value:
				self.extend(key, value)

			return

		self.__dict__[key] = value

	def delete_key(self, key):
		if key in self.__dict__:
			del self.__dict__[key]

	def append(self, key: str, value: D | dict | None = None, position: int = -1) -> D:
		"""Append an item to a child table.

		Example:
		        doc.append("childtable", {
		                "child_table_field": "value",
		                "child_table_int_field": 0,
		                ...
		        })
		"""
		if value is None:
			value = {}

		if (table := self.__dict__.get(key)) is None:
			self.__dict__[key] = table = []

		d = self._init_child(value, key)
		assert isinstance(table, list), "child table storage must be a list"
		assert d.parentfield == key, "appended child's parentfield must match the table key"

		if position == -1:
			table.append(d)

			if not getattr(d, "idx", False):
				d.idx = len(table)
		else:
			# insert at specific position
			table.insert(position, d)

			# re number idx
			for i, _d in enumerate(table, 1):
				_d.idx = i

		# reference parent document but with weak reference, parent_doc will be deleted if self is garbage collected.
		d._parent_doc = self._weakref

		return d

	@property
	def parent_doc(self):
		parent_doc_ref = getattr(self, "_parent_doc", None)

		if isinstance(parent_doc_ref, weakref.ReferenceType):
			return parent_doc_ref()
		elif isinstance(parent_doc_ref, Document):
			return parent_doc_ref

	@parent_doc.setter
	def parent_doc(self, value):
		self._parent_doc = value

	@parent_doc.deleter
	def parent_doc(self):
		self._parent_doc = None

	def extend(self, key, value):
		try:
			value = iter(value)
		except TypeError:
			raise ValueError

		for v in value:
			self.append(key, v)

	def remove(self, doc):
		"""Usage: from the parent doc, pass the child table doc to remove that child doc from the
		child table, thus removing it from the parent doc
		"""
		if doc.get("parentfield"):
			self.get(doc.parentfield).remove(doc)

			# re-number idx
			for i, _d in enumerate(self.get(doc.parentfield)):
				_d.idx = i + 1

	def _init_child(self, value, key):
		if isinstance(value, Document):
			child = value
		else:
			doctype = self._table_fieldnames.get(key)
			if not doctype:
				raise AttributeError(key)

			value["doctype"] = doctype
			controller = get_controller(doctype)
			child = controller.__new__(controller)
			child._table_fieldnames = TABLE_DOCTYPES_FOR_CHILD_TABLES
			child._non_computed_table_fieldnames = TABLE_DOCTYPES_FOR_CHILD_TABLES
			child.__init__(value)

		__dict = child.__dict__
		__dict["parent"] = self.name
		__dict["parenttype"] = self.doctype
		__dict["parentfield"] = key

		if __dict.get("docstatus") is None:
			__dict["docstatus"] = DocStatus.DRAFT

		if not __dict.get("name"):
			__dict["__islocal"] = 1
			__dict["__temporary_name"] = frappe.generate_hash(length=10)

		assert isinstance(child, Document), "initialized child must be a Document"
		assert __dict["parenttype"] == self.doctype, "child parenttype must reference its parent's doctype"
		return child

	@cached_property
	def _table_fieldnames(self) -> dict:
		if self.doctype == "DocType":
			return TABLE_DOCTYPES_FOR_DOCTYPE

		if self.doctype in DOCTYPES_FOR_DOCTYPE:
			return TABLE_DOCTYPES_FOR_CHILD_TABLES

		return self.meta._table_doctypes

	@cached_property
	def _non_computed_table_fieldnames(self) -> dict:
		if self.doctype in DOCTYPES_FOR_DOCTYPE:
			return self._table_fieldnames

		return self.meta._non_computed_table_doctypes

	def _get_table_fields(self, include_computed=False):
		"""
		To get table fields during Document init
		Meta.get_table_fields goes into recursion for special doctypes
		"""

		if self.doctype == "DocType":
			return DOCTYPE_TABLE_FIELDS

		# child tables don't have child tables
		if self.doctype in DOCTYPES_FOR_DOCTYPE:
			return ()

		return self.meta.get_table_fields(include_computed=include_computed)

	def _evaluate_virtual_field_options(self, options):
		from frappe.utils.safe_exec import expression_safe_globals

		return frappe.safe_eval(
			code=options,
			eval_globals=expression_safe_globals(),
			eval_locals={"doc": self},
		)

	def get_virtual_field_value(self, df):
		fieldname = df.fieldname

		if (prop := getattr(type(self), fieldname, None)) and is_a_property(prop):
			return getattr(self, fieldname)

		elif options := getattr(df, "options", None):
			return self._evaluate_virtual_field_options(options)

	def get_valid_dict(
		self, sanitize=True, convert_dates_to_str=False, ignore_nulls=False, ignore_virtual=False
	) -> _dict:
		d = _dict()
		field_values = self.__dict__
		field_map = self.meta._fields
		masked_fieldnames = self.flags.get("masked_fieldnames")

		for fieldname in self.meta.get_valid_fields():
			value = field_values.get(fieldname)

			# Masked fields hold the XXXXXXXX placeholder; pass it through untouched so it is not
			# cast back to 0 for numeric fieldtypes. Only truthy values get masked, so falsy ones
			# fall through to the normal null-aware path.
			if value and fieldname in (masked_fieldnames or ()):
				d[fieldname] = value
				continue

			# if no need for sanitization and value is None, continue
			if not sanitize and value is None:
				d[fieldname] = None
				continue

			df = field_map.get(fieldname)
			is_virtual_field = getattr(df, "is_virtual", False)

			if df:
				if is_virtual_field:
					if ignore_virtual or fieldname not in self.permitted_fieldnames:
						continue
					value = self.get_virtual_field_value(df)

				fieldtype = df.fieldtype
				if isinstance(value, list) and fieldtype not in table_fields and fieldtype != "JSON":
					frappe.throw(_("Value for {0} cannot be a list").format(_(df.label, context=df.parent)))

				if fieldtype == "Check":
					value = 1 if cint(value) else 0

				elif fieldtype == "Int" and not isinstance(value, int):
					value = cint(value)

				elif fieldtype == "JSON" and isinstance(value, (dict, list)):
					value = json.dumps(value, separators=(",", ":"))

				elif fieldtype in float_like_fields and not isinstance(value, float):
					value = flt(value)

				elif fieldtype == "Read Only" and value is not None and not isinstance(value, str):
					value = cstr(value)

				elif (fieldtype in datetime_fields and value == "") or (
					getattr(df, "unique", False) and cstr(value).strip() == ""
				):
					value = None

				elif (
					convert_dates_to_str
					and fieldtype in ("Datetime", "Date")
					and isinstance(value, str)
					and frappe.db.db_type == "sqlite"
				):
					# SQLite keeps the text as given; the other databases cast it to the column's type
					value = get_datetime(value) if fieldtype == "Datetime" else getdate(value)

			if convert_dates_to_str and isinstance(value, DatetimeTypes):
				value = str(value)

			if ignore_nulls and not is_virtual_field and value is None:
				continue

			# If the docfield is not nullable - set a default non-null value
			if value is None and getattr(df, "not_nullable", False):
				if df.default:
					value = df.default
				else:
					value = get_not_null_defaults(df.fieldtype)

			d[fieldname] = value

		return d

	def init_child_tables(self):
		"""
		This is needed so that one can loop over child table properties
		without worrying about whether or not they have values
		"""

		if not self._non_computed_table_fieldnames:
			return

		__dict = self.__dict__

		for fieldname in self._non_computed_table_fieldnames:
			if __dict.get(fieldname) is None:
				__dict[fieldname] = []

	def init_valid_columns(self):
		__dict = self.__dict__

		if __dict.get("docstatus") is None:
			__dict["docstatus"] = DocStatus.DRAFT

		if __dict.get("idx") is None:
			__dict["idx"] = 0

		for key in self.get_valid_columns():
			if key not in __dict:
				__dict[key] = None

	def get_valid_columns(self) -> list[str]:
		valid_columns_cache = frappe.local.valid_columns

		if self.doctype not in valid_columns_cache:
			if self.doctype in DOCTYPES_FOR_DOCTYPE:
				from frappe.model.meta import get_table_columns

				valid = get_table_columns(self.doctype)
			else:
				valid = self.meta.get_valid_columns()

			valid_columns_cache[self.doctype] = valid

		return valid_columns_cache[self.doctype]

	def is_new(self) -> bool:
		return bool(self.get("__islocal"))

	@property
	def docstatus(self) -> DocStatus:
		value = self.__dict__.get("docstatus")

		if not isinstance(value, DocStatus):
			value = DocStatus(value or 0)
			self.__dict__["docstatus"] = value

		return value

	@docstatus.setter
	def docstatus(self, value) -> None:
		if not isinstance(value, DocStatus):
			value = DocStatus(value or 0)

		self.__dict__["docstatus"] = value

	def as_dict(
		self,
		no_nulls=False,
		no_default_fields=False,
		convert_dates_to_str=False,
		no_child_table_fields=False,
		no_private_properties=False,
		*,
		ignore_computed_child_tables=False,
	) -> dict:
		doc = self.get_valid_dict(convert_dates_to_str=convert_dates_to_str, ignore_nulls=no_nulls)
		doc["doctype"] = self.doctype

		table_fieldnames = (
			self._non_computed_table_fieldnames if ignore_computed_child_tables else self._table_fieldnames
		)
		for fieldname in table_fieldnames:
			children = getattr(self, fieldname, None) or []
			doc[fieldname] = [
				d.as_dict(
					convert_dates_to_str=convert_dates_to_str,
					no_nulls=no_nulls,
					no_default_fields=no_default_fields,
					no_child_table_fields=no_child_table_fields,
					no_private_properties=no_private_properties,
				)
				for d in children
			]

		if no_default_fields:
			for key in default_fields:
				if key in doc:
					del doc[key]

		if no_child_table_fields:
			for key in child_table_fields:
				if key in doc:
					del doc[key]

		if not no_private_properties:
			for key in (
				"_user_tags",
				"__islocal",
				"__onload",
				"_liked_by",
				"__run_link_triggers",
				"__unsaved",
			):
				if value := getattr(self, key, None):
					doc[key] = value

		return doc

	def as_json(self):
		return frappe.as_json(self.as_dict())

	def get_table_field_doctype(self, fieldname):
		return self._table_fieldnames.get(fieldname)

	def get_parentfield_of_doctype(self, doctype):
		return next(
			(
				fieldname
				for fieldname, child_doctype in self._table_fieldnames.items()
				if child_doctype == doctype
			),
			None,
		)

	def _has_hash_name(self):
		"""Whether the name was generated by the `hash` rule, so a collision can be retried with a new one."""
		return self.meta.autoname == "hash" and bool(self.flags.name_from_hash)

	def _handle_hash_conflict(self):
		"""Regenerate hash name in case of collisions"""
		self.flags.retry_count = (self.flags.retry_count or 0) + 1
		if self.flags.retry_count >= 5:
			raise
		self.name = None
		return self.db_insert()

	def _set_name_and_owner_for_insert(self):
		if not self.name:
			# name will be set by document class in most cases
			set_new_name(self)

		assert self.name, "document name must be set before db_insert"

		if not self.creation:
			self.creation = self.modified = now()
			self.owner = self.modified_by = frappe.session.user

	def db_insert(self, ignore_if_duplicate=False):
		"""INSERT the document (with valid columns) in the database.

		args:
		        ignore_if_duplicate: ignore primary key collision
		                                        at database level (postgres, sqlite)
		                                        in python (mariadb)
		"""
		self._set_name_and_owner_for_insert()

		conflict_handler = ""
		returning = ""
		# On postgres we can't implcitly ignore PK collision
		# So instruct pg to ignore `name` field conflicts
		if (
			(ignore_if_duplicate or self._has_hash_name())
			and frappe.db.db_type == "postgres"
			and (self.flags.retry_count or 0) < 5
		):
			if self._has_hash_name():
				# A hash name that collides has to be regenerated, so only `name` may be skipped.
				conflict_handler = "on conflict (name) do nothing"
				returning = "RETURNING name"
			else:
				# Any unique index, not only the primary key: a doctype named after a unique field
				# breaks both with one row. Letting postgres skip the row keeps the transaction
				# usable, which catching the error below would not.
				conflict_handler = "on conflict do nothing"
		elif ignore_if_duplicate and frappe.db.db_type == "sqlite":
			conflict_handler = "on conflict (name) do nothing"

		# if doctype is "DocType", don't insert null values as we don't know who is valid yet
		d = self.get_valid_dict(
			convert_dates_to_str=True,
			ignore_nulls=self.doctype in DOCTYPES_FOR_DOCTYPE,
			ignore_virtual=True,
		)

		columns = list(d)
		try:
			name = frappe.db.sql(
				"""INSERT INTO `tab{doctype}` ({columns})
					VALUES ({values}) {conflict_handler} {returning}""".format(
					doctype=self.doctype,
					columns=", ".join("`" + c + "`" for c in columns),
					values=", ".join(["%s"] * len(columns)),
					conflict_handler=conflict_handler,
					returning=returning,
				),
				list(d.values()),
			)
			if (
				frappe.db.db_type == "postgres" and self._has_hash_name() and not name
			):  # To avoid a transaction block, we regen in try (pg specific)
				return self._handle_hash_conflict()
		except Exception as e:
			if frappe.db.is_primary_key_violation(e):
				if self._has_hash_name():
					# hash collision? try again
					return self._handle_hash_conflict()

				if not ignore_if_duplicate:
					frappe.msgprint(
						_("{0} {1} already exists").format(_(self.doctype), frappe.bold(self.name)),
						title=_("Duplicate Name"),
						indicator="red",
					)
					raise frappe.DuplicateEntryError(self.doctype, self.name, e)

			elif frappe.db.is_unique_key_violation(e):
				# A doctype named after a unique field breaks two indexes with one row, and which
				# one the backend blames is its own choice: MariaDB says PRIMARY and is handled
				# above, SQLite says the secondary index and arrives here. `ignore_if_duplicate`
				# has to mean the same thing in both places.
				if not ignore_if_duplicate:
					if frappe.db.db_type == "sqlite" and frappe.db.exists(self.doctype, self.name):
						frappe.msgprint(
							_("{0} {1} already exists").format(_(self.doctype), frappe.bold(self.name)),
							title=_("Duplicate Name"),
							indicator="red",
						)
						raise frappe.DuplicateEntryError(self.doctype, self.name, e)

					# unique constraint
					self.show_unique_validation_message(e)

			else:
				raise

		self.set("__islocal", False)

	def db_update(self):
		if self.get("__islocal") or not self.name:
			self.db_insert()
			return

		d = self.get_valid_dict(
			convert_dates_to_str=True,
			ignore_nulls=self.doctype in DOCTYPES_FOR_DOCTYPE,
			ignore_virtual=True,
		)

		# don't update name, as case might've been changed
		name = cstr(d["name"])
		del d["name"]

		columns = list(d)

		try:
			frappe.db.sql(
				"""UPDATE `tab{doctype}`
				SET {values} WHERE `name`=%s""".format(
					doctype=self.doctype, values=", ".join("`" + c + "`=%s" for c in columns)
				),
				[*list(d.values()), name],
			)

		except Exception as e:
			if frappe.db.is_data_too_long(e):
				column = re.search(r"column\s+'([^']+)'", e.args[1])
				if column:
					label = self.get_label_from_fieldname(column.group(1))

					# data too long for column
					frappe.throw(
						_(
							"The value of the field {0} is too long in the {1} document. To resolve this issue, please reduce the value length or change the {0} field Type to Long Text using customize form, and then try again."
						).format(frappe.bold(label), frappe.bold(self.doctype)),
						title=_("Value Too Long"),
					)

			if frappe.db.is_unique_key_violation(e):
				self.show_unique_validation_message(e)
			else:
				raise

		# link validation reads rows from this cache, so drop the stale ones
		frappe.db.value_cache.pop(self.doctype, None)

	def db_update_all(self):
		"""Raw update parent + children
		DOES NOT VALIDATE AND CALL TRIGGERS"""
		self.db_update()
		for fieldname in self._non_computed_table_fieldnames:
			for doc in self.get(fieldname):
				doc.db_update()

	def show_unique_validation_message(self, e):
		if frappe.db.db_type == "mariadb":
			fieldname = str(e).split("'")[-2]
			label = None

			# MariaDB gives key_name in error. Extracting fieldname from key name
			try:
				fieldname = self.get_field_name_by_key_name(fieldname)
			except IndexError:
				pass

			label = self.get_label_from_fieldname(fieldname)

			frappe.msgprint(_("{0} must be unique").format(label or fieldname))

		# this is used to preserve traceback
		raise frappe.UniqueValidationError(self.doctype, self.name, e)

	def get_field_name_by_key_name(self, key_name):
		"""MariaDB stores a mapping between `key_name` and `column_name`.
		Return the `column_name` associated with the `key_name` passed.

		Args:
		        key_name (str): The name of the database index.

		Raises:
		        IndexError: If the key is not found in the table.

		Return:
		        str: The column name associated with the key.
		"""
		return frappe.db.sql(
			f"""
			SHOW
				INDEX
			FROM
				`tab{self.doctype}`
			WHERE
				key_name=%s
			AND
				Non_unique=0
			""",
			key_name,
			as_dict=True,
		)[0].get("Column_name")

	def get_label_from_fieldname(self, fieldname):
		"""Return the associated label for fieldname.

		Args:
		        fieldname (str): The fieldname in the DocType to use to pull the label.

		Return:
		        str: The label associated with the fieldname, if found, otherwise `None`.
		"""
		df = self.meta.get_field(fieldname)
		if df:
			return _(df.label) if df.label else None

	def update_modified(self):
		"""Update modified timestamp"""
		self.set("modified", now())
		if getattr(self.meta, "issingle", False):
			frappe.db.set_single_value(self.doctype, "modified", self.modified, update_modified=False)
		else:
			frappe.db.set_value(self.doctype, self.name, "modified", self.modified, update_modified=False)

	def _fix_numeric_types(self):
		for df in self.meta.get("fields", {"fieldtype": ("in", numeric_fieldtypes)}):
			if df.fieldtype == "Check":
				self.set(df.fieldname, cint(self.get(df.fieldname)))

			elif self.get(df.fieldname) is not None:
				if df.fieldtype == "Int":
					self.set(df.fieldname, cint(self.get(df.fieldname)))

				elif df.fieldtype in ("Float", "Currency", "Percent"):
					self.set(df.fieldname, flt(self.get(df.fieldname)))

		# calling the docstatus property does the job
		self.docstatus

	def _get_missing_mandatory_fields(self):
		"""Get mandatory fields that do not have any values"""

		def get_msg(df):
			if df.fieldtype in table_fields:
				return _("Error: Data missing in table {0}").format(_(df.label, context=df.parent))

			# check if parentfield exists (only applicable for child table doctype)
			elif self.get("parentfield"):
				return _("Error: {0} Row #{1}: Value missing for: {2}").format(
					frappe.bold(_(self.doctype)),
					self.idx,
					_(df.label, context=df.parent),
				)

			return _("Error: Value missing for {0}: {1}").format(_(df.parent), _(df.label, context=df.parent))

		def has_content(df):
			value = cstr(self.get(df.fieldname))
			has_text_content = strip_html(value).strip()
			has_img_tag = "<img" in value
			has_text_or_img_tag = has_text_content or has_img_tag

			if df.fieldtype == "Text Editor" and has_text_or_img_tag:
				return True
			elif df.fieldtype == "Code" and df.options == "HTML" and has_text_or_img_tag:
				return True
			elif df.fieldtype == "Check":
				return True  # Checkboxes can't be mandatory, they're 0 by default
			else:
				return has_text_content

		missing = []

		for df in self.meta.get("fields", {"reqd": ("=", 1)}):
			if self.get(df.fieldname) in (None, []) or not has_content(df):
				missing.append((df.fieldname, get_msg(df)))

		# check for missing parent and parenttype
		if self.meta.istable:
			for fieldname in ("parent", "parenttype"):
				if not self.get(fieldname):
					missing.append((fieldname, get_msg(_dict(label=fieldname))))

		return missing

	def get_invalid_links(self, is_submittable=False, link_value_cache=None):
		"""Return list of invalid links and also update fetch values if not set.

		Args:
			is_submittable: Whether the parent document is submittable
			link_value_cache: Cache of prefetched link values for bulk optimization
		"""
		is_submittable = is_submittable or self.meta.is_submittable

		def get_msg(df, docname):
			# check if parentfield exists (only applicable for child table doctype)
			if self.get("parentfield"):
				return "{} #{}: {}: {}".format(_("Row"), self.idx, _(df.label, context=df.parent), docname)

			return f"{_(df.label, context=df.parent)}: {docname}"

		invalid_links = []
		cancelled_links = []

		for df in self.meta.get_link_fields() + self.meta.get_dynamic_link_fields():
			docname = self.get(df.fieldname)
			if not docname:
				continue

			assert isinstance(docname, str | int), f"Unexpected value for field {df.fieldname}: {docname}"

			if df.fieldtype == "Link":
				doctype = df.options
				if not doctype:
					frappe.throw(_("Options not set for link field {0}").format(df.fieldname))
			else:
				assert df.fieldtype == "Dynamic Link"
				doctype = self.get(df.options)
				if not doctype:
					frappe.throw(
						_("{0} must be set first").format(self.meta.get_translated_label(df.options))
					)
				invalidate_distinct_link_doctypes(df.parent, df.options, doctype)

			meta = frappe.get_meta(doctype)
			if not meta.istable:
				notify_link_count(doctype, docname)

			check_docstatus = is_submittable and frappe.get_meta(doctype).is_submittable

			# get a map of values ot fetch along with this link query
			# that are mapped as link_fieldname.source_fieldname in Options of
			# Readonly or Data or Text type fields
			fields_to_fetch = [
				_df
				for _df in self.meta.get_fields_to_fetch(df.fieldname)
				if not _df.get("fetch_if_empty")
				or (_df.get("fetch_if_empty") and not self.get(_df.fieldname))
			]
			values_to_fetch = tuple(
				sorted(
					{
						"name",
						*(_df.fetch_from.split(".")[-1] for _df in fields_to_fetch),
						*(("docstatus",) if check_docstatus else ()),
					}
				)
			)

			# Use cache if available (bulk optimization)
			if link_value_cache is not None:
				cache_for_dt = link_value_cache.get(doctype, {})

				# Get cached value with sentinel for miss detection
				if frappe.db.db_type == "mariadb" and isinstance(docname, str):
					cached = cache_for_dt.get(docname, _NOT_IN_CACHE)
					if cached is _NOT_IN_CACHE:
						cached = cache_for_dt.get(docname.casefold(), _NOT_IN_CACHE)
				else:
					cached = cache_for_dt.get(docname, _NOT_IN_CACHE)

				if cached is _NOT_IN_CACHE:
					# Not prefetched - fall back to original DB query path
					values = _fetch_link_values(doctype, docname, values_to_fetch, meta)
				elif cached is None:
					# Prefetch confirmed document doesn't exist
					values = _dict.fromkeys(values_to_fetch, None)
				elif all(f in cached for f in values_to_fetch):
					# Cache has all required fields
					values = cached
				else:
					# Cache missing some fields - fall back to DB
					values = _fetch_link_values(doctype, docname, values_to_fetch, meta)
					if values is None and not meta.get("is_virtual"):
						values = cached  # Fall back to partial cache
			else:
				# No cache - original behavior
				values = _fetch_link_values(doctype, docname, values_to_fetch, meta)

			# fallback to dict with field_to_fetch=None if link field value is not found
			# (for compatibility, `values` must have same data type)
			values = values or _dict.fromkeys(values_to_fetch, None)

			if getattr(meta, "issingle", 0):
				values.name = doctype

			if not df.get("is_virtual"):
				# MySQL is case insensitive. Preserve case of the original docname in the Link Field.
				setattr(self, df.fieldname, values.name)

			for _df in fields_to_fetch:
				if self.is_new() or not self.docstatus.is_submitted() or _df.allow_on_submit:
					self.set_fetch_from_value(doctype, _df, values)

			if not values.name:
				invalid_links.append((df.fieldname, docname, get_msg(df, docname)))

			elif (
				df.fieldname != "amended_from"
				and check_docstatus
				and DocStatus(values.docstatus or 0).is_cancelled()
			):
				cancelled_links.append((df.fieldname, docname, get_msg(df, docname)))

		return invalid_links, cancelled_links

	def set_fetch_from_value(self, doctype, df, values):
		fetch_from_fieldname = df.fetch_from.split(".")[-1]
		value = values[fetch_from_fieldname]
		if df.fieldtype in ["Small Text", "Text", "Data"]:
			from frappe.model.meta import get_default_df

			fetch_from_df = get_default_df(fetch_from_fieldname) or frappe.get_meta(doctype).get_field(
				fetch_from_fieldname
			)

			if not fetch_from_df:
				frappe.throw(
					_('Please check the value of "Fetch From" set for field {0}').format(
						frappe.bold(df.label)
					),
					title=_("Wrong Fetch From value"),
				)

			fetch_from_ft = fetch_from_df.get("fieldtype")
			if fetch_from_ft == "Text Editor" and value:
				value = unescape_html(strip_html(value))
		setattr(self, df.fieldname, value)

	def _validate_selects(self):
		if frappe.flags.in_import:
			return

		for df in self.meta.get_select_fields():
			if df.fieldname == "naming_series" or not self.get(df.fieldname) or not df.options:
				continue

			options = (df.options or "").split("\n")

			# if only empty options
			if not filter(None, options):
				continue

			# strip and set
			self.set(df.fieldname, cstr(self.get(df.fieldname)).strip())
			value = self.get(df.fieldname)

			if value not in options and not (frappe.in_test and value.startswith("_T-")):
				# show an elaborate message
				prefix = _("Row #{0}:").format(self.idx) if self.get("parentfield") else ""
				label = self.meta.get_translated_label(df.fieldname)
				comma_options = '", "'.join(_(each) for each in options)

				frappe.throw(
					_('{0} {1} cannot be "{2}". It should be one of "{3}"').format(
						prefix, label, value, comma_options
					)
				)

	def _validate_data_fields(self):
		from frappe.utils import (
			has_unsafe_url_scheme,
			split_emails,
			validate_email_address,
			validate_iban,
			validate_name,
			validate_phone_number,
			validate_phone_number_with_country_code,
			validate_url,
		)

		for phone_field in self.meta.get_phone_fields():
			phone = self.get(phone_field.fieldname)
			validate_phone_number_with_country_code(phone, phone_field.fieldname, _(phone_field.label))

		for attach_field in self.meta.get("fields", {"fieldtype": ["in", ["Attach", "Attach Image"]]}):
			file_url = self.get(attach_field.fieldname)
			if isinstance(file_url, str) and has_unsafe_url_scheme(file_url):
				frappe.throw(
					_("'{0}' is not a valid URL").format(frappe.bold(file_url)), title=_("Invalid URL")
				)

		# data_field options defined in frappe.model.data_field_options
		for data_field in self.meta.get_data_fields():
			data = self.get(data_field.fieldname)
			if not data:
				continue

			data_field_options = data_field.get("options")
			old_fieldtype = data_field.get("oldfieldtype")

			if old_fieldtype and old_fieldtype != "Data":
				continue

			if data_field_options == "Email":
				if (self.owner in frappe.STANDARD_USERS) and (data in frappe.STANDARD_USERS):
					continue

				for email_address in split_emails(data):
					validate_email_address(email_address, throw=True)

			if data_field_options == "Name":
				validate_name(data, throw=True)

			if data_field_options == "Phone":
				validate_phone_number(data, throw=True)

			if data_field_options == "URL":
				validate_url(data, throw=True)
				if has_unsafe_url_scheme(data):
					frappe.throw(
						_("'{0}' is not a valid URL").format(frappe.bold(data)), title=_("Invalid URL")
					)

			if data_field_options == "IBAN":
				validate_iban(data, throw=True)

	def _validate_length(self):
		if frappe.flags.in_install:
			return

		if getattr(self.meta, "issingle", 0):
			# single doctype value type is mediumtext
			return

		type_map = frappe.db.type_map

		for fieldname, value in self.get_valid_dict(ignore_virtual=True).items():
			df = self.meta.get_field(fieldname)

			if not df or df.fieldtype == "Check":
				# skip standard fields and Check fields
				continue

			column_type = type_map[df.fieldtype][0] or None

			if column_type == "varchar":
				default_column_max_length = type_map[df.fieldtype][1] or None
				max_length = cint(df.get("length")) or cint(default_column_max_length)

				if len(cstr(value)) > max_length:
					self.throw_length_exceeded_error(df, max_length, value)

			elif column_type in ("int", "bigint", "smallint"):
				if cint(df.get("length")) > 11:  # We implicitl switch to bigint for >11
					column_type = "bigint"

				max_length = max_positive_value[column_type]

				if abs(cint(value)) > max_length:
					self.throw_length_exceeded_error(df, max_length, value)

	def _validate_code_fields(self):
		for field in self.meta.get_code_fields():
			code_string = self.get(field.fieldname)
			language = field.get("options")

			if language == "Python":
				frappe.utils.validate_python_code(code_string, fieldname=field.label, is_expression=False)

			elif language == "PythonExpression":
				frappe.utils.validate_python_code(code_string, fieldname=field.label)

	def _sync_autoname_field(self):
		"""Keep autoname field in sync with `name`"""
		autoname = self.meta.autoname or ""
		_empty, _field_specifier, fieldname = autoname.partition("field:")

		if fieldname and self.name:
			df = self.meta.get_field(fieldname)
			name = self.cast(self.name, df) if df else self.name
			if name != self.get(fieldname):
				self.set(fieldname, name)

	def throw_length_exceeded_error(self, df, max_length, value):
		# check if parentfield exists (only applicable for child table doctype)
		if self.get("parentfield"):
			reference = _("{0}, Row {1}").format(_(self.doctype), self.idx)
		else:
			reference = f"{_(self.doctype)} {self.name}"

		frappe.throw(
			_("{0}: '{1}' ({3}) will get truncated, as max characters allowed is {2}").format(
				reference, frappe.bold(_(df.label, context=df.parent)), max_length, value
			),
			frappe.CharacterLengthExceededError,
			title=_("Value too big"),
		)

	def _validate_update_after_submit(self):
		# get the full doc with children
		db_values = frappe.get_doc(self.doctype, self.name).as_dict()

		for key in self.as_dict():
			df = self.meta.get_field(key)
			db_value = db_values.get(key)

			if df and not df.allow_on_submit and not df.is_virtual and (self.get(key) or db_value):
				if df.fieldtype in table_fields:
					# just check if the table size has changed
					# individual fields will be checked in the loop for children
					self_value = len(self.get(key))
					db_value = len(db_value)

				else:
					self_value = self.get_value(key)
				# Postgres stores values as `datetime.time`, MariaDB as `timedelta`
				if isinstance(self_value, datetime.timedelta) and isinstance(db_value, datetime.time):
					db_value = datetime.timedelta(
						hours=db_value.hour,
						minutes=db_value.minute,
						seconds=db_value.second,
						microseconds=db_value.microsecond,
					)
				if self_value != db_value:
					frappe.throw(
						_("{0} Not allowed to change {1} after submission from {2} to {3}").format(
							f"Row #{self.idx}:" if self.get("parent") else "",
							frappe.bold(_(df.label, context=df.parent)),
							frappe.bold(db_value),
							frappe.bold(self_value),
						),
						frappe.UpdateAfterSubmitError,
						title=_("Cannot Update After Submit"),
					)

	def _sanitize_content(self, action=None):
		"""Sanitize HTML and Email in field values. Used to prevent XSS.

		- Ignore if 'Ignore XSS Filter' is checked or fieldtype is 'Code'
		"""
		if frappe.flags.in_install:
			return

		action = action or getattr(self, "_action", None)

		for fieldname, value in self.get_valid_dict(ignore_virtual=True).items():
			if not value or not isinstance(value, str):
				continue

			value = frappe.as_unicode(value)

			if "<" not in value and ">" not in value:
				# doesn't look like html so no need
				continue

			elif "<!-- markdown -->" in value and not has_html_tags(value):
				# should be handled separately via the markdown converter function
				continue

			df = self.meta.get_field(fieldname)
			sanitized_value = value

			if df and (
				df.get("ignore_xss_filter")
				or (df.get("fieldtype") in ("Data", "Small Text", "Text") and df.get("options") == "Email")
				or df.get("fieldtype") in ("Attach", "Attach Image", "Barcode", "Code", "JSON")
				or self.docstatus.is_cancelled()
				# fields locked after submit can't change, so leave them as stored
				or (action == "update_after_submit" and not df.get("allow_on_submit") and not self.is_new())
				# same for set-only-once: re-sanitizing a stored value would read as a change
				or (df.get("set_only_once") and not self.is_new() and not self.meta.istable)
			):
				continue

			elif has_html_tags(value):
				sanitized_value = sanitize_html(value, linkify=df and df.fieldtype == "Text Editor")

			elif df and df.fieldtype in ("Text Editor", "HTML Editor", "Markdown Editor"):
				sanitized_value = escape_unfinished_tags(value)

			self.set(fieldname, sanitized_value)

	def _save_passwords(self):
		"""Save password field values in __Auth table"""
		from frappe.utils.password import remove_encrypted_password, set_encrypted_password

		if self.flags.ignore_save_passwords is True:
			return

		for df in self.meta.get("fields", {"fieldtype": ("=", "Password")}):
			if self.flags.ignore_save_passwords and df.fieldname in self.flags.ignore_save_passwords:
				continue
			new_password = self.get(df.fieldname)

			if not new_password:
				remove_encrypted_password(self.doctype, self.name, df.fieldname)

			if new_password and not self.is_dummy_password(new_password):
				# is not a dummy password like '*****'
				set_encrypted_password(self.doctype, self.name, new_password, df.fieldname)

				# set dummy password like '*****'
				self.set(df.fieldname, "*" * len(new_password))

	def get_password(self, fieldname="password", raise_exception=True):
		from frappe.utils.password import get_decrypted_password

		if self.get(fieldname) and not self.is_dummy_password(self.get(fieldname)):
			return self.get(fieldname)

		return get_decrypted_password(self.doctype, self.name, fieldname, raise_exception=raise_exception)

	def is_dummy_password(self, pwd):
		return "".join(set(pwd)) == "*"

	def precision(self, fieldname, parentfield=None) -> int | None:
		"""Return float precision for a particular field (or get global default).

		:param fieldname: Fieldname for which precision is required.
		:param parentfield: If fieldname is in child table."""
		from frappe.model.meta import get_field_precision

		if parentfield and not isinstance(parentfield, str) and parentfield.get("parentfield"):
			parentfield = parentfield.parentfield

		cache_key = parentfield or "main"

		if not hasattr(self, "_precision"):
			self._precision = _dict()

		if cache_key not in self._precision:
			self._precision[cache_key] = _dict()

		if fieldname not in self._precision[cache_key]:
			self._precision[cache_key][fieldname] = None

			doctype = self.meta.get_field(parentfield).options if parentfield else self.doctype
			df = frappe.get_meta(doctype).get_field(fieldname)

			if df and df.fieldtype in ("Currency", "Float", "Percent"):
				self._precision[cache_key][fieldname] = get_field_precision(df, self)

		return self._precision[cache_key][fieldname]

	def get_formatted(
		self, fieldname, doc=None, currency=None, absolute_value=False, translated=False, format=None
	):
		from frappe.utils.formatters import format_value

		df = self.meta.get_field(fieldname)
		if not df:
			from frappe.model.meta import get_default_df

			df = get_default_df(fieldname)

		if (
			df
			and df.fieldtype == "Currency"
			and not currency
			and (currency_field := df.get("options"))
			and (currency_value := self.get(currency_field))
		):
			currency = frappe.db.get_value("Currency", currency_value, cache=True)

		if fieldname and (prop := getattr(type(self), fieldname, None)) and is_a_property(prop):
			val = getattr(self, fieldname)
		else:
			val = self.get(fieldname)

		if translated:
			val = _(val)

		if not doc:
			doc = getattr(self, "parent_doc", None) or self

		if (
			absolute_value or (getattr(doc, "flags", None) and doc.flags.get("absolute_value"))
		) and isinstance(val, int | float):
			val = abs(self.get(fieldname))

		return format_value(val, df=df, doc=doc, currency=currency, format=format)

	def is_print_hide(self, fieldname, df=None, for_print=True):
		"""Return True if fieldname is to be hidden for print.

		Print Hide can be set via the Print Format Builder or in the controller as a list
		of hidden fields. Example

		        class MyDoc(Document):
		                def __setup__(self):
		                        self.print_hide = ["field1", "field2"]

		:param fieldname: Fieldname to be checked if hidden.
		"""
		meta_df = self.meta.get_field(fieldname)
		if meta_df and meta_df.get("__print_hide"):
			return True

		print_hide = 0

		if self.get(fieldname) == 0 and not self.meta.istable:
			print_hide = (df and df.print_hide_if_no_value) or (meta_df and meta_df.print_hide_if_no_value)

		if not print_hide:
			if df and df.print_hide is not None:
				print_hide = df.print_hide
			elif meta_df:
				print_hide = meta_df.print_hide

		return print_hide

	def in_format_data(self, fieldname):
		"""Compatibility shim for third-party server-side print templates.

		The classic print format builder that populated `format_data_map` has been
		removed; builder layouts now render through PrintFormatGenerator, so every
		field is considered in scope here."""
		return True

	def reset_values_if_no_permlevel_access(self, has_access_to, high_permlevel_fields, mask_fields=None):
		"""If the user does not have permissions at permlevel > 0, then reset the values to original / default"""
		to_reset = [
			df
			for df in high_permlevel_fields
			if (
				df.permlevel not in has_access_to
				and df.fieldtype not in display_fieldtypes
				and df.fieldname not in self.flags.get("ignore_permlevel_for_fields", [])
			)
		]

		if not mask_fields:
			mask_fields = []

		to_reset = to_reset + mask_fields

		if not to_reset:
			return

		is_new = self.is_new() or bool(self.parent_doc and self.parent_doc.is_new())
		if is_new:
			# if new, take the amended row's value or the default value
			ref_doc = self.get_amended_from_row() or frappe.new_doc(self.doctype)
		else:
			# get values from old doc
			if self.parent_doc:
				parent_doc = self.parent_doc.get_latest()
				child_docs = [d for d in parent_doc.get(self.parentfield) if d.name == self.name]
				if not child_docs:
					return
				ref_doc = child_docs[0]
			else:
				ref_doc = self.get_latest()

		masked_fieldnames = [df.fieldname for df in to_reset if df.get("mask_readonly")]
		ref_values = {}
		if not is_new and masked_fieldnames:
			ref_values = frappe.db.get_value(self.doctype, self.name, masked_fieldnames, as_dict=True) or {}

		for df in to_reset:
			if df.get("mask_readonly") and not is_new:
				if df.fieldname in ref_values:
					self.set(df.fieldname, ref_values[df.fieldname])
			else:
				self.set(df.fieldname, ref_doc.get(df.fieldname))

	def get_amended_from_row(self):
		parent_doc = self.parent_doc
		if not (parent_doc and parent_doc.get("amended_from") and self.get("_amended_from")):
			return None

		amended_doc = frappe.get_cached_doc(parent_doc.doctype, parent_doc.amended_from)
		if not amended_doc.has_permission("amend"):
			return None

		return next((d for d in amended_doc.get(self.parentfield) if d.name == self._amended_from), None)

	def get_value(self, fieldname):
		df = self.meta.get_field(fieldname)
		val = self.get(fieldname)

		return self.cast(val, df)

	def cast(self, value, df):
		return cast_fieldtype(df.fieldtype, value, show_warning=False)

	def _extract_images_from_text_editor(self):
		from frappe.core.doctype.file.utils import extract_images_from_doc

		if self.doctype != "DocType":
			for df in self.meta.get("fields", {"fieldtype": ("=", "Text Editor")}):
				extract_images_from_doc(self, df.fieldname)


def _filter(data, filters, limit=None):
	"""pass filters as:
	{"key": "val", "key": ["!=", "val"],
	"key": ["in", "val"], "key": ["not in", "val"], "key": "^val",
	"key" : True (exists), "key": False (does not exist) }"""

	out, _filters = [], {}

	if not data:
		return out

	# setup filters as tuples
	if filters:
		for f in filters:
			fval = filters[f]

			if not isinstance(fval, tuple | list):
				if fval is True:
					fval = ("not None", fval)
				elif fval is False:
					fval = ("None", fval)
				elif isinstance(fval, str) and fval.startswith("^"):
					fval = ("^", fval[1:])
				else:
					fval = ("=", fval)

			_filters[f] = fval

	for d in data:
		for f, fval in _filters.items():
			if not compare(getattr(d, f, None), fval[0], fval[1]):
				break
		else:
			out.append(d)
			if limit and len(out) >= limit:
				break

	return out


CACHED_PROPERTIES = tuple(
	prop for prop, value in vars(Document).items() if isinstance(value, cached_property)
)

UNPICKLABLE_KEYS = frozenset(
	(
		"_parent_doc",
		*CACHED_PROPERTIES,
	)
)

RESERVED_KEYWORDS = frozenset(
	(
		"doctype",
		"flags",
		"_parent_doc",
		"_doc_before_save",
		"_action",
		"dont_update_if_missing",
		*CACHED_PROPERTIES,
	)
)


@get_doc.register(Document)
def _identity(doc: Document, *args, **kwargs) -> Document:
	return doc


def execute_action(__doctype, __name, __action, **kwargs):
	"""Execute an action on a document (called by background worker)"""
	doc = frappe.get_doc(__doctype, __name)
	doc.unlock()
	try:
		getattr(doc, __action)(**kwargs)
	except Exception:
		frappe.db.rollback()

		# add a comment (?)
		if frappe.message_log:
			msg = frappe.message_log[-1].get("message")
		else:
			msg = "<pre><code>" + frappe.get_traceback() + "</pre></code>"

		doc.add_comment("Comment", _("Action Failed") + "<br><br>" + msg)
	doc.notify_update()


def bulk_insert(
	doctype: str,
	documents: Iterable["Document"],
	ignore_duplicates: bool = False,
	chunk_size=1000,
	commit_chunks=False,
):
	"""Insert simple Documents objects to database in bulk.

	Warning/Info:
	        - All documents are inserted without triggering ANY hooks.
	        - This function assumes you've done the due dilligence and inserts in similar fashion as db_insert
	        - Documents can be any iterable / generator containing Document objects
	"""

	doctype_meta = frappe.get_meta(doctype)

	valid_column_map = {
		doctype: doctype_meta.get_valid_columns(),
	}

	child_table_fields = doctype_meta.get_table_fields()
	for child_table in child_table_fields:
		valid_column_map[child_table.options] = frappe.get_meta(child_table.options).get_valid_columns()

	documents = iter(documents)
	while document_batch := list(itertools.islice(documents, chunk_size)):
		values_map = {
			doctype: _document_values_generator(document_batch, valid_column_map[doctype]),
		}

		for child_table in child_table_fields:
			values_map[child_table.options] = _document_values_generator(
				[
					ch_doc
					for ch_doc in (
						child_docs for doc in document_batch for child_docs in doc.get(child_table.fieldname)
					)
				],
				valid_column_map[child_table.options],
			)

		for dt, docs in values_map.items():
			frappe.db.bulk_insert(dt, valid_column_map[dt], docs, ignore_duplicates=ignore_duplicates)

		if commit_chunks:
			frappe.db.commit()


BULK_INSERT_SAVEPOINT = "db_insert_in_bulk"
BULK_INSERT_MIN_ROWS = 5


def db_insert_children(doc: Document) -> None:
	rows_in_bulk = {}
	for d in doc.get_all_children():
		if _can_insert_in_bulk(d):
			rows_in_bulk.setdefault(d.doctype, []).append(d)
		else:
			d.db_insert()

	for rows in rows_in_bulk.values():
		db_insert_in_bulk(rows)


def _can_insert_in_bulk(row: Document) -> bool:
	controller = type(row)
	return controller.insert_in_bulk and controller.db_insert is Document.db_insert


def db_insert_in_bulk(rows: list[Document]) -> None:
	if len(rows) < BULK_INSERT_MIN_ROWS or frappe.db.auto_commit_on_many_writes:
		for row in rows:
			row.db_insert()
		return

	for row in rows:
		row._set_name_and_owner_for_insert()

	transaction_writes = frappe.db.transaction_writes
	frappe.db.savepoint(BULK_INSERT_SAVEPOINT)
	try:
		_insert_rows(rows)
	except Exception as e:
		if not (frappe.db.is_primary_key_violation(e) or frappe.db.is_unique_key_violation(e)):
			raise

		frappe.db.rollback(save_point=BULK_INSERT_SAVEPOINT)
		frappe.db.release_savepoint(BULK_INSERT_SAVEPOINT)
		frappe.db.transaction_writes = transaction_writes
		for row in rows:
			row.db_insert()
		return

	frappe.db.release_savepoint(BULK_INSERT_SAVEPOINT)
	for row in rows:
		row.set("__islocal", False)


def _insert_rows(rows: list[Document]) -> None:
	values = [row.get_valid_dict(convert_dates_to_str=True, ignore_virtual=True) for row in rows]
	columns = list(values[0])
	frappe.db.bulk_insert(
		rows[0].doctype, columns, [[row_values[column] for column in columns] for row_values in values]
	)


def _document_values_generator(
	documents: Iterable["Document"],
	columns: list[str],
) -> Generator[tuple[Any]]:
	for doc in documents:
		doc.creation = doc.modified = now()
		doc.owner = doc.modified_by = frappe.session.user
		doc_values = doc.get_valid_dict(
			convert_dates_to_str=True,
			ignore_nulls=True,
			ignore_virtual=True,
		)
		yield tuple(doc_values.get(col) for col in columns)


@frappe.whitelist(methods=["POST"])
def unlock_document(doctype: str, name: str):
	doc = frappe.get_lazy_doc(doctype, name)
	doc.check_permission("write")
	doc.unlock()
	frappe.msgprint(frappe._("Document Unlocked"), alert=True)


def get_lazy_controller(doctype, *, site=None, meta=None, controller=None):
	"""Return the lazy-loading controller class for a doctype.

	`site`, `meta` and `controller` default to the current context. They can be passed
	explicitly during unpickling, where the pickled document must be reconstructed with the
	same schema it was pickled with and no frappe.local context is available.
	"""
	lazy_controllers = frappe.lazy_controllers.setdefault(site or frappe.local.site, {})
	if doctype not in lazy_controllers:
		if meta is None:
			meta = frappe.get_meta(doctype)
		original_controller = controller or get_controller(doctype)
		if meta.is_virtual:  # not supported
			lazy_controllers[doctype] = original_controller
			warnings.warn(f"Virtual doctypes don't support lazy loading: {doctype}", stacklevel=3)
			return original_controller

		# Dynamically construct a class that subclasses LazyDocument and original controller.
		lazy_controller = type(f"Lazy{original_controller.__name__}", (LazyDocument, original_controller), {})
		for df in meta.get_table_fields():
			setattr(lazy_controller, df.fieldname, LazyChildTable(df.fieldname, df.options))

		lazy_controllers[doctype] = lazy_controller
	return lazy_controllers[doctype]


def _reconstruct_lazy_doc(site: str, doctype: str, meta, original_controller):
	"""Reconstruct a lazy document instance during unpickling.

	The lazy controller class is created dynamically, so pickle can't find it by name.
	Rebuild it from the pickled site, meta and original controller instead, without making
	any frappe calls that require an initialized frappe.local.
	"""
	controller = get_lazy_controller(doctype, site=site, meta=meta, controller=original_controller)
	return controller.__new__(controller)


class LazyDocument:
	"""Mixin for Document class that implments lazy loading for child tables."""

	def __reduce__(self):
		"""Make dynamically created lazy controller instances pickle-able."""
		# Lazy controller is type("Lazy...", (LazyDocument, original_controller), {})
		original_controller = type(self).__bases__[1]
		return (
			_reconstruct_lazy_doc,
			(frappe.local.site, self.doctype, self.meta, original_controller),
			self.__getstate__(),
		)

	@override
	def load_children_from_db(self: Document):
		"""Override Document which eagerly loads child tables"""
		# This is a map of loaded children, it should get erased whenever load_children_from_db is
		# called to allow reloading lazily again.
		for fieldname in self._table_fieldnames:
			self.__dict__.pop(fieldname, None)

	@override
	def get(self: Document, key, filters=None, limit=None, default=None):
		# Ensure that table descriptor is triggered at least once
		if isinstance(key, str) and key in self._table_fieldnames:
			getattr(self, key, None)
		return super().get(key, filters, limit, default)

	@override
	def append(self, key: str, value: D | dict | None = None, position: int = -1) -> D:
		# Ensure that table descriptor is triggered at least once
		# key is assumed to be a table fieldname (as expected by Document.append)
		if key not in self.__dict__:
			getattr(self, key, None)
		return super().append(key, value, position)

	@override
	def db_update_all(self):
		self.db_update()
		for fieldname in self._table_fieldnames:
			if fieldname not in self.__dict__:
				# Not fetched, can't possibly change so no need to update
				continue
			for doc in self.get(fieldname):
				doc.db_update()

	@override
	def init_child_tables(self):
		# Avoid initializing anything, descriptor handles it.
		return


class LazyChildTable:
	__slots__ = ("doctype", "fieldname")

	def __init__(self, fieldname: str, doctype: str) -> None:
		self.fieldname = fieldname
		self.doctype = doctype

	def __get__(self, doc: Document, objtype=None):
		# Note: avoid any high level access here, can cause recursion
		fieldname = self.fieldname
		__dict = doc.__dict__
		assert fieldname not in __dict, "Descriptor should not override existing values"
		__dict[fieldname] = []
		children = doc._load_child_table_from_db(fieldname, self.doctype) or []
		# Update __dict__ and convert to Document objects
		doc.extend(fieldname, children)
		return __dict[fieldname]

	# Note: Don't implement __set__ method! https://docs.python.org/3/howto/descriptor.html#descriptor-protocol


def copy_doc(doc: "Document", ignore_no_copy: bool = True) -> "Document":
	"""No_copy fields also get copied."""
	import copy
	from types import MappingProxyType

	def remove_no_copy_fields(d):
		for df in d.meta.get("fields", {"no_copy": 1}):
			if hasattr(d, df.fieldname):
				d.set(df.fieldname, None)

	fields_to_clear = ["name", "owner", "creation", "modified", "modified_by"]

	if not frappe.in_test:
		fields_to_clear.append("docstatus")

	if isinstance(doc, Document):
		d = doc.as_dict()
	elif isinstance(doc, MappingProxyType):  # global test record
		d = dict(doc)
	else:
		d = doc

	newdoc = get_doc(copy.deepcopy(d))
	newdoc.set("__islocal", 1)
	for fieldname in [*fields_to_clear, "amended_from", "amendment_date"]:
		newdoc.set(fieldname, None)

	if not ignore_no_copy:
		remove_no_copy_fields(newdoc)

	for d in newdoc.get_all_children():
		d.set("__islocal", 1)

		for fieldname in fields_to_clear:
			d.set(fieldname, None)

		if not ignore_no_copy:
			remove_no_copy_fields(d)

	return newdoc


def new_doc(
	doctype: str,
	*,
	parent_doc: "Document" | None = None,
	parentfield: str | None = None,
	as_dict: bool = False,
	**kwargs,
) -> "Document":
	"""Return a new document of the given DocType with defaults set.

	:param doctype: DocType of the new document.
	:param parent_doc: [optional] add to parent document.
	:param parentfield: [optional] add against this `parentfield`.
	:param as_dict: [optional] return as dictionary instead of Document.
	:param kwargs: [optional] You can specify fields as field=value pairs in function call.
	"""

	from frappe.model.create_new import get_new_doc

	new_doc = get_new_doc(doctype, parent_doc, parentfield, as_dict=as_dict)

	return new_doc.update(kwargs)


def get_cached_doc(*args: Any, **kwargs: Any) -> "Document":
	"""Identical to `frappe.get_doc`, but return from cache if available."""
	if (key := can_cache_doc(args)) and (doc := frappe.cache.get_value(key)):
		return doc

	# Not found in cache, fetch from DB
	doc = get_doc(*args, **kwargs)

	# Store in cache
	if not key:
		key = get_document_cache_key(doc.doctype, doc.name)

	_set_document_in_cache(key, doc)

	return doc


def _set_document_in_cache(key: str, doc: "Document") -> None:
	frappe.cache.set_value(key, doc, expires_in_sec=3600)


def can_cache_doc(args) -> str | None:
	"""
	Determine if document should be cached based on get_doc params.
	Return cache key if doc can be cached, None otherwise.
	"""

	if not args:
		return

	doctype = args[0]
	name = doctype if len(args) == 1 or args[1] is None else args[1]

	# Only cache if both doctype and name are strings
	if isinstance(doctype, str) and isinstance(name, str):
		return get_document_cache_key(doctype, name)


def get_document_cache_key(doctype: str, name: str):
	return f"document_cache::{doctype}::{name}"


def _flush_pending_document_cache_clears() -> None:
	pending = getattr(frappe.db, "_pending_doc_cache_clears", None)
	if not pending:
		return
	frappe.db._pending_doc_cache_clears = set()
	exact_keys = []
	first_error: Exception | None = None
	for doctype, name in pending:
		if name is not None:
			exact_keys.append(get_document_cache_key(doctype, name))
		else:
			try:
				frappe.cache.delete_keys(get_document_cache_key(doctype, ""))
			except Exception as e:
				if first_error is None:
					first_error = e
				else:
					frappe.logger().error(f"Error clearing document cache for {doctype}", exc_info=True)
	if exact_keys:
		try:
			frappe.cache.delete_value(exact_keys)
		except Exception as e:
			if first_error is None:
				first_error = e
			else:
				frappe.logger().error("Error clearing document cache keys", exc_info=True)
	if first_error is not None:
		raise first_error


def clear_document_cache(doctype: str, name: str | None = None) -> None:
	from frappe.cache_manager import defer_unique_cache_clear

	frappe.db.value_cache.pop(doctype, None)

	if name is not None:
		frappe.cache.delete_value(get_document_cache_key(doctype, name))
	else:
		frappe.cache.delete_keys(get_document_cache_key(doctype, ""))

	defer_unique_cache_clear(
		"_pending_doc_cache_clears", (doctype, name), _flush_pending_document_cache_clears
	)

	if doctype == "System Settings" and hasattr(frappe.local, "system_settings"):
		delattr(frappe.local, "system_settings")

	if doctype == "Website Settings" and hasattr(frappe.local, "website_settings"):
		delattr(frappe.local, "website_settings")


def get_cached_value(
	doctype: str, name: str | dict, fieldname: str | Iterable[str] = "name", as_dict: bool = False
) -> Any:
	try:
		doc = get_cached_doc(doctype, name)
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		return

	if isinstance(fieldname, str):
		if as_dict:
			frappe.throw("Cannot make dict for single fieldname")
		return doc.get(fieldname)

	values = [doc.get(f) for f in fieldname]
	if as_dict:
		return frappe._dict(zip(fieldname, values, strict=False))
	return values


def get_single_value(setting: str, fieldname: str, /, *, as_dict: bool = False):
	"""Return the cached value associated with the given fieldname from single DocType.

	Usage:
		telemetry_enabled = frappe.get_single_value("System Settings", "telemetry_enabled")
	"""
	return get_cached_value(setting, setting, fieldname=fieldname, as_dict=as_dict)


def get_last_doc(
	doctype,
	filters: FilterSignature | None = None,
	order_by="creation desc",
	*,
	for_update=False,
):
	"""Get last created document of this type."""
	d = frappe.get_all(doctype, filters=filters, limit_page_length=1, order_by=order_by, pluck="name")
	if d:
		return get_doc(doctype, d[0], for_update=for_update)
	else:
		raise frappe.DoesNotExistError(doctype=doctype)


def get_single(doctype):
	"""Return a `frappe.model.document.Document` object of the given Single doctype."""
	return get_doc(doctype, doctype)


# backward compatibility: `BaseDocument` was merged into `Document`
# defined here so it can be imported from both the `document` and `base_document` modules
BaseDocument = Document
