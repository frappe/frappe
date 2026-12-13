# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

"""Which sidebar items one user may see, decided by the permission rule of each item's type.

Frappe's desk types reproduce what the desk always checked: a DocType link needs read access,
a Page, Report, Workspace or Dashboard link needs the desk's per-role lists to permit it
(`is_item_allowed`), and a URL, a section or a spacer is always shown.
"""

import frappe
from frappe.desk.doctype.sidebar_item.sidebar_item import item_type_columns, payload_columns
from frappe.desk.doctype.sidebar_item_type.sidebar_item_type import app_of_type, get_item_types
from frappe.desk.utils import is_item_allowed

# The rules, spelled as they are on `Sidebar Item Type.permission_rule`.
READABLE_DOCTYPE = "Readable DocType"
PERMITTED_PAGE = "Permitted Page"
DERIVED_FROM_CHILDREN = "Derived From Children"
ALWAYS_VISIBLE = "Always Visible"
CUSTOM = "Custom"


class ItemVisibility:
	"""The item types seen through one user's permissions (`perm_ctx`, a `DeskViews`)."""

	def __init__(self, perm_ctx):
		self.perm_ctx = perm_ctx
		self.types = get_item_types()

	def visible(self, rows: list) -> list:
		"""`rows` without the ones this user may not see, in order. Rows are stored or payload rows.

		A row whose type is unknown, or whose rule this version does not know, is shown to
		Administrator only, as the desk's old permission check did.
		"""
		verdicts: dict[int, bool | None] = {}
		custom: dict[str, list[int]] = {}
		for index, row in enumerate(rows):
			item_type, link_doctype = item_type_columns(row)
			rule = self.rule(item_type)
			if rule == CUSTOM:
				custom.setdefault(item_type, []).append(index)
			elif rule == DERIVED_FROM_CHILDREN:
				verdicts[index] = None
			else:
				verdicts[index] = self.decide(rule, item_type, link_doctype, row)

		for item_type, indexes in custom.items():
			verdicts.update(self.ask_the_type(item_type, indexes, rows))

		holding = sections_holding_something(rows, verdicts)
		return [row for index, row in enumerate(rows) if verdicts[index] or index in holding]

	def rule(self, item_type: str | None) -> str | None:
		known = self.types.get(item_type)
		return known.permission_rule if known else None

	def decide(self, rule: str | None, item_type: str, link_doctype: str | None, row) -> bool:
		if rule == ALWAYS_VISIBLE:
			return True

		target = self.types[item_type].target_doctype if rule else None
		if rule == READABLE_DOCTYPE:
			doctype = row.get("link_to") if target == "DocType" else link_doctype
			return is_item_allowed(doctype, "DocType", self.perm_ctx)

		if rule == PERMITTED_PAGE:
			kind = link_doctype or target
			return bool(kind) and is_item_allowed(row.get("link_to"), kind, self.perm_ctx)

		# A blank or unknown kind: only Administrator, who `is_item_allowed` let see any kind.
		return frappe.session.user == "Administrator"

	def ask_the_type(self, item_type: str, indexes: list[int], rows: list) -> dict[int, bool]:
		"""The Custom rule: the type's own `can_see(items, perm_ctx)` gets every item of its kind
		at once and returns the ones to show, matched by identity (`item_key`). A type with no
		`can_see`, or one that raises, shows nothing, and says so in the Error Log once an hour
		rather than on every boot."""
		from frappe.desk.doctype.sidebar.sidebar import item_key

		mine = [rows[index] for index in indexes]
		try:
			shown = {item_key(row) for row in self.can_see_of(item_type)(mine, self.perm_ctx)}
		except Exception:
			report_once(item_type)
			shown = set()

		return {index: item_key(rows[index]) in shown for index in indexes}

	def can_see_of(self, item_type: str):
		"""`<app>.<module>.sidebar_item_type.<type>.<type>.can_see`, beside the type's own file."""
		known = self.types[item_type]
		scrubbed = frappe.scrub(item_type)
		module = frappe.scrub(known.module)
		return frappe.get_attr(
			f"{app_of_type(known)}.{module}.sidebar_item_type.{scrubbed}.{scrubbed}.can_see"
		)


def report_once(item_type: str) -> None:
	flag = f"sidebar_item_type_failed:{item_type}"
	if frappe.cache.get_value(flag):
		return

	frappe.cache.set_value(flag, 1, expires_in_sec=3600)
	frappe.log_error(title=f"Sidebar item type {item_type} could not decide what to show")


def sections_holding_something(rows: list, verdicts: dict[int, bool | None]) -> set[int]:
	"""The Derived From Children rows with at least one shown member. A desk sidebar is flat: a
	`child` row belongs to the nearest section above it, the rule `nest_section_items` draws by."""
	holding = set()
	section = None
	for index, row in enumerate(rows):
		if payload_columns(row)[0] == "Section Break":
			section = index
		elif row.get("child") and section is not None and verdicts.get(index):
			holding.add(section)

	return {index for index in holding if verdicts.get(index) is None}
