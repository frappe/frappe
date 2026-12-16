# Copyright (c) 2024, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.permissions import _pop_debug_log, get_rights, has_permission
from frappe.utils import get_user_display_id, strip_html


class PermissionInspector(Document):
	_DOCTYPE_NAME = "Permission Inspector"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		docname: DF.DynamicLink | None
		output: DF.Code | None
		permission_type: DF.Literal[
			"read",
			"write",
			"create",
			"delete",
			"submit",
			"cancel",
			"select",
			"amend",
			"print",
			"email",
			"report",
			"import",
			"export",
			"share",
		]
		ref_doctype: DF.Link
		user: DF.Link
	# end: auto-generated types

	def onload(self):
		from frappe.core.doctype.permission_type.permission_type import get_doctype_ptype_map

		self.set_onload("doctype_ptype_map", get_doctype_ptype_map())

	def debug(self) -> dict:
		allowed = self.has_access(self.permission_type, debug=True)
		log = _pop_debug_log()

		self.output = "\n==============================\n".join(
			step.message + (f": {frappe.as_json(step.data, indent=8)}" if step.data else "") for step in log
		)
		self.output += "\n\n" + f"Output of has_permission: {allowed}"

		return {
			"allowed": allowed,
			"user": get_user_display_id(self.user),
			"steps": [{"message": strip_html(step.message), "data": step.data} for step in log],
			"roles": frappe.get_roles(self.user),
			"access": {ptype: self.has_access(ptype) for ptype in get_rights(self.ref_doctype)},
			"output": self.output,
		}

	def has_access(self, ptype: str, debug: bool = False) -> bool:
		return has_permission(
			self.ref_doctype,
			ptype=ptype,
			doc=self.docname,
			user=self.user,
			print_logs=False,
			debug=debug,
		)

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
def inspect(ref_doctype: str, user: str, permission_type: str = "read", docname: str | None = None) -> dict:
	frappe.has_permission("Permission Inspector", "read", throw=True)
	inspector = frappe.get_doc(
		{
			"doctype": "Permission Inspector",
			"ref_doctype": ref_doctype,
			"docname": docname,
			"user": user,
			"permission_type": permission_type,
		}
	)
	return inspector.debug()
