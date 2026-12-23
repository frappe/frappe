from frappe.model.utils.rename_field import rename_field


def execute():
	"""The token now opens website users' chats too, not only guests'."""
	rename_field("Flow Session", "guest_token", "chat_token")
