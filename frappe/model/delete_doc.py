# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import os
import shutil
from typing import Any

import frappe
import frappe.defaults
import frappe.model.meta
from frappe import _, get_module_path
from frappe.desk.doctype.tag.tag import delete_tags_for_document
from frappe.model.docstatus import DocStatus
from frappe.model.dynamic_links import get_dynamic_link_map
from frappe.model.naming import get_document_naming_rule, revert_series_if_last
from frappe.model.utils import is_virtual_doctype
from frappe.query_builder import DocType
from frappe.utils.data import get_link_to_form
from frappe.utils.file_manager import remove_all
from frappe.utils.global_search import delete_for_document
from frappe.utils.logging import connection_for
from frappe.utils.password import delete_all_passwords_for, delete_child_row_passwords


def delete_doc(
	doctype: str | None = None,
	name: str | int | list[str | int] | None = None,
	force: int | bool = 0,
	ignore_doctypes: list[str] | None = None,
	for_reload: bool = False,
	ignore_permissions: bool = False,
	flags: dict[str, Any] | None = None,
	ignore_on_trash: bool = False,
	ignore_missing: bool = True,
	delete_permanently: bool = False,
) -> bool | None:
	"""
	Deletes a document and validates if it is not submitted and not linked in a live record.

	Args:
		doctype (str, optional): The document type to delete. If not provided,
			retrieved from frappe.form_dict.get("dt"). Defaults to None.
		name (str | int | list, optional): The name/ID of the document(s) to delete.
			Can be a single name or a list of names. If not provided,
			retrieved from frappe.form_dict.get("dn"). Defaults to None.
		force (bool, optional): When True, bypasses link existence checks and allows
			deletion of documents that are linked to other records. Also allows
			deletion of standard DocTypes. Defaults to 0 (False).
		ignore_doctypes (list, optional): A list of child doctypes to ignore when
			deleting child table records associated with the document. Defaults to None.
		for_reload (bool, optional): When True, indicates the deletion is for reloading
			purposes (like during doctype updates). Skips certain validations like
			permissions and on_trash methods, and automatically sets delete_permanently=True.
			Defaults to False.
		ignore_permissions (bool, optional): When True, bypasses permission checks
			during deletion. Useful for system operations. Defaults to False.
		flags (dict, optional): Additional flags to set on the document during the
			deletion process. These flags affect document behavior during deletion.
			Defaults to None.
		ignore_on_trash (bool, optional): When True, skips calling the document's
			on_trash method, which typically contains cleanup logic. Defaults to False.
		ignore_missing (bool, optional): When True, doesn't raise an error if the
			document doesn't exist and returns False. When False, raises
			frappe.DoesNotExistError if document is missing. Defaults to True.
		delete_permanently (bool, optional): When True, permanently deletes the document
			without adding it to the "Deleted Document" table for recovery purposes.
			When False, the document is soft-deleted and can be recovered. Defaults to False.

	Raises:
		frappe.DoesNotExistError: When document doesn't exist and ignore_missing=False.
		frappe.LinkExistsError: When document is linked to other records and force=False.
		frappe.PermissionError: When user doesn't have delete permissions and ignore_permissions=False.
		frappe.ValidationError: When trying to delete a submitted document.
		frappe.QueryTimeoutError: When document is locked by another user.

	Returns:
		bool: False if document doesn't exist and ignore_missing=True, otherwise None.
	"""
	if not ignore_doctypes:
		ignore_doctypes = []

	# get from form
	if not doctype:
		doctype = frappe.form_dict.get("dt")
		name = frappe.form_dict.get("dn")

	is_virtual = is_virtual_doctype(doctype)

	names = name
	if isinstance(name, str) or isinstance(name, int):
		names = [name]

	for name in names or []:
		if is_virtual:
			doc = frappe.get_doc(doctype, name)
			update_flags(doc, flags, ignore_permissions)
			check_permission_and_not_submitted(doc)

			from frappe.model.document import Document

			if type(doc).delete == Document.delete:
				frappe.throw(
					_("{0} is a Virtual DocType and must implement its own delete() method.").format(doctype)
				)

			doc.delete()
			continue

		# already deleted..?
		if not frappe.db.exists(doctype, name):
			if not ignore_missing:
				raise frappe.DoesNotExistError(doctype=doctype)
			else:
				return False

		doc = None
		if doctype == "DocType":
			custom_field_parents = []
			if for_reload:
				try:
					doc = frappe.get_doc(doctype, name)
				except frappe.DoesNotExistError:
					pass
				else:
					doc.run_method("before_reload")

			else:
				doc = frappe.get_doc(doctype, name)
				if not (doc.custom or frappe.conf.developer_mode or frappe.flags.in_patch or force):
					frappe.throw(_("Standard DocType can not be deleted."))

				update_flags(doc, flags, ignore_permissions)
				check_permission_and_not_submitted(doc)
				# delete custom table fields using this doctype.
				custom_field_parents = frappe.get_all(
					"Custom Field",
					filters={"options": name, "fieldtype": ("in", frappe.model.table_fields)},
					pluck="dt",
				)
				frappe.db.delete(
					"Custom Field", {"options": name, "fieldtype": ("in", frappe.model.table_fields)}
				)
				frappe.db.delete("__global_search", {"doctype": name})

			delete_from_table(doctype, name, ignore_doctypes, None)

			if (
				frappe.conf.developer_mode
				and not doc.custom
				and not (
					for_reload
					or frappe.flags.in_migrate
					or frappe.flags.in_install
					or frappe.flags.in_uninstall
				)
			):
				try:
					delete_controllers(name, doc.module)
				except (OSError, KeyError):
					# in case a doctype doesnt have any controller code  nor any app and module
					pass

			frappe.clear_cache(doctype=name)
			for parent_doctype in custom_field_parents:
				frappe.clear_cache(doctype=parent_doctype)

		else:
			# Lock the doc without waiting
			try:
				frappe.db.get_value(doctype, name, for_update=True, wait=False)
			except (frappe.QueryTimeoutError, frappe.QueryDeadlockError) as error:
				# keep the type: a deadlock has already rolled the transaction back
				frappe.throw(
					_(
						"This document can not be deleted right now as it's being modified by another user. Please try again after some time."
					),
					exc=type(error),
				)
			doc = frappe.get_doc(doctype, name)

			if not for_reload:
				update_flags(doc, flags, ignore_permissions)
				check_permission_and_not_submitted(doc)
				doc.flags.force_delete = force

				if not ignore_on_trash:
					doc.run_method("on_trash")
					doc.flags.in_delete = True
					doc.run_method("on_change")

				# check if links exist
				if not force:
					try:
						check_if_doc_is_linked(doc)
						check_if_doc_is_dynamically_linked(doc)
					except frappe.LinkExistsError as e:
						if doc.meta.has_field("enabled") or doc.meta.has_field("disabled"):
							frappe.throw(
								_("You can disable this {0} instead of deleting it.").format(_(doctype)),
								frappe.LinkExistsError,
							)
						else:
							raise e

			update_naming_series(doc)
			delete_from_table(doctype, name, ignore_doctypes, doc)
			doc.run_method("after_delete")

			# delete attachments
			remove_all(doctype, name, from_delete=True, delete_permanently=delete_permanently)

			if not for_reload:
				# Enqueued at the end, because it gets committed
				# All the linked docs should be checked beforehand
				frappe.enqueue(
					"frappe.model.delete_doc.delete_dynamic_links",
					doctype=doc.doctype,
					name=doc.name,
					now=(
						frappe.in_test
						or frappe.flags.in_install
						or frappe.flags.in_migrate
						or frappe.flags.in_setup_wizard
					),
					enqueue_after_commit=True,
				)

		# delete passwords
		delete_all_passwords_for(doctype, name)

		# clear cache for Document
		doc.clear_cache()
		# delete global search entry
		delete_for_document(doc)
		# delete tag link entry
		delete_tags_for_document(doc)

		if for_reload:
			delete_permanently = True

		if not delete_permanently:
			add_to_deleted_document(doc)

		if doc and not for_reload:
			if not frappe.flags.in_patch:
				try:
					doc.notify_update()
					insert_feed(doc)
				except ImportError:
					pass


def add_to_deleted_document(doc):
	"""Add this document to Deleted Document table. Called after delete"""
	if doc.doctype != "Deleted Document" and frappe.flags.in_install != "frappe":
		frappe.get_doc(
			doctype="Deleted Document",
			deleted_doctype=doc.doctype,
			deleted_name=doc.name,
			data=doc.as_json(),
			owner=frappe.session.user,
		).db_insert()


def update_naming_series(doc):
	if rule := get_document_naming_rule(doc):
		revert_series_if_last(f"{rule.prefix}.#", doc.name, doc)

	if doc.meta.autoname:
		if doc.meta.autoname.startswith("naming_series:") and getattr(doc, "naming_series", None):
			revert_series_if_last(doc.naming_series, doc.name, doc)

		elif doc.meta.autoname.split(":", 1)[0] not in ("Prompt", "field", "hash", "autoincrement"):
			revert_series_if_last(doc.meta.autoname, doc.name, doc)


def delete_from_table(doctype: str, name: str, ignore_doctypes: list[str], doc):
	if doctype != "DocType" and doctype == name:
		frappe.db.delete("Singles", {"doctype": name})
	else:
		frappe.db.delete(doctype, {"name": name})
	if doc:
		child_doctypes = [
			d.options for d in doc.meta.get_table_fields() if frappe.get_meta(d.options).is_virtual == 0
		]

	else:
		child_doctypes = frappe.get_all(
			"DocField",
			fields="options",
			filters={"fieldtype": ["in", frappe.model.table_fields], "parent": doctype},
			pluck="options",
		)

	child_doctypes_to_delete = set(child_doctypes) - set(ignore_doctypes)
	for child_doctype in child_doctypes_to_delete:
		child_filters = {"parenttype": doctype, "parent": name}
		delete_child_row_passwords(child_doctype, child_filters)
		frappe.db.delete(child_doctype, child_filters)


def update_flags(doc, flags=None, ignore_permissions=False):
	if ignore_permissions:
		if not flags:
			flags = {}
		flags["ignore_permissions"] = ignore_permissions

	if flags:
		doc.flags.update(flags)


def check_permission_and_not_submitted(doc):
	# permission
	if not doc.flags.ignore_permissions and frappe.session.user != "Administrator":
		if doc.doctype == "DocType" and not doc.custom:
			frappe.throw(_("Only the Administrator can delete a standard DocType."))
		else:
			doc.check_permission("delete")

	# check if submitted
	if doc.meta.is_submittable and doc.docstatus.is_submitted():
		frappe.msgprint(
			_("{0} {1}: Submitted Record cannot be deleted. You must {2} Cancel {3} it first.").format(
				_(doc.doctype),
				doc.name,
				"<a href='https://docs.frappe.io/erpnext/user/manual/en/delete-submitted-document' target='_blank'>",
				"</a>",
			),
			raise_exception=True,
		)


class LinkedDocumentsOverflow(Exception):
	"""A bounded link lookup reached its limit, so the linked set may be larger than it shows."""


def get_linked_docs(doc, method="Delete", limit: int | None = None) -> list[dict]:
	"""Return the documents statically linked to the given document; with `limit`,
	raise LinkedDocumentsOverflow once a lookup reaches it."""
	from frappe.model.rename_doc import get_link_fields

	link_fields = get_link_fields(doc.doctype)
	ignored_doctypes = set()

	if method == "Cancel" and (doc_ignore_flags := doc.get("ignore_linked_doctypes")):
		ignored_doctypes.update(doc_ignore_flags)
	if method == "Delete":
		ignored_doctypes.update(frappe.get_hooks("ignore_links_on_delete"))

	linked_docs = []

	for lf in link_fields:
		link_dt, link_field, issingle = lf["parent"], lf["fieldname"], lf["issingle"]
		if link_dt in ignored_doctypes or (link_field == "amended_from" and method == "Cancel"):
			continue

		try:
			meta = frappe.get_meta(link_dt)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()
			# This mostly happens when app do not remove their customizations, we shouldn't
			# prevent link checks from failing in those cases
			continue

		if issingle:
			if frappe.db.get_single_value(link_dt, link_field) == doc.name:
				linked_docs.append(
					{"doc": doc.name, "reference_doctype": link_dt, "reference_docname": link_dt}
				)
			continue

		fields = ["name", "docstatus"]

		if meta.istable:
			fields.extend(["parent", "parenttype"])

		if limit and len(linked_docs) >= limit:
			raise LinkedDocumentsOverflow

		rows = frappe.db.get_values(
			link_dt,
			{link_field: doc.name},
			fields,
			as_dict=True,
			order_by=None,
			limit=limit,
		)
		if limit and len(rows) >= limit:
			# rows dropped below could hide blockers beyond the limit
			raise LinkedDocumentsOverflow

		for item in rows:
			# available only in child table cases
			item_parent = getattr(item, "parent", None)
			linked_parent_doctype = item.parenttype if item_parent else link_dt

			if linked_parent_doctype in ignored_doctypes:
				continue

			if method != "Delete" and (method != "Cancel" or not DocStatus(item.docstatus).is_submitted()):
				# don't add if not
				# linked to a non-cancelled doc when deleting or to a submitted doc when cancelling
				continue
			elif link_dt == doc.doctype and (item_parent or item.name) == doc.name:
				# don't add if linked to same item or doc having same name as the item
				continue
			else:
				reference_docname = item_parent or item.name
				linked_docs.append(
					{
						"doc": doc.name,
						"reference_doctype": linked_parent_doctype,
						"reference_docname": reference_docname,
					}
				)

	return linked_docs


def check_if_doc_is_linked(doc, method="Delete"):
	"""
	Raises exception if the given document is linked in another record.
	"""
	links = get_linked_docs(doc, method)
	if links:
		link = links[0]
		raise_link_exists_exception(doc, link["reference_doctype"], link["reference_docname"])


def get_dynamic_linked_docs(doc, method="Delete", limit: int | None = None) -> list[dict]:
	"""Return the documents dynamically linked to the given document; with `limit`,
	raise LinkedDocumentsOverflow once a lookup reaches it."""
	linked_docs = []

	for df in get_dynamic_link_map().get(doc.doctype, []):
		if limit and len(linked_docs) >= limit:
			raise LinkedDocumentsOverflow
		ignore_linked_doctypes = doc.get("ignore_linked_doctypes") or []

		if df.parent in frappe.get_hooks("ignore_links_on_delete") or (
			df.parent in ignore_linked_doctypes and method == "Cancel"
		):
			# don't check for communication and todo!
			continue

		meta = frappe.get_meta(df.parent)
		if meta.issingle:
			# dynamic link in single doc
			refdoc = frappe.db.get_singles_dict(df.parent)
			if (
				refdoc.get(df.options) == doc.doctype
				and refdoc.get(df.fieldname) == doc.name
				and (
					# linked to an non-cancelled doc when deleting
					(method == "Delete" and not DocStatus(refdoc.docstatus).is_cancelled())
					# linked to a submitted doc when cancelling
					or (method == "Cancel" and DocStatus(refdoc.docstatus).is_submitted())
				)
			):
				linked_docs.append(
					{
						"doc": doc.name,
						"reference_doctype": df.parent,
						"reference_docname": df.parent,
						"at_position": "",
					}
				)
		else:
			# dynamic link in table
			RefDoc = DocType(df.parent)
			fields = [RefDoc.name, RefDoc.docstatus]
			if meta.istable:
				fields.extend([RefDoc.parent, RefDoc.parenttype, RefDoc.idx])
			query = (
				frappe.qb.from_(RefDoc)
				.select(*fields)
				.where(RefDoc[df.options] == doc.doctype)
				.where(RefDoc[df.fieldname] == doc.name)
			)
			# filter before limiting, or irrelevant rows could fill the limit
			if method == "Delete":
				query = query.where(RefDoc.docstatus != DocStatus.cancelled())
				if df.parent == "Submission Queue":
					query = query.where(RefDoc.status == "Queued")
			elif method == "Cancel":
				query = query.where(RefDoc.docstatus == DocStatus.submitted())
			if limit:
				query = query.limit(limit)
			rows = query.run(as_dict=True)
			if limit and len(rows) >= limit:
				# rows dropped below could hide blockers beyond the limit
				raise LinkedDocumentsOverflow
			for refdoc in rows:
				# linked to an non-cancelled doc when deleting
				# or linked to a submitted doc when cancelling
				if (method == "Delete" and not DocStatus(refdoc.docstatus).is_cancelled()) or (
					method == "Cancel" and DocStatus(refdoc.docstatus).is_submitted()
				):
					reference_doctype = refdoc.parenttype if meta.istable else df.parent
					reference_docname = refdoc.parent if meta.istable else refdoc.name

					if reference_doctype in frappe.get_hooks("ignore_links_on_delete") or (
						reference_doctype in ignore_linked_doctypes and method == "Cancel"
					):
						# don't check for communication and todo!
						continue

					at_position = f"at Row: {refdoc.idx}" if meta.istable else ""

					linked_docs.append(
						{
							"doc": doc.name,
							"reference_doctype": reference_doctype,
							"reference_docname": reference_docname,
							"at_position": at_position,
						}
					)

	return linked_docs


def check_if_doc_is_dynamically_linked(doc, method="Delete"):
	"""Raise `frappe.LinkExistsError` if the document is dynamically linked"""
	links = get_dynamic_linked_docs(doc, method)
	if links:
		link = links[0]
		raise_link_exists_exception(
			doc, link["reference_doctype"], link["reference_docname"], link["at_position"]
		)


def raise_link_exists_exception(doc, reference_doctype, reference_docname, row=""):
	doc_link = get_link_to_form(doc.doctype, doc.name, doc.name)
	reference_link = get_link_to_form(reference_doctype, reference_docname, reference_docname)

	# hack to display Single doctype only once in message
	if reference_doctype == reference_docname:
		reference_doctype = ""

	exception = frappe.LinkExistsError()
	exception.linked_with = f"{_(reference_doctype)} {reference_link} {row}"
	frappe.throw(
		_("Cannot delete or cancel because {0} {1} is linked with {2} {3} {4}").format(
			_(doc.doctype), doc_link, _(reference_doctype), reference_link, row
		),
		exception,
	)


def delete_dynamic_links(doctype, name):
	delete_references("Submission Queue", doctype, name, "ref_doctype", "ref_docname")
	delete_references("ToDo", doctype, name, "reference_type")
	delete_references("Email Unsubscribe", doctype, name)
	delete_references("DocShare", doctype, name, "share_doctype", "share_name")
	delete_references("Version", doctype, name, "ref_doctype", "docname")
	delete_references("Comment", doctype, name)
	delete_references("View Log", doctype, name)
	delete_references("Document Follow", doctype, name, "ref_doctype", "ref_docname")
	delete_references("Notification Log", doctype, name, "document_type", "document_name")

	# unlink communications
	clear_timeline_references(doctype, name)
	clear_references("Communication", doctype, name)

	clear_references("Activity Log", doctype, name)
	clear_references("Activity Log", doctype, name, "timeline_doctype", "timeline_name")


def delete_references(
	doctype,
	reference_doctype,
	reference_name,
	reference_doctype_field="reference_doctype",
	reference_name_field="reference_name",
):
	# `connection_for` rather than `frappe.db`: this list mixes ordinary DocTypes with log
	# DocTypes, whose rows live in the site's SQLite log database.
	connection_for(doctype).delete(
		doctype, {reference_doctype_field: reference_doctype, reference_name_field: reference_name}
	)


def clear_references(
	doctype,
	reference_doctype,
	reference_name,
	reference_doctype_field="reference_doctype",
	reference_name_field="reference_name",
):
	# Activity Log is a log DocType, so this runs on the log database; Communication is not,
	# so it runs on the site database. The statement is identical on both -- backtick-quoted
	# identifiers and `%s` placeholders mean the same thing to each backend.
	connection_for(doctype).sql(
		f"""update
			`tab{doctype}`
		set
			{reference_doctype_field}=NULL, {reference_name_field}=NULL
		where
			{reference_doctype_field}=%s and {reference_name_field}=%s""",  # nosec
		(reference_doctype, reference_name),
	)


def clear_timeline_references(link_doctype, link_name):
	frappe.db.delete("Communication Link", {"link_doctype": link_doctype, "link_name": link_name})


def insert_feed(doc):
	if (
		frappe.flags.in_install
		or frappe.flags.in_uninstall
		or frappe.flags.in_import
		or getattr(doc, "no_feed_on_delete", False)
	):
		return

	from frappe.utils import get_fullname

	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Deleted",
			"reference_doctype": doc.doctype,
			"subject": f"{_(doc.doctype)} {doc.name}",
			"full_name": get_fullname(doc.owner),
		}
	).insert(ignore_permissions=True)


def delete_controllers(doctype, module):
	"""
	Delete controller code in the doctype folder
	"""
	from frappe.modules.utils import check_app_file_write_allowed

	check_app_file_write_allowed()
	module_path = get_module_path(module)
	dir_path = os.path.join(module_path, "doctype", frappe.scrub(doctype))

	shutil.rmtree(dir_path)
