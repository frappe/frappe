# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import gzip
import os
from unittest.mock import patch

from werkzeug.wrappers import Request

from frappe.tests import UnitTestCase
from frappe.website import native_modules


class TestWebFormAssets(UnitTestCase):
	def test_public_assets_need_source_mode_and_a_current_version(self):
		with patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="0"):
			self.assertEqual(native_modules.startup("form", "current").status_code, 404)

		with (
			patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="1"),
			patch.object(
				native_modules,
				"website_modules",
				return_value={"version": "current", "body": gzip.compress(b"public script")},
			),
			patch("frappe.request", Request.from_values()),
		):
			self.assertEqual(native_modules.startup("form", "old").status_code, 404)
			response = native_modules.startup("form", "current")
			self.assertEqual(response.mimetype, "application/javascript")
			self.assertEqual(response.data, b"public script")
			self.assertIn("immutable", response.headers["Cache-Control"])
