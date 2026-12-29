# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See LICENSE
import base64
import binascii
import hashlib
import hmac
from contextlib import suppress
from typing import NoReturn
from urllib.parse import quote, unquote, urlencode, urlparse

import redis
from werkzeug.wrappers import Response

import frappe
import frappe.database
import frappe.utils
import frappe.utils.user
from frappe import _
from frappe.apps import get_default_app, get_default_path
from frappe.core.doctype.activity_log.activity_log import add_authentication_log
from frappe.monitor import add_data_to_monitor
from frappe.sessions import Session, clear_sessions, delete_session, get_expiry_in_seconds
from frappe.translate import get_language
from frappe.twofactor import (
	authenticate_for_2factor,
	confirm_otp_token,
	end_login_link_2fa,
	get_cached_user_pass,
	get_login_link_tmp_id,
	should_run_2fa,
)
from frappe.utils import cint, date_diff, datetime, today
from frappe.utils.ip_network import get_client_ip
from frappe.utils.password import (
	MAX_PASSWORD_SIZE,
	check_api_secret,
	check_password,
	get_decrypted_password,
	validate_password_size,
)
from frappe.website.utils import get_home_page, get_role_home_page, get_role_home_page_via_hooks

SAFE_HTTP_METHODS = frozenset(("GET", "HEAD", "OPTIONS", "QUERY"))
UNSAFE_HTTP_METHODS = frozenset(("POST", "PUT", "DELETE", "PATCH"))
assert SAFE_HTTP_METHODS.isdisjoint(UNSAFE_HTTP_METHODS), "a HTTP method cannot be both safe and unsafe"

API_AUTH_FAILURE_LOG_INTERVAL = 5 * 60  # seconds
AGENT_NAME_LENGTH = 140


class HTTPRequest:
	def __init__(self):
		# set frappe.local.request_ip
		self.set_request_ip()

		# load cookies
		self.set_cookies()

		# login and start/resume user session
		self.set_session()

		# set request language
		self.set_lang()

		# match csrf token from current session
		self.validate_csrf_token()

		# write out latest cookies
		frappe.local.cookie_manager.init_cookies()

	@property
	def domain(self):
		if not getattr(self, "_domain", None):
			self._domain = frappe.request.host
			if self._domain and self._domain.startswith("www."):
				self._domain = self._domain[4:]

		return self._domain

	def set_request_ip(self):
		# bench start serves requests directly, so use the address of the connection itself
		if frappe._dev_server and frappe.request and frappe.request.remote_addr:
			frappe.local.request_ip = frappe.request.remote_addr
			return

		request = frappe.request
		peer = getattr(request, "remote_addr", None)
		forwarded_for = request.headers.getlist("X-Forwarded-For") if request else []
		frappe.local.request_ip = get_client_ip(peer, forwarded_for) or "127.0.0.1"

	def set_cookies(self):
		frappe.local.cookie_manager = CookieManager()

	def set_session(self):
		if frappe.request.path == "/api/method/login":
			self.validate_login_request()
		frappe.local.login_manager = LoginManager()

	def validate_login_request(self):
		if frappe.request.method != "POST" or (is_from_other_origin() and not self.is_allowed_referrer()):
			frappe.throw(_("Not permitted"), frappe.PermissionError)

	def validate_csrf_token(self):
		if (
			not frappe.request
			or frappe.request.method not in UNSAFE_HTTP_METHODS
			or frappe.conf.ignore_csrf
			or not frappe.session
			or frappe.session.user == "Guest"
			or not is_from_other_origin()
			or (
				(saved_token := frappe.session.data.csrf_token)
				and (
					frappe.get_request_header("X-Frappe-CSRF-Token")
					or frappe.form_dict.pop("csrf_token", None)
				)
				== saved_token
			)
			or self.is_allowed_referrer()
		):
			return

		frappe.flags.disable_traceback = True
		frappe.throw(_("Invalid Request"), frappe.CSRFTokenError)

	def set_lang(self):
		frappe.local.lang = get_language()

	def is_allowed_referrer(self):
		referrer = frappe.get_request_header("Referer")
		origin = frappe.get_request_header("Origin")

		# Get the list of allowed referrers from cache or configuration
		allowed_referrers = frappe.cache.get_value(
			"allowed_referrers",
			generator=lambda: frappe.conf.get("allowed_referrers", []),
		)

		# Check if the referrer or origin is in the allowed list
		if referrer:
			referrer_parsed = urlparse(referrer)
			if any(referrer_parsed.netloc == urlparse(allowed).netloc for allowed in allowed_referrers):
				return True

		return origin in allowed_referrers if origin else False


DEFAULT_PORTS = {"http": 80, "https": 443}


def is_from_other_origin() -> bool:
	"""Whether the browser marks this request as sent by a page on another origin. Browsers set
	`Sec-Fetch-Site` (secure origins) or `Origin`, and a page cannot change them; scripts send neither.
	When `Host` has no port (a proxy may drop it), only the hostname of `Origin` is compared.
	The raw `Host` header is used: Werkzeug's `request.host` is empty for a name such as `site_2`.
	It may carry a default port (`:80`, `:443`) that `Origin` leaves out."""
	if fetch_site := frappe.get_request_header("Sec-Fetch-Site"):
		return fetch_site not in ("same-origin", "none")
	if not (origin := frappe.get_request_header("Origin")):
		return False
	try:
		origin, host = urlparse(origin), urlparse("//" + frappe.get_request_header("Host", ""))
		if not host.port:
			return origin.hostname != host.hostname
		origin_port = origin.port or DEFAULT_PORTS.get(origin.scheme)
		return (origin.hostname, origin_port) != (host.hostname, host.port)
	except ValueError:
		return True


class LoginManager:
	__slots__ = ("full_name", "info", "resume", "user", "user_lang", "user_type")

	def __init__(self):
		self.user = None
		self.info = None
		self.full_name = None
		self.user_type = None

		if frappe.local.request.path == "/api/method/login":
			if self.login() is False:
				frappe.set_user("Guest")  # nosemgrep: frappe-setuser
				return
			self.resume = False
		else:
			try:
				self.resume = True
				self.make_session(resume=True)
				self.get_user_info()
				self.set_user_info(resume=True)
			except (AttributeError, frappe.DoesNotExistError):
				self.user = "Guest"
				self.get_user_info()
				self.make_session()
				self.set_user_info()

	def login(self):
		self.run_trigger("before_login")

		if login_link_tmp_id := get_login_link_tmp_id():
			return self.login_with_link(login_link_tmp_id)

		if frappe.get_system_settings("disable_user_pass_login"):
			frappe.throw(_("Login with username and password is not allowed."), frappe.AuthenticationError)

		user, pwd = get_cached_user_pass()
		self.authenticate(user=user, pwd=pwd)
		frappe.clear_cache(user=self.user)

		if should_run_2fa(self.user):
			authenticate_for_2factor(self.user)
			if not confirm_otp_token(self):
				return False

		return self.finish_login()

	def login_with_link(self, tmp_id: str) -> bool | None:
		"""Finish a login that a login link started: the link stands in for the password."""
		user = frappe.cache.get_value(f"{tmp_id}_usr", use_local_cache=False)
		if not frappe.db.get_value("User", user, "enabled"):
			self.fail("User disabled or missing", user=user)
		self.user = user
		frappe.clear_cache(user=self.user)

		if should_run_2fa(self.user) and not confirm_otp_token(self, tmp_id=tmp_id):
			frappe.local.response.pop("tmp_id", None)
			return False

		end_login_link_2fa(tmp_id)
		return self.finish_login()

	def finish_login(self):
		if self.force_user_to_reset_password():
			doc = frappe.get_doc("User", self.user)
			doc._reset_password(send_email=True, password_expired=True)
			frappe.local.response["message"] = "Password Reset"
			return False

		frappe.form_dict.pop("pwd", None)
		self.post_login()

	def post_login(self, session_end: str | None = None, audit_user: str | None = None):
		self.run_trigger("on_login")
		validate_ip_address(self.user)
		self.validate_hour()
		self.get_user_info()
		self.make_session(session_end=session_end, audit_user=audit_user)
		self.setup_boot_cache()
		self.set_user_info()

	def get_user_info(self):
		result = frappe.get_cached_value(
			"User", self.user, ["user_type", "first_name", "last_name", "user_image"], as_dict=1
		)
		if result is None:
			frappe.throw(_("User does not exist"), frappe.DoesNotExistError)
		self.info = result
		self.user_type = self.info.user_type

	def setup_boot_cache(self):
		frappe.cache_manager.build_table_count_cache()
		frappe.cache_manager.build_domain_restricted_doctype_cache()
		frappe.cache_manager.build_domain_restricted_page_cache()

	def set_user_info(self, resume=False):
		# set sid again
		frappe.local.cookie_manager.init_cookies()

		self.full_name = " ".join(filter(None, [self.info.first_name, self.info.last_name]))

		if self.info.user_type == "Website User":
			frappe.local.cookie_manager.set_cookie("system_user", "no", deduplicate=True)
			if not resume:
				frappe.local.response["message"] = "No App"
				frappe.local.response["home_page"] = get_default_path() or "/" + get_home_page()
		else:
			frappe.local.cookie_manager.set_cookie("system_user", "yes", deduplicate=True)
			if not resume:
				frappe.local.response["message"] = "Logged In"
				home_page = None
				if get_default_app() and not (
					get_role_home_page()
					or get_role_home_page_via_hooks()
					or frappe.get_user().load_user_default_workspace()
				):
					home_page = get_default_path()
				frappe.local.response["home_page"] = home_page or get_home_page() or "/desk"

		if not resume:
			frappe.response["full_name"] = self.full_name

		# redirect information
		if not resume and (redirect_to := frappe.cache.hget("redirect_after_login", self.user)):
			frappe.local.response["redirect_to"] = redirect_to
			frappe.cache.hdel("redirect_after_login", self.user)

		frappe.local.cookie_manager.set_cookie("full_name", self.full_name, deduplicate=True)
		frappe.local.cookie_manager.set_cookie("user_id", self.user, deduplicate=True)
		frappe.local.cookie_manager.set_cookie("user_image", self.info.user_image or "", deduplicate=True)
		frappe.local.cookie_manager.set_cookie("user_lang", frappe.local.lang, deduplicate=True)

	def clear_preferred_language(self):
		frappe.local.cookie_manager.delete_cookie("preferred_language")

	def make_session(
		self, resume: bool = False, session_end: str | None = None, audit_user: str | None = None
	):
		user_before_login = frappe.session.user

		# start session
		frappe.local.session_obj = Session(
			user=self.user,
			resume=resume,
			full_name=self.full_name,
			user_type=self.user_type,
			session_end=session_end,
			audit_user=audit_user,
		)

		# reset user if changed to Guest
		self.user = frappe.local.session_obj.user
		assert isinstance(self.user, str) and self.user, (
			"session must always resolve to a non-empty user name"
		)
		frappe.local.session = frappe.local.session_obj.data
		if user_before_login in ("", "Guest") and self.user != "Guest":
			add_data_to_monitor(auth_method="login")
		self.clear_active_sessions()
		if not resume:
			self.run_trigger("on_session_creation")

	def clear_active_sessions(self):
		"""Clear other sessions of the current user if `deny_multiple_sessions` is not set"""
		if frappe.session.user == "Guest":
			return

		if not (
			cint(frappe.conf.get("deny_multiple_sessions"))
			or cint(frappe.db.get_system_setting("deny_multiple_sessions"))
		):
			return

		clear_sessions(
			frappe.session.user,
			keep_current=True,
			force=frappe.session.user != "Administrator",
		)

	def authenticate(self, user: str | None = None, pwd: str | None = None):
		from frappe.core.doctype.user.user import User

		if not (user and pwd):
			user, pwd = frappe.form_dict.get("usr"), frappe.form_dict.get("pwd")
		if not (user and pwd):
			self.fail(_("Incomplete login details"), user=user)
		# a JSON body can send lists or numbers; answer them like any failed login
		if not (isinstance(user, str) and isinstance(pwd, str)):
			self.fail("Invalid login credentials")

		validate_password_size(pwd)

		_raw_user_name = user
		user = User.find_by_credentials(user, pwd)

		ip_tracker = get_login_attempt_tracker(frappe.local.request_ip)
		if not user:
			# track unknown names like real users so both reach the same lock at the same attempt
			unknown_tracker = get_login_attempt_tracker(_raw_user_name, unknown_user=True)
			unknown_tracker.add_failure_attempt()
			ip_tracker and ip_tracker.add_failure_attempt()
			self.fail("Invalid login credentials", user=_raw_user_name)

		user_tracker = get_login_attempt_tracker(user.name)

		if not user.is_authenticated:
			user_tracker.add_failure_attempt()
			ip_tracker and ip_tracker.add_failure_attempt()
			self.fail("Invalid login credentials", user=user.name)
		elif not (user.name == "Administrator" or user.enabled):
			user_tracker.add_failure_attempt()
			ip_tracker and ip_tracker.add_failure_attempt()
			self.fail("User disabled or missing", user=user.name)
		else:
			if not should_run_2fa(user.name):
				user_tracker.add_success_attempt()
			ip_tracker and ip_tracker.add_success_attempt()
		self.user = user.name
		assert self.user, "authenticated user name must be set after successful authentication"

	def force_user_to_reset_password(self):
		if not self.user:
			return

		if self.user in frappe.STANDARD_USERS:
			return False

		reset_pwd_after_days = cint(frappe.get_system_settings("force_user_to_reset_password"))

		if reset_pwd_after_days:
			last_password_reset_date, creation = frappe.db.get_value(
				"User", self.user, ["last_password_reset_date", "creation"]
			)

			last_pwd_reset_days = date_diff(today(), last_password_reset_date or creation)

			if last_pwd_reset_days > reset_pwd_after_days:
				return True

	def check_password(self, user, pwd):
		"""check password"""
		try:
			# return user in correct case
			return check_password(user, pwd)
		except frappe.AuthenticationError:
			self.fail("Incorrect password", user=user)

	def fail(self, message, user=None):
		if not user:
			user = _("Unknown User")
		frappe.local.response["message"] = message
		add_authentication_log(message, user, status="Failed")
		frappe.db.commit()
		raise frappe.AuthenticationError

	def run_trigger(self, event="on_login"):
		for method in frappe.get_hooks().get(event, []):
			frappe.call(frappe.get_attr(method), login_manager=self)

	def validate_hour(self):
		"""check if user is logging in during restricted hours"""
		login_before = cint(frappe.db.get_value("User", self.user, "login_before", ignore=True))
		login_after = cint(frappe.db.get_value("User", self.user, "login_after", ignore=True))

		if not (login_before or login_after):
			return

		from frappe.utils import now_datetime

		current_hour = int(now_datetime().strftime("%H"))

		if login_before and current_hour >= login_before:
			frappe.throw(_("Login not allowed at this time"), frappe.AuthenticationError)

		if login_after and current_hour < login_after:
			frappe.throw(_("Login not allowed at this time"), frappe.AuthenticationError)

	def login_as_guest(self):
		"""login as guest"""
		self.login_as("Guest")

	def login_as(self, user: str, session_end: str | None = None, audit_user: str | None = None):
		self.user = user
		self.post_login(session_end, audit_user)

	def impersonate(self, user):
		current_user = frappe.session.user
		session_data = frappe.local.session_obj.data.data
		self.login_as(user, session_end=session_data.session_end, audit_user=session_data.audit_user)
		# Flag this session as impersonated session, so other code can log this.
		frappe.local.session_obj.set_impersonated(current_user)

	def logout(self, arg="", user=None):
		if not user:
			user = frappe.session.user

		if user == frappe.session.user:
			self.run_trigger("on_logout")
			delete_session(frappe.session.sid, user=user, reason="User Manually Logged Out")
			self.clear_cookies()
			if frappe.request:
				self.login_as_guest()
		else:
			clear_sessions(user)

	def clear_cookies(self):
		clear_cookies()


class CookieManager:
	def __init__(self):
		self.cookies = {}
		self.to_delete = []

	def init_cookies(self):
		if not frappe.local.session.get("sid"):
			return

		if frappe.session.sid:
			self.set_cookie("sid", frappe.session.sid, max_age=get_expiry_in_seconds(), httponly=True)

	def set_cookie(
		self,
		key,
		value,
		expires=None,
		secure=False,
		httponly=False,
		samesite="Lax",
		max_age=None,
		deduplicate=False,
		path="/",
	):
		request = getattr(frappe.local, "request", None)
		if not secure and request is not None:
			secure = request.scheme == "https"
		if (
			deduplicate
			and not (expires or max_age)
			and request is not None
			and unquote(request.cookies.get(key, "")) == value
		):
			return

		self.cookies[key] = {
			"value": value,
			"expires": expires,
			"secure": secure,
			"httponly": httponly,
			"samesite": samesite,
			"max_age": max_age,
			"path": path,
		}

	def delete_cookie(self, to_delete):
		if not isinstance(to_delete, list | tuple):
			to_delete = [to_delete]

		self.to_delete.extend(to_delete)

	def flush_cookies(self, response: Response):
		for key, opts in self.cookies.items():
			response.set_cookie(
				key,
				quote((opts.get("value") or "").encode("utf-8")),
				expires=opts.get("expires"),
				secure=opts.get("secure"),
				httponly=opts.get("httponly"),
				samesite=opts.get("samesite"),
				max_age=opts.get("max_age"),
				path=opts.get("path"),
			)

		# expires yesterday!
		expires = datetime.datetime.now() + datetime.timedelta(days=-1)
		for key in set(self.to_delete):
			response.set_cookie(key, "", expires=expires)


@frappe.whitelist(methods=["GET", "POST"], allow_website_user=True)
def get_logged_user():
	return frappe.session.user


def clear_cookies():
	if hasattr(frappe.local, "session"):
		frappe.session.sid = ""
	frappe.local.cookie_manager.delete_cookie(
		["full_name", "user_id", "sid", "user_image", "user_lang", "system_user"]
	)


def validate_ip_address(user):
	"""
	Method to check if the user has IP restrictions enabled, and if so is the IP address they are
	connecting from inside one of the allowlisted networks.

	Certain methods called from our socketio backend need direct access, and so the IP is not
	checked for those
	"""
	if not is_ip_allowed(user):
		frappe.throw(
			_("Access not allowed from this IP Address") + f": {frappe.local.request_ip}",
			frappe.AuthenticationError,
		)


def is_ip_allowed(user) -> bool:
	request = getattr(frappe.local, "request", None)
	if request is not None and request.path.startswith("/api/method/frappe.realtime."):
		return True

	try:
		user_info = frappe.get_cached_doc("User", user)
	except frappe.DoesNotExistError:
		return True

	if not user_info.get_restricted_ip_list():
		return True

	check_request_ip()
	if user_info.is_ip_in_restricted_networks(frappe.local.request_ip):
		return True

	# check if bypass restrict ip is enabled for all users
	bypass_restrict_ip_check = frappe.get_system_settings("bypass_restrict_ip_check_if_2fa_enabled")

	# check if two factor auth is enabled
	if frappe.get_system_settings("enable_two_factor_auth") and not bypass_restrict_ip_check:
		# check if bypass restrict ip is enabled for login user
		bypass_restrict_ip_check = user_info.bypass_restrict_ip_check_if_2fa_enabled

	return bool(bypass_restrict_ip_check)


def get_login_attempt_tracker(key: str, raise_locked_exception: bool = True, unknown_user: bool = False):
	"""Get login attempt tracker instance.

	:param user_name: Name of the loggedin user
	:param raise_locked_exception: If set, raises an exception incase of user not allowed to login
	:param unknown_user: Key is a login name that matches no user, track it with expiring cache keys
	"""
	sys_settings = frappe.get_doc("System Settings")
	track_login_attempts = sys_settings.allow_consecutive_login_attempts > 0
	tracker_kwargs = {}

	if track_login_attempts:
		tracker_kwargs["lock_interval"] = sys_settings.allow_login_after_fail
		tracker_kwargs["max_consecutive_login_attempts"] = sys_settings.allow_consecutive_login_attempts

	tracker_class = UnknownUserLoginAttemptTracker if unknown_user else LoginAttemptTracker
	tracker = tracker_class(key, **tracker_kwargs)

	if raise_locked_exception and track_login_attempts and not tracker.is_user_allowed():
		frappe.throw(
			_("Too many failed login attempts. Please try again after {0} seconds").format(
				sys_settings.allow_login_after_fail
			),
			frappe.SecurityException,
		)
	return tracker


# One script so a counter can never exist without an expiry, which would lock a user out for good.
COUNT_FAILURE_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


class LoginAttemptTracker:
	"""Track login attemts of a user.

	Lock the account for s number of seconds if there have been n consecutive unsuccessful attempts to log in.
	"""

	def __init__(
		self,
		key: str,
		max_consecutive_login_attempts: int = 3,
		lock_interval: int = 5 * 60,
		*,
		user_name: str | None = None,
	):
		"""Initialize the tracker.

		:param user_name: Name of the loggedin user
		:param max_consecutive_login_attempts: Maximum allowed consecutive failed login attempts
		:param lock_interval: Locking interval incase of maximum failed attempts
		"""
		if user_name:
			from frappe.deprecation_dumpster import deprecation_warning

			deprecation_warning("unknown", "v17", "`username` parameter is deprecated, use `key` instead.")
		self.key = key or user_name
		self.lock_interval = datetime.timedelta(seconds=lock_interval)
		self.max_failed_logins = max_consecutive_login_attempts

	@property
	def cache_key(self):
		return frappe.cache.make_key(f"login_failed:{self.key}")

	@property
	def login_failed_count(self) -> int:
		"""Consecutive failures since the first one within the current lock interval."""
		with suppress(redis.exceptions.ConnectionError):
			return cint(frappe.cache.get(self.cache_key))  # nosemgrep: frappe-cache-breaks-multitenancy
		return 0

	def add_failure_attempt(self):
		"""Count a failure. The key expires `lock_interval` after the first failure, starting a new count."""
		window = max(1, int(self.lock_interval.total_seconds()))
		with suppress(redis.exceptions.ConnectionError):
			frappe.cache.eval(COUNT_FAILURE_SCRIPT, 1, self.cache_key, window)

	def add_success_attempt(self):
		"""Reset login failures."""
		with suppress(redis.exceptions.ConnectionError):
			frappe.cache.delete(self.cache_key)

	def is_user_allowed(self) -> bool:
		"""Is user allowed to login

		User is not allowed to login if login failures are greater than threshold within in lock interval from first login failure.
		"""
		return self.login_failed_count <= self.max_failed_logins


def validate_auth():
	"""
	Authenticate and sets user for the request.
	"""
	authorization_header = frappe.get_request_header("Authorization", "").split(" ")
	user_before_auth = frappe.session.user
	oauth_client_auth = _is_oauth_client_auth(authorization_header)

	if user_before_auth not in ("", "Guest"):
		resumed = frappe.local.login_manager.resume
		add_data_to_monitor(auth_method="session" if resumed else "login")

	if len(authorization_header) == 2:
		validate_oauth(authorization_header)
		if not oauth_client_auth:
			validate_auth_via_api_keys(authorization_header)

	validate_auth_via_hooks()

	# If login via bearer, basic or keypair didn't work then authentication failed and we
	# should terminate here.
	if len(authorization_header) == 2 and not oauth_client_auth and frappe.session.user in ("", "Guest"):
		raise frappe.AuthenticationError

	# `restrict_ip` is enforced for interactive logins in `LoginManager.post_login` and for
	# cookie-based requests in `Session.resume`. A request authenticated here takes neither
	# path, so the allowlist has to be enforced explicitly - without this, API keys, tokens
	# and bearer tokens bypass the user's IP restrictions entirely.
	if frappe.session.user != user_before_auth and frappe.session.user not in ("", "Guest"):
		validate_ip_address(frappe.session.user)
		set_agent_from_header()


def _is_oauth_client_auth(authorization_header) -> bool:
	"""True if the request carries OAuth client credentials, which OAuthLib authenticates itself.

	Matched on the resolved method name so that every route form is covered: `/api/method/<m>`,
	`/api/v1/method/<m>`, `/api/v2/method/<m>`, each with an optional trailing slash.
	A false positive only leaves the session as Guest, never grants access.
	"""
	from frappe.integrations.oauth2 import ENDPOINTS

	if len(authorization_header) != 2 or authorization_header[0].lower() != "basic":
		return False

	client_auth_methods = {
		ENDPOINTS["token_endpoint"].rpartition("/")[2],
		ENDPOINTS["revocation_endpoint"].rpartition("/")[2],
		ENDPOINTS["introspection_endpoint"].rpartition("/")[2],
	}
	return frappe.request.path.removesuffix("/").rpartition("/")[2] in client_auth_methods


def validate_oauth(authorization_header):
	"""
	Authenticate request using OAuth and set session user

	Args:
	        authorization_header (list of str): The 'Authorization' header containing the prefix and token
	"""

	from frappe.app import is_streaming_request
	from frappe.integrations.doctype.oauth_bearer_token.oauth_bearer_token import get_oauth_token_hash
	from frappe.integrations.oauth2 import get_oauth_server
	from frappe.oauth import get_url_delimiter

	if authorization_header[0].lower() != "bearer":
		return

	form_dict = frappe.local.form_dict
	token = authorization_header[1]
	req = frappe.request
	parsed_url = urlparse(req.url)
	access_token = {"access_token": token}
	uri = parsed_url.scheme + "://" + parsed_url.netloc + parsed_url.path + "?" + urlencode(access_token)
	http_method = req.method
	headers = req.headers
	# a streaming route's body has no size cap; only its handler reads it
	body = None if is_streaming_request(req) else req.get_data()
	if req.content_type and "multipart/form-data" in req.content_type:
		body = None

	try:
		token_hash = get_oauth_token_hash(token)
		token_filters = {"access_token": token_hash}
		token_details = frappe.db.get_value(
			"OAuth Bearer Token", token_filters, ("scopes", "user", "client"), as_dict=True
		)
		if not token_details:
			return
		required_scopes = token_details.scopes.split(get_url_delimiter())
		valid, _oauthlib_request = get_oauth_server().verify_request(
			uri, http_method, body, headers, required_scopes
		)
		if valid:
			user = token_details.user
			if not frappe.get_cached_value("User", user, "enabled"):
				frappe.throw(_("User is disabled"), frappe.AuthenticationError)
			frappe.set_user(user)
			frappe.session.data.oauth_client = token_details.client
			add_data_to_monitor(auth_method="oauth", oauth_client=token_details.client)
			frappe.local.form_dict = form_dict
	except AttributeError:
		pass


def validate_auth_via_api_keys(authorization_header):
	"""
	Authenticate request using API keys and set session user

	Args:
	        authorization_header (list of str): The 'Authorization' header containing the prefix and token
	"""

	try:
		auth_type, auth_token = authorization_header
		authorization_source = frappe.get_request_header("Frappe-Authorization-Source")
		if auth_type.lower() == "basic":
			api_key, api_secret = frappe.safe_decode(base64.b64decode(auth_token)).split(":")
			validate_api_key_secret(api_key, api_secret, authorization_source)
		elif auth_type.lower() == "token":
			api_key, api_secret = auth_token.split(":")
			validate_api_key_secret(api_key, api_secret, authorization_source)
	except binascii.Error:
		frappe.throw(
			_("Failed to decode token, please provide a valid base64-encoded token."),
			frappe.InvalidAuthorizationToken,
		)
	except (AttributeError, TypeError, ValueError):
		pass


def validate_api_key_secret(api_key, api_secret, frappe_authorization_source=None):
	"""frappe_authorization_source to provide api key and secret for a doctype apart from User"""
	if not api_key or not api_secret:
		reject_api_key_auth("missing API key or secret")

	doctype = frappe_authorization_source or "User"
	try:
		docname = frappe.db.get_value(
			doctype=doctype, filters={"api_key": api_key, "enabled": True}, fieldname=["name"]
		)
	except Exception:
		raise frappe.AuthenticationError

	if not docname:
		reject_api_key_auth("invalid API key")
	form_dict = frappe.local.form_dict
	if doctype == "User":
		is_valid_secret = check_api_secret(docname, api_secret)
	else:
		doc_secret = get_decrypted_password(doctype, docname, fieldname="api_secret", raise_exception=False)
		is_valid_secret = doc_secret and hmac.compare_digest(api_secret.encode(), doc_secret.encode())
	if is_valid_secret:
		if doctype == "User":
			user = frappe.db.get_value(doctype="User", filters={"api_key": api_key}, fieldname=["name"])
		else:
			user = frappe.db.get_value(doctype, docname, "user")
		if frappe.local.login_manager.user in ("", "Guest"):
			frappe.set_user(user)
			add_data_to_monitor(auth_method="api_key", api_key_suffix=api_key[-4:])
		frappe.local.form_dict = form_dict
	else:
		reject_api_key_auth("invalid API secret", user=docname if doctype == "User" else None)


def reject_api_key_auth(reason: str, user: str | None = None) -> NoReturn:
	"""Log a failed login and reject the request.

	At most one entry is written per user (or for unknown keys) each interval, so failed
	requests cannot grow the Activity Log without bound. Neither the key nor the secret that
	was sent is recorded.
	"""
	throttle_key = f"api_auth_failure_logged:{user or 'unknown'}"
	if not frappe.cache.get_value(throttle_key, expires=True):
		frappe.cache.set_value(throttle_key, 1, expires_in_sec=API_AUTH_FAILURE_LOG_INTERVAL)
		add_authentication_log(
			f"API key authentication failed: {reason}", user or _("Unknown User"), status="Failed"
		)

	raise frappe.AuthenticationError


def set_agent(
	name: str, via: str, reference_doctype: str | None = None, reference_name: str | None = None
) -> None:
	"""Record the LLM agent that acts for the current user, for attribution in Version.

	Call it after `frappe.set_user`, which clears it. It does nothing in a cookie session,
	because that session is saved and the agent would stay in it for later requests.
	"""
	session_obj = getattr(frappe.local, "session_obj", None)
	if session_obj and session_obj.sid != "Guest":
		return

	agent = frappe._dict(name=name[:AGENT_NAME_LENGTH], via=via)
	if reference_doctype and reference_name:
		agent.update(reference_doctype=reference_doctype, reference_name=reference_name)
	frappe.session.data.agent = agent


def set_agent_from_header() -> None:
	"""Read the agent that a token or OAuth client names in the `X-Frappe-Agent` header."""
	header = (frappe.get_request_header("X-Frappe-Agent") or "").strip()
	if not header:
		return
	client_name = get_oauth_client_name()
	name = f"{client_name} ({header})" if client_name and client_name != header else header
	set_agent(name, "API")


def get_oauth_client_name() -> str | None:
	"""The registered name of the OAuth client that made the current request."""
	if client := frappe.session.data.get("oauth_client"):
		return frappe.get_cached_value("OAuth Client", client, "app_name")


def validate_auth_via_hooks():
	for auth_hook in frappe.get_hooks("auth_hooks", []):
		user_before_hook = frappe.session.user
		frappe.get_attr(auth_hook)()
		if frappe.session.user != user_before_hook:
			add_data_to_monitor(auth_method="hook", auth_hook=auth_hook)


def check_request_ip():
	if frappe.local.request_ip is None:
		frappe.local.request_ip = "127.0.0.1"


class UnknownUserLoginAttemptTracker(LoginAttemptTracker):
	"""Track failed logins for names that match no user.

	The name is hashed and the counter expires with the lock interval, so arbitrary names cannot
	grow the cache without bound.
	"""

	def __init__(self, key: str, *args, **kwargs):
		digest = hashlib.sha256(key.strip().lower().encode()).hexdigest()
		super().__init__(digest, *args, **kwargs)

	@property
	def cache_key(self):
		return frappe.cache.make_key(f"login_failed_unknown:{self.key}")
