# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import os
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from frappe.desk.highlight import HIGHLIGHT_IMPORTS, get_module
from frappe.tests import UnitTestCase


class TestHighlightModules(UnitTestCase):
	def test_only_registered_modules_are_available_in_source_mode(self):
		with patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="0"):
			self.assertEqual(get_module("core").status_code, 404)
		with patch.dict(os.environ, FRAPPE_DESK_SOURCE_MODULES="1"):
			for name in ("../package", "languages/ruby", "unknown"):
				self.assertEqual(get_module(name).status_code, 404)

			with patch("pathlib.Path.read_bytes", return_value=b"module.exports = 1;") as read:
				for url in HIGHLIGHT_IMPORTS.values():
					name = parse_qs(urlsplit(url).query)["name"][0]
					response = get_module(name)
					self.assertEqual(response.mimetype, "application/javascript")
					self.assertIn(b"module.exports = 1;", response.data)
					self.assertTrue(response.data.endswith(b"export default module.exports;"))
				self.assertEqual(read.call_count, 15)
