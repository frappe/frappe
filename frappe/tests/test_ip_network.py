from ipaddress import IPv4Network, IPv6Network

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils.ip_network import get_ip_networks, is_ip_in_networks, validate_ip_networks


class TestIPNetwork(FrappeTestCase):
	def test_networks_are_normalized(self):
		self.assertEqual(
			validate_ip_networks(
				["10.0.0.0/24", "203.0.113.7", "172.16.0.0/255.255.0.0", "2001:0DB8:0000::/48", "2001:db9::1"]
			),
			[
				IPv4Network("10.0.0.0/24"),
				IPv4Network("203.0.113.7/32"),
				IPv4Network("172.16.0.0/16"),
				IPv6Network("2001:db8::/48"),
				IPv6Network("2001:db9::1/128"),
			],
		)

	def test_invalid_entries_are_rejected(self):
		for entry in (
			"10.0.0",
			"192.168.",
			"10.0.0.1/24",
			"10.0.0.0/33",
			"2001:db8:",
			"2001:db8::1/32",
			"2001:db8::/129",
			"fe80::1%eth0",
			"example.com",
		):
			with self.subTest(entry=entry), self.assertRaises(frappe.ValidationError):
				validate_ip_networks([entry])

	def test_invalid_entry_is_escaped_in_error(self):
		with self.assertRaises(frappe.ValidationError) as error:
			validate_ip_networks(["<img src=x onerror=alert(1)>"])
		self.assertNotIn("<img", str(error.exception))

	def test_overlapping_networks_are_rejected(self):
		for entries in (
			["10.0.0.0/24", "10.0.0.128/25"],
			["10.0.0.0/24", "10.0.0.0/24"],
			["10.0.0.0/8", "10.1.2.3"],
			["2001:db8::/32", "2001:db8:1::/48"],
		):
			with self.subTest(entries=entries), self.assertRaises(frappe.ValidationError):
				validate_ip_networks(entries)

	def test_adjacent_networks_are_allowed(self):
		self.assertEqual(len(validate_ip_networks(["10.0.0.0/25", "10.0.0.128/25", "::/0"])), 3)

	def test_invalid_entries_are_left_out_when_reading(self):
		self.assertEqual(
			get_ip_networks("10.0.0, 10.0.0.0/24,,2001:db8::/32,2001:db8:,fe80::1%eth0,cafe"),
			[IPv4Network("10.0.0.0/24"), IPv6Network("2001:db8::/32")],
		)

	def test_ip_in_networks(self):
		networks = [IPv4Network("10.0.0.0/24"), IPv4Network("192.168.1.0/30"), IPv6Network("2001:db8::/32")]

		for ip in ("10.0.0.200", "192.168.1.3", "::ffff:10.0.0.7", "2001:db8:ffff::1", "2001:DB8::1"):
			with self.subTest(ip=ip):
				self.assertTrue(is_ip_in_networks(ip, networks))

		for ip in ("10.0.1.1", "192.168.1.4", "10.0.0.2000", "2001:db9::1", "::ffff:10.0.1.1", "", None):
			with self.subTest(ip=ip):
				self.assertFalse(is_ip_in_networks(ip, networks))

	def test_ip_is_not_matched_by_string_prefix(self):
		self.assertFalse(is_ip_in_networks("10.0.0.10", [IPv4Network("10.0.0.1/32")]))

	def test_ipv4_mapped_address_matches_ipv4_mapped_network(self):
		self.assertTrue(is_ip_in_networks("::ffff:10.0.0.7", [IPv6Network("::ffff:10.0.0.0/104")]))
