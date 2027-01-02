import re
from ipaddress import IPv4Network, IPv6Network, collapse_addresses, ip_network

import frappe

PARTIAL_IPV4 = re.compile(r"^\d{1,3}(\.\d{1,3}){0,2}\.?$")


def execute():
	"""Convert `User.restrict_ip` from prefix strings to IPv4 and IPv6 CIDR networks.

	A full address becomes a single-host network (/32 or /128). A partial IPv4 address such as
	`10.0.0` becomes the network of its whole octets (`10.0.0.0/24`). Overlapping networks are merged.
	An entry that cannot be converted, such as a partial IPv6 address, is kept as it is. It no longer
	allows the addresses it used to, so the user stays restricted until someone corrects it. System
	Managers get an alert that lists these entries.
	"""
	unconverted_by_user = {}
	for user in frappe.get_all(
		"User", filters={"restrict_ip": ("is", "set")}, fields=["name", "restrict_ip"]
	):
		restrict_ip, unconverted = convert(user.restrict_ip)
		if restrict_ip != user.restrict_ip:
			frappe.db.set_value("User", user.name, "restrict_ip", restrict_ip, update_modified=False)
		if unconverted:
			unconverted_by_user[user.name] = unconverted

	if unconverted_by_user:
		notify_system_managers(unconverted_by_user)


def convert(restrict_ip: str) -> tuple[str, list[str]]:
	"""Return the converted value and the entries that could not be converted."""
	networks, unconverted = [], []
	for entry in (entry.strip() for entry in restrict_ip.split(",")):
		if not entry:
			continue
		if network := to_network(entry):
			networks.append(network)
		else:
			unconverted.append(entry)

	merged = [
		str(network)
		for version in (4, 6)
		for network in collapse_addresses(network for network in networks if network.version == version)
	]
	return ", ".join(merged + unconverted), unconverted


def to_network(entry: str) -> IPv4Network | IPv6Network | None:
	if PARTIAL_IPV4.match(entry):
		octets = entry.rstrip(".").split(".")
		entry = ".".join(octets + ["0"] * (4 - len(octets))) + f"/{8 * len(octets)}"
	elif entry.endswith("::"):
		return None

	try:
		network = ip_network(entry, strict=False)
	except ValueError:
		return None

	if getattr(network.network_address, "scope_id", None):
		return None
	return network


def notify_system_managers(unconverted_by_user: dict[str, list[str]]) -> None:
	import click

	from frappe import _
	from frappe.desk.doctype.notification_log.notification_log import make_notification_logs
	from frappe.utils import escape_html
	from frappe.utils.user import get_system_managers

	subject = _("Some Restrict IP entries could not be converted to CIDR notation")
	message = _(
		"These entries no longer allow the IP addresses they used to, so these users may not be able to log in. Correct them in each user's Restrict IP field, for example 10.0.0.0/24 or 2001:db8::/32."
	)
	details = "<br>".join(
		f"{escape_html(user)}: {escape_html(', '.join(entries))}"
		for user, entries in unconverted_by_user.items()
	)
	click.secho(f"{subject}. Users: {', '.join(unconverted_by_user)}", fg="yellow")

	make_notification_logs(
		{"type": "Alert", "subject": subject, "email_content": f"{message}<br><br>{details}"},
		["Administrator", *get_system_managers(only_name=True)],
	)
