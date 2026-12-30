# Copyright (c) 2017, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import datetime
import inspect
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pyotp

import frappe
from frappe.auth import (
	CookieManager,
	HTTPRequest,
	LoginManager,
	get_login_attempt_tracker,
	validate_ip_address,
)
from frappe.tests.utils import FrappeTestCase, change_settings
from frappe.twofactor import (
	LOGIN_LINK_2FA_COOKIE,
	ExpiredLoginException,
	authenticate_for_2factor,
	claim_totp_code,
	clear_2fa_data,
	clear_default,
	confirm_otp_token,
	get_cached_user_pass,
	get_default,
	get_login_link_tmp_id,
	get_login_link_verification,
	get_otpsecret_for_,
	get_verification_obj,
	is_login_link_2fa,
	reset_otp_secret,
	set_default,
	should_run_2fa,
	start_2fa,
	two_factor_is_enabled_for_,
)
from frappe.utils import cint, set_request

from . import get_system_setting, update_system_settings


class TestTwoFactor(FrappeTestCase):
	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.default_allowed_login_attempts = get_system_setting("allow_consecutive_login_attempts")

	def setUp(self):
		self.http_requests = create_http_request()
		self.login_manager = frappe.local.login_manager
		self.user = self.login_manager.user
		clear_default(self.user + "_otplogin")
		update_system_settings({"allow_consecutive_login_attempts": 2})

	def tearDown(self):
		frappe.set_user(self.user)
		frappe.local.response["verification"] = None
		frappe.local.response["tmp_id"] = None
		disable_2fa()
		frappe.clear_cache(user=self.user)
		frappe.cache.delete_keys(f"2fa_used_totp:{self.user}:")
		update_system_settings({"allow_consecutive_login_attempts": self.default_allowed_login_attempts})

	def test_should_run_2fa(self):
		"""Should return true if enabled."""
		toggle_2fa_all_role(state=True)
		self.assertTrue(should_run_2fa(self.user))
		toggle_2fa_all_role(state=False)
		self.assertFalse(should_run_2fa(self.user))

	def test_setup_link_uses_site_address(self):
		from unittest.mock import patch

		from frappe.twofactor import get_link_for_qrcode
		from frappe.utils import get_url

		self.addCleanup(setattr, frappe.local, "request", frappe.local.request)
		set_request(base_url="https://other.example")
		for host in (None, "https://site.example.com:8443"):
			with patch.dict(frappe.local.conf, host_name=host, hostname=None):
				site = host or get_url(allow_header_override=False)
				link = get_link_for_qrcode(self.user, "otpauth://totp/test@example.com")
				self.assertTrue(link.startswith(f"{site}/qrcode?k="), link)

	def test_get_cached_user_pass(self):
		"""Cached data should not contain user and pass before 2fa."""
		user, pwd = get_cached_user_pass()
		self.assertTrue(all([not user, not pwd]))

	def test_authenticate_for_2factor(self):
		"""Verification obj and tmp_id should be set in frappe.local."""
		authenticate_for_2factor(self.user)
		verification_obj = frappe.local.response["verification"]
		tmp_id = frappe.local.response["tmp_id"]
		self.assertTrue(verification_obj)
		self.assertTrue(tmp_id)
		for k in ["_usr", "_pwd", "_otp_secret"]:
			self.assertTrue(frappe.cache.get_value(f"{tmp_id}{k}", expires=True), f"{k} not available")

	def test_two_factor_is_enabled(self):
		"""
		1. Should return true, if enabled and not bypass_2fa_for_retricted_ip_users
		2. Should return false, if not enabled
		3. Should return true, if enabled and not bypass_2fa_for_retricted_ip_users and ip in restrict_ip
		4. Should return true, if enabled and bypass_2fa_for_retricted_ip_users and not restrict_ip
		5. Should return false, if enabled and bypass_2fa_for_retricted_ip_users and ip in restrict_ip
		"""

		# Scenario 1
		enable_2fa()
		self.assertTrue(should_run_2fa(self.user))

		# Scenario 2
		disable_2fa()
		self.assertFalse(should_run_2fa(self.user))

		# Scenario 3
		enable_2fa()
		user = frappe.get_doc("User", self.user)
		user.restrict_ip = frappe.local.request_ip
		user.save()
		self.assertTrue(should_run_2fa(self.user))

		# Scenario 4
		user = frappe.get_doc("User", self.user)
		user.restrict_ip = ""
		user.save()
		enable_2fa(1)
		self.assertTrue(should_run_2fa(self.user))

		# Scenario 5
		user = frappe.get_doc("User", self.user)
		user.restrict_ip = frappe.local.request_ip
		user.save()
		enable_2fa(1)
		self.assertFalse(should_run_2fa(self.user))

	def test_two_factor_is_enabled_for_user(self):
		"""Should return true if enabled for user."""
		toggle_2fa_all_role(state=True)
		self.assertTrue(two_factor_is_enabled_for_(self.user))
		toggle_2fa_all_role(state=False)
		self.assertFalse(two_factor_is_enabled_for_(self.user))

	def test_get_otpsecret_for_user(self):
		"""OTP secret should be set for user."""
		self.assertTrue(get_otpsecret_for_(self.user))
		self.assertTrue(get_default(self.user + "_otpsecret"))

	def test_reset_otp_secret_logs_out_sessions(self):
		sessions = frappe.qb.DocType("Sessions")
		frappe.qb.into(sessions).columns(sessions.user, sessions.sid).insert(self.user, "otp-reset-sid").run()

		with (
			change_settings("System Settings", {"logout_on_password_reset": 1}),
			self.set_user(self.user),
		):
			reset_otp_secret(self.user)

		self.assertFalse(
			frappe.qb.from_(sessions).select(sessions.sid).where(sessions.sid == "otp-reset-sid").run()
		)

	def test_code_step_finishes_only_for_its_user(self):
		authenticate_for_2factor(self.user)
		tmp_id = frappe.local.response["tmp_id"]
		frappe.cache.set_value(tmp_id + "_usr", "other@example.com", expires_in_sec=60)
		tracker = get_login_attempt_tracker(self.user)
		self.addCleanup(tracker.add_success_attempt)
		with patch("pyotp.TOTP.verify", return_value=False) as verify:
			with self.assertRaises(frappe.AuthenticationError):
				confirm_otp_token(self.login_manager, otp="wrong-code", tmp_id=tmp_id)
			verify.assert_not_called()
		self.assertEqual(tracker.login_failed_count, 1)

	def test_confirm_otp_token(self):
		"""Ensure otp is confirmed"""
		frappe.flags.otp_expiry = 2
		authenticate_for_2factor(self.user)
		tmp_id = frappe.local.response["tmp_id"]
		otp = "wrongotp"
		with self.assertRaises(frappe.AuthenticationError):
			confirm_otp_token(self.login_manager, otp=otp, tmp_id=tmp_id)
		with self.freeze_time(datetime.datetime.now()):
			otp = get_otp(self.user)
			self.assertTrue(confirm_otp_token(self.login_manager, otp=otp, tmp_id=tmp_id))
			with self.assertRaises(ExpiredLoginException):
				confirm_otp_token(self.login_manager, otp=otp, tmp_id=tmp_id)

		authenticate_for_2factor(self.user)
		tmp_id = frappe.local.response["tmp_id"]
		frappe.flags.otp_expiry = None
		if frappe.flags.tests_verbose:
			print("Sleeping for 2 secs to confirm token expires..")
		time.sleep(2)
		with self.assertRaises(ExpiredLoginException):
			confirm_otp_token(self.login_manager, otp=get_otp(self.user), tmp_id=tmp_id)

	def test_otp_app_code_logs_in_once(self):
		set_default(self.user + "_otplogin", 1)
		first_tmp_id, second_tmp_id = start_2fa(self.user)[0], start_2fa(self.user)[0]
		now = datetime.datetime.now()
		with self.freeze_time(now):
			otp = get_otp(self.user)
			self.assertTrue(confirm_otp_token(self.login_manager, otp=otp, tmp_id=first_tmp_id))
			with self.assertRaises(frappe.AuthenticationError):
				confirm_otp_token(self.login_manager, otp=otp, tmp_id=second_tmp_id)
			self.assertIn("This code was used already", frappe.local.response["message"])
		with self.freeze_time(now + datetime.timedelta(seconds=30)):
			self.assertTrue(
				confirm_otp_token(self.login_manager, otp=get_otp(self.user), tmp_id=second_tmp_id)
			)

	def test_used_code_stays_used_after_cache_clear(self):
		self.assertTrue(claim_totp_code(self.user, "123456"))
		frappe.clear_cache()
		self.assertFalse(claim_totp_code(self.user, "123456"))

	def enable_2fa(self, otp_app_ready=True):
		toggle_2fa_all_role(state=True)
		self.addCleanup(toggle_2fa_all_role, state=False)
		self.addCleanup(frappe.set_user, frappe.session.user)
		if otp_app_ready:
			set_default(self.user + "_otplogin", 1)
		frappe.set_user("Guest")

	def open_login_link(self):
		"""Open a login link for `self.user`. Return the `tmp_id` in its cookie, if it set one."""
		from frappe.www.login import _generate_temporary_login_link, login_via_key

		link = _generate_temporary_login_link(self.user, 10)
		key = parse_qs(urlparse(link).query)["key"][0]
		set_request(method="GET", path="/api/method/frappe.www.login.login_via_key")
		frappe.local.cookie_manager = CookieManager()
		frappe.local.flags.commit = False
		with (
			patch.object(LoginManager, "login_as") as self.login_as,
			patch("frappe.www.login.redirect_post_login"),
		):
			inspect.unwrap(login_via_key)(key)
		return frappe.local.cookie_manager.cookies.get(LOGIN_LINK_2FA_COOKIE, {}).get("value")

	def set_login_link_request(self, tmp_id, form):
		cookie = {"Cookie": f"{LOGIN_LINK_2FA_COOKIE}={tmp_id}"}
		set_request(method="POST", path="/api/method/login", headers=cookie)
		frappe.form_dict.clear()
		frappe.form_dict.update(form)

	def submit_code(self, tmp_id, otp=None):
		self.set_login_link_request(tmp_id, {"cmd": "login", "otp": otp})
		frappe.local.cookie_manager = CookieManager()
		LoginManager()
		return frappe.session.user

	def test_login_link_logs_in_when_2fa_code_goes_to_email(self):
		self.enable_2fa()
		with change_settings("System Settings", two_factor_method="Email"):
			self.assertIsNone(self.open_login_link())
		self.login_as.assert_called_once_with(self.user)

	def test_login_link_asks_for_2fa_code(self):
		self.enable_2fa()
		tmp_id = self.open_login_link()
		self.login_as.assert_not_called()
		self.assertEqual(frappe.local.response["location"], "/login")
		cookie = frappe.local.cookie_manager.cookies[LOGIN_LINK_2FA_COOKIE]
		self.assertTrue(cookie["httponly"])
		self.assertEqual(get_login_link_verification(tmp_id)["method"], "OTP App")

		self.assertEqual(self.submit_code(tmp_id), "Guest")
		with self.assertRaises(frappe.AuthenticationError):
			self.submit_code(tmp_id, otp="wrong-code")
		with self.freeze_time(datetime.datetime.now()):
			self.assertEqual(self.submit_code(tmp_id, otp=get_otp(self.user)), self.user)
			self.assertIn(LOGIN_LINK_2FA_COOKIE, frappe.local.cookie_manager.to_delete)
			frappe.set_user("Guest")
			with self.assertRaises(frappe.AuthenticationError):
				self.submit_code(tmp_id, otp=get_otp(self.user))
		self.assertIsNone(get_login_link_verification(tmp_id))

	def test_login_link_without_its_user_is_expired(self):
		self.enable_2fa()
		tmp_id = self.open_login_link()
		frappe.cache.delete_value(tmp_id + "_usr")
		with self.assertRaises(frappe.AuthenticationError):
			self.submit_code(tmp_id, otp="wrong-code")
		self.assertIsNone(get_login_link_verification(tmp_id))

	def test_login_link_step_finishes_only_for_its_user(self):
		self.enable_2fa()
		tmp_id = self.open_login_link()
		self.addCleanup(clear_2fa_data, tmp_id)
		frappe.cache.set_value(tmp_id + "_usr", "other@example.com", expires_in_sec=60)
		self.addCleanup(get_login_attempt_tracker(self.user).add_success_attempt)
		with patch("pyotp.TOTP.verify", return_value=False) as verify:
			with self.assertRaises(frappe.AuthenticationError):
				confirm_otp_token(self.login_manager, otp="wrong-code", tmp_id=tmp_id)
			verify.assert_not_called()

	def test_login_link_sets_up_otp_app(self):
		self.enable_2fa(otp_app_ready=False)
		tmp_id = self.open_login_link()
		self.assertTrue(
			frappe.local.flags.commit, "GET request must keep the OTP secret and the QR code email"
		)
		self.assertEqual(get_login_link_verification(tmp_id)["method"], "Email")
		with self.freeze_time(datetime.datetime.now()):
			self.assertEqual(self.submit_code(tmp_id, otp=get_otp(self.user)), self.user)
		self.assertTrue(get_default(self.user + "_otplogin"))

	def test_expired_login_link_says_so(self):
		self.enable_2fa()
		tmp_id = self.open_login_link()
		# The cookie must outlive the cached step, or a late code takes the password path.
		self.assertIsNone(frappe.local.cookie_manager.cookies[LOGIN_LINK_2FA_COOKIE]["max_age"])
		clear_2fa_data(tmp_id)
		with self.freeze_time(datetime.datetime.now()), self.assertRaises(frappe.AuthenticationError):
			self.submit_code(tmp_id, otp=get_otp(self.user))
		self.assertIn("This login link has expired", str(frappe.local.message_log))

	def test_login_link_without_2fa_left_logs_in_once(self):
		self.enable_2fa()
		tmp_id = self.open_login_link()
		toggle_2fa_all_role(state=False)
		self.assertEqual(self.submit_code(tmp_id), self.user)
		frappe.set_user("Guest")
		with self.assertRaises(frappe.AuthenticationError):
			self.submit_code(tmp_id)

	def test_password_login_never_takes_login_link_path(self):
		self.enable_2fa()
		tmp_id = self.open_login_link()
		for form in ({"usr": self.user}, {"tmp_id": "password-flow-id"}, {}):
			self.set_login_link_request(tmp_id, form)
			self.assertEqual(get_login_link_tmp_id(), None if form else tmp_id)

		authenticate_for_2factor(self.user)
		self.assertFalse(is_login_link_2fa(frappe.local.response["tmp_id"]))

	def test_login_link_code_is_refused_for_disabled_user(self):
		self.enable_2fa()
		tmp_id = self.open_login_link()
		frappe.db.set_value("User", self.user, "enabled", 0)
		self.addCleanup(frappe.db.set_value, "User", self.user, "enabled", 1)
		with self.freeze_time(datetime.datetime.now()), self.assertRaises(frappe.AuthenticationError):
			self.submit_code(tmp_id, otp=get_otp(self.user))

	def test_login_link_sends_no_code_to_locked_user(self):
		self.enable_2fa()
		tracker = get_login_attempt_tracker(self.user)
		self.addCleanup(tracker.add_success_attempt)
		for _ in range(3):
			tracker.add_failure_attempt()
		with patch("frappe.twofactor.start_2fa") as start_2fa:
			self.assertIsNone(self.open_login_link())
		self.login_as.assert_not_called()
		start_2fa.assert_not_called()
		self.assertEqual(frappe.local.response["http_status_code"], 429)

	def test_get_verification_obj(self):
		"""Confirm verification object is returned."""
		otp_secret = get_otpsecret_for_(self.user)
		token = int(pyotp.TOTP(otp_secret).now())
		self.assertTrue(get_verification_obj(self.user, token, otp_secret))

	def test_render_string_template(self):
		"""String template renders as expected with variables."""
		args = {"issuer_name": "Frappe Technologies"}
		_str = "Verification Code from {{issuer_name}}"
		_str = frappe.render_template(_str, args)
		self.assertEqual(_str, "Verification Code from Frappe Technologies")

	def test_bypass_restict_ip(self):
		"""
		1. Raise error if user not login from one of the restrict_ip, Bypass restrict ip check disabled by default
		2. Bypass restrict ip check enabled in System Settings
		3. Bypass restrict ip check enabled for User
		"""

		# 1
		user = frappe.get_doc("User", self.user)
		user.restrict_ip = "192.168.255.254"  # Dummy IP
		user.bypass_restrict_ip_check_if_2fa_enabled = 0
		user.save()
		enable_2fa(bypass_restrict_ip_check=0)
		with self.assertRaises(frappe.AuthenticationError):
			validate_ip_address(self.user)

		# 2
		enable_2fa(bypass_restrict_ip_check=1)
		self.assertIsNone(validate_ip_address(self.user))

		# 3
		user = frappe.get_doc("User", self.user)
		user.bypass_restrict_ip_check_if_2fa_enabled = 1
		user.save()
		enable_2fa()
		self.assertIsNone(validate_ip_address(self.user))

	def test_otp_attempt_tracker(self):
		"""Check that OTP login attempts are tracked."""
		authenticate_for_2factor(self.user)
		tmp_id = frappe.local.response["tmp_id"]
		otp = "wrongotp"
		with self.assertRaises(frappe.AuthenticationError):
			confirm_otp_token(self.login_manager, otp=otp, tmp_id=tmp_id)

		with self.assertRaises(frappe.AuthenticationError):
			confirm_otp_token(self.login_manager, otp=otp, tmp_id=tmp_id)

		# REMOVE ME: current logic allows allow_consecutive_login_attempts+1 attempts
		# before raising security exception, remove below line when that is fixed.
		with self.assertRaises(frappe.AuthenticationError):
			confirm_otp_token(self.login_manager, otp=otp, tmp_id=tmp_id)

		with self.assertRaises(frappe.SecurityException):
			confirm_otp_token(self.login_manager, otp=otp, tmp_id=tmp_id)

		# Remove tracking cache so that user can try loging in again
		tracker = get_login_attempt_tracker(self.user, raise_locked_exception=False)
		tracker.add_success_attempt()

		otp = get_otp(self.user)
		self.assertTrue(confirm_otp_token(self.login_manager, otp=otp, tmp_id=tmp_id))


def create_http_request():
	"""Get http request object."""
	set_request(method="POST", path="login")
	enable_2fa()
	user = frappe.session.user
	credentials = {"usr": "test@example.com", "pwd": "Eastern_43A1W", "cmd": "login"}
	frappe.form_dict.update(credentials)
	http_request = HTTPRequest()
	frappe.set_user(user)
	frappe.form_dict.update(credentials)
	return http_request


def enable_2fa(bypass_two_factor_auth=0, bypass_restrict_ip_check=0):
	"""Enable Two factor in system settings."""
	system_settings = frappe.get_doc("System Settings")
	system_settings.enable_two_factor_auth = 1
	system_settings.bypass_2fa_for_retricted_ip_users = cint(bypass_two_factor_auth)
	system_settings.bypass_restrict_ip_check_if_2fa_enabled = cint(bypass_restrict_ip_check)
	system_settings.two_factor_method = "OTP App"
	system_settings.flags.ignore_mandatory = True
	system_settings.save(ignore_permissions=True)
	frappe.db.commit()


def disable_2fa():
	system_settings = frappe.get_doc("System Settings")
	system_settings.enable_two_factor_auth = 0
	system_settings.flags.ignore_mandatory = True
	system_settings.save(ignore_permissions=True)
	frappe.db.commit()


def toggle_2fa_all_role(state=None):
	"""Enable or disable 2fa for 'all' role on the system."""
	all_role = frappe.get_doc("Role", "All")
	state = state if state is not None else False
	if not isinstance(state, bool):
		return

	all_role.two_factor_auth = cint(state)
	all_role.save(ignore_permissions=True)
	frappe.db.commit()


def get_otp(user):
	otp_secret = get_otpsecret_for_(user)
	otp = pyotp.TOTP(otp_secret)
	return otp.now()
