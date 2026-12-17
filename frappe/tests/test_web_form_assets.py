# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import gzip
import os
from unittest.mock import patch

from werkzeug.wrappers import Request

from frappe.tests import UnitTestCase
from frappe.website.doctype.web_form import web_form


class TestWebFormAssets(UnitTestCase):
	def test_public_assets_need_source_mode_and_a_current_version(self):
		with patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="0"):
			self.assertEqual(web_form.web_form_assets("current").status_code, 404)

		with (
			patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="1"),
			patch.object(
				web_form,
				"_web_form_modules",
				return_value={"version": "current", "body": gzip.compress(b"public script")},
			),
			patch("frappe.request", Request.from_values()),
		):
			self.assertEqual(web_form.web_form_assets("old").status_code, 404)
			response = web_form.web_form_assets("current")
			self.assertEqual(response.mimetype, "application/javascript")
			self.assertEqual(response.data, b"public script")
			self.assertIn("immutable", response.headers["Cache-Control"])
