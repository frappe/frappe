from collections.abc import Iterable
from contextlib import suppress
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network

import frappe
from frappe import _
from frappe.utils.data import escape_html

IPNetwork = IPv4Network | IPv6Network

TRUSTED_PROXY_NETWORKS = tuple(
	ip_network(network)
	for network in (
		"127.0.0.0/8",
		"10.0.0.0/8",
		"172.16.0.0/12",
		"192.168.0.0/16",
		"169.254.0.0/16",
		"::1/128",
		"fc00::/7",
		"fe80::/10",
	)
)


def get_client_ip(peer: str | None, forwarded_for: Iterable[str]) -> str | None:
	"""Return the address of the client that sent a request over a connection from `peer`.

	`X-Forwarded-For` is read only from a proxy on this host or on a private network. Each proxy appends
	the address it got the request from, so read the header from the right and stop at the first address
	that is not such a proxy: the client can write anything to the left of it.
	"""
	if peer and not is_ip_in_networks(peer, TRUSTED_PROXY_NETWORKS):
		return peer

	client = peer
	hops = [hop for value in forwarded_for for hop in value.split(",")]
	for hop in reversed(hops):
		if not (address := parse_forwarded_address(hop)):
			break
		client = address
		if not is_ip_in_networks(address, TRUSTED_PROXY_NETWORKS):
			break
	return client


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


def parse_forwarded_address(hop: str) -> str | None:
	"""Return the IP address in an `X-Forwarded-For` entry, without the port that some proxies add."""
	hop = hop.strip()
	for candidate in (hop, hop.strip("[]"), hop.rpartition(":")[0].strip("[]")):
		with suppress(ValueError):
			return str(ip_address(candidate))
	return None
