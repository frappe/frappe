import frappe
from frappe.core.doctype.user.test_user import test_user
from frappe.tests import IntegrationTestCase
from frappe.tests.classes.context_managers import set_user
from frappe.utils import set_request
from frappe.website.serve import get_response
from frappe.www.list import get_list_context, get_list_data


class TestWebform(IntegrationTestCase):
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

		with test_user(roles=[]) as user, set_user(user.name):
			rows = get_list_data("Web Page", txt="_Test List Data Page")

		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].route, "test-list-data-page")
		self.assertCountEqual(rows[0].keys(), frappe.get_meta("Web Page").get_list_fields())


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
	frappe.client_cache.delete_value("app_hooks")
