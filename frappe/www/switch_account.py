# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe
from frappe import _
from frappe.multi_account import is_enabled

no_cache = 1


def get_context(context):
	if not is_enabled():
		raise frappe.PageDoesNotExistError
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login"
		raise frappe.Redirect
	context.title = _("Switch Account")
	context.no_header = True
