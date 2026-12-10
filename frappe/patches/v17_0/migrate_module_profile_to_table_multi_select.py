import frappe
from frappe.model.document import bulk_insert


def execute():
	users = frappe.get_all(
		"User", filters={"module_profile": ["is", "set"]}, fields=["name", "module_profile"]
	)
	migrated = set(frappe.get_all("User Module Profile", pluck="parent", distinct=True))
	user_profiles = []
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
		user_profiles.append(profile)

	bulk_insert("User Module Profile", user_profiles, ignore_duplicates=True)
