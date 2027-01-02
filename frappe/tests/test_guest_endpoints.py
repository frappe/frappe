import frappe
from frappe.tests import UnitTestCase


class TestGuestEndpoints(UnitTestCase):
	def test_whitelist_rate_limit_only_accepts_none(self):
		def exempt():
			pass

		exempt = frappe.whitelist(allow_guest=True, methods=["GET"], rate_limit=None)(exempt)
		self.assertIn(exempt, frappe.guest_methods)

		with self.assertRaises(TypeError):
			frappe.whitelist(allow_guest=True, methods=["GET"], rate_limit=10)
