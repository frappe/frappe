import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import set_request
from frappe.website.serve import get_response
from frappe.www.list import get, get_list_context, get_list_data


class TestWebform(FrappeTestCase):
	def test_webform_publish_functionality(self):
		request_data = frappe.get_doc("Web Form", "request-data")
		# publish webform
		request_data.published = True
		request_data.save()
		set_request(method="GET", path="request-data/new")
		response = get_response()
		self.assertEqual(response.status_code, 200)

		# un-publish webform
		request_data.published = False
		request_data.save()
		response = get_response()
		self.assertEqual(response.status_code, 404)

	def test_get_context_hook_of_webform(self):
		create_custom_doctype()
		create_webform()

		# check context for apps without any hook
		context_list = get_list_context("", "Custom Doctype", "test-webform")
		self.assertFalse(context_list)

		# create a hook to get webform_context
		set_webform_hook(
			"webform_list_context",
			"frappe.www._test._test_webform.webform_list_context",
		)
		# check context for apps with hook
		context_list = get_list_context("", "Custom Doctype", "test-webform")
		self.assertTrue(context_list)

	def test_list_data_returns_list_fields_only(self):
		page = frappe.get_doc(
			doctype="Web Page",
			title="_Test List Data Page",
			route="test-list-data-page",
			published=1,
			main_section="<p>public</p>",
			context_script="context.x = 1",
		).insert()
		self.addCleanup(page.delete)
		list_fields = frappe.get_meta("Web Page").get_list_fields()

		with self.set_user("Guest"):
			rows = get_list_data("Web Page", txt="_Test List Data Page")
			raw_rows = frappe.parse_json(get("Web Page", txt="_Test List Data Page")["raw_result"])

		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].route, "test-list-data-page")
		self.assertCountEqual(rows[0].keys(), list_fields)
		self.assertCountEqual(raw_rows[0].keys(), [*list_fields, "doctype"])


def create_custom_doctype():
	frappe.get_doc(
		{
			"doctype": "DocType",
			"name": "Custom Doctype",
			"module": "Core",
			"custom": 1,
			"fields": [{"label": "Title", "fieldname": "title", "fieldtype": "Data"}],
		}
	).insert(ignore_if_duplicate=True)


def create_webform():
	frappe.get_doc(
		{
			"doctype": "Web Form",
			"module": "Core",
			"title": "Test Webform",
			"route": "test-webform",
			"doc_type": "Custom Doctype",
			"web_form_fields": [
				{
					"doctype": "Web Form Field",
					"fieldname": "title",
					"fieldtype": "Data",
					"label": "Title",
				}
			],
		}
	).insert(ignore_if_duplicate=True)


def set_webform_hook(key, value):
	from frappe import hooks

	# reset hooks
	for hook in "webform_list_context":
		if hasattr(hooks, hook):
			delattr(hooks, hook)

	setattr(hooks, key, value)
	frappe.cache.delete_key("app_hooks")
