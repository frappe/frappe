import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime

import frappe
from frappe.utils.password import get_decrypted_password, set_encrypted_password

DEFAULT_PULSE_HOST = "https://pulse.m.frappe.cloud"

_site_secrets: dict[str, str] = {}


def pulse_host() -> str:
	# Normalize once, here: callers (server transport + the browser `client_url`)
	# must all see an absolute, scheme-qualified host. A scheme-less value would
	# make the browser resolve the client import against the Frappe origin.
	return ensure_http(frappe.conf.get("pulse_host") or DEFAULT_PULSE_HOST).rstrip("/")


def site_id() -> str:
	"""The ID this site is known by in Pulse. It says nothing about which site it is."""
	return f"site_{_keyed_hash('site')}"


def anonymize_user(user):
	"""The ID `user` is known by in Pulse: stable on this site, different on every other."""
	if not user or user in frappe.STANDARD_USERS:
		return user

	# if already anonymized, return as-is
	if re.match(r"^user_[a-f0-9]{16}$", user):
		return user

	return f"user_{_keyed_hash(f'user:{user}')}"


def _keyed_hash(message: str) -> str:
	return hmac.new(_site_secret().encode(), message.encode(), hashlib.sha256).hexdigest()[:16]


def _site_secret() -> str:
	# Not in site config: Frappe Cloud keeps a copy of that next to the site's team.
	site = frappe.local.site
	if secret := _site_secrets.get(site):
		return secret

	key = ("System Settings", "System Settings")
	secret = get_decrypted_password(*key, fieldname="pulse_secret", raise_exception=False)
	if not secret:
		secret = secrets.token_hex(32)
		set_encrypted_password(*key, secret, fieldname="pulse_secret")
		# GET requests, such as the desk's first load, roll back otherwise
		frappe.local.flags.commit = True
		frappe.local.flags.new_pulse_secret = True
	elif not frappe.local.flags.new_pulse_secret:
		# only a committed secret is safe to keep: a rollback drops a new one
		_site_secrets[site] = secret
	return secret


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
