# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import datetime
import inspect
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pyotp
import requests
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

import frappe
from frappe.auth import LoginAttemptTracker, validate_api_key_secret, validate_auth
from frappe.core.doctype.user.user import generate_keys
from frappe.frappeclient import AuthError, FrappeClient
from frappe.sessions import Session, get_expired_sessions, get_expiry_in_seconds, get_sessions_to_clear
from frappe.tests.test_api import FrappeAPITestCase
from frappe.tests.utils import FrappeTestCase, change_settings
from frappe.twofactor import clear_default, get_otpsecret_for_, set_default
from frappe.utils import add_days, get_datetime, get_site_url, get_test_client, getdate, now, today
from frappe.utils.data import add_to_date
from frappe.www.login import _generate_temporary_login_link, _send_login_link, send_login_link


def add_user(email, password, username=None, mobile_no=None):
	first_name = email.split("@", 1)[0]
	user = frappe.get_doc(
		dict(doctype="User", email=email, first_name=first_name, username=username, mobile_no=mobile_no)
	).insert()
	user.new_password = password
	user.simultaneous_sessions = 1
	user.add_roles("System Manager")
	frappe.db.commit()


class TestAuth(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.HOST_NAME = frappe.get_site_config().host_name or get_site_url(frappe.local.site)
		cls.test_user_email = "test_auth@test.com"
		cls.test_user_name = "test_auth_user"
		cls.test_user_mobile = "+911234567890"
		cls.test_user_password = "pwd_012"

		cls.tearDownClass()
		add_user(
			email=cls.test_user_email,
			password=cls.test_user_password,
			username=cls.test_user_name,
			mobile_no=cls.test_user_mobile,
		)

	@classmethod
	def tearDownClass(cls):
		frappe.db.rollback()
		frappe.delete_doc("User", cls.test_user_email, force=True)
		frappe.local.request_ip = None
		frappe.form_dict.email = None
		frappe.local.response["http_status_code"] = None
		frappe.db.commit()

	def set_system_settings(self, k, v):
		frappe.db.set_single_value("System Settings", k, v)
		frappe.clear_cache()
		frappe.db.commit()

	def test_login_rejects_a_user_name_that_is_not_text(self):
		from frappe.auth import LoginManager

		self.addCleanup(frappe.form_dict.clear)
		self.addCleanup(setattr, frappe.local, "response", frappe.local.response)
		frappe.local.response = frappe._dict()
		frappe.form_dict.update({"usr": ["like", "%"], "pwd": "wrong_pwd_012"})
		with self.assertRaises(frappe.AuthenticationError):
			LoginManager.__new__(LoginManager).authenticate()
		self.assertEqual(frappe.local.response.get("message"), "Invalid login credentials")

	def test_allow_login_using_mobile(self):
		self.set_system_settings("allow_login_using_mobile_number", 1)
		self.set_system_settings("allow_login_using_user_name", 0)

		# Login by both email and mobile should work
		FrappeClient(self.HOST_NAME, self.test_user_mobile, self.test_user_password)
		FrappeClient(self.HOST_NAME, self.test_user_email, self.test_user_password)

		# login by username should fail
		with self.assertRaises(AuthError):
			FrappeClient(self.HOST_NAME, self.test_user_name, self.test_user_password)

	def test_allow_login_using_only_email(self):
		self.set_system_settings("allow_login_using_mobile_number", 0)
		self.set_system_settings("allow_login_using_user_name", 0)

		# Login by mobile number should fail
		with self.assertRaises(AuthError):
			FrappeClient(self.HOST_NAME, self.test_user_mobile, self.test_user_password)

		# login by username should fail
		with self.assertRaises(AuthError):
			FrappeClient(self.HOST_NAME, self.test_user_name, self.test_user_password)

		# Login by email should work
		FrappeClient(self.HOST_NAME, self.test_user_email, self.test_user_password)

	def test_allow_login_using_username(self):
		self.set_system_settings("allow_login_using_mobile_number", 0)
		self.set_system_settings("allow_login_using_user_name", 1)

		# Mobile login should fail
		with self.assertRaises(AuthError):
			FrappeClient(self.HOST_NAME, self.test_user_mobile, self.test_user_password)

		# Both email and username logins should work
		FrappeClient(self.HOST_NAME, self.test_user_email, self.test_user_password)
		FrappeClient(self.HOST_NAME, self.test_user_name, self.test_user_password)

	def test_allow_login_using_username_and_mobile(self):
		self.set_system_settings("allow_login_using_mobile_number", 1)
		self.set_system_settings("allow_login_using_user_name", 1)

		# Both email and username and mobile logins should work
		FrappeClient(self.HOST_NAME, self.test_user_mobile, self.test_user_password)
		FrappeClient(self.HOST_NAME, self.test_user_email, self.test_user_password)
		FrappeClient(self.HOST_NAME, self.test_user_name, self.test_user_password)

	def test_deny_multiple_login(self):
		self.set_system_settings("deny_multiple_sessions", 1)
		self.addCleanup(self.set_system_settings, "deny_multiple_sessions", 0)

		first_login = FrappeClient(self.HOST_NAME, self.test_user_email, self.test_user_password)
		first_login.get_list("ToDo")

		second_login = FrappeClient(self.HOST_NAME, self.test_user_email, self.test_user_password)
		second_login.get_list("ToDo")
		with self.assertRaises(Exception):
			first_login.get_list("ToDo")

		third_login = FrappeClient(self.HOST_NAME, self.test_user_email, self.test_user_password)
		with self.assertRaises(Exception):
			first_login.get_list("ToDo")
		with self.assertRaises(Exception):
			second_login.get_list("ToDo")
		third_login.get_list("ToDo")

	def test_disable_user_pass_login(self):
		FrappeClient(self.HOST_NAME, self.test_user_email, self.test_user_password).get_list("ToDo")
		self.set_system_settings("disable_user_pass_login", 1)
		self.addCleanup(self.set_system_settings, "disable_user_pass_login", 0)

		with self.assertRaises(Exception):
			FrappeClient(self.HOST_NAME, self.test_user_email, self.test_user_password).get_list("ToDo")

	def test_login_with_email_link(self):
		user = self.test_user_email

		# Logs in
		res = requests.get(_generate_temporary_login_link(user, 10))
		self.assertEqual(res.status_code, 200)
		self.assertTrue(res.cookies.get("sid"))
		self.assertNotEqual(res.cookies.get("sid"), "Guest")

		# Random incorrect URL
		res = requests.get(_generate_temporary_login_link(user, 10) + "aa")
		self.assertEqual(res.cookies.get("sid"), "Guest")

		# POST doesn't work
		res = requests.post(_generate_temporary_login_link(user, 10))
		self.assertEqual(res.status_code, 403)

		# Rate limiting
		for _ in range(6):
			res = requests.get(_generate_temporary_login_link(user, 10))
			if res.status_code == 429:
				break
		else:
			self.fail("Rate limting not working")

	def test_login_link_is_sent_from_a_job(self):
		for email in (self.test_user_email, "no-such-user@example.com"):
			with (
				change_settings("System Settings", login_with_email_link=1),
				patch("frappe.enqueue") as enqueue,
				patch("frappe.sendmail") as sendmail,
			):
				inspect.unwrap(send_login_link)(email)

			enqueue.assert_called_once()
			self.assertEqual(enqueue.call_args.kwargs["lang"], frappe.local.lang)
			sendmail.assert_not_called()

	def test_login_link_job_uses_the_request_language(self):
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		sent_in = []
		with patch("frappe.sendmail", side_effect=lambda **kwargs: sent_in.append(frappe.local.lang)):
			_send_login_link(self.test_user_email, "de")

		self.assertEqual(sent_in, ["de"])

	def test_correct_cookie_expiry_set(self):
		import pytz

		client = FrappeClient(self.HOST_NAME, self.test_user_email, self.test_user_password)

		expiry_time = next(x for x in client.session.cookies if x.name == "sid").expires
		current_time = datetime.datetime.now(tz=pytz.UTC).timestamp()
		self.assertAlmostEqual(get_expiry_in_seconds(), expiry_time - current_time, delta=60 * 60)


class TestPasswordReset(FrappeAPITestCase):
	password = "Starting-password-42W"
	update_method = "/api/method/frappe.core.doctype.user.user.update_password"

	def setUp(self):
		super().setUp()
		self.TEST_CLIENT = get_test_client()
		self.user = f"password-reset-{frappe.generate_hash(length=10)}@example.com"
		enqueue = frappe.enqueue

		# Contact jobs from a request can outlive the test user.
		def enqueue_without_contact(method, *args, **kwargs):
			if method == "frappe.core.doctype.user.user.create_contact" and kwargs["user"].name == self.user:
				return
			return enqueue(method, *args, **kwargs)

		self.enterContext(patch("frappe.enqueue", enqueue_without_contact))
		self.sendmail = self.enterContext(patch("frappe.sendmail", return_value=True))
		self.all_role_2fa = frappe.db.get_value("Role", "All", "two_factor_auth")
		frappe.get_doc(
			doctype="User",
			email=self.user,
			first_name="Password Reset",
			new_password=self.password,
			send_welcome_email=0,
		).insert()
		self.addCleanup(self.cleanup_user)
		frappe.db.set_value("Role", "All", "two_factor_auth", 1)

	def cleanup_user(self):
		frappe.db.set_value("Role", "All", "two_factor_auth", self.all_role_2fa)
		clear_default(self.user + "_otpsecret")
		frappe.delete_doc("User", self.user, force=True)
		frappe.db.commit()

	def login_with_expired_password(self):
		previous = frappe.db.get_single_value("System Settings", "force_user_to_reset_password")
		self.addCleanup(
			frappe.db.set_single_value, "System Settings", "force_user_to_reset_password", previous
		)
		frappe.db.set_single_value("System Settings", "force_user_to_reset_password", 1)
		frappe.db.set_value("User", self.user, "last_password_reset_date", add_days(today(), -2))
		frappe.db.commit()
		self.sendmail.reset_mock()
		response = self.post("/api/method/login", {"usr": self.user, "pwd": self.password})
		self.assertEqual(response.status_code, 200)
		if tmp_id := response.json.get("tmp_id"):
			self.addCleanup(
				frappe.cache.delete_value,
				[tmp_id + suffix for suffix in ("_usr", "_pwd", "_otp_secret", "_token")],
			)
		return response.json

	@change_settings("System Settings", enable_two_factor_auth=0, commit=True)
	def test_forced_password_reset_emails_link(self):
		response = self.login_with_expired_password()
		self.assert_reset_link_emailed(response)

	def assert_reset_link_emailed(self, response):
		self.assertEqual(response["message"], "Password Reset")
		self.assertNotIn("redirect_to", response)
		self.sendmail.assert_called_once()
		mail = self.sendmail.call_args.kwargs
		self.assertEqual(mail["recipients"], self.user)
		self.assertIn("/update-password?key=", mail["args"]["link"])

	@change_settings("System Settings", enable_two_factor_auth=1, two_factor_method="Email", commit=True)
	def test_forced_password_reset_waits_for_2fa(self):
		response = self.login_with_expired_password()
		self.assertIn("tmp_id", response)
		self.assertEqual(response["verification"]["method"], "Email")
		self.assertNotEqual(response.get("message"), "Password Reset")
		self.assertNotIn("redirect_to", response)
		self.assertFalse(frappe.db.get_value("User", self.user, "reset_password_key"))

	@change_settings(
		"System Settings",
		enable_two_factor_auth=1,
		two_factor_method="OTP App",
		allow_consecutive_login_attempts=2,
		commit=True,
	)
	def test_forced_password_reset_emails_link_after_verification(self):
		self.enterContext(self.freeze_time(datetime.datetime.now()))
		secret = get_otpsecret_for_(self.user)
		set_default(self.user + "_otplogin", 1)
		self.addCleanup(clear_default, self.user + "_otplogin")
		tmp_id = self.login_with_expired_password()["tmp_id"]

		response = self.post("/api/method/login", {"tmp_id": tmp_id, "otp": "wrong-code"})
		self.assertEqual(response.status_code, 401)
		self.sendmail.assert_not_called()

		response = self.post("/api/method/login", {"tmp_id": tmp_id, "otp": pyotp.TOTP(secret).now()})
		self.assertEqual(response.status_code, 200)
		self.assertFalse(get_sessions_to_clear(self.user, force=True))
		self.assertNotIn("/update-password", response.get_data(as_text=True))
		self.assert_reset_link_emailed(response.json)

	def reset_password(self):
		link = frappe.get_doc("User", self.user)._reset_password()
		key = parse_qs(urlparse(link).query)["key"][0]
		frappe.db.commit()
		response = self.post(
			self.update_method, {"key": key, "new_password": "Fresh-password-89Y", "logout_all_sessions": 1}
		)
		self.assertEqual(response.status_code, 200)
		return response.json["message"]

	@change_settings("System Settings", enable_two_factor_auth=1, two_factor_method="Email", commit=True)
	def test_password_reset_with_2fa_goes_to_login(self):
		self.assertEqual(self.reset_password(), "/login")
		self.assertEqual(self.TEST_CLIENT.get_cookie("sid").value, "Guest")
		self.assertFalse(frappe.db.get_value("User", self.user, "reset_password_key"))
		self.assertEqual(frappe.db.get_value("User", self.user, "last_password_reset_date"), getdate())

	@change_settings("System Settings", enable_two_factor_auth=0, commit=True)
	def test_password_reset_without_2fa_logs_in(self):
		self.reset_password()
		self.assertEqual(self.get("/api/method/frappe.auth.get_logged_user").json["message"], self.user)

	@change_settings("System Settings", enable_two_factor_auth=0, commit=True)
	def test_password_change_keeps_user_logged_in(self):
		login = self.post("/api/method/login", {"usr": self.user, "pwd": self.password})
		self.assertEqual(login.status_code, 200)
		with change_settings(
			"System Settings", enable_two_factor_auth=1, two_factor_method="Email", commit=True
		):
			response = self.post(
				self.update_method,
				{
					"old_password": self.password,
					"new_password": "Fresh-password-89Y",
					"logout_all_sessions": 1,
				},
			)
			self.assertEqual(response.status_code, 200)
			self.assertNotEqual(response.json["message"], "/login")
			self.assertEqual(self.get("/api/method/frappe.auth.get_logged_user").json["message"], self.user)


class TestRequestIP(FrappeTestCase):
	def tearDown(self):
		frappe.local.request = None

	def request_ip(self, peer, headers):
		environ = EnvironBuilder(headers=headers, environ_base={"REMOTE_ADDR": peer}).get_environ()
		frappe.local.request = Request(environ)
		with patch.object(frappe, "_dev_server", False):
			frappe.auth.HTTPRequest.__new__(frappe.auth.HTTPRequest).set_request_ip()
		return frappe.local.request_ip

	def test_request_ip_is_read_from_the_proxy_header(self):
		self.assertEqual(
			self.request_ip("127.0.0.1", {"X-Forwarded-For": "203.0.113.66, 198.51.100.1"}), "198.51.100.1"
		)

	def test_request_ip_proxy_header_from_a_public_peer_is_ignored(self):
		self.assertEqual(self.request_ip("203.0.113.9", {"X-Forwarded-For": "198.51.100.1"}), "203.0.113.9")

	def test_request_ip_remote_addr_header_is_ignored(self):
		self.assertEqual(self.request_ip("127.0.0.1", {"REMOTE_ADDR": "198.51.100.1"}), "127.0.0.1")


class TestAPIKeyAuthFailureLog(FrappeTestCase):
	"""Failed API key authentication is written to the Activity Log, a bounded number of times."""

	SUBJECT = "API key authentication failed%"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.user_email = "test_api_auth_failure@example.com"
		if not frappe.db.exists("User", cls.user_email):
			frappe.get_doc(doctype="User", email=cls.user_email, first_name="API Auth Failure").insert(
				ignore_permissions=True
			)
		cls.api_secret = generate_keys(cls.user_email)["api_secret"]
		cls.api_key = frappe.db.get_value("User", cls.user_email, "api_key")

	def setUp(self):
		self._request = getattr(frappe.local, "request", None)
		self._request_ip = getattr(frappe.local, "request_ip", None)
		self._login_manager = getattr(frappe.local, "login_manager", None)
		self.addCleanup(self._restore)
		self._reset()

	def _restore(self):
		frappe.local.request = self._request
		frappe.local.request_ip = self._request_ip
		frappe.local.login_manager = self._login_manager
		frappe.set_user("Administrator")
		self._reset()

	def _reset(self):
		frappe.db.delete("Activity Log", {"subject": ["like", self.SUBJECT]})
		frappe.db.commit()
		frappe.cache.delete_value(
			[f"api_auth_failure_logged:{self.user_email}", "api_auth_failure_logged:unknown"]
		)

	def _entries(self):
		return frappe.get_all(
			"Activity Log",
			filters={"subject": ["like", self.SUBJECT]},
			fields=["user", "status", "operation", "subject", "ip_address"],
		)

	def _request_with(self, api_key, api_secret, request_ip="10.0.0.1"):
		env = EnvironBuilder(headers={"Authorization": f"token {api_key}:{api_secret}"}).get_environ()
		frappe.local.request = Request(env)
		frappe.local.request_ip = request_ip
		frappe.local.login_manager = frappe._dict(user="Guest")
		frappe.set_user("Guest")

	def _fail_with(self, api_key, api_secret, **kwargs):
		self._request_with(api_key, api_secret, **kwargs)
		with self.assertRaises(frappe.AuthenticationError):
			validate_auth()

	def test_failed_api_key_auth_is_logged_without_the_credentials(self):
		self._fail_with(self.api_key, "not-the-secret")
		self._fail_with("unknown-key-123", "unknown-secret-456")

		entries = {entry.user: entry for entry in self._entries()}
		self.assertEqual(len(entries), 2)

		known = entries[self.user_email]
		self.assertEqual(known.status, "Failed")
		self.assertEqual(known.ip_address, "10.0.0.1")
		self.assertEqual(known.subject, "API key authentication failed: invalid API secret")

		unknown = next(entry for user, entry in entries.items() if user != self.user_email)
		self.assertEqual(unknown.subject, "API key authentication failed: invalid API key")
		for entry in entries.values():
			for sent in ("not-the-secret", "unknown-key-123", "unknown-secret-456", self.api_key):
				self.assertNotIn(sent, frappe.as_json(entry))

	def test_repeated_failures_are_logged_once_per_interval(self):
		for i in range(5):
			self._fail_with(self.api_key, "not-the-secret")
			self._fail_with(f"unknown-key-{i}", "x")

		self.assertEqual(len(self._entries()), 2)

	def test_failed_key_lookup_is_rejected_without_a_log_entry(self):
		self._request_with(self.api_key, "x")
		with self.assertRaises(frappe.AuthenticationError):
			validate_api_key_secret(self.api_key, "x", frappe_authorization_source="ToDo")

		self.assertEqual(self._entries(), [])


class TestLoginAttemptTracker(FrappeTestCase):
	def test_account_lock(self):
		"""Make sure that account locks after `n consecutive failures"""
		tracker = LoginAttemptTracker("tester", max_consecutive_login_attempts=3, lock_interval=60)
		# Clear the cache by setting attempt as success
		tracker.add_success_attempt()

		tracker.add_failure_attempt()
		self.assertTrue(tracker.is_user_allowed())

		tracker.add_failure_attempt()
		self.assertTrue(tracker.is_user_allowed())

		tracker.add_failure_attempt()
		self.assertTrue(tracker.is_user_allowed())

		tracker.add_failure_attempt()
		self.assertFalse(tracker.is_user_allowed())

	def test_account_unlock(self):
		"""Make sure that locked account gets unlocked after lock_interval of time."""
		lock_interval = 2  # In sec
		tracker = LoginAttemptTracker("tester", max_consecutive_login_attempts=1, lock_interval=lock_interval)
		# Clear the cache by setting attempt as success
		tracker.add_success_attempt()

		tracker.add_failure_attempt()
		self.assertTrue(tracker.is_user_allowed())

		tracker.add_failure_attempt()
		self.assertFalse(tracker.is_user_allowed())

		# Sleep for lock_interval of time, so that next request con unlock the user access.
		time.sleep(lock_interval)

		tracker.add_failure_attempt()
		self.assertTrue(tracker.is_user_allowed())


class TestSessionExpiry(FrappeAPITestCase):
	def test_session_expires(self):
		sid = self.sid  # triggers login for test case login
		s: Session = frappe.local.session_obj

		expiry_in = get_expiry_in_seconds()
		session_created = now()

		# Try with 1% increments of times, it should always work
		for step in range(0, 100, 1):
			seconds_elapsed = expiry_in * step / 100

			time_now = add_to_date(session_created, seconds=seconds_elapsed, as_string=True)
			with self.freeze_time(time_now):
				data = s.get_session_data_from_db()
				self.assertEqual(data.user, "Administrator")

		# 1% higher should immediately expire
		time_of_expiry = add_to_date(session_created, seconds=expiry_in * 1.01, as_string=True)
		with self.freeze_time(time_of_expiry):
			self.assertIn(sid, get_expired_sessions())
			self.assertFalse(s.get_session_data_from_db())


class TestIPRestrictionForAPIAuth(FrappeTestCase):
	"""Header-authenticated requests must honour the user's `restrict_ip` allowlist.

	`validate_ip_address` runs in `LoginManager.post_login` for interactive logins and in
	`Session.resume` for cookie-based requests. A request authenticated purely from an
	`Authorization` header takes neither path, so `validate_auth` has to enforce it.
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.user_email = "test_api_ip_restriction@test.com"
		if not frappe.db.exists("User", cls.user_email):
			frappe.get_doc(doctype="User", email=cls.user_email, first_name="API IP Restricted").insert(
				ignore_permissions=True
			)

		cls.api_secret = generate_keys(cls.user_email)["api_secret"]
		cls.api_key = frappe.db.get_value("User", cls.user_email, "api_key")
		frappe.db.commit()

	def setUp(self):
		self._request = getattr(frappe.local, "request", None)
		self._request_ip = getattr(frappe.local, "request_ip", None)
		self._login_manager = getattr(frappe.local, "login_manager", None)
		self.addCleanup(self._restore)

	def _restore(self):
		frappe.local.request = self._request
		frappe.local.request_ip = self._request_ip
		frappe.local.login_manager = self._login_manager
		frappe.set_user("Administrator")

	def _authenticated_request_from(self, request_ip):
		"""Simulate an unauthenticated request carrying an API key/secret token."""
		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request

		env = EnvironBuilder(
			headers={"Authorization": f"token {self.api_key}:{self.api_secret}"}
		).get_environ()
		frappe.local.request = Request(env)
		frappe.local.request_ip = request_ip
		frappe.local.login_manager = frappe._dict(user="Guest")
		frappe.set_user("Guest")

	def _set_restrict_ip(self, value):
		frappe.db.set_value("User", self.user_email, "restrict_ip", value)
		frappe.clear_cache(user=self.user_email)

	def test_api_auth_blocked_from_disallowed_ip(self):
		self._set_restrict_ip("192.168.255.254")
		self._authenticated_request_from("10.0.0.1")

		with self.assertRaises(frappe.AuthenticationError):
			validate_auth()

	def test_api_auth_allowed_from_allowed_ip(self):
		self._set_restrict_ip("10.0.0.1")
		self._authenticated_request_from("10.0.0.1")

		validate_auth()
		self.assertEqual(frappe.session.user, self.user_email)

	def test_api_auth_unaffected_without_ip_restriction(self):
		self._set_restrict_ip("")
		self._authenticated_request_from("10.0.0.1")

		validate_auth()
		self.assertEqual(frappe.session.user, self.user_email)

	def test_auth_hook_user_without_user_record(self):
		from unittest.mock import patch

		from werkzeug.test import EnvironBuilder
		from werkzeug.wrappers import Request

		frappe.local.request = Request(EnvironBuilder().get_environ())
		frappe.local.request_ip = "10.0.0.1"
		frappe.set_user("Guest")

		with patch(
			"frappe.auth.validate_auth_via_hooks",
			side_effect=lambda: frappe.set_user("no-such-user@example.com"),
		):
			validate_auth()

		self.assertEqual(frappe.session.user, "no-such-user@example.com")
