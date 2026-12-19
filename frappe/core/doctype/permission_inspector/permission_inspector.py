# Copyright (c) 2024, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _, permission_trace
from frappe.model.document import Document
from frappe.permissions import get_applicable_rights, has_permission


class PermissionInspector(Document):
	_DOCTYPE_NAME = "Permission Inspector"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		docname: DF.DynamicLink | None
		permission_type: DF.Data | None
		ref_doctype: DF.Link
		user: DF.Link
	# end: auto-generated types

	# None of these apply, overriden for sanity.
	def load_from_db(self):
		self.init_from_dict({"modified": None, "permission_type": "read"})

	def db_insert(self, *args, **kwargs): ...

	def db_update(self): ...

	@staticmethod
	def get_list(): ...

	@staticmethod
	def get_count(): ...

	@staticmethod
	def get_stats(): ...

	def delete(self): ...


@frappe.whitelist(methods=["GET", "POST"])
def get_permission_trace(
	ref_doctype: str, user: str, permission_type: str = "read", docname: str | None = None
) -> dict:
	"""Explain whether `user` has `permission_type` on a DocType, or on one of its records.

	Returns `{allowed, stages, access, log}`: the stages `has_permission` went through, whether the user
	has each right that applies to the DocType, and the same trace as plain text. Returns `{not_found}`
	when the record doesn't exist."""
	frappe.has_permission("Permission Inspector", "read", throw=True)

	try:
		# load the record once; every check below reuses it
		doc = frappe.get_lazy_doc(ref_doctype, docname) if docname else None
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		return {"not_found": _("{0} {1} not found").format(_(ref_doctype), docname)}
	# debug=True is the point here: it records the trace this method returns
	allowed = has_permission(  # nosemgrep: frappe-query-debug-statement
		ref_doctype, ptype=permission_type, doc=doc, user=user, print_logs=False, debug=True
	)
	trace = permission_trace.pop()

	access = {
		ptype: allowed
		if ptype == permission_type
		else has_permission(ref_doctype, ptype=ptype, doc=doc, user=user, print_logs=False)
		for ptype in get_applicable_rights(ref_doctype)
	}
	return {**trace.as_dict(), "access": access, "log": trace.as_text()}
