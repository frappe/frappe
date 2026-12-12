import os
from typing import Any

import frappe
from frappe import _
from frappe.permissions import AUTOMATIC_ROLES
from frappe.tests.test_helpers import create_test_blog_category
from frappe.tests.utils import whitelist_for_tests
from frappe.utils import add_to_date, get_user_by_email, now

UI_TEST_USER = "frappe@example.com"


@whitelist_for_tests()
def create_if_not_exists(doc: Any):
	"""Create records if they dont exist.
	Will check for uniqueness by checking if a record exists with these field value pairs

	:param doc: dict of field value pairs. can be a list of dict for multiple records.
	"""

	doc = frappe.parse_json(doc)

	if not isinstance(doc, list):
		docs = [doc]
	else:
		docs = doc

	names = []
	for doc in docs:
		doc = frappe._dict(doc)
		filters = doc.copy()
		filters.pop("doctype")
		name = frappe.db.exists(doc.doctype, filters)
		if not name:
			d = frappe.get_doc(doc)
			d.insert(ignore_permissions=True)
			name = d.name
		names.append(name)

	return names


@whitelist_for_tests()
def create_todo_records():
	frappe.db.truncate("ToDo")

	todo_1 = frappe.get_doc(
		{
			"doctype": "ToDo",
			"date": add_to_date(now(), days=7),
			"description": "this is first todo",
		}
	).insert()
	frappe.get_doc(
		{
			"doctype": "ToDo",
			"date": add_to_date(now(), days=-7),
			"description": "this is second todo",
		}
	).insert()
	frappe.get_doc(
		{
			"doctype": "ToDo",
			"date": add_to_date(now(), months=2),
			"description": "this is third todo",
		}
	).insert()
	frappe.get_doc(
		{
			"doctype": "ToDo",
			"date": add_to_date(now(), months=-2),
			"description": "this is fourth todo",
			"reference_type": "ToDo",
			"reference_name": todo_1.name,
		}
	).insert()


@whitelist_for_tests()
def prepare_webform_test():
	for note in frappe.get_all("Note", pluck="name"):
		frappe.delete_doc("Note", note, force=True)

	frappe.delete_doc_if_exists("Web Form", "note")


@whitelist_for_tests()
def create_doctype_for_attachment():
	create_test_blog_category()
	doc = frappe.get_doc("Test Blog Category", "_Test Blog Category 2")
	return doc


@whitelist_for_tests()
def create_datetime_test_doctype():
	dt = frappe.new_doc("DocType")
	dt.module = "Core"
	dt.name = "Test Datetime Precision"
	dt.custom = 1
	dt.is_submittable = 1
	dt.autoname = "autoincrement"
	dt.append(
		"fields",
		{
			"fieldname": "datetime",
			"fieldtype": "Datetime",
			"label": "Datetime",
		},
	)
	dt.append(
		"permissions",
		{
			"role": "System Manager",
			"read": 1,
			"submit": 1,
		},
	)
	dt.insert(ignore_if_duplicate=True)


@whitelist_for_tests()
def create_datetime_test_record():
	doc = frappe.new_doc("Test Datetime Precision")
	doc.datetime = frappe.utils.now_datetime()
	doc.insert()
	return doc


@whitelist_for_tests()
def setup_workflow():
	from frappe.workflow.doctype.workflow.test_workflow import create_todo_workflow

	create_todo_workflow()
	create_todo_records()
	frappe.clear_cache()


@whitelist_for_tests()
def create_contact_phone_nos_records():
	if frappe.get_all("Contact", {"first_name": "Test Contact"}):
		return

	doc = frappe.new_doc("Contact")
	doc.first_name = "Test Contact"
	for index in range(1000):
		doc.append("phone_nos", {"phone": f"123456{index}"})
	doc.insert()


@whitelist_for_tests()
def create_doctype(name: str | int, fields: str | list | dict):
	fields = frappe.parse_json(fields)
	if frappe.db.exists("DocType", name):
		return
	frappe.get_doc(
		{
			"doctype": "DocType",
			"module": "Core",
			"custom": 1,
			"autoname": "autoincrement",
			"fields": fields,
			"permissions": [{"role": "System Manager", "read": 1}],
			"name": name,
		}
	).insert()


@whitelist_for_tests()
def create_child_doctype(name: str | int, fields: str | list | dict):
	fields = frappe.parse_json(fields)
	if frappe.db.exists("DocType", name):
		return
	frappe.get_doc(
		{
			"doctype": "DocType",
			"module": "Core",
			"istable": 1,
			"custom": 1,
			"fields": fields,
			"permissions": [{"role": "System Manager", "read": 1}],
			"name": name,
		}
	).insert()


@whitelist_for_tests()
def create_contact_records():
	if frappe.get_all("Contact", {"first_name": "Test Form Contact 1"}):
		return

	insert_contact("Test Form Contact 1", "12345")
	insert_contact("Test Form Contact 2", "54321")
	insert_contact("Test Form Contact 3", "12345")


@whitelist_for_tests()
def create_multiple_todo_records():
	if frappe.get_all("ToDo", {"description": "Multiple ToDo 1"}):
		frappe.db.sql("UPDATE `tabToDo` SET status = 'Open' WHERE description LIKE 'Multiple ToDo %'")
		return

	values = [(f"100{i}", f"Multiple ToDo {i}", "Open") for i in range(1, 1002)]

	frappe.db.bulk_insert("ToDo", fields=["name", "description", "status"], values=set(values))


@whitelist_for_tests()
def ensure_todo_kanban_board():
	"""Create the ToDo Kanban board used by playwright/tests/kanban.spec.js."""
	if frappe.db.exists("Kanban Board", "ToDo Kanban"):
		return "ToDo Kanban"

	doc = frappe.get_doc(
		{
			"doctype": "Kanban Board",
			"kanban_board_name": "ToDo Kanban",
			"reference_doctype": "ToDo",
			"field_name": "status",
			"private": 0,
			"show_labels": 0,
			"columns": [
				{"column_name": "Open", "status": "Active", "indicator": "Gray"},
				{"column_name": "Closed", "status": "Active", "indicator": "Gray"},
				{"column_name": "Cancelled", "status": "Active", "indicator": "Gray"},
			],
		}
	)
	doc.insert(ignore_permissions=True)
	# new boards are v2; this one covers the classic board
	doc.db_set("use_kanban_v2", 0)
	return doc.name


@whitelist_for_tests()
def db_set_values(doctype: str, name: str, values: str | dict):
	"""Set fields without running validation, for UI test setup; callers reset what they change."""
	values = frappe.parse_json(values)
	frappe.db.set_value(doctype, name, values, update_modified=False)
	return frappe.get_doc(doctype, name).as_dict()


def insert_contact(first_name, phone_number):
	doc = frappe.get_doc({"doctype": "Contact", "first_name": first_name})
	doc.append("phone_nos", {"phone": phone_number})
	doc.insert()


@whitelist_for_tests()
def create_form_tour():
	if frappe.db.exists("Form Tour", {"name": "Test Form Tour"}):
		return

	tour = frappe.get_doc(
		{
			"doctype": "Form Tour",
			"title": "Test Form Tour",
			"reference_doctype": "Contact",
			"save_on_complete": 1,
			"steps": [
				{
					"title": "Test Title 1",
					"description": "Test Description 1",
					"has_next_condition": 1,
					"next_step_condition": "eval: doc.first_name",
					"fieldname": "first_name",
					"fieldtype": "Data",
				},
				{
					"title": "Test Title 2",
					"description": "Test Description 2",
					"has_next_condition": 1,
					"next_step_condition": "eval: doc.last_name",
					"fieldname": "last_name",
					"fieldtype": "Data",
				},
				{
					"title": "Test Title 3",
					"description": "Test Description 3",
					"fieldname": "phone_nos",
					"fieldtype": "Table",
				},
				{
					"title": "Test Title 4",
					"description": "Test Description 4",
					"is_table_field": 1,
					"parent_fieldname": "phone_nos",
					"next_step_condition": "eval: doc.phone",
					"has_next_condition": 1,
					"fieldname": "phone",
					"fieldtype": "Data",
				},
			],
		}
	)
	tour.insert()


@whitelist_for_tests()
def create_data_for_discussions():
	web_page = create_web_page("Test page for discussions", "test-page-discussions", False)
	create_topic_and_reply(web_page)
	create_web_page("Test single thread discussion", "test-single-thread", True)


def create_web_page(title, route, single_thread):
	web_page = frappe.db.exists("Web Page", {"route": route})
	if web_page:
		return web_page
	web_page = frappe.get_doc({"doctype": "Web Page", "title": title, "route": route, "published": True})
	web_page.save()

	web_page.append(
		"page_blocks",
		{
			"web_template": "Discussions",
			"web_template_values": frappe.as_json(
				{
					"title": "Discussions",
					"cta_title": "New Discussion",
					"docname": web_page.name,
					"single_thread": single_thread,
				}
			),
		},
	)
	web_page.save()

	return web_page.name


def create_topic_and_reply(web_page):
	topic = frappe.db.exists(
		"Discussion Topic", {"reference_doctype": "Web Page", "reference_docname": web_page}
	)

	if not topic:
		topic = frappe.get_doc(
			{
				"doctype": "Discussion Topic",
				"reference_doctype": "Web Page",
				"reference_docname": web_page,
				"title": "Test Topic",
			}
		)
		topic.save()

		reply = frappe.get_doc(
			{"doctype": "Discussion Reply", "topic": topic.name, "reply": "This is a test reply"}
		)

		reply.save()


@whitelist_for_tests()
def update_webform_to_multistep():
	if not frappe.db.exists("Web Form", "update-profile-duplicate"):
		doc = frappe.get_doc("Web Form", "edit-profile")
		_doc = frappe.copy_doc(doc)
		_doc.title = "update-profile-duplicate"
		_doc.route = "update-profile-duplicate"
		_doc.web_form_fields[5].fieldtype = "Page Break"
		_doc.is_standard = False
		_doc.save()


def _append_doctype_to_link_field(doc) -> bool:
	if any(field.fieldname == "doctype_to_link" for field in doc.fields):
		return False

	doc.append(
		"fields",
		{
			"fieldname": "doctype_to_link",
			"fieldtype": "Link",
			"in_list_view": 1,
			"label": "Doctype to Link",
			"options": "Doctype to Link",
		},
	)
	return True


@whitelist_for_tests()
def update_child_table(name: str | int):
	doc = frappe.get_doc("DocType", name)
	if _append_doctype_to_link_field(doc):
		doc.save()


@whitelist_for_tests()
def add_link_field_and_dashboard_link(name: str | int):
	"""Show `name` in the Connections tab of `Doctype to Link`, linked through a field on `name`.

	Wired up here instead of in the fixtures because the two doctypes reference each other: the
	Link field needs `Doctype to Link` to exist, and the Document Link row needs the field.
	"""
	doc = frappe.get_doc("DocType", name)
	if _append_doctype_to_link_field(doc):
		doc.save()

	parent = frappe.get_doc("DocType", "Doctype to Link")
	if any(link.link_doctype == name for link in parent.links):
		return

	parent.append(
		"links",
		{
			"group": "Child Doctype",
			"link_doctype": name,
			"link_fieldname": "doctype_to_link",
		},
	)
	parent.save()


@whitelist_for_tests()
def insert_doctype_with_child_table_record(name: str | int):
	if frappe.get_all(name, {"title": "Test Grid Search"}):
		return

	def insert_child(doc, data, barcode, check, rating, duration, date):
		doc.append(
			"child_table_1",
			{
				"data": data,
				"barcode": barcode,
				"check": check,
				"rating": rating,
				"duration": duration,
				"date": date,
			},
		)

	doc = frappe.new_doc(name)
	doc.title = "Test Grid Search"
	doc.append("child_table", {"title": "Test Grid Search"})

	insert_child(doc, "Data", "09709KJKKH2432", 1, 0.5, 266851, "2022-02-21")
	insert_child(doc, "Test", "09209KJHKH2432", 1, 0.8, 547877, "2021-05-27")
	insert_child(doc, "New", "09709KJHYH1132", 0, 0.1, 3, "2019-03-02")
	insert_child(doc, "Old", "09701KJHKH8750", 0, 0, 127455, "2022-01-11")
	insert_child(doc, "Alpha", "09204KJHKH2432", 0, 0.6, 364, "2019-12-31")
	insert_child(doc, "Delta", "09709KSPIO2432", 1, 0.9, 1242000, "2020-04-21")
	insert_child(doc, "Update", "76989KJLVA2432", 0, 1, 183845, "2022-02-10")
	insert_child(doc, "Delete", "29189KLHVA1432", 0, 0, 365647, "2021-05-07")
	insert_child(doc, "Make", "09689KJHAA2431", 0, 0.3, 24, "2020-11-11")
	insert_child(doc, "Create", "09709KLKKH2432", 1, 0.3, 264851, "2021-02-21")
	insert_child(doc, "Group", "09209KJLKH2432", 1, 0.8, 537877, "2020-03-15")
	insert_child(doc, "Slide", "01909KJHYH1132", 0, 0.5, 9, "2018-03-02")
	insert_child(doc, "Drop", "09701KJHKH8750", 1, 0, 127255, "2018-01-01")
	insert_child(doc, "Beta", "09204QJHKN2432", 0, 0.6, 354, "2017-12-30")
	insert_child(doc, "Flag", "09709KXPIP2432", 1, 0, 1241000, "2021-04-21")
	insert_child(doc, "Upgrade", "75989ZJLVA2432", 0.8, 1, 183645, "2020-08-13")
	insert_child(doc, "Down", "28189KLHRA1432", 1, 0, 362647, "2020-06-17")
	insert_child(doc, "Note", "09689DJHAA2431", 0, 0.1, 29, "2021-09-11")
	insert_child(doc, "Click", "08189DJHAA2431", 1, 0.3, 209, "2020-07-04")
	insert_child(doc, "Drag", "08189DIHAA2981", 0, 0.7, 342628, "2022-05-04")

	doc.insert()


@whitelist_for_tests()
def insert_translations():
	translation = [
		{
			"doctype": "Translation",
			"language": "de",
			"source_text": "Other",
			"translated_text": "Sonstiges",
		},
		{
			"doctype": "Translation",
			"language": "de",
			"source_text": "Genderqueer",
			"translated_text": "Nichtbinär",
		},
		{
			"doctype": "Translation",
			"language": "de",
			"source_text": "Non-Conforming",
			"translated_text": "Nicht konform",
		},
		{
			"doctype": "Translation",
			"language": "de",
			"source_text": "Prefer not to say",
			"translated_text": "Keine Angabe",
		},
	]

	for doc in translation:
		frappe.get_doc(doc).insert(ignore_if_duplicate=True)


@whitelist_for_tests()
def create_test_user(username: str | None = None):
	name = username or UI_TEST_USER

	if get_user_by_email(name):
		return

	user = frappe.new_doc("User")
	user.email = name
	user.first_name = "Frappe"
	user.new_password = frappe.local.conf.admin_password
	user.send_welcome_email = 0
	user.time_zone = "Asia/Kolkata"
	user.flags.ignore_password_policy = True
	user.insert()

	user.reload()

	all_roles = set(frappe.get_all("Role", pluck="name"))

	for role in all_roles - set(AUTOMATIC_ROLES):
		user.append("roles", {"role": role})

	user.save()


@whitelist_for_tests()
def setup_tree_doctype():
	frappe.delete_doc_if_exists("DocType", "Custom Tree", force=True)

	frappe.get_doc(
		{
			"doctype": "DocType",
			"module": "Core",
			"custom": 1,
			"fields": [
				{"fieldname": "tree", "fieldtype": "Data", "label": "Tree"},
			],
			"permissions": [{"role": "System Manager", "read": 1}],
			"name": "Custom Tree",
			"is_tree": True,
			"naming_rule": "By fieldname",
			"autoname": "field:tree",
		}
	).insert()

	if not frappe.db.exists("Custom Tree", "All Trees"):
		frappe.get_doc({"doctype": "Custom Tree", "tree": "All Trees", "is_group": 1}).insert()

	for parent, child, is_group in (
		("All Trees", "Parent Node", 1),
		("Parent Node", "Child Node", 0),
		("All Trees", "Second Parent Node", 1),
	):
		if not frappe.db.exists("Custom Tree", child):
			frappe.get_doc(
				{"doctype": "Custom Tree", "tree": child, "parent_custom_tree": parent, "is_group": is_group}
			).insert()

	for i in range(40):
		name = f"Scroll Node {i}"
		if not frappe.db.exists("Custom Tree", name):
			frappe.get_doc(
				{"doctype": "Custom Tree", "tree": name, "parent_custom_tree": "All Trees", "is_group": 0}
			).insert()


@whitelist_for_tests()
def setup_image_doctype():
	frappe.delete_doc_if_exists("DocType", "Custom Image", force=True)

	frappe.get_doc(
		{
			"doctype": "DocType",
			"module": "Core",
			"custom": 1,
			"fields": [
				{"fieldname": "image", "fieldtype": "Attach Image", "label": "Image"},
			],
			"permissions": [{"role": "System Manager", "read": 1}],
			"name": "Custom Image",
			"image_field": "image",
		}
	).insert()


@whitelist_for_tests()
def setup_inbox():
	frappe.db.delete("User Email")
	doc = frappe.new_doc("Email Account")
	doc.email_id = "email_linking@example.com"
	doc.insert(ignore_permissions=True, ignore_if_duplicate=True)

	user = frappe.get_doc("User", frappe.session.user)
	user.append("user_emails", {"email_account": "Email Linking"})
	user.save()


@whitelist_for_tests()
def setup_default_view(view: Any, force_reroute: int | bool | None = None):
	frappe.delete_doc_if_exists("Property Setter", "Event-main-default_view")
	frappe.delete_doc_if_exists("Property Setter", "Event-main-force_re_route_to_default_view")

	frappe.get_doc(
		{
			"is_system_generated": 0,
			"doctype_or_field": "DocType",
			"doc_type": "Event",
			"property": "default_view",
			"property_type": "Select",
			"value": view,
			"doctype": "Property Setter",
		}
	).insert()

	if force_reroute:
		frappe.get_doc(
			{
				"is_system_generated": 0,
				"doctype_or_field": "DocType",
				"doc_type": "Event",
				"property": "force_re_route_to_default_view",
				"property_type": "Check",
				"value": "1",
				"doctype": "Property Setter",
			}
		).insert()


@whitelist_for_tests()
def create_kanban():
	if not frappe.db.exists("Custom Field", "Note-kanban"):
		frappe.get_doc(
			{
				"is_system_generated": 0,
				"dt": "Note",
				"label": "Kanban",
				"fieldname": "kanban",
				"insert_after": "seen_by",
				"fieldtype": "Select",
				"options": "Open\nClosed",
				"doctype": "Custom Field",
			}
		).insert()

	if not frappe.db.exists("Kanban Board", "_Note _Kanban"):
		frappe.get_doc(
			{
				"doctype": "Kanban Board",
				"name": "_Note _Kanban",
				"kanban_board_name": "_Note _Kanban",
				"reference_doctype": "Note",
				"field_name": "kanban",
				"private": 1,
				"show_labels": 0,
				"columns": [
					{
						"column_name": "Open",
						"status": "Active",
						"indicator": "Gray",
					},
					{
						"column_name": "Closed",
						"status": "Active",
						"indicator": "Gray",
					},
				],
			}
		).insert()


@whitelist_for_tests()
def create_todo(description: str):
	return frappe.get_doc({"doctype": "ToDo", "description": description}).insert()


@whitelist_for_tests()
def create_todo_with_attachment_limit(description: str):
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	make_property_setter("ToDo", None, "max_attachments", 12, "int", for_doctype=True)

	return frappe.get_doc({"doctype": "ToDo", "description": description}).insert()


@whitelist_for_tests()
def create_admin_kanban():
	if not frappe.db.exists("Kanban Board", "Admin Kanban"):
		frappe.get_doc(
			{
				"doctype": "Kanban Board",
				"name": "Admin Kanban",
				"owner": "Administrator",
				"kanban_board_name": "Admin Kanban",
				"reference_doctype": "ToDo",
				"field_name": "status",
				"private": 0,
				"show_labels": 0,
				"columns": [
					{
						"column_name": "Open",
						"status": "Active",
						"indicator": "Gray",
					},
					{
						"column_name": "Closed",
						"status": "Active",
						"indicator": "Gray",
					},
				],
			}
		).insert()


@whitelist_for_tests()
def add_remove_role(action: str, user: str, role: str):
	user_doc = frappe.get_doc("User", get_user_by_email(user) or user)
	if action == "remove":
		user_doc.remove_roles(role)
	else:
		user_doc.add_roles(role)


@whitelist_for_tests()
def publish_realtime(
	event: str | None = None,
	message: str | dict | None = None,
	room: str | None = None,
	user: str | None = None,
	doctype: str | None = None,
	docname: str | None = None,
	task_id: str | None = None,
):
	frappe.publish_realtime(
		event=event,
		message=message,
		room=room,
		user=user,
		doctype=doctype,
		docname=docname,
		task_id=task_id,
	)


@whitelist_for_tests()
def publish_progress(
	duration: int = 3, title: str | None = None, doctype: str | None = None, docname: str | None = None
):
	# This should consider session user and only show it to current user.
	frappe.enqueue(slow_task, duration=duration, title=title, doctype=doctype, docname=docname)


def slow_task(duration, title, doctype, docname):
	import time

	steps = 10

	for i in range(steps + 1):
		frappe.publish_progress(i * 10, title=title, doctype=doctype, docname=docname)
		time.sleep(int(duration) / steps)


LIST_LAYOUT_TEST_PREFIX = "_test_layout_"


@whitelist_for_tests()
def clear_list_layout_test_layouts():
	"""Remove saved layouts created by the saved-layout UI tests."""
	frappe.db.delete("List Filter", {"filter_name": ["like", f"{LIST_LAYOUT_TEST_PREFIX}%"]})


@whitelist_for_tests()
def reset_list_layout_test_user_settings(doctype: str = "ToDo"):
	"""Clear saved layout preference so UI tests start from Default Layout."""
	import json

	from frappe.model.utils.user_settings import get_user_settings, update_user_settings

	settings = json.loads(get_user_settings(doctype, for_update=True) or "{}")
	list_settings = settings.get("List") or {}
	list_settings["active_layout_name"] = ""
	settings["List"] = list_settings
	update_user_settings(doctype, settings)


@whitelist_for_tests()
def create_list_layout_test_layout(
	layout_name: str | None = None,
	filter_name: str | None = None,
	reference_doctype: str = "ToDo",
	for_user: str | None = None,
	filters: str | None = None,
	columns: str | None = None,
	sort_field: str = "modified",
	sort_order: str = "desc",
):
	"""Insert a saved list filter for UI tests."""
	import json

	filter_name = filter_name or layout_name or f"{LIST_LAYOUT_TEST_PREFIX}open"

	if frappe.db.exists("List Filter", {"filter_name": filter_name, "reference_doctype": reference_doctype}):
		frappe.db.delete(
			"List Filter",
			{"filter_name": filter_name, "reference_doctype": reference_doctype},
		)

	doc = frappe.get_doc(
		{
			"doctype": "List Filter",
			"filter_name": filter_name,
			"reference_doctype": reference_doctype,
			"for_user": for_user if for_user is not None else frappe.session.user,
			"filters": filters if filters is not None else json.dumps([["ToDo", "status", "=", "Open"]]),
			"columns": columns
			if columns is not None
			else json.dumps([{"fieldname": "status", "label": "Status"}]),
			"sort_field": sort_field,
			"sort_order": sort_order,
		}
	).insert(ignore_permissions=True)
	return doc.name


@whitelist_for_tests()
def create_webform_with_child_table_dropdown():
	"""Set up a Web Form that is long enough to scroll and has a child table with an
	Autocomplete field, so tests can check where the dropdown is drawn."""
	frappe.delete_doc_if_exists("Web Form", "test-grid-dropdown")
	frappe.delete_doc_if_exists("DocType", "Test Grid Dropdown Parent")
	frappe.delete_doc_if_exists("DocType", "Test Grid Dropdown Child")

	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": "Test Grid Dropdown Child",
			"module": "Custom",
			"custom": 1,
			"istable": 1,
			"editable_grid": 1,
			"fields": [
				{
					"fieldname": "item",
					"label": "Item",
					"fieldtype": "Autocomplete",
					"options": "Almond\nBlueberry\nChocolate\nCinnamon",
					"in_list_view": 1,
					"columns": 4,
				},
				{"fieldname": "qty", "label": "Qty", "fieldtype": "Int", "in_list_view": 1, "columns": 2},
			],
		}
	).insert()

	# filler fields so the child table sits well below the fold
	fields = [{"fieldname": "title", "label": "Title", "fieldtype": "Data"}]
	fields += [
		{"fieldname": f"filler_{i}", "label": f"Filler {i}", "fieldtype": "Small Text"} for i in range(8)
	]
	fields.append(
		{
			"fieldname": "rows",
			"label": "Rows",
			"fieldtype": "Table",
			"options": "Test Grid Dropdown Child",
		}
	)

	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": "Test Grid Dropdown Parent",
			"module": "Custom",
			"custom": 1,
			"naming_rule": "Expression",
			"autoname": "format:TEST-GRID-DROPDOWN-{#####}",
			"fields": fields,
			"permissions": [
				{"role": "System Manager", "read": 1, "write": 1, "create": 1, "delete": 1},
				{"role": "Guest", "read": 1, "write": 1, "create": 1},
			],
		}
	).insert()

	meta = frappe.get_meta("Test Grid Dropdown Parent")
	frappe.get_doc(
		{
			"doctype": "Web Form",
			"title": "Test Grid Dropdown",
			"route": "test-grid-dropdown",
			"doc_type": "Test Grid Dropdown Parent",
			"module": "Custom",
			"published": 1,
			"login_required": 0,
			"allow_multiple": 1,
			"web_form_fields": [
				{
					"fieldname": df.fieldname,
					"label": df.label,
					"fieldtype": df.fieldtype,
					"options": df.options,
				}
				for df in meta.fields
			],
		}
	).insert()


@whitelist_for_tests()
def create_business_module_doctypes():
	"""Two doctypes for the business module UI test.

	"Test Module Fields" has a plain field, a field tagged "Stock", two child
	tables whose "tagged_col" column is tagged "Stock", and a tab tagged "Stock".
	"""
	create_child_doctype(
		"Test Module Child",
		[
			{"label": "Plain Column", "fieldname": "plain_col", "fieldtype": "Data", "in_list_view": 1},
			{"label": "Tagged Column", "fieldname": "tagged_col", "fieldtype": "Data", "in_list_view": 1},
		],
	)
	create_doctype(
		"Test Module Fields",
		[
			{"label": "Plain", "fieldname": "plain", "fieldtype": "Data"},
			{"label": "Tagged", "fieldname": "tagged", "fieldtype": "Data"},
			{"label": "Items", "fieldname": "items", "fieldtype": "Table", "options": "Test Module Child"},
			{
				"label": "More Items",
				"fieldname": "more_items",
				"fieldtype": "Table",
				"options": "Test Module Child",
			},
			{"label": "Tagged Tab", "fieldname": "tagged_tab", "fieldtype": "Tab Break"},
			{"label": "In Tagged Tab", "fieldname": "in_tagged_tab", "fieldtype": "Data"},
		],
	)
	# No app registers modules on a test site, so set the tag directly.
	for parent, fieldname in (
		("Test Module Fields", "tagged"),
		("Test Module Fields", "tagged_tab"),
		("Test Module Child", "tagged_col"),
	):
		frappe.db.set_value(
			"DocField", {"parent": parent, "fieldname": fieldname}, "show_for_module", "Stock"
		)
		frappe.clear_cache(doctype=parent)
