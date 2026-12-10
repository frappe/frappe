# Copyright (c) 2020, Frappe Technologies and contributors
# License: MIT. See LICENSE

import frappe
from frappe.model.document import Document


class ModuleProfile(Document):
	_DOCTYPE_NAME = "Module Profile"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.core.doctype.block_module.block_module import BlockModule
		from frappe.types import DF

		block_modules: DF.Table[BlockModule]
		module_profile_name: DF.Data
	# end: auto-generated types

	def onload(self):
		from frappe.permissions import has_permission
		from frappe.utils.modules import get_blockable_module_names

		if not has_permission(self.doctype, "write", self, print_logs=False):
			return

		self.set_onload(
			"all_modules", get_blockable_module_names(blocked=[d.module for d in self.block_modules])
		)

	def get_permission_log_options(self, event=None):
		return {"fields": ["block_modules"]}

	def on_update(self):
		self.clear_cache()
		self.queue_action(
			"update_all_users",
			now=frappe.flags.in_test or frappe.flags.in_install,
			enqueue_after_commit=True,
			queue="long",
		)

	def update_all_users(self):
		"""Changes in module_profile reflected across all its user"""
		users = frappe.get_all("User Module Profile", filters={"module_profile": self.name}, pluck="parent")
		for user in users:
			frappe.get_doc("User", user).save()
