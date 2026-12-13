import frappe
from frappe.utils import get_user_by_email


def make_studio_user(email: str) -> str:
	if existing := get_user_by_email(email):
		return existing

	user = frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0]})
	user.insert(ignore_permissions=True)
	user.add_roles("Studio User")
	return user.name
