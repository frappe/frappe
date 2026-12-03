import frappe


def execute():
	system_time_zone = frappe.get_system_settings("time_zone")
	if not system_time_zone or system_time_zone == "Asia/Kolkata":
		return

	for user in ("Administrator", "Guest"):
		if frappe.db.get_value("User", user, "time_zone") == "Asia/Kolkata":
			frappe.db.set_value("User", user, "time_zone", None, update_modified=False)
		frappe.defaults.clear_default("time_zone", "Asia/Kolkata", parent=user)
