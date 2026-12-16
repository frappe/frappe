from collections.abc import Iterable
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network

import frappe
from frappe import _
from frappe.utils.data import escape_html

IPNetwork = IPv4Network | IPv6Network


def validate_ip_networks(entries: Iterable[str]) -> list[IPNetwork]:
	"""Parse IPv4 and IPv6 networks in CIDR notation, such as `10.0.0.0/24` or `2001:db8::/32`. A full
	address is a single-host network (/32 or /128).

	Throw if an entry is not a valid network or overlaps another entry.
	"""
	networks = []
	for entry in entries:
		network = parse_ip_network(entry)
		for other in networks:
			if network.overlaps(other):
				frappe.throw(
					_("IP range {0} overlaps with {1}").format(frappe.bold(network), frappe.bold(other)),
					title=_("Overlapping IP Ranges"),
				)
		networks.append(network)
	return networks


def parse_ip_network(entry: str) -> IPNetwork:
	try:
		network = ip_network(entry)
	except ValueError:
		network = None

	if network is None or getattr(network.network_address, "scope_id", None):
		frappe.throw(
			_("{0} is not a valid IP address or network in CIDR notation, such as {1} or {2}").format(
				frappe.bold(escape_html(entry)), frappe.bold("10.0.0.0/24"), frappe.bold("2001:db8::/32")
			),
			title=_("Invalid IP Range"),
		)

	return network


def get_ip_networks(value: str) -> list[IPNetwork]:
	"""Return the valid networks in a comma-separated `value`. An invalid entry is left out, so it
	matches no address."""
	networks = []
	for entry in value.split(","):
		try:
			network = ip_network(entry.strip())
		except ValueError:
			continue
		if not getattr(network.network_address, "scope_id", None):
			networks.append(network)
	return networks


def is_ip_in_networks(ip: str | None, networks: Iterable[IPNetwork]) -> bool:
	"""Return True if the IP address is in one of `networks`. An IPv4-mapped IPv6 address also matches
	the IPv4 networks."""
	try:
		address = ip_address(ip)
	except ValueError:
		return False

	addresses = [address]
	if address.version == 6 and address.ipv4_mapped:
		addresses.append(address.ipv4_mapped)

	return any(address in network for network in networks for address in addresses)
