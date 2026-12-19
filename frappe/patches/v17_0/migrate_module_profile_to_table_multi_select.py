from collections.abc import Iterator

import frappe
from frappe.model.document import Document, bulk_insert


def execute() -> None:
	bulk_insert("User Module Profile", get_records_to_insert(), ignore_duplicates=True, chunk_size=1000)


def get_records_to_insert() -> Iterator[Document]:
	users = frappe.get_all(
		"User", filters={"module_profile": ["is", "set"]}, fields=["name", "module_profile"]
	)
	migrated = set(frappe.get_all("User Module Profile", pluck="parent", distinct=True))
	for user in users:
		if user.name in migrated:
			continue
		profile = frappe.get_doc(
			{
				"doctype": "User Module Profile",
				"module_profile": user.module_profile,
				"parent": user.name,
				"parenttype": "User",
				"parentfield": "module_profiles",
			}
		)
		profile.set_new_name()
		yield profile
