import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime

import frappe
from frappe.utils import cint, get_file_json
from frappe.utils.caching import site_cache
from frappe.utils.password import get_decrypted_password, set_encrypted_password

DEFAULT_PULSE_HOST = "https://pulse.m.frappe.cloud"
WEBSITE_ANALYTICS = "pulse_website_analytics"

_site_secrets: dict[str, str] = {}


def pulse_host() -> str:
	# Normalize once, here: callers (server transport + the browser `client_url`)
	# must all see an absolute, scheme-qualified host. A scheme-less value would
	# make the browser resolve the client import against the Frappe origin.
	return ensure_http(frappe.conf.get("pulse_host") or DEFAULT_PULSE_HOST).rstrip("/")


def site_id() -> str:
	"""The ID this site is known by in Pulse. Unless it is a public website, it says nothing about which site it is."""
	if website_analytics():
		return frappe.local.site

	return f"site_{_keyed_hash('site')}"


def website_analytics() -> bool:
	# Also sends this site's real name; set only on a public website such as frappe.io.
	# Only the site's own site_config.json counts: a common_site_config.json value would name
	# every site on the bench.
	return bool(cint(frappe.conf.get(WEBSITE_ANALYTICS))) and _set_in_site_config()


@site_cache(ttl=60)
def _set_in_site_config() -> bool:
	path = frappe.get_site_path("site_config.json")
	try:
		return bool(cint(get_file_json(path).get(WEBSITE_ANALYTICS)))
	except Exception:
		return False


def anonymize_user(user):
	"""The ID `user` is known by in Pulse: stable on this site, different on every other."""
	if not user or user in frappe.STANDARD_USERS:
		return user

	# if already anonymized, return as-is
	if re.match(r"^user_[a-f0-9]{16}$", user):
		return user

	# a website's users are not the users of the site's anonymous series
	kind = "website-user" if website_analytics() else "user"
	return f"user_{_keyed_hash(f'{kind}:{user}')}"


def _keyed_hash(message: str) -> str:
	# The site's name is mixed in so that a copy of the site gets IDs of its own.
	keyed = f"{frappe.local.site}:{message}".encode()
	return hmac.new(site_secret().encode(), keyed, hashlib.sha256).hexdigest()[:16]


def site_secret() -> str | None:
	"""The secret behind this site's Pulse IDs, or None before install or migrate made it."""
	site = frappe.local.site
	if secret := _site_secrets.get(site):
		return secret
	if secret := _stored_secret():
		_site_secrets[site] = secret
	return secret


def create_site_secret():
	"""Make the site's Pulse secret, unless it has one. Runs after install and migrate."""
	# Not in site config: Frappe Cloud keeps a copy of that next to the site's team.
	if not _stored_secret():
		set_encrypted_password(
			"System Settings", "System Settings", secrets.token_hex(32), fieldname="pulse_secret"
		)


def _stored_secret() -> str | None:
	return get_decrypted_password(
		"System Settings", "System Settings", fieldname="pulse_secret", raise_exception=False
	)


def parse_interval(interval):
	"""
	Parse interval string or integer into seconds.

	Args:
	    interval: Can be:
	        - Integer: seconds (e.g., 3600)
	        - String: number + unit (e.g., "1h", "30m", "7d")

	Returns:
	    int: Total seconds

	Examples:
	    parse_interval(3600) -> 3600
	    parse_interval("1h") -> 3600
	    parse_interval("30m") -> 1800
	    parse_interval("7d") -> 604800
	"""
	if interval is None:
		return None

	# If already an integer, return as-is (assuming seconds)
	if isinstance(interval, int):
		return interval

	# Parse string format
	interval = str(interval).strip().lower()

	# Extract number and unit
	if interval[-1].isdigit():
		# No unit specified, assume seconds
		return int(interval)

	unit = interval[-1]
	try:
		number = int(interval[:-1])
	except ValueError:
		raise ValueError(f"Invalid interval format: {interval}")

	# Convert to seconds
	multipliers = {
		"s": 1,  # seconds
		"m": 60,  # minutes
		"h": 3600,  # hours
		"d": 86400,  # days
		"w": 604800,  # weeks
		"y": 31536000,  # years
	}

	if unit not in multipliers:
		raise ValueError(f"Invalid time unit '{unit}'. Use: s, m, h, d, w, y")

	return number * multipliers[unit]


def utc_iso() -> str:
	return datetime.now(UTC).isoformat()


def ensure_http(url: str) -> str:
	return url if url.startswith(("http://", "https://")) else "https://" + url
