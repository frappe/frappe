# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import json
from unittest.mock import patch

from werkzeug.wrappers import Request, Response

import frappe
from frappe.flow.launcher import add_to_page, get_app_roots
from frappe.flow.permissions import FLOW_USER_ROLE, ensure_flow_role
from frappe.flow.tests.test_flow_enabled import delete_models_and_providers
from frappe.flow.tests.test_permissions import _user
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import set_request
from frappe.www.flow import index


class TestSourceLauncher(UnitTestCase):
	def test_only_non_desk_apps_need_a_scoped_import_map(self):
		src = "/assets/frappe/js/flow_launcher.bundle.js?v=123"
		host = "@framework/ui/island/host"
		modules = {
			"assets": {"flow_launcher.bundle.js": src},
			"map": {"imports": {host: "data:text/javascript,export%20{}"}},
		}
		with (
			patch.dict("os.environ", FRAPPE_DESK_SOURCE_MODULES="1"),
			patch("frappe.desk.native_modules.desk_modules", return_value=modules),
			patch("frappe.flow.launcher.get_app_roots", return_value={"desk", "studio", "crm"}),
			patch("frappe.has_permission", return_value=True),
			patch("frappe.flow.launcher.is_enabled", return_value=True),
			patch(
				"frappe.flow.launcher.get_assets_json",
				return_value={"frappe.flow.chat.island.js": "/chat.js"},
			),
		):
			for root in ("desk", "studio", "crm"):
				with self.subTest(root=root):
					response = Response("<html><body></body></html>", mimetype="text/html")
					add_to_page(response, Request.from_values(path=f"/{root}/test"))
					html = response.get_data(as_text=True)
					self.assertIn(f'<script src="{src}" type="module" data-flow-launcher', html)
					self.assertIn('data-island="/chat.js"', html)
					if root == "desk":
						self.assertNotIn("importmap", html)
					else:
						raw_map = html.split('<script type="importmap">')[1].split("</script>")[0]
						self.assertEqual(json.loads(raw_map), {"scopes": {src: modules["map"]["imports"]}})
						self.assertLess(html.index("importmap"), html.index("data-flow-launcher"))


class TestFlowPage(IntegrationTestCase):
	def setUp(self):
		# the page commits its CSRF token, which would keep the test's writes too
		self.enterContext(patch.object(frappe.db, "commit"))

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_the_page_boots_a_user_and_sends_a_guest_to_login_and_back(self):
		boot = index.get_context(frappe._dict()).boot
		self.assertTrue(boot["csrf_token"])
		self.assertEqual(boot["site_name"], frappe.local.site)
		self.assertIn("socketio_port", boot)
		self.assertEqual(boot["lang"], frappe.local.lang)
		self.assertTrue(boot["translations_version"])
		self.assertEqual(boot["flow_boot"]["user"]["name"], "Administrator")
		self.assertIn("agents", boot["flow_boot"])

		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		set_request(path="/flow/s/4uaiaqp7g3")
		frappe.set_user("Guest")
		with self.assertRaises(frappe.Redirect):
			index.get_context(frappe._dict())
		# back to the chat asked for, not just the page
		self.assertEqual(frappe.local.flags.redirect_location, "/login?redirect-to=%2Fflow%2Fs%2F4uaiaqp7g3")

	def _page(self, path):
		set_request(path=path)
		response = Response("<html><body><p>page</p></body></html>", mimetype="text/html")
		add_to_page(response, frappe.local.request)
		return response.get_data(as_text=True)

	def test_the_launcher_joins_app_pages_of_flow_users(self):
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		ensure_flow_role()
		member = _user("flow-launcher-member@example.com", FLOW_USER_ROLE)
		outsider = _user("flow-launcher-none@example.com")
		page = self._page
		frappe.get_doc(
			{
				"doctype": "Flow Model",
				"title": "Launcher Model",
				"model_id": "openai/gpt-4o-mini",
				"api_key": "sk-launcher",
				"enabled": 1,
			}
		).insert()

		frappe.set_user(member)
		assets = {
			"frappe.flow.chat.island.js": "/assets/frappe/dist/flow/frappe.flow.chat.island.ABC.js",
			"frappe.flow.chat.island.css": "/assets/frappe/dist/flow/frappe.island.DEF.css",
		}
		with (
			patch.dict("os.environ", FRAPPE_DESK_SOURCE_MODULES="0"),
			patch("frappe.flow.launcher.get_assets_json", return_value=assets),
		):
			self.assertRegex(
				page("/desk/user"),
				r'<p>page</p><script src="[^"]+flow_launcher\.bundle[^"]*" defer'
				r' data-island="/assets/frappe/dist/flow/frappe\.flow\.chat\.island\.ABC\.js"'
				r' data-island-css="/assets/frappe/dist/flow/frappe\.island\.DEF\.css"></script></body>',
			)
		# not on the website, nor on /flow itself
		self.assertNotIn("flow_launcher", page("/about"))
		self.assertNotIn("flow_launcher", page("/flow"))
		# nor in Raven, which has an integration of its own
		with patch("frappe.get_hooks", return_value=[{"route": "/desk"}, {"route": "/raven"}]):
			self.assertEqual(get_app_roots(), {"desk", "studio"})
			self.assertNotIn("flow_launcher", page("/raven/channel/general"))
		# nor for anyone who may not use Flow
		for user in (outsider, "Guest"):
			frappe.set_user(user)
			self.assertNotIn("flow_launcher", page("/desk/user"))

	def test_the_launcher_waits_for_flow_to_chat_unless_the_user_can_set_it_up(self):
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		delete_models_and_providers()
		ensure_flow_role()
		member = _user("flow-launcher-member@example.com", FLOW_USER_ROLE)
		manager = _user("flow-launcher-manager@example.com", "System Manager")

		frappe.set_user(member)
		self.assertNotIn("flow_launcher", self._page("/desk/user"))
		frappe.set_user(manager)
		self.assertIn("flow_launcher", self._page("/desk/user"))
