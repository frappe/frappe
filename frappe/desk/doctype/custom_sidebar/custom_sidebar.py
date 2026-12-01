# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

from collections import Counter

import frappe
from frappe import _
from frappe.desk.doctype.custom_sidebar.address import (
	SITE_LAYER,
	SidebarAddress,
	delete_layers,
	lock_layer_writes,
)
from frappe.desk.doctype.custom_sidebar.arrangement import (
	as_sent,
	is_section,
	reduce_arrangement,
	resolve_for_viewer,
	resolve_rows,
)
from frappe.desk.doctype.custom_sidebar.unseen import reduce_for_viewer
from frappe.desk.doctype.sidebar.sidebar import is_linked, item_key, validate_item_route
from frappe.desk.doctype.sidebar_item.sidebar_item import item_type_columns, set_item_columns
from frappe.desk.doctype.sidebar_item_type.sidebar_item_type import offered_item_types
from frappe.desk.doctype.workspace.workspace import (
	check_layer_keeps_its_owner,
	check_workspace_manager,
	is_workspace_manager,
)
from frappe.model.document import Document
from frappe.utils import escape_html


class CustomSidebar(Document):
	_DOCTYPE_NAME = "Custom Sidebar"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.desk.doctype.sidebar_item.sidebar_item import SidebarItem
		from frappe.types import DF

		header_icon: DF.Icon | None
		label: DF.Data | None
		module: DF.Link | None
		sidebar: DF.Link | None
		sidebar_items: DF.Table[SidebarItem]
		user: DF.Link | None
	# end: auto-generated types

	def before_validate(self):
		previous = self.get_doc_before_save()
		set_item_columns(self.sidebar_items, previous.sidebar_items if previous else ())

	def validate(self):
		check_layer_keeps_its_owner(self)
		self.check_site_layer_stays()
		self.validate_target()
		self.validate_unique()
		self.validate_item_routes()
		self.drop_private_workspaces()
		self.anchor_the_items()
		self.validate_one_row_per_item()
		self.validate_added_item_types()

	def check_site_layer_stays(self):
		"""Refuse moving a site layer to another sidebar, module or user unless the caller may edit
		the sidebar it is on.

		`has_permission` reads the sidebar off the layer being saved, so an editor of one sidebar
		could otherwise point another sidebar's layer at theirs and save it. A save that skips
		permissions is the system's own, such as a sidebar taking over its module's layer
		(`SidebarAddress.writable_layer`).
		"""
		before = self.get_doc_before_save()
		if self.flags.ignore_permissions or not before or before.user:
			return

		stored, submitted = site_address(before), site_address(self)
		same = (stored.shell, stored.sidebar or None) == (submitted.shell, submitted.sidebar or None)
		# A move to a user counts too: that layer could then be moved and handed back to the site.
		if (self.user or not same) and not stored.is_site_editor():
			frappe.throw(
				_("You need the {0} role to move this sidebar's layer for everyone.").format(
					" / ".join(_(role) for role in stored.editor_roles)
				),
				frappe.PermissionError,
			)

	def validate_target(self):
		"""Check what the layer arranges in the model rather than in the endpoints, since
		`_validate_links` below no longer checks this document's own Link fields.

		A layer keyed by a sidebar carries that sidebar's module too, kept in step here, so
		everything that finds layers by module (a module being deleted, Reset to standard) still
		finds it. A sidebar its app ships with no module has none.
		"""
		# The site layer is `''`, never NULL, so one index entry stands for it (`on_doctype_update`).
		self.user = self.user or SITE_LAYER

		if self.sidebar:
			if not frappe.db.exists("Sidebar", self.sidebar):
				frappe.throw(_("{0} is not a sidebar.").format(frappe.bold(self.sidebar)))
			self.module = frappe.db.get_value("Sidebar", self.sidebar, "module")
		elif not self.module:
			frappe.throw(_("A customization needs the sidebar or the module it changes."))

		if self.module:
			check_module(self.module)

	def validate_item_routes(self):
		for item in self.sidebar_items:
			validate_item_route(item)

	def validate_unique(self):
		target = (
			{"sidebar": self.sidebar}
			if self.sidebar
			else {"module": self.module, "sidebar": ["is", "not set"]}
		)
		existing = frappe.db.exists(
			self._DOCTYPE_NAME,
			{**target, "user": self.user or ["in", ["", None]], "name": ["!=", self.name]},
		)
		if existing:
			frappe.throw(
				_("A customization for {0} already exists for this layer.").format(
					self.sidebar or self.module
				),
				frappe.DuplicateEntryError,
			)

	def drop_private_workspaces(self):
		"""Drop rows naming someone else's private workspace, or any private one from the site's
		layer.

		A row naming a private page belongs in one place only: the layer of the user who owns it.
		There it is what makes the page's place in the sidebar a stored fact, so the owner can
		arrange it, rename it and hide it from a module's sidebar. Anywhere else it is a row about
		a page its reader cannot open, and in the site's layer it also puts a row per private page
		into the document the whole site shares, where an admin tidying up finds other users'
		pages.

		A page with no row of its own still reaches its owner's sidebar, derived on read from the
		workspace itself (`sidebar.get_private_workspaces`). That is what every page made before
		rows were written relies on, and it is why a row dropped here loses nothing.

		This is enforced here rather than in the endpoints, because every write is a way in: the
		two save endpoints, `add_user_sidebar_item`, `add_site_sidebar_item`, the form and the
		API. It also clears rows a site stored in the wrong layer, on the next save of that layer.

		A public workspace is untouched: its link is stored, and arranging or hiding it is what
		the layers are for. So is a page with no owner at all: `get_workspaces` shows one to
		everybody, so it is a shared page in all but the column, and a layer may hold it.
		"""
		named = {row.link_to for row in self.sidebar_items if row.item_type == "Workspace" and row.link_to}
		if not named:
			return

		# Owned pages only, named rather than excluded. A `!=` filter is wrapped in `ifnull(col, '')`,
		# so on the site layer, whose `user` is the empty string, `for_user != ''` matched nothing
		# and an unowned page was kept there while every owned one was dropped -- the rule stated
		# one way and behaving another.
		owners = frappe.get_all(
			"Workspace",
			filters={"name": ["in", list(named)], "public": 0, "for_user": ["is", "set"]},
			fields=["name", "for_user"],
		)
		private = {row.name for row in owners if row.for_user != self.user}
		if private:
			self.set(
				"sidebar_items",
				[
					row
					for row in self.sidebar_items
					if not (row.item_type == "Workspace" and row.link_to in private)
				],
			)

	def anchor_the_items(self):
		"""Require every row to name a base item the way the model names one.

		A reference that names nothing, with no link and no key, is dropped rather than given a
		derived identity. A derived identity would be a coincidence, and coinciding with a real
		base item is worse than naming nothing. An added row is an item and names itself, from the
		same columns a base item is named by. Nothing is anchored to a row's `name`, because child
		rows are hash-named and recreated on every save.

		A linked row's stored key is blanked here. Its columns are its identity, and a rename
		rewrites them for base and delta together, so a key stored beside them would survive the
		rename still naming the old target. The exception is a reference to an item its app gave
		that fixed key: that key is the item's identity (`item_key`), so the reference keeps it.
		Any other key would make the row name nothing. An added row names itself by its columns,
		so it never takes another item's key.
		"""
		self.set(
			"sidebar_items",
			[row for row in self.sidebar_items if row.added or is_linked(row) or row.key],
		)
		fixed = self.fixed_keys_named_by(self.sidebar_items)
		for row in self.sidebar_items:
			row.key = kept_key(row, fixed)

	def fixed_keys_named_by(self, rows: list) -> set[str]:
		"""`fixed_keys`, asked only when a row holds a key that could be one."""
		keyed = [row for row in rows if row.get("key") and "|" not in row.get("key")]
		return self.fixed_keys() if keyed else set()

	def fixed_keys(self) -> set[str]:
		"""The fixed keys the sidebars this layer arranges give their rows."""
		sidebars = (
			[self.sidebar]
			if self.sidebar
			else frappe.get_all("Sidebar", {"module": self.module, "not_a_desk_shell": 0}, pluck="name")
		)
		return set(
			frappe.get_all(
				"Sidebar Item",
				filters={"parenttype": "Sidebar", "parent": ["in", sidebars or [""]], "key": ["is", "set"]},
				pluck="key",
			)
		)

	def validate_one_row_per_item(self):
		"""Every write to a layer, not only the editor's save (`refuse_duplicate_items`).

		The rows it replaces are the stored ones, or the module layer's for a sidebar's first layer
		copied from it (`SidebarAddress.writable_layer`). They are read with the keys a save leaves
		them (`kept_key`), as the rows being saved now are.
		"""
		before = self.get_doc_before_save()
		rows = before.sidebar_items if before else self.flags.copied_rows or []
		fixed = self.fixed_keys_named_by(rows)
		refuse_duplicate_items(
			self.sidebar_items, [{**row.as_dict(), "key": kept_key(row, fixed)} for row in rows]
		)

	def validate_added_item_types(self):
		"""Refuse an added row of a type this sidebar does not offer (`offered_item_types`), the
		rule every Add menu shows. Rows the layer added before are left alone, so a layer an app
		has since narrowed still saves."""
		before = self.get_doc_before_save()
		already = {item_key(row) for row in before.sidebar_items if row.added} if before else set()
		new = [row for row in self.sidebar_items if row.added and item_key(row) not in already]
		if not new:
			return

		offered = offered_item_types(self.sidebar, self.module)
		for row in new:
			if row.item_type not in offered:
				frappe.throw(
					_("{0} items cannot be added to this sidebar.").format(
						frappe.bold(row.item_type or _("Untyped"))
					),
					title=_("Item Type Not Allowed"),
				)

	def _validate_links(self):
		"""Skip link validation, because a row names a document rather than referencing it.

		Frappe checks that a Dynamic Link's target still exists on every save. Here that would
		mean one deleted report turning every later write to this layer into an error, whether
		relabelling the sidebar or adding a new workspace's link. A row naming something that is
		gone stops applying when the sidebar resolves, which is what an app deleting an item has
		always done to a delta naming it.

		`ignore_links_on_delete` in hooks is the same decision from the other side of the link: a
		sidebar preference must not stop a document being deleted.
		"""
		return

	def on_update(self):
		self.clear_customization_cache()

	def on_trash(self):
		self.clear_customization_cache()

	def clear_customization_cache(self):
		if self.user:
			# A user-scoped arrangement only invalidates that user's boot.
			frappe.cache.hdel("bootinfo", self.user)
		else:
			frappe.cache.delete_key("bootinfo")


def kept_key(row, fixed: set[str]) -> str | None:
	"""The key a stored row keeps (`CustomSidebar.anchor_the_items`)."""
	if is_linked(row) and (row.added or row.key not in fixed):
		return None
	if row.added and row.key in fixed:
		# An added section is its own item, never a shipped one.
		return None
	return row.key


def get_customization(module: str, user: str | None) -> "CustomSidebar | None":
	"""Return the layer for one module's own sidebar at one level, or None."""
	return SidebarAddress.of(module=module).layer(user)


def get_layers(module: str, user: str | None) -> list["CustomSidebar"]:
	"""Return the layers to apply to `module`'s own sidebar, in order: the site's, then the user's."""
	return SidebarAddress.of(module=module).layers(user)


def check_module(module: str) -> None:
	"""Throw unless `module` exists, since a layer is anchored to a module.

	It checks the module, not its sidebar. Most modules have no `Sidebar` document, because their
	base is computed from their contents, and those are customizable, readable and resettable on
	the same terms as a shipped one. What must exist is what the layer is anchored to.
	"""
	if not frappe.db.exists("Module Def", module):
		frappe.throw(_("{0} is not a module.").format(module))


# ---------------------------------------------------------------------------------------
# The merge engine
# ---------------------------------------------------------------------------------------


def resolve_arrangement(
	items: list[dict], layers: list["CustomSidebar"]
) -> tuple[list[dict], dict[str, bool]]:
	"""Fold each layer into `items` in order, returning the result and which items are hidden.

	The merge is `frappe.desk.layers`, which the dock also uses. Each layer is applied by its own
	rule: by anchors when it stores only its changes, as a whole arrangement when it is older than
	that (`arrangement.apply_sidebar_layer`).

	What to do with a hidden item is left to the caller, because the sidebar's two callers differ:
	rendering drops it (`merge_layers`), and the editor keeps it (`layer_arrangement`), since an
	editor that cannot see a hidden item cannot offer to bring it back.
	"""
	return resolve_rows(items, [layer.sidebar_items for layer in layers])


def merge_layers(items: list[dict], layers: list["CustomSidebar"]) -> list[dict]:
	"""Return the arrangement as it renders, for a caller that does not need the hidden keys."""
	return merged_arrangement(items, layers)[0]


def merged_arrangement(items: list[dict], layers: list["CustomSidebar"]) -> tuple[list[dict], set[str]]:
	"""Return the arrangement as it renders, and the keys the layers hid.

	An item left hidden by every layer is removed, rather than rendered as hidden the way the
	dock renders one. Which keys those were is still worth knowing, because a hidden item is a
	decision and a later step can undo it by accident: a private page hidden here is left out of
	the list, so the derived append no longer finds it and adds it straight back. The append is
	given these keys and skips them (`sidebar.append_derived_items`).
	"""
	return without_hidden(*resolve_arrangement(items, layers))


def merged_for_viewer(rows: list, layers: list["CustomSidebar"], perm_ctx) -> tuple[list[dict], set[str]]:
	"""`merged_arrangement` from a sidebar's base rows, for one user. See
	`arrangement.resolve_for_viewer` for why the permission filter runs after an anchored layer."""
	return without_hidden(*resolve_for_viewer(rows, [layer.sidebar_items for layer in layers], perm_ctx))


def without_hidden(resolved: list[dict], hidden: dict[str, bool]) -> tuple[list[dict], set[str]]:
	"""The resolved items that render, and the keys the layers hid."""
	kept = []
	for item in resolved:
		if hidden.get(item_key(item)):
			continue

		# The base's own flag has already done its work, in the seed `resolve_arrangement`
		# builds. Leaving it behind would put `hidden` on an item the payload is about to
		# render, which happens whenever a layer above brings back something the app ships off
		# by default. Popping is safe because every item here is a dict the merge just built.
		item.pop("hidden", None)
		kept.append(item)

	return kept, {key for key, is_hidden in hidden.items() if is_hidden}


# ---------------------------------------------------------------------------------------
# Read API: what the editor opens on
#
# One endpoint per layer, each with its own gate, the same as the dock's reads and this module's
# saves and resets. A single endpoint taking a layer name would put the gate in a branch instead.
# ---------------------------------------------------------------------------------------


def layer_arrangement(module: str, user: str | None) -> list[dict]:
	"""Return `module`'s own sidebar as one layer arranges it. See `arrangement_of`."""
	return arrangement_of(SidebarAddress.of(module=module), user)


def arrangement_of(address: SidebarAddress, user: str | None, include_own: bool = True) -> list[dict]:
	"""Return a sidebar as one layer arranges it, keeping hidden items.

	This is what the editor opens on, and it differs from the boot payload, which drops hidden
	items: an editor that cannot see a hidden item cannot offer to bring it back.

	The layer being edited is included, so the result is the arrangement as it stands, and an
	unarranged layer reads as the layer below it. With `include_own` off it is that layer below:
	the sidebar up to the site's layer for a user, the base for the site. That is what "Default:
	…", "Hidden for everyone" and Reset to default read.

	`added` marks only this layer's own added rows. An item added by a lower layer is a reference
	from here; marking it as added would copy its body into this layer and freeze the label, icon
	and link the lower layer owns.

	The two layers differ on the permission filter, the same as the dock's two reads. A user's own
	arrangement is what is in front of them, so it is filtered. The site's is not: permission is a
	fact about each user, applied to what they boot, so it is not part of what the site arranged.

	A user arranging their own layer is also shown the private pages they made, including the ones
	no row names yet, marked as rows of theirs, so the first save says where each page is instead
	of leaving it to the derivation. The site's layer is shown none of them, because it may hold
	none (`drop_private_workspaces`).
	"""
	layers = address.layers(user) if include_own else address.layers_below(user)
	resolved, hidden, perm_ctx = resolved_for(address, user, layers)

	own = address.layer(user) if include_own else None
	own_added = {item_key(row) for row in own.sidebar_items if row.added} if own else set()

	arrangement = [
		{
			**item,
			"hidden": int(hidden.get(item_key(item), 0)),
			"added": int(item_key(item) in own_added),
		}
		for item in resolved
	]
	if not include_own:
		return arrangement

	return arrangement + unstored_private_items(address.module, user, arrangement, perm_ctx)


def resolved_for(address: SidebarAddress, user: str | None, layers: list) -> tuple[list[dict], dict, object]:
	"""The sidebar with `layers` applied, its hidden map, and the permission context it used.

	Filtered by permission for a user and not for the site, for the reason `arrangement_of` gives.
	"""
	from frappe.desk.doctype.sidebar.sidebar import PRIVATE_MODULE, allowed_added_item

	perm_ctx = frappe.new_doc("Workspace")
	# The Private shell is drawn from the pages this user made rather than from what the module
	# holds, and what it holds is public, so the base has nothing to say about it. See
	# `sidebar.resolve_private_sidebar`.
	rows = [] if address.module == PRIVATE_MODULE else address.base_rows
	resolved, hidden = resolve_for_viewer(
		rows, [layer.sidebar_items for layer in layers], perm_ctx, check_permission=bool(user)
	)
	if user:
		# A row a layer added was never in the base, so the filter above did not see it.
		resolved = [item for item in resolved if allowed_added_item(item, perm_ctx)]

	return resolved, hidden, perm_ctx


def unstored_private_items(
	module: str | None, user: str | None, arrangement: list[dict], perm_ctx
) -> list[dict]:
	"""The user's private pages this layer does not name yet, shaped as rows of their own.

	They are marked `added`, because that is what they become: saving the arrangement stores them,
	and from then on the page's place is a stored fact rather than something derived after the
	merge.
	"""
	from frappe.desk.doctype.sidebar.sidebar import (
		PRIVATE_MODULE,
		all_private_rows,
		filter_sidebar_items,
		get_private_workspaces,
	)

	if not user or not module:
		return []

	by_module = get_private_workspaces(user)
	rows = all_private_rows(by_module) if module == PRIVATE_MODULE else by_module.get(module)
	if not rows:
		return []

	seen = {item_key(item) for item in arrangement}
	return [
		{**item, "hidden": 0, "added": 1}
		for item in filter_sidebar_items(rows, perm_ctx)
		if item_key(item) not in seen
	]


@frappe.whitelist(methods=["GET"])
def get_sidebar_layer(layer: str = "user", sidebar: str | None = None, module: str | None = None) -> dict:
	"""Return what an editor of one layer opens on, for a sidebar or a module's own.

	`items` is the arrangement as the layer stands and `below` the same sidebar without it (see
	`arrangement_of`). `modified` is the layer's stamp, and for a user's layer `site_modified` the
	site's: a save sends them back, and is refused when either layer was saved in between.
	"""
	address = SidebarAddress.of(sidebar, module)
	return layer_state(address, layer_user(address, layer))


def layer_state(address: SidebarAddress, user: str | None) -> dict:
	"""What an editor of one layer opens on (`get_sidebar_layer`), for a caller that has checked who
	may edit it."""
	state = {
		"items": arrangement_of(address, user),
		"below": arrangement_of(address, user, include_own=False),
		"modified": address.stamp(user),
		# What its Add menu offers: the rule a save enforces (`offered_item_types`).
		"item_types": offered_item_types(address.sidebar, address.module),
	}
	if user:
		state["site_modified"] = address.stamp(None)

	return state


def get_resolved_sidebar_items(sidebar: str) -> list[dict]:
	"""Return a sidebar's rows as they render for the session user, in order.

	For an app that draws a sidebar of its own. The site's layer and the user's are applied, rows
	the user may not see are left out, and so are hidden rows and the rows of a hidden section. A
	section is a Section Break row followed by its rows with `child` 1.

	Permission is the session user's, so there is no `user` argument. A section whose rows the user
	may not see is still returned, as desk's boot returns it. Desk's boot resolves its module
	sidebars itself (`sidebar.resolve_sidebar`), which adds a user's private pages and keeps the
	rows of a hidden section.

	Not cached: a handful of queries and a permission check per row, so read it once per page
	load, not on every request.
	"""
	address = SidebarAddress.of(sidebar)
	user = frappe.session.user
	resolved, hidden, _perm_ctx = resolved_for(address, user, address.layers(user))
	return without_hidden_sections(resolved, hidden)


def without_hidden_sections(resolved: list[dict], hidden: dict[str, bool]) -> list[dict]:
	"""The rows that render: `without_hidden`'s list, without the rows of a hidden section too."""
	shown = []
	section_hidden = False
	for item in resolved:
		if is_section(item):
			section_hidden = hidden.get(item_key(item), False)
		if not (item.get("child") and section_hidden):
			shown.append(item)

	return without_hidden(shown, hidden)[0]


@frappe.whitelist()
def get_user_sidebar_layer(module: str | None = None, sidebar: str | None = None) -> list[dict]:
	"""Return how this user has a sidebar arranged. No gate, because it is theirs."""
	return arrangement_of(SidebarAddress.of(sidebar, module), frappe.session.user)


@frappe.whitelist()
def get_site_sidebar_layer(module: str | None = None, sidebar: str | None = None) -> list[dict]:
	address = SidebarAddress.of(sidebar, module)
	return arrangement_of(address, layer_user(address, "site"))


def layer_user(address: SidebarAddress, layer: str) -> str | None:
	"""The `user` a layer is stored under, after checking the caller may edit it."""
	if layer == "user":
		return frappe.session.user

	if layer == "site":
		address.check_site_editor(
			_("You need the {0} role to change this sidebar for everyone.").format(
				" / ".join(_(role) for role in address.editor_roles)
			)
		)
		return None

	frappe.throw(_("{0} is not a layer. A sidebar has a user layer and a site layer.").format(layer))


# ---------------------------------------------------------------------------------------
# Write API
# ---------------------------------------------------------------------------------------


def module_payload(**extra) -> dict:
	"""Return the desk state a customization write invalidates, for the client to swap in."""
	from frappe.boot import build_entity_module_map, get_module_sidebars

	module_sidebars = get_module_sidebars()
	return {
		"module_sidebars": module_sidebars,
		"entity_module": build_entity_module_map(module_sidebars),
		**extra,
	}


@frappe.whitelist()
def save_sidebar_customization(
	module: str | None = None,
	items: list | str | None = None,
	label: str | None = None,
	header_icon: str | None = None,
	sidebar: str | None = None,
	modified: str | None = None,
	site_modified: str | None = None,
):
	"""Save the session user's arrangement of a sidebar, named by `sidebar` or by its module.

	`items` is the whole ordered arrangement the client is showing, the shape a Sortable produces,
	not a delta. A row naming an item carries `key` plus whatever the user changed; a row the user
	added carries `added: 1` and the item itself. Only the differences from the layer below are
	stored (`arrangement.reduce_arrangement`). If `items` is omitted the arrangement is left as it
	is, which is what lets the header be renamed on its own.

	`modified` and `site_modified` are the stamps `get_sidebar_layer` handed out. Sent, they make a
	save made against a layer someone has saved since fail instead of overwriting it.
	"""
	return save_layer(
		SidebarAddress.of(sidebar, module),
		frappe.session.user,
		items,
		label=label,
		header_icon=header_icon,
		modified=modified,
		site_modified=site_modified,
	)


@frappe.whitelist()
def save_site_sidebar(
	module: str | None = None,
	items: list | str | None = None,
	label: str | None = None,
	header_icon: str | None = None,
	sidebar: str | None = None,
	modified: str | None = None,
):
	"""Save the site-wide layer, which applies to every user whose own layer does not override
	it."""
	address = SidebarAddress.of(sidebar, module)
	return save_layer(
		address, layer_user(address, "site"), items, label=label, header_icon=header_icon, modified=modified
	)


@frappe.whitelist()
def reset_user_sidebar(module: str | None = None, sidebar: str | None = None):
	"""Drop the user's own layer, falling back to the site layer and then the base."""
	return reset_layer(SidebarAddress.of(sidebar, module), frappe.session.user)


@frappe.whitelist()
def reset_site_sidebar(module: str | None = None, sidebar: str | None = None):
	address = SidebarAddress.of(sidebar, module)
	return reset_layer(address, layer_user(address, "site"))


@frappe.whitelist()
def reset_to_standard(module: str | None = None, sidebar: str | None = None):
	"""Remove every layer from a sidebar, so it goes back to the one its app ships.

	The other two resets drop one layer and let the next show through. This drops all of them,
	and everyone sees the arrangement the app ships, or the computed base for a module no app
	shipped one for. Named by sidebar while its module's older layers are shared, it leaves those
	for the module's other sidebars and puts an empty layer in front of each for this one. That is why it is called
	"to Standard" rather than "one layer down".

	Named by module, it reaches every layer of the module, as it always has. It reaches every
	user's layer, not just the site's and the caller's, which is why this confirms before it runs
	and is behind the right to curate for everyone.

	The rows are deleted one at a time so each layer's `on_trash` runs: a user's own arrangement
	invalidates their boot cache and nobody else's, and only the document knows whose.
	"""
	address = SidebarAddress.of(sidebar, module)
	if module or not address.sidebar:
		# Every sidebar of the module, so the module's curators decide, as they always have.
		check_workspace_manager(_("You need to be Workspace Manager to reset this for everyone."))
		delete_layers(frappe.get_all("Custom Sidebar", filters={"module": address.module}, pluck="name"))
	else:
		layer_user(address, "site")
		address.reset_every_layer()

	return module_payload()


def save_layer(
	address: SidebarAddress,
	user: str | None,
	items: list | str | None,
	*,
	label: str | None = None,
	header_icon: str | None = None,
	modified: str | None = None,
	site_modified: str | None = None,
) -> dict:
	"""Store one layer of `address` (`write_layer`) and return the desk state it invalidates."""
	write_layer(
		address,
		user,
		items,
		label=label,
		header_icon=header_icon,
		modified=modified,
		site_modified=site_modified,
	)
	return module_payload()


def save_sidebar_layer(
	sidebar: str,
	layer: str,
	items: list[dict] | None,
	*,
	label: str | None = None,
	header_icon: str | None = None,
	modified: str | None = None,
	site_modified: str | None = None,
) -> dict:
	"""Save one layer of one sidebar and return the layer as `get_sidebar_layer` reads it.

	For an app that draws a sidebar of its own. It takes what the desk endpoints take
	(`save_sidebar_customization`, `save_site_sidebar`) and checks the same: who may edit the site
	layer, a stale `modified` / `site_modified`, and two rows for one item. It does not build the
	desk's module payload, which those endpoints return.

	A guest has no layer of their own: the desk endpoints are closed to guests, and a wrapper that
	is not must not let one visitor change the sidebar of every other.
	"""
	if layer == "user" and frappe.session.user == "Guest":
		frappe.throw(_("Log in to customize this sidebar."), frappe.PermissionError)

	address = SidebarAddress.of(sidebar)
	user = layer_user(address, layer)
	write_layer(
		address,
		user,
		items,
		label=label,
		header_icon=header_icon,
		modified=modified,
		site_modified=site_modified,
	)
	return layer_state(address, user)


def write_layer(
	address: SidebarAddress,
	user: str | None,
	items: list | str | None,
	*,
	label: str | None = None,
	header_icon: str | None = None,
	modified: str | None = None,
	site_modified: str | None = None,
) -> None:
	"""Store one layer of `address`: its header, and the arrangement `items` reduces to."""
	doc = address.writable_layer(user)
	address.check_not_stale(user, modified, site_modified)

	if label is not None:
		doc.label = label
	if header_icon is not None:
		doc.header_icon = header_icon

	if items is not None:
		doc.set("sidebar_items", reduced_layer(address, user, doc, sent_rows(items)))

	# ignore_permissions: a user arranging their own sidebar does not need write access to this
	# doctype. Only their own layer is touched, and the arrangement is re-filtered by permissions
	# on every boot whatever is stored here. The savepoint lets the refusal below, and a caller that
	# catches it, still query: Postgres aborts the transaction on a failed statement.
	savepoint = "write_sidebar_layer"
	frappe.db.savepoint(savepoint)
	try:
		doc.save(ignore_permissions=True)
	except Exception as error:
		# Another first save of this layer landed first (`on_doctype_update`). Frappe 16 on Postgres
		# raises the violation raw, since it knows a unique index only by a `_key` name.
		raced = isinstance(error, frappe.UniqueValidationError | frappe.DuplicateEntryError)
		if not (raced or frappe.db.is_duplicate_entry(error)):
			raise
		frappe.db.rollback(save_point=savepoint)
		frappe.clear_last_message()
		frappe.throw(
			_("Someone saved this sidebar after you opened it. Reload it and make your change again."),
			frappe.TimestampMismatchError,
			title=_("Sidebar Changed"),
		)
	frappe.db.release_savepoint(savepoint)


def reduced_layer(
	address: SidebarAddress, user: str | None, doc: CustomSidebar, sent: list[dict]
) -> list[dict]:
	"""The rows a save of `sent` stores in `doc`, the layer `user` edits.

	A user's editor shows only what they may read, so their save also keeps what their stored layer
	says about the rest (`unseen.reduce_for_viewer`). The site's editor shows everything.
	"""
	from frappe.desk.doctype.sidebar.sidebar import PRIVATE_MODULE, filter_sidebar_items

	below_layers = address.layers_below(user)
	below, hidden, perm_ctx = resolved_for(address, user, below_layers)
	# Before the reduction, which folds two rows for one item into one. Read as the reduction reads
	# them: an added linked row is named by its columns, whatever key it was sent with.
	refuse_duplicate_items([as_sent(row) for row in sent], below)
	if not user or not doc.sidebar_items:
		return reduce_arrangement(below, hidden, sent)

	shown = resolved_for(address, user, [*below_layers, doc])[0]
	rows = [] if address.module == PRIVATE_MODULE else address.base_rows
	return reduce_for_viewer(
		below,
		hidden,
		sent,
		seen={item_key(item) for item in shown},
		base=filter_sidebar_items(rows, perm_ctx, check_permission=False),
		levels=[layer.sidebar_items for layer in below_layers],
		stored=doc.sidebar_items,
	)


def refuse_duplicate_items(rows: list, before: list) -> None:
	"""Refuse rows that name one item (`item_key`) more often than `before` does.

	The merge keeps one row per item and drops the rest without a word, so the same DocType added
	twice, or two sections with one label, would lose one of them. What `before` already holds more
	than once still saves: a layer stored before this check, or a sidebar its app ships that way.

	Not while installing or migrating: a refusal there would stop an upgrade, with nobody to read it.
	"""
	if frappe.flags.in_patch or frappe.flags.in_migrate or frappe.flags.in_install:
		return

	allowed = Counter(item_key(row) for row in before)
	counts = Counter(item_key(row) for row in rows)
	for row in rows:
		key = item_key(row)
		if counts[key] > max(allowed[key], 1):
			frappe.throw(
				_("{0} is on this sidebar more than once. Remove one of them and save again.").format(
					frappe.bold(escape_html(row.get("label") or row.get("link_to") or row.get("url") or key))
				),
				title=_("Item Already on the Sidebar"),
			)


def sent_rows(items: list | str) -> list[dict]:
	"""The rows of a save, refusing anything that is not a list of rows."""
	rows = frappe.parse_json(items) if isinstance(items, str) else items
	if not isinstance(rows or [], list) or not all(isinstance(row, dict) for row in rows or []):
		frappe.throw(_("An arrangement is a list of items."), title=_("Not an Arrangement"))

	return rows or []


def reset_layer(address: SidebarAddress, user: str | None) -> dict:
	address.reset_layer(user)
	return module_payload()


def add_user_sidebar_item(module: str, user: str, item: dict) -> None:
	"""Append one item to `user`'s own layer, leaving the rest unchanged.

	The per-user mirror of `add_site_sidebar_item`, and the whole reason it is per user: the only
	rows written this way are the links to a user's own private pages, which belong in that user's
	layer and nowhere else (`drop_private_workspaces`).

	A user with no layer for this module gets one holding just this row. That is a layer of
	additions and nothing else, which the merge reads as appends rather than as an arrangement, so
	the row lands at the end of the sidebar and nothing else in it moves
	(`frappe/desk/layers.py`).

	An item already present is skipped, so the caller does not have to check, and so is an item of
	a kind this sidebar does not take (`offered_item_types`).
	"""
	for doc in SidebarAddress.of(module=module).layers_for_an_addition(user):
		append_once(doc, item, ignore_permissions=False)


def append_once(doc, item: dict, ignore_permissions: bool) -> None:
	"""Append `item` to a layer as an added row, unless the layer already holds it or its sidebar
	does not take items of that kind (`offered_item_types`): the system adding a row for a new page
	follows the rule a person's save does, rather than failing the page's own save."""
	if item_type_columns(item)[0] not in offered_item_types(doc.sidebar, doc.module):
		return

	if any(item_key(row) == item_key(item) for row in doc.sidebar_items):
		return

	doc.append("sidebar_items", {**item, "added": 1})
	# Saved under the caller's own permissions, which already say exactly who may write a layer:
	# your own, or anyone's if you curate navigation for everyone (`has_permission`). A page's
	# owner writing their own layer passes it, and so does a Workspace Manager making a page for
	# somebody else. Nobody else can reach here, because `Workspace.validate_private_page_is_yours`
	# refuses the page itself. The site's additions pass `ignore_permissions`, for the reason
	# `add_site_sidebar_item` gives.
	doc.save(ignore_permissions=ignore_permissions)


def release_sidebar_layers(sidebar) -> None:
	"""Hand a deleted sidebar's layers back to its module, or drop them.

	The module's last sidebar going away leaves the module drawing its computed base, and its
	layers go on applying there, keyed by module again, which is what they did before layers were
	keyed by sidebar. Each is the latest word at its level, so it replaces a module-keyed layer
	left there. While the module has other sidebars, a module-keyed layer would reach them too, so
	the deleted sidebar's layers are dropped instead.
	"""
	lock_layer_writes()
	# A sidebar drawn outside desk was never the module's, so its layers go with it.
	last = (
		sidebar.module
		and not sidebar.not_a_desk_shell
		and not frappe.db.exists(
			"Sidebar", {"module": sidebar.module, "name": ["!=", sidebar.name], "not_a_desk_shell": 0}
		)
	)
	address = SidebarAddress(sidebar.module, sidebar.module, None) if last else None
	for layer in frappe.get_all("Custom Sidebar", filters={"sidebar": sidebar.name}, fields=["name", "user"]):
		if not address:
			frappe.delete_doc("Custom Sidebar", layer.name, ignore_permissions=True, force=True)
			continue

		if older := address.module_layer_name(layer.user or None):
			frappe.delete_doc("Custom Sidebar", older, ignore_permissions=True, force=True)
		frappe.db.set_value("Custom Sidebar", layer.name, "sidebar", None, update_modified=False)
		forget_layers([layer])


def layers_holding(
	link_to: str, user: str | None = None, added_only: bool = False, not_labelled: str | None = None
) -> list[frappe._dict]:
	"""The layers holding a row that names this workspace, as `name` and `user`.

	One query for however many layers there are, and it answers with the owner of each, which is
	what the cache invalidation below needs. Asking `Sidebar Item` for parents and then asking
	`Custom Sidebar` about those parents was two queries for one question.

	`user` narrows it to one person's layers, `added_only` to rows that carry an item rather than
	reference one, and `not_labelled` to rows whose label is out of date.
	"""
	item = frappe.qb.DocType("Sidebar Item")
	layer = frappe.qb.DocType("Custom Sidebar")

	query = (
		frappe.qb.from_(item)
		.join(layer)
		.on(item.parent == layer.name)
		.select(layer.name, layer.user)
		.distinct()
		.where(
			(item.parenttype == "Custom Sidebar")
			& (item.item_type == "Workspace")
			& (item.link_to == link_to)
		)
	)
	if user:
		query = query.where(layer.user == user)
	if added_only:
		query = query.where(item.added == 1)
	if not_labelled is not None:
		# A row with no label at all is out of date too, and `<>` alone would not say so.
		query = query.where((item.label != not_labelled) | item.label.isnull())

	return query.run(as_dict=True)


def forget_layers(layers: list[frappe._dict]) -> None:
	"""Clear what a save or a delete of these layers would have cleared.

	The writes below go through `frappe.db`, which touches no document and runs no hook, so the two
	caches a `Custom Sidebar` keeps warm have to be dropped here: the document itself, which
	`get_layers_for` reads through `get_cached_doc`, and the boot of whoever the layer belongs to.

	This loops, and it has to: each user's boot is its own cache key. They are Redis deletes, not
	queries, so the loop costs nothing that grows with the database.
	"""
	for layer in layers:
		frappe.clear_document_cache("Custom Sidebar", layer.name)
		if layer.user:
			frappe.cache.hdel("bootinfo", layer.user)
		else:
			# The site's layer applies to everyone, so everyone's boot is stale.
			frappe.cache.delete_key("bootinfo")


def remove_workspace_rows(link_to: str, owner: str | None = None) -> None:
	"""Drop every row naming `link_to` as a workspace, from every layer that holds one.

	What a row names can stop being the page it named: the page is deleted, it moves to another
	module, or it stops being private and earns a stored link of its own instead. A row left behind
	names nothing, and while resolution skips such a row (`apply_sidebar_row`), leaving it there
	would put the page back in a module's sidebar if a page of that name ever came back.

	Every layer, always. A page that has just become private was shared a moment ago, so its rows
	are in the site's layer and in the layer of everyone who had arranged the module that listed it,
	and none of those people may keep a row naming a page they can no longer open. Narrowing the
	removal to one person left exactly those rows behind.

	`owner` is who the page belongs to, when it belongs to anybody. It says nothing about which rows
	go; it says whose emptied layers may go with them, which is the one part of this that costs a
	document write apiece (`drop_layers_saying_nothing`).

	Three statements, whatever the number of layers. This used to load and save each layer as a
	document, which is fine for a private page, where only its owner holds a row, and not fine for
	a shared one: every user who has ever arranged that module's sidebar holds a reference to it, so
	deleting a workspace on a large site was a document read and a document write per user, inside
	the delete. The rows are removed with `db.delete` instead and the caches are dropped by hand
	(`forget_layers`), because nothing in a row removal needs `validate` to run.

	It writes past permissions, as the document version did: this runs after a workspace is gone,
	over every layer that named it, and somebody deleting a shared page they own cannot write the
	arrangements of everyone who had put that page in their sidebar. Nothing user-supplied is
	written -- rows naming one deleted document are removed, and nothing else is touched.

	Child rows rather than documents, which is what makes one statement enough: a `Sidebar Item` has
	no controller and nothing hangs off it, so there is no lifecycle to skip. The layers themselves
	are documents and are deleted as documents, which is why that only happens on the narrow path
	below.
	"""
	layers = layers_holding(link_to)
	if not layers:
		return

	lock_layer_writes()
	names = [layer.name for layer in layers]
	frappe.db.delete(
		"Sidebar Item",
		{
			"parenttype": "Custom Sidebar",
			"item_type": "Workspace",
			"link_to": link_to,
			"parent": ["in", names],
		},
	)
	if owner:
		drop_layers_saying_nothing([layer.name for layer in layers if layer.user == owner])
	forget_layers(layers)


def drop_layers_saying_nothing(names: list[str]) -> None:
	"""Delete any of `names` left with no rows, no label and no icon.

	An empty layer is not the same as an empty arrangement: one of these was never arranged, it just
	lost the single row it was created for. Left behind it is read on every boot of whoever owns it,
	which is a read to learn that nobody has an opinion.

	Only the owner's layers, which is what keeps this bounded: a page has one owner and at most two
	layers of theirs name it. The layers that exist because of a single page are the ones a page's
	own write path created (`add_user_sidebar_item`), and those are the owner's. A shared page's
	rows sit in layers somebody arranged by hand, which hold more than that one row and do not
	empty, so nothing is lost by leaving them alone.

	The layers are deleted as documents, in one call with every name, because a `Custom Sidebar` is
	a document: `on_trash` clears its owner's boot, and the deletion is recorded like any other.

	An empty layer of a sidebar that stands in front of its module's older layer is not saying
	nothing: it says that layer no longer applies here, which is what a reset left. It is kept.
	"""
	layers = frappe.get_all(
		"Custom Sidebar",
		filters={
			"name": ["in", names],
			"label": ["in", ["", None]],
			"header_icon": ["in", ["", None]],
		},
		fields=["name", "sidebar", "module", "user"],
	)
	unopinionated = [layer.name for layer in layers if not hides_a_module_layer(layer)]
	if not unopinionated:
		return

	still_holding = set(
		frappe.get_all(
			"Sidebar Item",
			filters={"parenttype": "Custom Sidebar", "parent": ["in", unopinionated]},
			pluck="parent",
			distinct=True,
		)
	)
	empty = [name for name in unopinionated if name not in still_holding]
	if empty:
		# ignore_permissions for the reason the caller gives: this is cleanup after a page is gone.
		frappe.delete_doc("Custom Sidebar", empty, ignore_permissions=True, force=True)


def hides_a_module_layer(layer: frappe._dict) -> bool:
	"""Whether a sidebar's layer stands in front of its module's older layer at the same level."""
	if not layer.sidebar or not layer.module:
		return False

	return bool(
		SidebarAddress(layer.sidebar, layer.module, layer.sidebar).module_layer_name(layer.user or None)
	)


def relabel_workspace_rows(link_to: str, label: str) -> None:
	"""Rename the rows that name this workspace, wherever they are.

	A row that carries an item rather than a reference to one stores what the item is called, so
	a page's rows keep its old title until somebody says otherwise. A reference row stores a label
	only when a layer overrode it, and that override is a name somebody chose and is left alone.

	The rows named a private page in practice, since those are the added rows a page's own write
	path creates.

	One update, whatever the number of rows, for the reason `remove_workspace_rows` gives: this runs
	inside a workspace save, and a rename must not cost a document write per layer. It writes past
	permissions on the same terms, and the only value it writes is the page's own title.
	"""
	layers = layers_holding(link_to, added_only=True, not_labelled=label)
	if not layers:
		return

	lock_layer_writes()
	frappe.db.set_value(
		"Sidebar Item",
		{
			"parenttype": "Custom Sidebar",
			"item_type": "Workspace",
			"link_to": link_to,
			"added": 1,
			"parent": ["in", [layer.name for layer in layers]],
		},
		"label",
		label,
		update_modified=False,
	)
	forget_layers(layers)


def add_site_sidebar_item(module: str, item: dict) -> None:
	"""Append one item to the site-wide layer, leaving the rest unchanged.

	The caller is the system noticing that something on the site needs a way in, such as a
	workspace someone just created. That is site intent, and the base is app content the site
	cannot write to, so it goes here.

	This is not `save_site_sidebar`, which replaces the whole arrangement. That is right when a
	user has just arranged it and wrong when one row is added, because it would drop every
	preference the site had recorded. An item already present is skipped, so the caller does not
	have to check, and so is an item of a kind this sidebar does not take.
	"""
	# ignore_permissions: creating the workspace is what earned this row, and the arrangement is
	# re-filtered by permissions on every boot whatever is stored here.
	for doc in SidebarAddress.of(module=module).layers_for_an_addition(None):
		append_once(doc, item, ignore_permissions=True)


def _save_customization(
	module: str,
	items: list | str | None,
	user: str | None,
	label: str | None = None,
	header_icon: str | None = None,
):
	"""Save one layer of `module`'s own sidebar. For the patches that hold only a module."""
	return save_layer(SidebarAddress.of(module=module), user, items, label=label, header_icon=header_icon)


def layers_below(module: str, user: str | None) -> list["CustomSidebar"]:
	"""Return the layers already applied to what the layer being saved was shown."""
	return SidebarAddress.of(module=module).layers_below(user)


def base_items(module: str) -> list[dict]:
	"""Return the module's base rows, unfiltered."""
	from frappe.desk.doctype.sidebar.sidebar import get_module_base

	return [dict(row) for row in get_module_base(module).rows]


def on_doctype_update():
	"""Index how a layer is found: by sidebar or by module, and by level. Boot and every save look
	layers up this way.

	One layer per sidebar and level is enforced in the schema, the way `Dock` does it. Two first
	saves of one layer at once both find nothing and insert, and `validate_unique` cannot see
	the other's uncommitted row; the index makes the second fail instead of leaving two layers.
	A layer from before layers were keyed by sidebar has no sidebar, and NULLs never clash.
	"""
	frappe.db.add_unique("Custom Sidebar", ["sidebar", "user"], constraint_name="unique_sidebar_layer")
	frappe.db.add_index("Custom Sidebar", ["module", "user"])


# ---------------------------------------------------------------------------------------
# Who may touch which layer
# ---------------------------------------------------------------------------------------


def has_permission(doc, ptype="read", user=None, debug=False):
	"""Allow a Workspace Manager to curate the site; everyone else gets only their own layer.

	This is the document-level half of the gate the endpoints hold. Without it a plain Desk User
	could write the site layer from the form and turn one user's preference into everyone's
	navigation. A sidebar that names who edits it for everyone lets those roles at its site layer.
	"""
	user = user or frappe.session.user
	if not doc.user:
		# The site layer, by the same rule as the endpoints: the sidebar's editor roles, which
		# are Workspace Manager unless its app names others.
		return site_address(doc).is_site_editor(user)

	return user == "Administrator" or is_workspace_manager(user) or doc.user == user


def site_address(layer) -> SidebarAddress:
	"""The sidebar a layer arranges, as far as who edits its site layer goes."""
	return SidebarAddress(layer.sidebar or layer.module, layer.module, layer.sidebar)


def get_permission_query_conditions(user=None):
	"""Restrict list queries so everyone but a Workspace Manager sees only their own layer.

	It also keeps one user's preferences out of everyone else's reads, since reports, the API and
	the desk's export all go through it.
	"""
	user = user or frappe.session.user
	if user == "Administrator" or is_workspace_manager(user):
		return ""

	return f"`tabCustom Sidebar`.`user` = {frappe.db.escape(user)}"
