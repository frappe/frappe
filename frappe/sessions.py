# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
"""
Boot session from cache or build

Session bootstraps info needed by common client side activities including
permission, homepage, default variables, system defaults etc
"""

import json
from datetime import UTC, datetime
from urllib.parse import unquote

import redis

import frappe
import frappe.translate
import frappe.utils
from frappe import _
from frappe.apps import get_apps, get_default_path, is_desk_apps
from frappe.cache_manager import clear_user_cache, reset_metadata_version
from frappe.database import savepoint
from frappe.query_builder import Order
from frappe.utils import cint, cstr, get_assets_build_version, get_assets_json, get_user_display_id
from frappe.utils.change_log import has_app_update_notifications
from frappe.utils.data import add_to_date, sha256_hash
from frappe.utils.island import get_ui_islands

HOST_COOKIE_PREFIX = "__Host-"


def get_session_cookie_name(name: str = "sid") -> str:
	"""The name of the cookie that holds a session key.

	`secure_session_cookie` in the site config adds the `__Host-` prefix. Browsers then accept the cookie
	only from this exact host and over HTTPS, so another site on the same domain cannot replace it.
	"""
	return f"{HOST_COOKIE_PREFIX}{name}" if cint(frappe.conf.secure_session_cookie) else name


def hash_sid(sid: str) -> str:
	"""Return the stored form of a session id.

	`frappe.session.sid` and the client's cookie both hold the raw sid; only the
	`Sessions` table and the session cache key off this hash, so leaking either
	does not yield usable session tokens. "Guest" is shared and public, so it is
	left as-is.
	"""
	if not sid or sid == "Guest":
		return sid

	return sha256_hash(sid)


@frappe.whitelist(methods=["POST"], allow_website_user=True)
def clear():
	# updating session causes a commit, explicit commit not needed
	frappe.local.session_obj.update(force=True)
	clear_user_cache(frappe.session.user)
	frappe.response["message"] = _("Cache Cleared")


def clear_sessions(user=None, keep_current=False, force=False):
	"""Clear other sessions of the current user. Called at login / logout

	:param user: user name (default: current user)
	:param keep_current: keep current session (default: false)
	:param force: triggered by the user (default false)
	"""

	reason = "Logged In From Another Session"
	if force:
		reason = "Force Logged out by the user"

	for sid_hash in get_sessions_to_clear(user, keep_current, force):
		delete_session(sid_hash=sid_hash, reason=reason)


def get_sessions_to_clear(user=None, keep_current=False, force=False):
	"""Return stored (hashed) ids of the user's sessions. Called at login / logout.

	:param user: user name (default: current user)
	:param keep_current: keep current session (default: false)
	:param force: ignore simultaneous sessions count, log the user out of all except current (default: false)
	"""
	if not user:
		user = frappe.session.user

	offset = 0
	if not force and user == frappe.session.user:
		simultaneous_sessions = frappe.db.get_value("User", user, "simultaneous_sessions") or 1
		offset = simultaneous_sessions

	session = frappe.qb.DocType("Sessions")
	session_id = frappe.qb.from_(session).where(session.user == user)
	if keep_current:
		if not force:
			offset = max(0, offset - 1)
		# sessions are stored under the hash of the sid
		session_id = session_id.where(session.sid != hash_sid(frappe.session.sid))

	query = session_id.select(session.sid).orderby(session.lastupdate, order=Order.desc)

	return query.run(pluck=True)[offset:]


def delete_session(sid=None, user=None, reason="Session Expired", *, sid_hash=None):
	"""Delete a session.

	:param sid: raw session id, as held by the client
	:param sid_hash: the stored form of the sid, for callers that only have it
		(`get_expired_sessions`, `get_sessions_to_clear` and friends all return
		stored ids). Takes precedence over `sid` if both are given.
	"""
	from frappe.core.doctype.activity_log.feed import logout_feed

	if frappe.flags.read_only:
		# This isn't manually initiated logout, most likely user's cookies were expired in such case
		# we should just ignore it till database is back up again.
		return

	sid_hash = sid_hash or hash_sid(sid)
	if not sid_hash:
		# nothing to delete
		return

	if not user:
		table = frappe.qb.DocType("Sessions")
		user_details = (
			frappe.qb.from_(table).where(table.sid == sid_hash).select(table.user).run(as_dict=True)
		)
		if user_details:
			user = user_details[0].get("user")

	logout_feed(user, reason)
	frappe.db.delete("Sessions", {"sid": sid_hash})
	frappe.db.commit(chain=True)

	frappe.cache.hdel("session", sid_hash)


def clear_all_sessions(reason=None):
	"""This effectively logs out all users"""
	frappe.only_for("Administrator")
	if not reason:
		reason = "Deleted All Active Session"
	for sid_hash in frappe.qb.from_("Sessions").select("sid").run(pluck=True):
		delete_session(sid_hash=sid_hash, reason=reason)


def get_expired_sessions():
	"""Return stored (hashed) ids of expired sessions."""

	sessions = frappe.qb.DocType("Sessions")
	return (
		frappe.qb.from_(sessions).select(sessions.sid).where(sessions.lastupdate < get_expired_threshold())
	).run(pluck=True)


def clear_expired_sessions():
	"""This function is meant to be called from scheduler"""
	for sid_hash in get_expired_sessions():
		delete_session(sid_hash=sid_hash, reason="Session Expired")


def get():
	"""get session boot info"""
	from frappe.boot import get_bootinfo
	from frappe.desk.doctype.note.note import get_unseen_notes
	from frappe.flow.lib.model import is_enabled as is_flow_enabled
	from frappe.flow.lib.model import is_turned_off as is_flow_turned_off
	from frappe.utils.change_log import get_change_log
	from frappe.utils.legacy_gravatar_cleanup import (
		should_show_gravatar_deletion_prompt,
	)
	from frappe.utils.new_navigation_nudge import should_show_new_navigation_prompt

	bootinfo = None
	if not getattr(frappe.conf, "disable_session_cache", None):
		# check if cache exists
		bootinfo = frappe.cache.hget("bootinfo", frappe.session.user)
		if bootinfo:
			bootinfo["from_cache"] = 1
			bootinfo["user"]["recent"] = json.dumps(frappe.cache.hget("user_recent", frappe.session.user))

	if not bootinfo:
		# if not create it
		bootinfo = get_bootinfo()
		frappe.cache.hset("bootinfo", frappe.session.user, bootinfo)
		try:
			frappe.cache.ping()
		except redis.exceptions.ConnectionError:
			message = _("Redis cache server not running. Please contact Administrator / Tech support")
			if "messages" in bootinfo:
				bootinfo["messages"].append(message)
			else:
				bootinfo["messages"] = [message]

		# check only when clear cache is done, and don't cache this
		if frappe.local.request:
			bootinfo["change_log"] = get_change_log()

	bootinfo["metadata_version"] = frappe.client_cache.get_value("metadata_version")
	if not bootinfo["metadata_version"]:
		bootinfo["metadata_version"] = reset_metadata_version()

	bootinfo.notes = get_unseen_notes()
	bootinfo.flow_enabled = is_flow_enabled()
	bootinfo.flow_turned_off = is_flow_turned_off()
	bootinfo.notification_unread_count = frappe.db.count(
		"Notification Log", {"read": 0, "for_user": frappe.session.user}
	)
	bootinfo.assets_json = get_assets_json()
	bootinfo.ui_islands = get_ui_islands()
	bootinfo.read_only = bool(frappe.flags.read_only)

	for hook in frappe.get_hooks("extend_bootinfo"):
		frappe.get_attr(hook)(bootinfo=bootinfo)

	bootinfo["lang"] = frappe.translate.get_user_lang()
	bootinfo["disable_async"] = frappe.conf.disable_async

	bootinfo["setup_complete"] = frappe.is_setup_complete()
	bootinfo["apps_data"] = {
		"apps": get_apps() or [],
		"is_desk_apps": 1 if bool(is_desk_apps(get_apps())) else 0,
		"default_path": get_default_path() or "",
	}

	bootinfo["desk_theme"] = frappe.get_cached_value("User", frappe.session.user, "desk_theme") or "Light"
	bootinfo["user"]["impersonated_by"] = frappe.session.data.get("impersonated_by")
	bootinfo["navbar_settings"] = frappe.client_cache.get_doc("Navbar Settings")
	bootinfo.has_app_updates = has_app_update_notifications()
	bootinfo.show_external_link_warning = frappe.get_system_settings("show_external_link_warning")
	bootinfo.show_gravatar_deletion_prompt = should_show_gravatar_deletion_prompt()
	bootinfo.show_new_navigation_prompt = should_show_new_navigation_prompt()

	return bootinfo


@frappe.whitelist(methods=["GET", "POST"])
def get_boot_assets_json():
	return get_assets_json()


@frappe.whitelist(methods=["GET"], allow_website_user=True)
def get_current_build_version() -> str | None:
	"""Version of the assets the site serves now, or None when it is unknown.

	An open page compares it with the `build_version` it booted with, to know that it is outdated.
	"""
	return get_assets_build_version()


def get_csrf_token():
	if not frappe.local.session.data.csrf_token:
		generate_csrf_token()

	return frappe.local.session.data.csrf_token


def generate_csrf_token():
	frappe.local.session.data.csrf_token = frappe.generate_hash()
	if not frappe.in_test:
		frappe.local.session_obj.update(force=True)


class Session:
	__slots__ = ("_update_in_cache", "data", "full_name", "sid", "time_diff", "user", "user_type")

	def __init__(
		self,
		user: str,
		resume: bool = False,
		full_name: str | None = None,
		user_type: str | None = None,
		session_end: str | None = None,
		audit_user: str | None = None,
	):
		request = getattr(frappe.local, "request", None)
		self.sid = cstr(
			frappe.form_dict.pop("sid", None)
			or unquote(
				request.cookies.get(get_session_cookie_name(), "Guest") if request is not None else "Guest"
			)
		)
		assert isinstance(self.sid, str), "sid must be a string after cstr normalization"
		self.user = user
		self.user_type = user_type
		self.full_name = full_name
		self.data = frappe._dict({"data": frappe._dict({})})
		self.time_diff = None
		self._update_in_cache = False

		# set local session
		frappe.local.session = self.data

		if resume:
			self.resume()
			if self.user != "Guest":
				self.validate_user()

		else:
			if self.user:
				self.validate_user()
				self.start(session_end, audit_user)

	@property
	def sid_hash(self) -> str:
		"""The stored form of `sid`: what the `Sessions` table and the cache key off."""
		return hash_sid(self.sid)

	def validate_user(self):
		if not frappe.get_cached_value("User", self.user, "enabled"):
			frappe.throw(
				_("User {0} is disabled. Please contact your System Manager.").format(
					get_user_display_id(self.user)
				),
				frappe.ValidationError,
			)

	def start(self, session_end: str | None = None, audit_user: str | None = None):
		"""start a new session"""
		# generate sid
		if self.user == "Guest":
			sid = "Guest"
		else:
			sid = frappe.generate_hash()

		self.data.user = self.user
		self.sid = self.data.sid = sid
		self.data.data.user = self.user
		self.data.data.session_ip = frappe.local.request_ip

		if frappe.request:
			self.data.data.user_agent = frappe.request.headers.get("User-Agent")

		if session_end:
			self.data.data.session_end = session_end

		if audit_user:
			self.data.data.audit_user = audit_user

		if self.user != "Guest":
			self.data.data.update(
				{
					"last_updated": frappe.utils.now(),
					"creation": frappe.utils.now(),
					"session_expiry": get_expiry_period(),
					"full_name": self.full_name,
					"user_type": self.user_type,
					"csrf_token": frappe.generate_hash(),
				}
			)

		# insert session
		if self.user != "Guest":
			self.insert_session_record()

			# update user's login metadata
			now = frappe.utils.now()
			update_user_metadata(
				self.data["user"],
				run_notifications=True,
				last_login=now,
				last_ip=frappe.local.request_ip,
				last_active=now,
			)
			frappe.db.commit()

		assert (self.user == "Guest") == (sid == "Guest"), (
			"Guest user must use the shared 'Guest' sid and vice versa"
		)

	def insert_session_record(self):
		Sessions = frappe.qb.DocType("Sessions")
		now = frappe.utils.now()

		(
			frappe.qb.into(Sessions)
			.columns(Sessions.sessiondata, Sessions.user, Sessions.lastupdate, Sessions.sid, Sessions.status)
			.insert(
				(
					frappe.as_json(self.data["data"], indent=None, separators=(",", ":")),
					self.data["user"],
					now,
					self.sid_hash,
					"Active",
				)
			)
		).run()
		frappe.cache.hset("session", self.sid_hash, self.data["data"])

	def resume(self):
		"""non-login request: load a session"""
		import frappe
		from frappe.auth import validate_ip_address

		data = self.get_session_record()

		if data:
			self.data.update({"data": data, "user": data.user, "sid": self.sid})
			self.user = data.user
			validate_ip_address(self.user)
			if self.user != "Guest" and not data.get("csrf_token"):
				data["csrf_token"] = frappe.generate_hash()
				self._update_in_cache = True
		else:
			self.start_as_guest()

		if self.sid != "Guest":
			frappe.local.lang = frappe.translate.get_user_lang(self.data.user)

	def get_session_record(self):
		"""get session record, or return the standard Guest Record"""
		from frappe.auth import clear_cookies

		r = self.get_session_data()

		if not (r and r.get("user")):
			frappe.response["session_expired"] = 1
			clear_cookies()
			self.sid = "Guest"
			r = self.get_session_data()

		return r

	def get_session_data(self):
		if self.sid == "Guest":
			return frappe._dict({"user": "Guest"})

		data = self.get_session_data_from_cache()
		if not (data and data.get("user")):
			self._update_in_cache = True
			data = self.get_session_data_from_db()
		return data

	def get_session_data_from_cache(self):
		session_data = frappe.cache.hget("session", self.sid_hash)
		if session_data:
			# set user for correct timezone
			self.time_diff = frappe.utils.time_diff_in_seconds(
				frappe.utils.now(), session_data.get("last_updated")
			)
			expiry = get_expiry_in_seconds(session_data.get("session_expiry"))

			if self.time_diff > expiry or (
				(session_end := session_data.get("session_end"))
				and datetime.now(tz=UTC) > datetime.fromisoformat(session_end)
			):
				self._delete_session()
				session_data = None

		return session_data

	def get_session_data_from_db(self):
		sessions = frappe.qb.DocType("Sessions")

		record = (
			frappe.qb.from_(sessions)
			.select(sessions.user, sessions.sessiondata)
			.where(sessions.sid == self.sid_hash)
			.where(sessions.lastupdate > get_expired_threshold())
		).run()

		if record:
			data = frappe.parse_json(record[0][1] or "{}")
			data.user = record[0][0]
		else:
			self._delete_session()
			data = None

		return data

	def _delete_session(self):
		delete_session(sid_hash=self.sid_hash, reason="Session Expired")

	def start_as_guest(self):
		"""all guests share the same 'Guest' session"""
		self.user = "Guest"
		self.start()

	def update(self, force=False):
		"""Extend session expiry.

		A request authenticated by an API key or OAuth token keeps the sid "Guest" and has no
		stored session, so nothing is saved for it.
		"""

		if frappe.session.user == "Guest" or self.sid == "Guest":
			return

		now = frappe.utils.now_datetime()

		# update session in db
		last_updated = self.data.data.last_updated
		time_diff = frappe.utils.time_diff_in_seconds(now, last_updated) if last_updated else None

		threshold = min(get_expiry_in_seconds() / 2, 600) or 600

		# database persistence is secondary, don't update it too often
		updated_in_db = False
		if (
			force or (time_diff is None) or (time_diff > threshold) or self._update_in_cache
		) and not frappe.flags.read_only:
			self.data.data.last_updated = now
			self.data.data.lang = str(frappe.lang)
			self.data.data.session_ip = frappe.local.request_ip

			Sessions = frappe.qb.DocType("Sessions")
			# update sessions table
			(
				frappe.qb.update(Sessions)
				.where(Sessions.sid == self.sid_hash)
				.set(
					Sessions.sessiondata,
					frappe.as_json(self.data["data"], indent=None, separators=(",", ":")),
				)
				.set(Sessions.lastupdate, now)
			).run()

			update_user_metadata(frappe.session.user, last_active=now, last_ip=frappe.local.request_ip)

			frappe.db.commit(chain=True)
			updated_in_db = True
			frappe.cache.hset("session", self.sid_hash, self.data["data"])

		return updated_in_db

	def set_impersonated(self, original_user):
		self.data.data.impersonated_by = original_user
		# Forcefully flush session
		self.update(force=True)


def update_user_metadata(
	user: str,
	*,
	last_login: str | None = None,
	last_ip: str | None = None,
	last_active: str | None = None,
	run_notifications: bool = False,
):
	"""Best-effort update of a user's session metadata (``last_login``, ``last_ip``, ``last_active``).

	A user can be logged in from many sessions/tabs at once, so these writes frequently
	contend on the same User row and can deadlock. The data is non-critical -- the next
	request refreshes it -- so the write is wrapped in a savepoint and any failure is
	swallowed rather than aborting the surrounding transaction.
	"""
	values = {}
	if last_login is not None:
		values["last_login"] = last_login
	if last_ip is not None:
		values["last_ip"] = last_ip
	if last_active is not None:
		values["last_active"] = last_active

	if user == "Guest" or not values:
		return

	with savepoint(frappe.QueryDeadlockError):
		user_doctype = frappe.qb.DocType("User")
		query = frappe.qb.update(user_doctype).where(user_doctype.name == user)
		for field, value in values.items():
			query = query.set(user_doctype[field], value)
		query.run()

		if run_notifications:
			user_doc = frappe.get_lazy_doc("User", user)
			user_doc.run_notifications("before_change")
			user_doc.run_notifications("on_update")


def get_expiry_period_for_query():
	if frappe.db.db_type == "postgres":
		return get_expiry_period()
	else:
		return get_expiry_in_seconds()


def get_expiry_in_seconds(expiry=None):
	if not expiry:
		expiry = get_expiry_period()

	parts = expiry.split(":")
	return (cint(parts[0]) * 3600) + (cint(parts[1]) * 60) + cint(parts[2])


def get_expired_threshold():
	"""Get cutoff time before which all sessions are considered expired."""

	now = frappe.utils.now()
	expiry_in_seconds = get_expiry_in_seconds()

	return add_to_date(now, seconds=-expiry_in_seconds, as_string=True)


def get_expiry_period():
	exp_sec = frappe.get_system_settings("session_expiry") or "240:00:00"

	# incase seconds is missing
	if len(exp_sec.split(":")) == 2:
		exp_sec = exp_sec + ":00"

	assert len(exp_sec.split(":")) == 3, "expiry period must be normalized to HH:MM:SS"
	return exp_sec
