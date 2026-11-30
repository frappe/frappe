# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

"""Which sidebar a `Custom Sidebar` layer arranges, and which layer that is.

A layer is keyed by the sidebar it changes. Layers stored before that are keyed by module only,
and still apply to every sidebar of their module, as they always did, until that sidebar has a
layer of its own at the same level. So a module with two sidebars can give each its own layer,
and an app's sidebar that has no module, such as CRM's, can be customized at all.
"""

from dataclasses import dataclass
from functools import cached_property

import frappe
from frappe import _
from frappe.utils import get_datetime

SITE_LAYER = ""
DEFAULT_EDITOR_ROLES = ("Workspace Manager",)


@dataclass(frozen=True)
class SidebarAddress:
	"""One sidebar the editor arranges.

	`shell` is what the desk draws: the `Sidebar` document's name, or the module's name when its
	base is computed. `sidebar` is that document's name, and `None` for a computed base, which a
	layer can only be keyed to by module.
	"""

	shell: str
	module: str | None
	sidebar: str | None

	@classmethod
	def of(cls, sidebar: str | None = None, module: str | None = None) -> "SidebarAddress":
		"""The sidebar a caller names. Naming only a module means the module's own sidebar, which is
		what every caller did before layers were keyed by sidebar."""
		from frappe.desk.doctype.custom_sidebar.custom_sidebar import check_module
		from frappe.desk.doctype.sidebar.sidebar import get_module_shell

		if sidebar and frappe.db.exists("Sidebar", sidebar):
			owner = frappe.db.get_value("Sidebar", sidebar, "module")
			if module and owner != module:
				frappe.throw(
					_("{0} is not a sidebar of {1}.").format(frappe.bold(sidebar), frappe.bold(module)),
					title=_("Sidebar Moved"),
				)
			return cls(shell=sidebar, module=owner, sidebar=sidebar)

		# A computed sidebar is named after its module, and that is all a client has to send for it.
		if sidebar and not module and not frappe.db.exists("Module Def", sidebar):
			frappe.throw(_("{0} is not a sidebar.").format(frappe.bold(sidebar)))

		module = module or sidebar
		if not module:
			frappe.throw(_("Name the sidebar to customize."))

		check_module(module)
		document = get_module_shell(module)
		if document:
			return cls(shell=document.name, module=module, sidebar=document.name)
		return cls(shell=module, module=module, sidebar=None)

	@cached_property
	def is_module_sidebar(self) -> bool:
		"""Whether this is the sidebar a module-keyed layer was arranged against: the one an editor
		opened when it could only name the module."""
		from frappe.desk.doctype.sidebar.sidebar import get_module_shell

		if not self.sidebar or not self.module:
			return not self.sidebar

		document = get_module_shell(self.module)
		return bool(document) and document.name == self.sidebar

	# -----------------------------------------------------------------------------------
	# The layers
	# -----------------------------------------------------------------------------------

	def layer(self, user: str | None) -> "frappe.Document | None":
		"""This sidebar's layer at one level: its own, or else its module's from before layers were
		keyed by sidebar."""
		name = self.own_layer_name(user) or self.module_layer_name(user)
		return frappe.get_cached_doc("Custom Sidebar", name) if name else None

	def layers(self, user: str | None) -> list:
		"""The layers to apply, in order: the site's, then the user's own. Later ones win."""
		layers = [self.layer(None)]
		if user:
			layers.append(self.layer(user))
		return [layer for layer in layers if layer]

	def layers_below(self, user: str | None) -> list:
		"""The layers under the one `user` edits: the site's under a user's, nothing under the site's."""
		return self.layers(None) if user else []

	def own_layer_name(self, user: str | None, for_update: bool = False) -> str | None:
		if not self.sidebar:
			return None
		filters = {"sidebar": self.sidebar, "user": level_filter(user)}
		return frappe.db.get_value("Custom Sidebar", filters, "name", for_update=for_update)

	def module_layer_name(self, user: str | None, for_update: bool = False) -> str | None:
		if not self.module:
			return None
		filters = {"module": self.module, "sidebar": ["is", "not set"], "user": level_filter(user)}
		return frappe.db.get_value("Custom Sidebar", filters, "name", for_update=for_update)

	def every_layer_name(self) -> list[str]:
		"""Every layer this sidebar owns, at every level and for every user, and the module's older
		layers when this is the module's own sidebar. Another sidebar of the module leaves those to
		the sidebars that still use them."""
		names = []
		if self.sidebar:
			names = frappe.get_all("Custom Sidebar", filters={"sidebar": self.sidebar}, pluck="name")
		if self.module and self.is_module_sidebar:
			names += frappe.get_all(
				"Custom Sidebar", filters={"module": self.module, "sidebar": ["is", "not set"]}, pluck="name"
			)
		return names

	def reset_layer(self, user: str | None) -> None:
		"""Drop this sidebar's layer at one level, so the layer below shows through.

		The module's older layer is shared with the module's other sidebars, so another sidebar
		resetting is given an empty layer of its own instead, which says nothing and stops the
		module's applying to it.
		"""
		if name := self.own_layer_name(user):
			frappe.delete_doc("Custom Sidebar", name, ignore_permissions=True, force=True)

		if not (name := self.module_layer_name(user)):
			return

		if self.is_module_sidebar:
			frappe.delete_doc("Custom Sidebar", name, ignore_permissions=True, force=True)
		else:
			self.writable_layer(user).insert(ignore_permissions=True)

	def writable_layer(self, user: str | None) -> "frappe.Document":
		"""The layer a save at this level writes, locked until the request commits.

		The module's layer from before is taken over when this is the sidebar it was arranged
		against, so it is rewritten rather than left behind. Another sidebar of the module starts a
		layer of its own, and the module's stops applying to it.
		"""
		name = self.own_layer_name(user)
		if not name and self.is_module_sidebar:
			name = self.module_layer_name(user)

		if name:
			doc = frappe.get_doc("Custom Sidebar", name, for_update=True)
		else:
			doc = frappe.new_doc("Custom Sidebar").update({"module": self.module, "user": user or SITE_LAYER})

		doc.sidebar = self.sidebar
		return doc

	# -----------------------------------------------------------------------------------
	# Who may edit the site layer, and whether a save is stale
	# -----------------------------------------------------------------------------------

	@property
	def base_rows(self) -> list:
		"""The rows the layers apply to: the shipped sidebar's, or the module's computed ones."""
		from frappe.desk.doctype.sidebar.sidebar import get_module_base, get_sidebar_items

		if self.module:
			return get_module_base(self.module, self.shell).rows

		return get_sidebar_items([self.sidebar]).get(self.sidebar, [])

	@cached_property
	def editor_roles(self) -> list[str]:
		"""Who may change this sidebar for everyone: the roles its app names, else Workspace Manager."""
		roles = []
		if self.sidebar:
			roles = frappe.get_all(
				"Has Role",
				filters={"parenttype": "Sidebar", "parent": self.sidebar, "parentfield": "editor_roles"},
				pluck="role",
			)
		return roles or list(DEFAULT_EDITOR_ROLES)

	def is_site_editor(self, user: str | None = None) -> bool:
		user = user or frappe.session.user
		return user == "Administrator" or bool(set(self.editor_roles) & set(frappe.get_roles(user)))

	def check_site_editor(self, message: str) -> None:
		if not self.is_site_editor():
			frappe.throw(message, frappe.PermissionError)

	def stamp(self, user: str | None, for_update: bool = False) -> str:
		"""The `modified` of this sidebar's layer at one level, as an editor is handed it: an empty
		string when there is none. Read from the table, not the document cache.

		`for_update` makes it a locking read, which sees a save another request committed since this
		one started; a plain read under REPEATABLE READ would not.
		"""
		name = self.own_layer_name(user, for_update) or self.module_layer_name(user, for_update)
		if not name:
			return ""
		return str(frappe.db.get_value("Custom Sidebar", name, "modified", for_update=for_update))

	def check_not_stale(self, user: str | None, modified: str | None, site_modified: str | None) -> None:
		"""Refuse a save made against a layer someone has saved since the editor opened.

		`modified` is the stamp of the layer being saved, as the editor read it, and an empty string
		when there was none. A user's save also sends the site layer's, since a change made for
		everyone underneath is just as invisible to them. A stamp not sent is not checked, which is
		what older clients do. Call it after `writable_layer`, which holds the lock.
		"""
		if modified is not None and not same_stamp(self.stamp(user, for_update=True), modified):
			frappe.throw(
				_("Someone saved this sidebar after you opened it. Reload it and make your change again."),
				frappe.TimestampMismatchError,
				title=_("Sidebar Changed"),
			)

		if (
			user
			and site_modified is not None
			and not same_stamp(self.stamp(None, for_update=True), site_modified)
		):
			frappe.throw(
				_(
					"This sidebar was changed for everyone after you opened it. Reload it and make your change again."
				),
				frappe.TimestampMismatchError,
				title=_("Sidebar Changed"),
			)


def level_filter(user: str | None):
	"""A filter for one level. A blank Link stores as `''` or NULL depending on how the row was
	written, and both are the site layer."""
	return user or ["in", ["", None]]


def same_stamp(current: str, sent: str) -> bool:
	if not current or not sent:
		return not current and not sent
	return get_datetime(current) == get_datetime(sent)


def get_layers_for(
	user: str, modules: list[str], shells: dict[str, str | None] | None = None
) -> dict[str, list]:
	"""Return every layer that applies to `user`, keyed by shell and in application order.

	`shells` maps each shell being resolved to its module; without it each module stands for its
	own shell. Which layers apply depends on the user, so it is one query for however many shells
	are resolved, the same batching `SidebarContext` does for the bases.

	A shell takes its own layer at each level, else its module's from before layers were keyed by
	sidebar.
	"""
	shells = shells if shells is not None else {module: module for module in modules}
	if not shells:
		return {}

	rows = frappe.get_all(
		"Custom Sidebar",
		filters={"user": ["in", [SITE_LAYER, user]]},
		or_filters={"module": ["in", modules], "sidebar": ["in", list(shells)]},
		fields=["name", "module", "user", "sidebar"],
	)
	own = {(row.sidebar, row.user or SITE_LAYER): row.name for row in rows if row.sidebar}
	by_module = {(row.module, row.user or SITE_LAYER): row.name for row in rows if not row.sidebar}

	# The site's layer first, then the user's own: the application order, not the column's.
	levels = [SITE_LAYER] if user == SITE_LAYER else [SITE_LAYER, user]
	layers: dict[str, list] = {}
	for shell, module in shells.items():
		for level in levels:
			if name := own.get((shell, level)) or by_module.get((module, level)):
				layers.setdefault(shell, []).append(frappe.get_cached_doc("Custom Sidebar", name))

	return layers
