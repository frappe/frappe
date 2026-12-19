# Copyright (c) 2019, Frappe Technologies and contributors
# License: MIT. See LICENSE

import frappe
from frappe.app_state import filter_out_disabled_doctypes
from frappe.database.query import _cast_autoincrement_name
from frappe.model.document import Document
from frappe.permissions import get_doctypes_with_read
from frappe.query_builder import Criterion, DocType


class TagLink(Document):
	_DOCTYPE_NAME = "Tag Link"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		document_name: DF.DynamicLink | None
		document_type: DF.Link | None
		tag: DF.Link | None
		title: DF.Data | None

	# end: auto-generated types

	def clear_cache(self):
		super().clear_cache()
		# Once a doctype has tags the cached value stays true; only "no tags" goes stale
		if not has_tags(self.document_type):
			frappe.client_cache.delete_value(f"doctype_has_tags::{self.document_type}")


def on_doctype_update():
	frappe.db.add_index("Tag Link", ["document_type", "document_name"])


def get_permission_query_conditions(user: str | None = None) -> str | Criterion:
	user = user or frappe.session.user

	if user == "Administrator":
		return ""

	tagged_doctypes = frappe.get_all("Tag Link", pluck="document_type", distinct=True)
	return get_read_condition(tagged_doctypes, user) or " 1 = 0 "


def get_read_condition(doctypes: list[str], user: str) -> Criterion | None:
	"""Tag Link rows of `doctypes` whose documents `user` can read. None if there are none."""
	tag_link = DocType("Tag Link")
	readable_doctypes = set(filter_out_disabled_doctypes(get_doctypes_with_read(user)))

	conditions = []
	for doctype in doctypes:
		if doctype not in readable_doctypes or doctype == "Tag Link":
			continue

		meta = frappe.get_meta(doctype)
		if meta.issingle or meta.is_virtual:
			conditions.append(tag_link.document_type == doctype)
			continue

		visible_names = frappe.qb.get_query(
			doctype,
			fields=_cast_autoincrement_name(DocType(doctype).name, doctype),
			ignore_permissions=False,
			user=user,
		)
		conditions.append((tag_link.document_type == doctype) & tag_link.document_name.isin(visible_names))

	if not conditions:
		return None

	return Criterion.any(conditions)


def has_tags(doctype: str):
	"""Short circuit checks for tags by first checking if users even uses tags"""

	def check_db():
		# client_cache treats None as a miss
		return bool(frappe.db.exists("Tag Link", {"document_type": doctype}))

	return frappe.client_cache.get_value(f"doctype_has_tags::{doctype}", generator=check_db)
