# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import copy
import functools
from collections.abc import Iterable
from uuid import UUID

from pypika.terms import Not

import frappe
import frappe.share
from frappe import _, msgprint
from frappe.app_state import is_module_disabled
from frappe.core.doctype.custom_docperm.custom_docperm import update_custom_docperm
from frappe.core.doctype.permission_type.permission_type import get_doctype_ptype_map
from frappe.query_builder import Criterion, DocType
from frappe.utils import cint, create_batch, cstr, get_user_display_id

std_rights = (
	"select",
	"read",
	"write",
	"create",
	"delete",
	"submit",
	"cancel",
	"amend",
	"print",
	"email",
	"report",
	"import",
	"export",
	"share",
)

rights = std_rights


GUEST_ROLE = "Guest"
ALL_USER_ROLE = "All"  # This includes website users too.
SYSTEM_USER_ROLE = "Desk User"
ADMIN_ROLE = "Administrator"


# These roles are automatically assigned based on user type
AUTOMATIC_ROLES = (GUEST_ROLE, ALL_USER_ROLE, SYSTEM_USER_ROLE, ADMIN_ROLE)


def print_has_permission_check_logs(func):
	@functools.wraps(func)
	def inner(*args, **kwargs):
		if not kwargs.get("print_logs", True):
			outer_check_logs = frappe.flags.pop("has_permission_check_logs", None)
			try:
				return func(*args, **kwargs)
			finally:
				frappe.flags["has_permission_check_logs"] = outer_check_logs

		self_perm_check = True if not kwargs.get("user") else kwargs.get("user") == frappe.session.user
		frappe.flags["has_permission_check_logs"] = []

		result = func(*args, **kwargs)

		# print only if access denied
		# and if user is checking their own permission
		if not result and self_perm_check:
			if logs := frappe.flags.get("has_permission_check_logs"):
				msgprint(("<br>").join(logs))

		frappe.flags.pop("has_permission_check_logs", None)
		return result

	return inner


def _debug_log(log: str, data: dict | list | None = None):
	if not hasattr(frappe.local, "permission_debug_log"):
		frappe.local.permission_debug_log = []
	frappe.local.permission_debug_log.append(frappe._dict(message=log, data=data))


def _pop_debug_log() -> list[frappe._dict]:
	if log := getattr(frappe.local, "permission_debug_log", None):
		del frappe.local.permission_debug_log
		return log
	return []


@print_has_permission_check_logs
def has_permission(
	doctype,
	ptype="read",
	doc=None,
	user=None,
	*,
	parent_doctype=None,
	print_logs=True,
	debug=False,
	ignore_share_permissions=False,
) -> bool:
	"""Return True if user has permission `ptype` for given `doctype`.
	If `doc` is passed, also check user, share and owner permissions.

	:param doctype: DocType to check permission for
	:param ptype: Permission Type to check
	:param doc: Check User Permissions for specified document.
	:param user: User to check permission for. Defaults to current user.
	:param print_logs: If True, will display a message using frappe.msgprint
	                which explains why the permission check failed.
	:param parent_doctype:
	        Required when checking permission for a child DocType (unless doc is specified)
	"""

	if not user:
		user = frappe.session.user

	if user == "Administrator":
		debug and _debug_log("Allowed everything because user is Administrator")
		return True

	if ptype == "share" and frappe.get_system_settings("disable_document_sharing"):
		debug and _debug_log("User can't share because sharing is disabled globally from system settings")
		return False

	if not doc and hasattr(doctype, "doctype"):
		# first argument can be doc or doctype
		doc = doctype
		doctype = doc.doctype

	if frappe.is_table(doctype):
		return has_child_permission(
			doctype,
			ptype,
			doc,
			user,
			parent_doctype,
			debug=debug,
			print_logs=print_logs,
		)

	meta = frappe.get_meta(doctype)

	if is_module_disabled(meta.module):
		debug and _debug_log(f"Not allowed because {meta.module} belongs to a disabled app")
		return False

	# docname == doctype for single doctypes
	if not doc and meta.issingle and not meta.is_virtual:
		doc = meta.name

	if doc:
		if isinstance(doc, str | int):
			# perf: Avoid loading child tables for perm checks
			doc = frappe.get_lazy_doc(meta.name, doc)
		perm = get_doc_permissions(doc, user=user, ptype=ptype, debug=debug).get(ptype)
		if not perm:
			debug and _debug_log(
				"Permission check failed from role permission system. Check if user's role grant them permission to the document."
			)
			if not frappe.flags.get("has_permission_check_logs"):
				msg = _("User {0} does not have access to this document").format(
					frappe.bold(get_user_display_id(user))
				)
				if meta.issingle:
					msg += f": {_(doc.doctype)}"
				elif has_permission(doc.doctype, print_logs=False):
					msg += f": {_(doc.doctype)} - {doc.name}"
				push_perm_check_log(msg, debug=debug)
	else:
		if ptype == "submit" and not cint(meta.is_submittable):
			push_perm_check_log(_("Document Type is not submittable"), debug=debug)
			return False

		if ptype == "import" and not cint(meta.allow_import):
			push_perm_check_log(_("Document Type is not importable"), debug=debug)
			return False

		role_permissions = get_role_permissions(meta, user=user, debug=debug)
		debug and _debug_log(
			"User has following permissions using role permission system", copy.deepcopy(role_permissions)
		)

		perm = role_permissions.get(ptype)

		if not perm:
			push_perm_check_log(
				_("User {0} does not have doctype access via role permission for document {1}").format(
					frappe.bold(get_user_display_id(user)), frappe.bold(_(doctype))
				),
				debug=debug,
			)

	def false_if_not_shared():
		share_rights = ["read", "write", "share", "submit", "email", "print"]
		custom_rights = get_doctype_ptype_map().get(doctype, [])

		if ptype not in share_rights + custom_rights:
			debug and _debug_log(f"Permission type {ptype} can not be shared")
			return False

		rights = ["read" if ptype in ("email", "print") else ptype]

		if doc:
			doc_name = get_doc_name(doc)
			shared = frappe.share.get_shared(
				doctype,
				user,
				rights=rights,
				filters=[["share_name", "=", doc_name]],
				limit=1,
			)
			debug and _debug_log(f"Document is shared with user for {ptype}? {bool(shared)}")
			return bool(shared)

		elif frappe.share.get_shared(doctype, user, rights=rights, limit=1):
			# if atleast one shared doc of that type, then return True
			# this is used in db_query to check if permission on DocType
			debug and _debug_log(f"At least one document is shared with user with perm: {rights}")
			return True

		return False

	if not perm and not ignore_share_permissions:
		debug and _debug_log("Checking if document/doctype is explicitly shared with user")
		perm = false_if_not_shared()

	# select permission is implied by read permission
	if not perm and ptype == "select":
		debug and _debug_log("Checking read permission, because read permission gives select permission")
		perm = has_permission(
			doctype,
			ptype="read",
			doc=doc,
			user=user,
			parent_doctype=parent_doctype,
			print_logs=print_logs,
			debug=debug,
			ignore_share_permissions=ignore_share_permissions,
		)

	return bool(perm)


def get_doc_permissions(doc, user=None, ptype=None, debug=False):
	"""Return a dict of evaluated permissions for given `doc` like `{"read":1, "write":1}`"""
	if not user:
		user = frappe.session.user

	meta = frappe.get_meta(doc.doctype)

	def is_user_owner():
		return (doc.get("owner") or "").lower() == user.lower()

	if not has_controller_permissions(doc, ptype, user=user, debug=debug):
		push_perm_check_log(_("Not allowed via controller permission check"), debug=debug)
		return {ptype: 0}

	permissions = copy.deepcopy(get_role_permissions(meta, user=user, is_owner=is_user_owner(), debug=debug))

	debug and _debug_log(
		"User has following permissions using role permission system", copy.deepcopy(permissions)
	)

	if not cint(meta.is_submittable):
		permissions["submit"] = 0

	if not cint(meta.allow_import):
		permissions["import"] = 0

	# Override with `if_owner` perms irrespective of user
	if permissions.get("has_if_owner_enabled"):
		# apply owner permissions on top of existing permissions
		# some access might be only for the owner
		# eg. everyone might have read access but only owner can delete
		permissions.update(permissions.get("if_owner", {}))
		debug and _debug_log(
			"User is owner of document, so permissions are updated to", copy.deepcopy(permissions)
		)

	if not has_user_permission(doc, user, debug=debug, ptype=ptype):
		if is_user_owner():
			# replace with owner permissions
			permissions = permissions.get("if_owner", {})
			# if_owner does not come with create rights...
			permissions["create"] = 0
			debug and _debug_log("User has only 'If owner' permissions because of User Permissions")
		else:
			debug and _debug_log("User has no permissions because of User Permissions")
			permissions = {}

	debug and _debug_log(
		"Final applicable permissions after evaluating user permissions", copy.deepcopy(permissions)
	)
	return permissions


def get_role_permissions(doctype_meta, user=None, is_owner=None, debug=False):
	"""
	Return dict of evaluated role permissions like:
	        {
	                "read": 1,
	                "write": 0,
	                // if "if_owner" is enabled
	                "if_owner":
	                        {
	                                "read": 1,
	                                "write": 0
	                        }
	        }
	"""
	if isinstance(doctype_meta, str):
		doctype_meta = frappe.get_meta(doctype_meta)  # assuming doctype name was passed

	if not user:
		user = frappe.session.user

	cache_key = (doctype_meta.name, user, bool(is_owner))

	if user == "Administrator":
		debug and _debug_log("all permissions granted because user is Administrator")
		return allow_everything(doctype_meta.name)

	if not frappe.local.role_permissions.get(cache_key) or debug:
		perms = frappe._dict(if_owner={})

		roles = frappe.get_roles(user)
		debug and _debug_log("User has following roles", roles)

		def is_perm_applicable(perm):
			return perm.role in roles and cint(perm.permlevel) == 0

		def has_permission_without_if_owner_enabled(ptype):
			return any(p.get(ptype, 0) and not p.get("if_owner", 0) for p in applicable_permissions)

		applicable_permissions = list(filter(is_perm_applicable, getattr(doctype_meta, "permissions", [])))
		has_if_owner_enabled = any(p.get("if_owner", 0) for p in applicable_permissions)
		perms["has_if_owner_enabled"] = has_if_owner_enabled

		for ptype in get_rights(doctype_meta.name):
			pvalue = any(p.get(ptype, 0) for p in applicable_permissions)
			# check if any perm object allows perm type
			perms[ptype] = cint(pvalue)
			if (
				pvalue
				and has_if_owner_enabled
				and not has_permission_without_if_owner_enabled(ptype)
				and ptype != "create"
			):
				perms["if_owner"][ptype] = cint(pvalue and is_owner)
				# has no access if not owner
				# only provide select or read access so that user is able to at-least access list
				# (and the documents will be filtered based on owner sin further checks)
				perms[ptype] = 1 if ptype in ("select", "read") else 0

		frappe.local.role_permissions[cache_key] = perms

	return frappe.local.role_permissions[cache_key]


def requires_owner_constraint(role_permissions) -> bool | None:
	"""Return True if "select" or "read" isn't available without being creator."""
	if not role_permissions.get("has_if_owner_enabled"):
		return

	if_owner_perms = role_permissions.get("if_owner")
	if not if_owner_perms:
		return

	# has select or read without if owner, no need for constraint
	for perm_type in ("select", "read"):
		if role_permissions.get(perm_type) and perm_type not in if_owner_perms:
			return

	# not checking if either select or read if present in if_owner_perms
	# because either of those is required to perform a query
	return True


def get_user_permissions(user):
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions

	return get_user_permissions(user)


def has_user_permission(doc, user=None, debug=False, *, ptype=None, strict=True):
	"""Return True if User is allowed to view considering User Permissions."""
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions

	user_permissions = get_user_permissions(user)

	if not user_permissions:
		# no user permission rules specified for this doctype
		debug and _debug_log("User is not affected by any user permissions")
		return True

	doctype = doc.get("doctype")
	docname = doc.get("name")

	# don't apply strict user permissions for single doctypes since they contain empty link fields
	apply_strict_user_permissions = strict and (
		False if doc.meta.issingle else frappe.get_system_settings("apply_strict_user_permissions")
	)
	if apply_strict_user_permissions:
		debug and _debug_log("Strict user permissions will be applied")

	if (
		apply_strict_user_permissions
		and doc.get("__islocal")
		and ptype in ("read", "write")
		and (not docname or (docname and not frappe.db.exists(doctype, docname, cache=True)))
	):
		apply_strict_user_permissions = False
		debug and _debug_log("Strict permissions will be skipped on local document")

	# STEP 1: ---------------------
	# check user permissions on self
	if doctype in user_permissions:
		doctype_up = user_permissions.get(doctype, [])
		allowed_docs = get_allowed_docs_for_doctype(doctype_up, doctype)

		# if allowed_docs is empty it states that there is no applicable permission under the current doctype

		# only check if allowed_docs is not empty
		if allowed_docs:
			not_permitted = True
			if doc.meta.is_tree and ptype == "create":
				if parent := doc.get(doc.nsm_parent_field):
					doc_hide_descendants = {d.doc: d.hide_descendants for d in doctype_up}
					for d in _get_parent_and_ancestors(doctype, parent):
						if d in allowed_docs and not doc_hide_descendants[d]:
							not_permitted = False
							break
			else:
				not_permitted = not docname or str(docname) not in allowed_docs

			if not_permitted:
				# no user permissions for this doc specified
				debug and _debug_log(
					"User doesn't have access to this document because of User Permissions, allowed documents",
					list(allowed_docs),
				)
				push_perm_check_log(_("Not allowed for {0}: {1}").format(_(doctype), docname), debug=debug)
				return False

		debug and _debug_log(f"User Has access to {docname} via User Permissions.")

	# STEP 2: ---------------------------------
	# check user permissions in all link fields

	@functools.cache
	def get_allowed_docs(link_doctype):
		return set(get_allowed_docs_for_doctype(user_permissions[link_doctype], doctype))

	def check_user_permission_on_link_fields(d, link_fields):
		# check user permissions for the given link fields of the document object d
		#
		# called for both parent and child records
		for field in link_fields:
			# empty value, do you still want to apply user permissions?
			if not d.get(field.fieldname) and not apply_strict_user_permissions:
				continue

			allowed_docs = get_allowed_docs(field.options)
			if allowed_docs and str(d.get(field.fieldname)) not in allowed_docs:
				# restricted for this link field, and no matching values found
				# make the right message and exit
				link_value = d.get(field.fieldname)
				field_label = _(field.label, context=field.parent) if field.label else field.fieldname
				if not link_value:
					if d.get("parentfield"):
						reason = _(
							"Your User Permissions require field {0} in row {1} of this {2} record."
						).format(field_label, d.idx, _(d.doctype))
					else:
						reason = _("Your User Permissions require field {0} in this {1} record.").format(
							field_label, _(d.doctype)
						)

					if field.fetch_from and not field.fetch_if_empty:
						source_fieldname = field.fetch_from.split(".")[0]
						source_label = d.meta.get_translated_label(source_fieldname)
						hint = _(
							"It is fetched from field {0}. Check that {0} is set and has a {1} that you are allowed to access."
						).format(source_label, _(field.options))
					else:
						hint = _("Set it to a {0} that you are allowed to access.").format(_(field.options))

					msg = f"{reason} {hint}"
				elif d.get("parentfield"):
					# "You are not allowed to access this Employee record because it is linked
					# to Company 'Restricted Company' in row 3, field Reference Type"
					msg = _(
						"You are not allowed to access this {0} record because it is linked to {1} '{2}' in row {3}, field {4}"
					).format(_(d.doctype), _(field.options), link_value, d.idx, field_label)
				else:
					# "You are not allowed to access Company 'Restricted Company' in field Reference Type"
					msg = _(
						"You are not allowed to access this {0} record because it is linked to {1} '{2}' in field {3}"
					).format(_(d.doctype), _(field.options), link_value, field_label)

				push_perm_check_log(msg, debug=debug)

				return False

		return True

	if not check_user_permission_on_link_fields(
		doc, get_user_permission_link_fields(doc.meta, user_permissions)
	):
		return False

	for table_field in doc.meta.get_table_fields(include_computed=True):
		link_fields = get_user_permission_link_fields(frappe.get_meta(table_field.options), user_permissions)
		if not any(get_allowed_docs(field.options) for field in link_fields):
			continue

		for d in doc.get(table_field.fieldname) or []:
			if not check_user_permission_on_link_fields(d, link_fields):
				return False

	return True


def get_user_permission_link_fields(meta, user_permissions):
	"""Return the Link fields of `meta` that point at a DocType the user has User Permissions on."""
	return [
		field
		for field in meta.get_link_fields()
		if not field.ignore_user_permissions and field.options in user_permissions
	]


def has_controller_permissions(doc, ptype, user=None, debug=False) -> bool:
	"""Return controller permissions if denied, True if not defined.

	Controllers can only deny permission, they can not explicitly grant any permission that wasn't
	already present."""
	if not user:
		user = frappe.session.user

	hooks = frappe.get_hooks("has_permission")
	methods = hooks.get(doc.doctype, []) + hooks.get("*", [])

	for method in reversed(methods):
		controller_permission = frappe.call(method, doc=doc, ptype=ptype, user=user, debug=debug)
		debug and _debug_log(f"Controller permission check from {method}: {controller_permission}")
		if not controller_permission:
			return bool(controller_permission)

	return True


def get_doctypes_with_read(user: str | None = None):
	return list({cstr(p.parent) for p in get_valid_perms(user=user) if p.parent and p.read})


@frappe.request_cache
def get_cached_doctypes_with_read(user: str) -> list[str]:
	"""`get_doctypes_with_read`, computed once per request for `user`. Do not mutate the result."""
	return get_doctypes_with_read(user)


def get_valid_perms(doctype=None, user=None, roles=None):
	"""Get valid permissions for the current user from DocPerm and Custom DocPerm"""
	roles = roles or get_roles(user)

	filters = {}
	if doctype:
		filters["parent"] = doctype

	perms = get_perms_for(roles, filters=filters)
	custom_perms = get_perms_for(roles, "Custom DocPerm", filters=filters)

	doctypes_with_custom_perms = get_doctypes_with_custom_docperms()
	if doctype and doctype not in doctypes_with_custom_perms:
		custom_perms.extend(perms)

	elif not doctype:
		for p in perms:
			if p["parent"] not in doctypes_with_custom_perms:
				custom_perms.append(p)

	return custom_perms


def get_all_perms(role):
	"""Return valid permissions for a given role."""
	perms = frappe.get_all("DocPerm", fields="*", filters=dict(role=role))
	custom_perms = frappe.get_all("Custom DocPerm", fields="*", filters=dict(role=role))
	doctypes_with_custom_perms = frappe.get_all("Custom DocPerm", pluck="parent", distinct=True)

	for p in perms:
		if p.parent not in doctypes_with_custom_perms:
			custom_perms.append(p)
	return custom_perms


def get_roles(user=None, with_standard=True):
	"""get roles of current user"""
	if not user:
		user = frappe.session.user

	if user == "Guest" or not user:
		return [GUEST_ROLE]

	def get():
		if user == "Administrator":
			return frappe.get_all("Role", pluck="name")  # return all available roles
		else:
			table = DocType("Has Role")
			roles = (
				frappe.qb.from_(table)
				.where(
					(table.parenttype == "User")
					& (table.parent == user)
					& (table.role.notin(AUTOMATIC_ROLES))
				)
				.select(table.role)
				.run(pluck=True)
			)
			roles += [ALL_USER_ROLE, GUEST_ROLE]
			if is_system_user(user):
				roles.append(SYSTEM_USER_ROLE)
			return roles

	roles = frappe.cache.hget("roles", user, get)

	# filter standard if required
	if not with_standard:
		roles = [r for r in roles if r not in AUTOMATIC_ROLES]

	return roles


def get_doctype_roles(doctype, access_type="read"):
	"""Return a list of roles that are allowed to access the given `doctype`."""
	meta = frappe.get_meta(doctype)
	return [d.role for d in meta.get("permissions") if d.get(access_type)]


def get_perms_for(roles, perm_doctype="DocPerm", filters=None):
	"""Get perms for given roles"""
	query_filters = {"permlevel": 0, "docstatus": 0, "role": ["in", roles]}

	if filters:
		query_filters.update(filters)

	return frappe.get_all(perm_doctype, fields=["*"], filters=query_filters)


def get_doctypes_with_custom_docperms():
	"""Return all the doctypes with Custom Docperms."""

	doctypes = frappe.get_all("Custom DocPerm", fields=["parent"], distinct=1)
	return [d.parent for d in doctypes]


def add_user_permission(
	doctype,
	name,
	user,
	ignore_permissions=False,
	applicable_for=None,
	is_default=0,
	hide_descendants=0,
):
	"""Add user permission"""
	from frappe.core.doctype.user_permission.user_permission import user_permission_exists

	if not user_permission_exists(user, doctype, name, applicable_for):
		if not frappe.db.exists(doctype, name):
			frappe.throw(_("{0} {1} not found").format(_(doctype), name), frappe.DoesNotExistError)

		frappe.get_doc(
			doctype="User Permission",
			user=user,
			allow=doctype,
			for_value=name,
			is_default=is_default,
			applicable_for=applicable_for,
			apply_to_all_doctypes=0 if applicable_for else 1,
			hide_descendants=hide_descendants,
		).insert(ignore_permissions=ignore_permissions)


def remove_user_permission(doctype, name, user, ignore_permissions=False):
	user_permission_name = frappe.db.get_value(
		"User Permission", dict(user=user, allow=doctype, for_value=name)
	)
	frappe.delete_doc(
		"User Permission", user_permission_name, force=True, ignore_permissions=ignore_permissions
	)


def clear_user_permissions_for_doctype(doctype, user=None):
	filters = {"allow": doctype}
	if user:
		filters["user"] = user
	user_permissions_for_doctype = frappe.get_all("User Permission", filters=filters)
	for d in user_permissions_for_doctype:
		frappe.delete_doc("User Permission", d.name, force=True)


def can_import(doctype, raise_exception=False):
	if not ("System Manager" in frappe.get_roles() or has_permission(doctype, "import")):
		if raise_exception:
			raise frappe.PermissionError(f"You are not allowed to import: {doctype}")
		else:
			return False
	return True


def can_export(doctype, raise_exception=False, is_owner=False):
	if "System Manager" in frappe.get_roles():
		return True
	else:
		role_permissions = frappe.permissions.get_role_permissions(doctype, is_owner=is_owner)
		has_access = role_permissions.get("export") or role_permissions.get("if_owner").get("export")
		if not has_access and raise_exception:
			raise frappe.PermissionError(_("You are not allowed to export {} doctype").format(doctype))
		return has_access


def update_permission_property(
	doctype,
	role,
	permlevel,
	ptype,
	value=None,
	validate=True,
	if_owner=0,
):
	"""Update a property in Custom Perm"""
	from frappe.core.doctype.custom_docperm.custom_docperm import update_custom_docperm
	from frappe.core.doctype.doctype.doctype import validate_permissions_for_doctype

	out = setup_custom_perms(doctype)

	custom_docperm = frappe.db.get_value(
		"Custom DocPerm", dict(parent=doctype, role=role, permlevel=permlevel)
	)
	if custom_docperm:
		update_custom_docperm(custom_docperm, {ptype: value})

	if validate:
		validate_permissions_for_doctype(doctype)

	return out


def setup_custom_perms(parent):
	"""if custom permssions are not setup for the current doctype, set them up"""
	if not frappe.db.exists("Custom DocPerm", dict(parent=parent)):
		copy_perms(parent)
		return True


def add_permission(doctype, role, permlevel=0, ptype=None):
	"""Add a new permission rule to the given doctype
	for the given Role and Permission Level"""
	from frappe.core.doctype.doctype.doctype import validate_permissions_for_doctype

	setup_custom_perms(doctype)

	if frappe.db.get_value(
		"Custom DocPerm", dict(parent=doctype, role=role, permlevel=permlevel, if_owner=0)
	):
		frappe.msgprint(
			_("Rule for this doctype, role, permlevel and if-owner combination already exists.").format(
				doctype,
			),
			alert=True,
		)
		return

	if not ptype:
		ptype = "read"

	custom_docperm = frappe.get_doc(
		{
			"doctype": "Custom DocPerm",
			"__islocal": 1,
			"parent": doctype,
			"parenttype": "DocType",
			"parentfield": "permissions",
			"role": role,
			"permlevel": permlevel,
			ptype: 1,
		}
	)

	custom_docperm.save()

	validate_permissions_for_doctype(doctype)
	return custom_docperm.name


def copy_perms(parent):
	"""Copy all DocPerm in to Custom DocPerm for the given document"""
	for d in frappe.get_all("DocPerm", fields="*", filters=dict(parent=parent)):
		custom_perm = frappe.new_doc("Custom DocPerm")
		custom_perm.update(d)
		custom_perm.insert(ignore_permissions=True)


def get_rule_key(rule):
	return (rule.get("role"), cint(rule.get("permlevel")), cint(rule.get("if_owner")))


def is_sync_tombstone(rule):
	return bool(cint(rule.get("deleted")) and cint(rule.get("sync_to_custom_permissions")))


def sync_custom_perms_with_standard(doctype, standard_perms_before, standard_perms_after, removed_perms):
	"""Apply the app's changes to rules ticked "Sync on Migrate" to the DocType's Custom DocPerm rows.

	Each rule is compared with `standard_perms_before`, the standard rules the site had before this
	migrate, so a change is applied only once. `removed_perms` are the synced deletes.
	"""
	standard_rule_keys = set()
	synced_perms = []
	for standard_perm in standard_perms_after:
		standard_rule_keys.add(get_rule_key(standard_perm))
		if cint(standard_perm.get("sync_to_custom_permissions")):
			synced_perms.append(standard_perm)

	if not synced_perms and not removed_perms:
		return

	custom_perms_by_key = {}
	for custom_perm in frappe.get_all("Custom DocPerm", filters={"parent": doctype}, fields="*"):
		custom_perms_by_key[get_rule_key(custom_perm)] = custom_perm

	if not custom_perms_by_key:
		return

	standard_perms_before_by_key = {}
	for standard_perm in standard_perms_before:
		standard_perms_before_by_key[get_rule_key(standard_perm)] = standard_perm

	permission_types = (*get_rights(doctype), "mask")

	for standard_perm in synced_perms:
		rule_key = get_rule_key(standard_perm)
		standard_perm_before = standard_perms_before_by_key.get(rule_key)
		custom_perm = custom_perms_by_key.get(rule_key)
		if standard_perm_before and custom_perm:
			_apply_changed_permissions(custom_perm, standard_perm_before, standard_perm, permission_types)
		elif not standard_perm_before and not custom_perm:
			_copy_standard_perm_to_custom(doctype, standard_perm, permission_types)

	for removed_perm in removed_perms:
		rule_key = get_rule_key(removed_perm)
		if rule_key in standard_rule_keys or rule_key not in standard_perms_before_by_key:
			continue

		custom_perm = custom_perms_by_key.pop(rule_key, None)
		if custom_perm:
			_remove_custom_perm(custom_perm, custom_perms_by_key.values(), permission_types)


def _apply_changed_permissions(custom_perm, standard_perm_before, standard_perm, permission_types):
	changed_permissions = {}
	for permission_type in permission_types:
		new_value = cint(standard_perm.get(permission_type))
		if new_value != cint(standard_perm_before.get(permission_type)):
			changed_permissions[permission_type] = new_value

	if changed_permissions:
		update_custom_docperm(custom_perm.name, changed_permissions)


def _copy_standard_perm_to_custom(doctype, standard_perm, permission_types):
	permission_values = {}
	for permission_type in permission_types:
		permission_values[permission_type] = cint(standard_perm.get(permission_type))

	new_custom_perm = frappe.new_doc("Custom DocPerm")
	new_custom_perm.update(
		{
			"parent": doctype,
			"parenttype": "DocType",
			"parentfield": "permissions",
			"role": standard_perm.get("role"),
			"permlevel": cint(standard_perm.get("permlevel")),
			"if_owner": cint(standard_perm.get("if_owner")),
			**permission_values,
		}
	)
	new_custom_perm.insert(ignore_permissions=True)


def _remove_custom_perm(custom_perm, other_custom_perms, permission_types):
	# Deleting the last row the site reads would switch the DocType back to its standard rules.
	# Rows of a disabled app are not read.
	other_visible_perms = [perm for perm in other_custom_perms if not cint(perm.get("is_app_disabled"))]
	if not other_visible_perms:
		update_custom_docperm(custom_perm.name, dict.fromkeys(permission_types, 0))
		return

	frappe.delete_doc("Custom DocPerm", custom_perm.name, ignore_permissions=True, force=True)


def reset_perms(doctype):
	"""Reset permissions for given doctype."""
	from frappe.desk.notifications import delete_notification_count_for

	delete_notification_count_for(doctype)
	for custom_docperm in frappe.get_all("Custom DocPerm", filters={"parent": doctype}, pluck="name"):
		frappe.delete_doc("Custom DocPerm", custom_docperm, ignore_permissions=True, force=True)


def get_linked_doctypes(dt: str) -> list:
	meta = frappe.get_meta(dt)
	linked_doctypes = [dt] + [
		d.options
		for d in meta.get(
			"fields",
			{"fieldtype": "Link", "ignore_user_permissions": ("!=", 1), "options": ("!=", "[Select]")},
		)
	]

	return list(set(linked_doctypes))


def get_doc_name(doc):
	if not doc:
		return None
	return doc if isinstance(doc, str) else str(doc.name)


def get_rights(doctype=None):
	if not doctype:
		return std_rights
	custom_rights = get_doctype_ptype_map().get(doctype, [])
	return list(std_rights) + custom_rights


def allow_everything(doctype=None):
	"""Return a dict with access to everything, eg. {"read": 1, "write": 1, ...}."""
	return {ptype: 1 for ptype in get_rights(doctype)}


def get_allowed_docs_for_doctype(user_permissions, doctype):
	"""Return all the docs from the passed `user_permissions` that are allowed under provided doctype."""
	return filter_allowed_docs_for_doctype(user_permissions, doctype, with_default_doc=False)


def filter_allowed_docs_for_doctype(user_permissions, doctype, with_default_doc=True):
	"""Return all the docs from the passed `user_permissions` that are
	allowed under provided doctype along with default doc value if `with_default_doc` is set."""
	allowed_doc = []
	default_doc = None
	for doc in user_permissions:
		if not doc.get("applicable_for") or doc.get("applicable_for") == doctype:
			allowed_doc.append(doc.get("doc"))
			if doc.get("is_default") or (len(user_permissions) == 1 and with_default_doc):
				default_doc = doc.get("doc")

	return (allowed_doc, default_doc) if with_default_doc else allowed_doc


def get_child_user_permission_conditions(doctype: str, user: str | None = None) -> list[Criterion]:
	"""Return the conditions list queries add for User Permissions on child table Link fields."""
	from frappe.database.query import Engine

	engine = Engine()
	engine.get_query(doctype, user=user)
	return engine.get_child_user_permission_conditions(doctype, frappe.qb.DocType(doctype))


def get_child_restricted_docs(doctype: str, names: Iterable[str], user: str | None = None) -> set[str]:
	"""Return the given names of documents hidden by User Permissions on a child table Link field.

	Queries apply this rule in SQL. Report rows are filtered after the query has run, so
	they need the same rule as a plain set of denied names. As in queries, shared documents
	are not hidden. Values match as the `name` column stores them, so '00042' matches 42.
	"""
	values_by_name = {}
	for value in {cstr(name) for name in names}:
		if name := get_stored_name(doctype, value):
			values_by_name.setdefault(name, []).append(value)

	if not values_by_name:
		return set()

	table = frappe.qb.DocType(doctype)
	conditions = get_child_user_permission_conditions(doctype, user)
	if not conditions:
		return set()

	restricted = set()
	for batch in create_batch(list(values_by_name), 5000):
		query = (
			frappe.qb.from_(table)
			.select(table.name)
			.where(table.name.isin(batch))
			.where(Not(Criterion.all(conditions)))
		)
		restricted.update(cstr(name) for name in query.run(pluck=True))

	if restricted:
		restricted -= set(
			frappe.share.get_shared(doctype, user, filters=[["share_name", "in", list(restricted)]])
		)

	return {value for name in restricted for value in values_by_name.get(name, ())}


def get_stored_name(doctype: str, value: str) -> str | None:
	"""Return `value` as the DocType's typed `name` column stores it, or None if it cannot be stored there."""
	autoname = frappe.get_meta(doctype).autoname
	if autoname == "autoincrement":
		digits = value.lstrip("0") or "0"
		if value.isascii() and value.isdigit() and len(digits) <= 19 and int(digits) < 2**63:
			return digits
		return None

	if autoname == "UUID":
		try:
			return str(UUID(value))
		except ValueError:
			return None

	return value or None


def push_perm_check_log(log, debug=False):
	debug and _debug_log(log)
	if frappe.flags.get("has_permission_check_logs") is None:
		return

	frappe.flags.get("has_permission_check_logs").append(log)


def has_child_permission(
	child_doctype,
	ptype="read",
	child_doc=None,
	user=None,
	parent_doctype=None,
	*,
	debug=False,
	print_logs=True,
) -> bool:
	debug and _debug_log("This doctype is a child table, permissions will be checked on parent.")
	if isinstance(child_doc, str):
		child_doc = frappe.db.get_value(
			child_doctype,
			child_doc,
			("parent", "parenttype", "parentfield"),
			as_dict=True,
		)

	if child_doc:
		parent_doctype = child_doc.parenttype

	if not parent_doctype:
		push_perm_check_log(
			_("Please specify a valid parent DocType for {0}").format(frappe.bold(child_doctype)),
			debug=debug,
		)
		return False

	parent_meta = frappe.get_meta(parent_doctype)

	if parent_meta.istable or not (
		valid_parentfields := [
			df.fieldname
			for df in parent_meta.get_table_fields(include_computed=True)
			if df.options == child_doctype
		]
	):
		push_perm_check_log(
			_("{0} is not a valid parent DocType for {1}").format(
				frappe.bold(parent_doctype), frappe.bold(child_doctype)
			),
			debug=debug,
		)
		return False

	if child_doc:
		parentfield = child_doc.parentfield
		if not parentfield:
			push_perm_check_log(
				_("Parentfield not specified in {0}: {1}").format(
					frappe.bold(child_doctype), frappe.bold(child_doc.name)
				),
				debug=debug,
			)
			return False

		if parentfield not in valid_parentfields:
			push_perm_check_log(
				_("{0} is not a valid parentfield for {1}").format(
					frappe.bold(parentfield), frappe.bold(child_doctype)
				),
				debug=debug,
			)
			return False

		permlevel = parent_meta.get_field(parentfield).permlevel
		# checking for select == checking for "select or read"
		# select does not support access of higher permlevel child tables, but read does
		accessible_permlevels = parent_meta.get_permlevel_access(
			"read" if ptype == "select" else ptype, user=user
		)
		if permlevel > 0 and permlevel not in accessible_permlevels:
			push_perm_check_log(
				_("Insufficient Permission Level for {0}").format(frappe.bold(parent_doctype)), debug=debug
			)
			debug and _debug_log(
				f"This table is perm level {permlevel} but user only has access to {accessible_permlevels}"
			)
			return False

		parent_doc = child_doc.parent_doc if hasattr(child_doc, "parent_doc") else None
		if parent_doc is None:
			parent_doc = child_doc.parent
	else:
		parent_doc = None

	return has_permission(
		parent_doctype,
		ptype=ptype,
		doc=parent_doc,
		user=user,
		print_logs=print_logs,
		debug=debug,
	)


def is_system_user(user: str | None = None) -> bool:
	return frappe.get_cached_value("User", user or frappe.session.user, "user_type") == "System User"


def validate_desk_user() -> None:
	"""Raise PermissionError for Website Users and Guest; custom user types may have desk access."""
	from frappe.utils.user import is_website_user

	if is_website_user():
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def check_doctype_permission(doctype: str, ptype: str = "read") -> None:
	"""
	Designed specfically to override DoesNotExistError in some scenarios.
	Ignores share permissions.
	"""

	_message_log = frappe.local.message_log
	frappe.local.message_log = []
	try:
		frappe.has_permission(doctype, ptype, throw=True, ignore_share_permissions=True)
	except frappe.PermissionError:
		frappe.flags.disable_traceback = True
		raise

	frappe.local.message_log = _message_log


def handle_does_not_exist_error(fn):
	"""
	Decorator to override DoesNotExistError when handling exceptions.
	Requires the first argument to be an Exception.
	"""

	@functools.wraps(fn)
	def wrapper(e, *args, **kwargs):
		if isinstance(e, frappe.DoesNotExistError) and (doctype := getattr(e, "doctype", None)):
			try:
				check_doctype_permission(doctype)
			except frappe.PermissionError as _e:
				return fn(_e, *args, **kwargs)

		return fn(e, *args, **kwargs)

	return wrapper


def _get_parent_and_ancestors(doctype, parent):
	yield parent

	from frappe.utils.nestedset import get_ancestors_of

	yield from get_ancestors_of(doctype, parent)


def check_app_permission():
	is_system_manager = "System Manager" in frappe.get_roles(frappe.session.user)
	if is_system_user() and is_system_manager:
		return True
	return False
