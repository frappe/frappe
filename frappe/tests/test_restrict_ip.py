import frappe
from frappe.auth import validate_ip_address
from frappe.tests import IntegrationTestCase
from frappe.utils import get_user_by_email


class TestRestrictIP(IntegrationTestCase):
	def setUp(self):
		self.user = frappe.get_doc("User", get_user_by_email("test@example.com"))
		self.addCleanup(frappe.db.set_value, "User", self.user.name, "restrict_ip", None)

		request_ip = getattr(frappe.local, "request_ip", None)
		self.addCleanup(setattr, frappe.local, "request_ip", request_ip)

	def set_restrict_ip(self, value):
		self.user.restrict_ip = value
		self.user.save(ignore_permissions=True)

	def test_restrict_ip_is_normalized_on_save(self):
		self.set_restrict_ip(" 10.0.0.0/24 , 203.0.113.7 ,")
		self.assertEqual(self.user.restrict_ip, "10.0.0.0/24, 203.0.113.7/32")

	def test_invalid_restrict_ip_is_rejected_on_save(self):
		with self.assertRaises(frappe.ValidationError):
			self.set_restrict_ip("10.0.0")

	def test_unchanged_legacy_value_does_not_block_save(self):
		frappe.db.set_value("User", self.user.name, "restrict_ip", "10.0.0")
		user = frappe.get_doc("User", self.user.name)
		user.first_name = "Restricted"
		user.save(ignore_permissions=True)

		self.assertEqual(user.restrict_ip, "10.0.0")
		self.assertFalse(user.is_ip_in_restricted_networks("10.0.0.1"))

	def test_request_ip_is_checked_against_networks(self):
		self.set_restrict_ip("10.0.0.0/24,2001:db8::/32")

		for request_ip in ("10.0.0.200", "2001:db8::5"):
			frappe.local.request_ip = request_ip
			with self.subTest(request_ip=request_ip):
				self.assertIsNone(validate_ip_address(self.user.name))

		for request_ip in ("10.0.1.1", "10.0.0.2000", "2001:db9::5"):
			frappe.local.request_ip = request_ip
			with self.subTest(request_ip=request_ip), self.assertRaises(frappe.AuthenticationError):
				validate_ip_address(self.user.name)
