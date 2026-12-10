# Copyright (c) 2021, Frappe Technologies and contributors
# License: MIT. See LICENSE

import json
from typing import Any

import frappe
from frappe import _
from frappe.core.utils import find
from frappe.desk.form.linked_with import get_linked_doctypes
from frappe.model.document import Document
from frappe.query_builder import Order
from frappe.utils import cint, cstr


class UserPermission(Document):
	_DOCTYPE_NAME = "User Permission"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		allow: DF.Link
		applicable_for: DF.Link | None
		apply_to_all_doctypes: DF.Check
		for_value: DF.DynamicLink
		hide_descendants: DF.Check
		is_default: DF.Check
		user: DF.Link
	# end: auto-generated types

	def validate(self):
		self.apply_to_all_doctypes = 0 if self.applicable_for else 1
		self.validate_user_permission()
		self.validate_default_permission()

	def on_update(self):
		frappe.cache.hdel("user_permissions", self.user)
		frappe.publish_realtime("update_user_permissions", user=self.user, after_commit=True)

	def on_trash(self):
		frappe.cache.hdel("user_permissions", self.user)
		frappe.publish_realtime("update_user_permissions", user=self.user, after_commit=True)

	def validate_user_permission(self):
		"""checks for duplicate user permission records"""

		duplicate_exists = frappe.get_all(
			self.doctype,
			filters={
				"allow": self.allow,
				"for_value": self.for_value,
				"user": self.user,
				"applicable_for": cstr(self.applicable_for),
				"apply_to_all_doctypes": self.apply_to_all_doctypes,
				"name": ["!=", self.name],
			},
			limit=1,
		)
		if duplicate_exists:
			frappe.throw(_("User permission already exists"), frappe.DuplicateEntryError)

	def validate_default_permission(self):
		"""validate user permission overlap for default value of a particular doctype"""
		overlap_exists = []
		if self.is_default:
			overlap_exists = frappe.get_all(
				self.doctype,
				filters={"allow": self.allow, "user": self.user, "is_default": 1, "name": ["!=", self.name]},
				or_filters={
					"applicable_for": cstr(self.applicable_for),
					"apply_to_all_doctypes": 1,
				},
				limit=1,
			)
		if overlap_exists:
			ref_link = frappe.get_desk_link(self.doctype, overlap_exists[0].name)
			frappe.throw(_("{0} has already assigned default value for {1}.").format(ref_link, self.allow))

	def get_permission_log_options(self, event=None):
		pass


def send_user_permissions(bootinfo):
	bootinfo.user["user_permissions"] = get_user_permissions()


@frappe.whitelist(methods=["GET", "POST"])
def get_current_user_permissions():
	"""Return the permissions of the logged in user."""
	return get_user_permissions(frappe.session.user)


def get_user_permissions(user: str | None = None):
	"""Get all users permissions for the user as a dict of doctype"""
	if not user:
		user = frappe.session.user

	if not user or user in ("Administrator", "Guest"):
		return {}

	cached_user_permissions = frappe.cache.hget("user_permissions", user)

	if cached_user_permissions is not None:
		return cached_user_permissions

	out = {}

	def add_doc_to_perm(perm, doc_name, is_default, hide_descendants):
		# group rules for each type
		# for example if allow is "Customer", then build all allowed customers
		# in a list
		if not out.get(perm.allow):
			out[perm.allow] = []

		out[perm.allow].append(
			frappe._dict(
				{
					"doc": doc_name,
					"applicable_for": perm.get("applicable_for"),
					"is_default": is_default,
					"hide_descendants": hide_descendants,
				}
			)
		)

	try:
		for perm in frappe.get_all(
			"User Permission",
			fields=["allow", "for_value", "applicable_for", "is_default", "hide_descendants"],
			filters=dict(user=user),
		):
			add_doc_to_perm(perm, perm.for_value, perm.is_default, perm.hide_descendants)

			if not frappe.db.exists("DocType", perm.allow, cache=True):
				continue

			meta = frappe.get_meta(perm.allow)
			if meta.is_nested_set() and not perm.hide_descendants:
				decendants = frappe.db.get_descendants(perm.allow, perm.for_value)
				for doc in decendants:
					add_doc_to_perm(perm, doc, False, False)

		out = frappe._dict(out)
		frappe.cache.hset("user_permissions", user, out)
	except frappe.db.SQLError as e:
		if frappe.db.is_table_missing(e):
			# called from patch
			pass

	return out


def clear_descendant_user_permissions(doctype: str) -> None:
	"""Clear the cached permissions that list descendants of `doctype` records, before and after commit."""
	users = frappe.get_all(
		"User Permission",
		filters={"allow": doctype, "hide_descendants": 0},
		pluck="user",
		distinct=True,
	)
	if not users:
		return

	def clear():
		frappe.cache.hdel("user_permissions", users)

	clear()
	frappe.db.after_commit.add(clear)
	frappe.db.after_rollback.add(clear)


def user_permission_exists(user, allow, for_value, applicable_for=None):
	"""Checks if similar user permission already exists"""
	user_permissions = get_user_permissions(user).get(allow, [])
	if not user_permissions:
		return None
	return find(
		user_permissions,
		lambda perm: perm["doc"] == for_value and perm.get("applicable_for") == applicable_for,
	)


@frappe.whitelist(methods=["GET", "POST"])
@frappe.validate_and_sanitize_search_inputs
def get_applicable_for_doctype_list(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict[str, Any]
):
	actual_doctype = filters.get("doctype")
	linked_doctypes_map = get_linked_doctypes(actual_doctype, True)

	linked_doctypes = []
	for linked_doctype, linked_doctype_values in linked_doctypes_map.items():
		linked_doctypes.append(linked_doctype)
		for child_link in linked_doctype_values.get("child_links") or [linked_doctype_values]:
			if child_doctype := child_link.get("child_doctype"):
				linked_doctypes.append(child_doctype)

	linked_doctypes += [actual_doctype]

	if txt:
		linked_doctypes = [d for d in linked_doctypes if txt.lower() in d.lower()]

	linked_doctypes = sorted(set(linked_doctypes))

	return [[doctype] for doctype in linked_doctypes[start : start + page_len]]


def get_permitted_documents(doctype):
	"""Return permitted documents from the given doctype for the session user."""
	# sort permissions in a way to make the first permission in the list to be default
	user_perm_list = sorted(
		get_user_permissions().get(doctype, []), key=lambda x: x.get("is_default"), reverse=True
	)

	return [d.get("doc") for d in user_perm_list if d.get("doc")]


@frappe.whitelist(methods=["GET", "POST"])
def check_applicable_doc_perm(user: str, doctype: str, docname: str | int):
	frappe.only_for("System Manager")
	applicable = []
	doc_exists = frappe.get_all(
		"User Permission",
		fields=["name"],
		filters={
			"user": user,
			"allow": doctype,
			"for_value": docname,
			"apply_to_all_doctypes": 1,
		},
		limit=1,
	)
	if doc_exists:
		applicable = get_linked_doctypes(doctype).keys()
	else:
		data = frappe.get_all(
			"User Permission",
			fields=["applicable_for"],
			filters={
				"user": user,
				"allow": doctype,
				"for_value": docname,
			},
		)
		for permission in data:
			applicable.append(permission.applicable_for)
	return applicable


@frappe.whitelist(methods=["POST"])
def clear_user_permissions(user: str, for_doctype: str):
	frappe.only_for("System Manager")
	# the rows are removed in bulk, so check the delete permission a row-by-row delete would
	frappe.has_permission("User Permission", "delete", throw=True)
	total = frappe.db.count("User Permission", {"user": user, "allow": for_doctype})

	if total:
		frappe.db.delete(
			"User Permission",
			{
				"allow": for_doctype,
				"user": user,
			},
		)
		frappe.clear_cache()

	return total


@frappe.whitelist(methods=["GET", "POST"])
def get_user_permission_list(allow: str, txt: str | None = None, start: int = 0, page_length: int = 50):
	"""One page of User Permissions for `allow`, with each user's name, email and image joined in.
	`txt` searches the user, their email, their name, the value and the applicable doctype."""
	frappe.only_for("System Manager")

	up = frappe.qb.DocType("User Permission")
	user = frappe.qb.DocType("User")
	query = (
		frappe.qb.from_(up)
		.left_join(user)
		.on(up.user == user.name)
		.select(
			up.name,
			up.user,
			up.for_value,
			up.applicable_for,
			up.apply_to_all_doctypes,
			user.full_name,
			user.email,
			user.user_image,
		)
		.where(up.allow == allow)
		.orderby(up.modified, order=Order.desc)
		.orderby(up.name, order=Order.desc)
		.limit(cint(page_length))
		.offset(cint(start))
	)
	if txt:
		like = f"%{txt}%"
		query = query.where(
			up.user.like(like)
			| user.email.like(like)
			| user.full_name.like(like)
			| up.for_value.like(like)
			| up.applicable_for.like(like)
		)
	return query.run(as_dict=True)


@frappe.whitelist(methods=["POST"])
def add_user_permissions(data: str | dict[str, Any]):
	"""Add and update the user permissions"""
	frappe.only_for("System Manager")
	if isinstance(data, str):
		data = json.loads(data)
	data = frappe._dict(data)

	# get all doctypes on whom this permission is applied
	perm_applied_docs = check_applicable_doc_perm(data.user, data.doctype, data.docname)
	exists = frappe.db.exists(
		"User Permission",
		{
			"user": data.user,
			"allow": data.doctype,
			"for_value": data.docname,
			"apply_to_all_doctypes": 1,
		},
	)
	if data.apply_to_all_doctypes == 1 and not exists:
		remove_applicable(perm_applied_docs, data.user, data.doctype, data.docname)
		insert_user_perm(
			data.user, data.doctype, data.docname, data.is_default, data.hide_descendants, apply_to_all=1
		)
		return 1
	elif len(data.applicable_doctypes) > 0 and data.apply_to_all_doctypes != 1:
		remove_apply_to_all(data.user, data.doctype, data.docname)
		update_applicable(perm_applied_docs, data.applicable_doctypes, data.user, data.doctype, data.docname)
		for applicable in data.applicable_doctypes:
			if applicable not in perm_applied_docs:
				insert_user_perm(
					data.user,
					data.doctype,
					data.docname,
					data.is_default,
					data.hide_descendants,
					applicable=applicable,
				)
			elif exists:
				insert_user_perm(
					data.user,
					data.doctype,
					data.docname,
					data.is_default,
					data.hide_descendants,
					applicable=applicable,
				)
		return 1
	return 0


def insert_user_perm(
	user, doctype, docname, is_default=0, hide_descendants=0, apply_to_all=None, applicable=None
):
	user_perm = frappe.new_doc("User Permission")
	user_perm.user = user
	user_perm.allow = doctype
	user_perm.for_value = docname
	user_perm.is_default = is_default
	user_perm.hide_descendants = hide_descendants
	if applicable:
		user_perm.applicable_for = applicable
		user_perm.apply_to_all_doctypes = 0
	else:
		user_perm.apply_to_all_doctypes = 1
	user_perm.insert()


def remove_applicable(perm_applied_docs, user, doctype, docname):
	for applicable_for in perm_applied_docs:
		frappe.db.delete(
			"User Permission",
			{
				"applicable_for": applicable_for,
				"for_value": docname,
				"allow": doctype,
				"user": user,
			},
		)


def remove_apply_to_all(user, doctype, docname):
	frappe.db.delete(
		"User Permission",
		{
			"apply_to_all_doctypes": 1,
			"for_value": docname,
			"allow": doctype,
			"user": user,
		},
	)


def update_applicable(already_applied, to_apply, user, doctype, docname):
	for applied in already_applied:
		if applied not in to_apply:
			frappe.db.delete(
				"User Permission",
				{
					"applicable_for": applied,
					"for_value": docname,
					"allow": doctype,
					"user": user,
				},
			)
