# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
"""Several accounts signed in to one browser, one of them active.

The active account keeps Frappe's own `sid` cookie. Every other signed-in account is parked in an
HttpOnly cookie `parked_sid_<n>` that holds its raw sid and is sent only to `/api/`, or to every path
when `secure_session_cookie` is on, because a `__Host-` cookie cannot have a path. Switching swaps
two cookies; the `Sessions` table stays the only record of who is signed in, so a parked account
lives exactly as long as its session.
"""

import datetime
import itertools
from urllib.parse import unquote

import frappe
from frappe import _
from frappe.auth import clear_cookies, is_ip_allowed
from frappe.core.doctype.activity_log.activity_log import add_authentication_log
from frappe.rate_limiter import rate_limit
from frappe.realtime.util import get_hostname
from frappe.sessions import (
	delete_session,
	get_expired_threshold,
	get_expiry_in_seconds,
	get_session_cookie_name,
	hash_sid,
)
from frappe.utils import cint, get_datetime, get_fullname, now_datetime

PARKED_COOKIE_PREFIX = "parked_sid_"
# Browsers match cookie paths on "/" boundaries and method names are dotted, so `/api/` is the
# narrowest path that still reaches these methods.
PARKED_COOKIE_PATH = "/api/"


def is_enabled() -> bool:
	return bool(cint(frappe.get_system_settings("allow_multiple_accounts")))


def get_max_accounts() -> int:
	return cint(frappe.get_system_settings("max_accounts_per_browser")) or 5


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=60, seconds=60, user_based=True)
def list_accounts() -> list[dict]:
	"""The accounts this browser is signed in to, active first."""
	validate_request()
	return get_accounts()


@frappe.whitelist(methods=["POST"], allow_website_user=True)
@rate_limit(limit=30, seconds=60, user_based=True)
def begin_add_account() -> str:
	"""Park the active account and leave the browser signed out, ready to sign in to another."""
	validate_request()
	accounts = get_accounts()
	if len(accounts) >= get_max_accounts():
		frappe.throw(
			_("You can be signed in to at most {0} accounts in one browser.").format(get_max_accounts()),
			title=_("Too many accounts"),
		)

	add_authentication_log(
		_("{0} left the session open to sign in to another account").format(get_fullname()),
		frappe.session.user,
		operation="Logout",
	)
	set_parked_cookie(get_free_slot(), frappe.session.sid)

	clear_cookies()
	cookie_manager = frappe.local.cookie_manager
	for key in cookie_manager.to_delete:
		cookie_manager.cookies.pop(key, None)
	return "/login"


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=60, seconds=60, user_based=True)
def switch_account(n: int) -> str:
	"""Make parked account `n` active and park the active one. Returns where to go next."""
	validate_request()
	target = next((account for account in get_accounts() if account.n == n), None)
	if not target:
		frappe.throw(
			_("This account was signed out. Please sign in to it again."),
			title=_("Signed out"),
		)

	target_sid = get_parked_sids()[n]
	add_authentication_log(
		_("{0} switched to {1} in the same browser").format(get_fullname(), get_fullname(target.user)),
		target.user,
	)
	if frappe.session.user == "Guest":
		delete_parked_cookie(n)
	else:
		set_parked_cookie(n, frappe.session.sid)
	cookie_manager = frappe.local.cookie_manager
	session_cookie = get_session_cookie_name()
	# A stale session cookie makes the session lookup queue its deletion, and deletions are written last.
	cookie_manager.to_delete = [key for key in cookie_manager.to_delete if key != session_cookie]
	cookie_manager.set_cookie(session_cookie, target_sid, max_age=get_expiry_in_seconds(), httponly=True)
	# `/login` sends a signed-in user to their own home page, worked out in their own session.
	return "/login"


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60, user_based=True)
def sign_out(n: int | None = None) -> list[dict]:
	"""Sign out of parked account `n`, or of the active account when `n` is not given."""
	validate_request()
	if n is None:
		if frappe.session.user != "Guest":
			frappe.local.login_manager.logout()
	elif sid := get_parked_sids().get(n):
		end_parked_session(n, sid)
	return get_accounts()


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=30, seconds=60, user_based=True)
def sign_out_all() -> None:
	"""End every session this browser holds."""
	validate_request()
	for n, sid in get_parked_sids().items():
		end_parked_session(n, sid)
	if frappe.session.user != "Guest":
		frappe.local.login_manager.logout()


def validate_request():
	if not is_enabled():
		frappe.throw(_("Signing in to several accounts is not enabled."), frappe.PermissionError)

	if frappe.get_request_header("Authorization"):
		frappe.throw(
			_("Accounts cannot be switched with API keys or tokens."),
			frappe.PermissionError,
		)

	if frappe.session.data.get("impersonated_by"):
		frappe.throw(
			_("Accounts cannot be switched while impersonating a user."),
			frappe.PermissionError,
		)

	# A Guest request carries no CSRF token, so the origin is checked for every request instead.
	# Only host names are compared: nginx forwards `Host` without the port.
	origin = frappe.get_request_header("Origin")
	try:
		is_same_host = bool(origin) and get_hostname(origin) == get_hostname(frappe.request.host)
	except ValueError:
		is_same_host = False
	if not is_same_host:
		frappe.throw(_("Invalid Request"), frappe.CSRFTokenError)


def get_accounts() -> list[frappe._dict]:
	"""Resolve the parked cookies against `Sessions`, dropping dead and duplicate ones."""
	accounts = []
	if frappe.session.user != "Guest":
		accounts.append(get_account_info(frappe.session.user, n=None))

	parked = []
	for n, sid in sorted(get_parked_sids().items())[: get_max_accounts()]:
		session = get_parked_session(sid)
		if session is None:
			delete_parked_cookie(n)
		elif session is not False:
			parked.append((n, sid, session))

	seen = {account.user for account in accounts}
	for n, sid, session in sorted(parked, key=lambda row: row[2].last_updated, reverse=True):
		if session.user in seen:
			end_parked_session(n, sid)
			continue
		seen.add(session.user)
		accounts.append(get_account_info(session.user, n=n))

	return accounts


def get_account_info(user: str, n: int | None) -> frappe._dict:
	info = frappe.get_cached_value("User", user, ["full_name", "email", "user_image"], as_dict=True)
	return frappe._dict(
		n=n,
		user=user,
		email=info.email,
		full_name=info.full_name or info.email,
		user_image=info.user_image,
		active=n is None,
	)


def get_parked_sids() -> dict[int, str]:
	parked = {}
	prefix = get_session_cookie_name(PARKED_COOKIE_PREFIX)
	for name, value in frappe.request.cookies.items():
		slot = name.removeprefix(prefix)
		if slot != name and slot.isdigit() and value:
			parked[int(slot)] = unquote(value)
	return parked


def get_free_slot() -> int:
	used = get_parked_sids()
	return next(n for n in itertools.count() if n not in used)


def get_parked_session(sid: str) -> frappe._dict | None | bool:
	"""The live session behind a parked sid, read without extending it.

	Returns None when the session is gone, expired or its user disabled, and False when it is alive
	but may not be used from this IP address.
	"""
	if sid == frappe.session.sid:
		return None

	sid_hash = hash_sid(sid)
	data = frappe.cache.hget("session", sid_hash)
	if data and data.get("user"):
		last_updated = get_datetime(data.get("last_updated"))
		if (now_datetime() - last_updated).total_seconds() > get_expiry_in_seconds(
			data.get("session_expiry")
		):
			return None
	else:
		sessions = frappe.qb.DocType("Sessions")
		record = (
			frappe.qb.from_(sessions)
			.select(sessions.user, sessions.sessiondata, sessions.lastupdate)
			.where(sessions.sid == sid_hash)
			.where(sessions.lastupdate > get_expired_threshold())
		).run(as_dict=True)
		if not record:
			return None
		data = frappe.parse_json(record[0].sessiondata or "{}")
		data.user, last_updated = record[0].user, record[0].lastupdate

	if (session_end := data.get("session_end")) and datetime.datetime.now(
		tz=datetime.UTC
	) > datetime.datetime.fromisoformat(session_end):
		return None

	if not frappe.get_cached_value("User", data.user, "enabled"):
		return None

	if not is_ip_allowed(data.user):
		return False

	return frappe._dict(user=data.user, last_updated=last_updated)


def end_parked_session(n: int, sid: str):
	if sid != frappe.session.sid:
		delete_session(sid=sid, reason="Signed out from the account switcher")
	delete_parked_cookie(n)


def set_parked_cookie(n: int, sid: str, max_age: int | None = None):
	name = f"{PARKED_COOKIE_PREFIX}{n}"
	cookie_name = get_session_cookie_name(name)
	frappe.local.cookie_manager.set_cookie(
		cookie_name,
		sid,
		httponly=True,
		samesite="Strict",
		max_age=get_expiry_in_seconds() if max_age is None else max_age,
		path=PARKED_COOKIE_PATH if cookie_name == name else "/",
	)


def delete_parked_cookie(n: int):
	set_parked_cookie(n, "", max_age=0)
