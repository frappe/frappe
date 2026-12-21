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
	def shares_module_layer(self) -> bool:
		"""Whether the module's layer from before layers were keyed by sidebar applies to more than
		this sidebar. It applies to every sidebar of the module, so it is shared while the module
		has more than one. Then a write for one sidebar never rewrites or removes it; only an
		addition the system makes for the whole module is appended to it (`layers_for_an_addition`)."""
		if not self.sidebar or not self.module or self.is_outside_desk:
			return False

		return frappe.db.count("Sidebar", {"module": self.module, "not_a_desk_shell": 0}) > 1

	@cached_property
	def is_outside_desk(self) -> bool:
		"""Whether this sidebar is drawn by its own app outside desk (`not_a_desk_shell`). It is none
		of its module's desk sidebars, so the module's layer from before never applies to it."""
		return bool(self.sidebar and frappe.db.get_value("Sidebar", self.sidebar, "not_a_desk_shell"))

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

	def own_layer_name(self, user: str | None) -> str | None:
		if not self.sidebar:
			return None
		return frappe.db.get_value("Custom Sidebar", {"sidebar": self.sidebar, "user": level_filter(user)})

	def module_layer_name(self, user: str | None) -> str | None:
		if not self.module or self.is_outside_desk:
			return None
		filters = {"module": self.module, "sidebar": ["is", "not set"], "user": level_filter(user)}
		return frappe.db.get_value("Custom Sidebar", filters)

	def reset_every_layer(self) -> None:
		"""Drop every layer of this sidebar, at every level and for every user.

		While the module's older layers are shared, they stay for the module's other sidebars, and
		this one is given an empty layer in front of each, so none of them applies here either.
		"""
		lock_layer_writes()
		delete_layers(self.every_layer_name())

		if not self.shares_module_layer:
			return

		older = {"module": self.module, "sidebar": ["is", "not set"]}
		for user in frappe.get_all("Custom Sidebar", filters=older, pluck="user"):
			self.new_layer(user or None).insert(ignore_permissions=True)

	def every_layer_name(self) -> list[str]:
		"""Every layer this sidebar owns, at every level and for every user, and the module's older
		layers unless the module's other sidebars still use them."""
		names = []
		if self.sidebar:
			names = frappe.get_all("Custom Sidebar", filters={"sidebar": self.sidebar}, pluck="name")
		if self.module and not self.shares_module_layer:
			names += frappe.get_all(
				"Custom Sidebar", filters={"module": self.module, "sidebar": ["is", "not set"]}, pluck="name"
			)
		return names

	def reset_layer(self, user: str | None) -> None:
		"""Drop this sidebar's layer at one level, so the layer below shows through.

		While the module's older layer is shared, it stays for the module's other sidebars, and
		this one is given an empty layer of its own, which says nothing and stops the module's
		applying to it.
		"""
		lock_layer_writes()
		if name := self.own_layer_name(user):
			frappe.delete_doc("Custom Sidebar", name, ignore_permissions=True, force=True)

		if not (name := self.module_layer_name(user)):
			return

		if self.shares_module_layer:
			self.new_layer(user).insert(ignore_permissions=True)
		else:
			frappe.delete_doc("Custom Sidebar", name, ignore_permissions=True, force=True)

	def writable_layer(self, user: str | None) -> "frappe.Document":
		"""The layer a save at this level writes, its row, or the row it is copied from, locked
		until the request commits.

		With no layer of its own yet, this sidebar takes over the module's layer from before, so it
		is rewritten rather than left behind. While the module's other sidebars still use that
		layer, it is copied instead, so it goes on applying to them unchanged. The copy is read
		under the module layer's lock, so it holds what an addition just appended to it.
		"""
		lock_layer_writes()
		if name := self.own_layer_name(user):
			return locked_layer(name)

		if not (name := self.module_layer_name(user)):
			return self.new_layer(user)

		if self.shares_module_layer:
			copy = frappe.copy_doc(locked_layer(name))
			copy.sidebar = self.sidebar
			# What the copy replaces, for the checks that compare a save with it.
			copy.flags.copied_rows = copy.sidebar_items[:]
			return copy

		doc = locked_layer(name)
		doc.sidebar = self.sidebar
		return doc

	def layers_for_an_addition(self, user: str | None) -> list:
		"""The layers an item the system adds to the module's sidebar goes in, at one level.

		A link the system adds, such as a new workspace's, has always gone in the module's layer
		and so reached every sidebar of the module. While that layer is shared it still does: the
		row goes in the module's layer, for the sidebars with no layer of their own, and in each
		layer a sidebar of the module does have.
		"""
		lock_layer_writes()
		if not self.shares_module_layer:
			return [self.writable_layer(user)]

		# The module's layer first, the lock a first write's copy also takes, so a sidebar's copy
		# made at the same time either holds this row already or is found below.
		module_layer = [locked_layer(name)] if (name := self.module_layer_name(user)) else []

		sidebars = frappe.get_all(
			"Sidebar", filters={"module": self.module, "not_a_desk_shell": 0}, pluck="name"
		)
		filters = {"sidebar": ["in", sidebars], "user": level_filter(user)}
		own = [
			name
			for (name,) in frappe.db.get_values(
				"Custom Sidebar", filters, "name", order_by="name asc", for_update=True
			)
		]
		layers = [*module_layer, *(locked_layer(name) for name in own)]
		if module_layer or len(own) == len(sidebars):
			return layers

		return [*layers, SidebarAddress(self.module, self.module, None).new_layer(user)]

	def new_layer(self, user: str | None) -> "frappe.Document":
		return frappe.new_doc("Custom Sidebar").update(
			{"sidebar": self.sidebar, "module": self.module, "user": user or SITE_LAYER}
		)

	# -----------------------------------------------------------------------------------
	# Who may edit the site layer, and whether a save is stale
	# -----------------------------------------------------------------------------------

	@property
	def base_rows(self) -> list:
		"""The rows the layers apply to: the shipped sidebar's, or the module's computed ones.

		A sidebar drawn outside desk is not one of its module's desk shells, so its own rows are read.
		"""
		from frappe.desk.doctype.sidebar.sidebar import get_module_base, get_sidebar_items

		if self.module and not self.is_outside_desk:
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

		`for_update` locks that one row by name, which is a read that sees a save another request
		committed since this one started. The name is found without a lock: a locking read filtered
		on other columns would lock every row it scanned.
		"""
		name = self.own_layer_name(user) or self.module_layer_name(user)
		modified = name and frappe.db.get_value("Custom Sidebar", name, "modified", for_update=for_update)
		return str(modified) if modified else ""

	def check_not_stale(self, user: str | None, modified: str | None, site_modified: str | None) -> None:
		"""Refuse a save made against a layer someone has saved since the editor opened.

		`modified` is the stamp of the layer being saved, as the editor read it, and an empty string
		when there was none. A user's save also sends the site layer's, since a change made for
		everyone underneath is just as invisible to them. A stamp not sent is not checked, which is
		what older clients do. Call it after `writable_layer`, which holds the layer's own row, so
		every save takes its locks in one order: its own row, then the site's.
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


def lock_layer_writes() -> None:
	"""Take the one lock every write to sidebar layers takes first, so they run one at a time.

	A layer that stores only its changes holds a few rows, so the rows a save deletes and inserts
	sit next to other layers' rows in `Sidebar Item`'s parent index, and two saves at once
	deadlock on each other's gap locks. Saves are rare and short, so ordering them all costs
	nothing anybody waits for. The row is `Custom Sidebar`'s own `DocType`, which only a
	doctype sync writes; reads are not blocked.
	"""
	frappe.db.get_value("DocType", "Custom Sidebar", "name", for_update=True)


def locked_layer(name: str) -> "frappe.Document":
	"""A layer whose row is locked until the request commits.

	Only the row, by name. `get_doc(..., for_update=True)` also reads the child rows FOR UPDATE,
	which takes gap locks on `Sidebar Item`'s parent index for the whole request; two saves of
	neighbouring layers then deadlock on each other's inserts. The child rows are locked by the
	save itself, as every document save does.

	The plain load reads this request's snapshot, which is older than the lock when another save
	of this layer committed while this one waited. Then, and only then, it is read again FOR
	UPDATE, which sees that save.
	"""
	modified = frappe.db.get_value("Custom Sidebar", name, "modified", for_update=True)
	doc = frappe.get_doc("Custom Sidebar", name)
	if get_datetime(doc.modified) != get_datetime(modified):
		doc = frappe.get_doc("Custom Sidebar", name, for_update=True)
	return doc


def delete_layers(names: list[str]) -> None:
	"""Delete layers users' first and the site's last, the order a save locks them in."""
	lock_layer_writes()
	if not names:
		return

	levels = frappe.get_all("Custom Sidebar", filters={"name": ["in", names]}, fields=["name", "user"])
	for layer in sorted(levels, key=lambda layer: not layer.user):
		frappe.delete_doc("Custom Sidebar", layer.name, ignore_permissions=True, force=True)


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
