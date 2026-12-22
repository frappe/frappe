from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase
from frappe.utils import redis_wrapper


class TestReleaseCache(UnitTestCase):
	def test_two_releases_do_not_share_what_they_read_from_code(self):
		cache = frappe.cache
		with patch.object(redis_wrapper, "RELEASE", "old"):
			old = cache.make_key("app_hooks"), cache.make_key("bootinfo")
		with patch.object(redis_wrapper, "RELEASE", "new"):
			new = cache.make_key("app_hooks"), cache.make_key("bootinfo")

		self.assertNotEqual(old[0], new[0])
		self.assertEqual(old[1], new[1])
