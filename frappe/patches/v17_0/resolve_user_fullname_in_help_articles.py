import frappe


def execute():
	"""Replace the unresolved `user_fullname` default with the name of the article's owner."""
	for owner in frappe.get_all(
		"Help Article",
		filters={"author": "user_fullname"},
		pluck="owner",
		distinct=True,
		order_by="owner asc",
	):
		frappe.db.set_value(
			"Help Article",
			{"author": "user_fullname", "owner": owner},
			"author",
			frappe.db.get_value("User", owner, "full_name") or owner,
			update_modified=False,
		)
