import datetime
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from urllib.parse import urlsplit

import pyotp

import frappe
from frappe.auth import get_login_attempt_tracker
from frappe.core.doctype.user.test_user import test_user
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.twofactor import clear_default, get_default, get_otpsecret_for_, reset_otp_secret, set_default
from frappe.utils import add_days, get_test_client, today
from frappe.utils.password import update_password


class TestTwoFactorLogin(IntegrationTestCase):
	"""HTTP requests use separate database connections, so fixtures and cleanup require commits."""

	user = "twofactor-login@example.com"
	password = "TwoFactor-login-43A1W"
	role = "_Test Two Factor Login"

	def setUp(self):
		super().setUp()
		self.enterContext(patch("frappe.sendmail", return_value=True))
		self.enterContext(self.freeze_time(datetime.datetime.now()))
		self.enterContext(
			self.change_settings(
				"System Settings",
				{
					"enable_two_factor_auth": 1,
					"two_factor_method": "OTP App",
					"allow_consecutive_login_attempts": 2,
					"allow_login_after_fail": 300,
				},
				commit=True,
			)
		)
		self.client = get_test_client(use_cookies=False)
		self.tmp_ids = []
		self.addCleanup(self.cleanup_login)
		frappe.get_doc(doctype="Role", role_name=self.role, two_factor_auth=1).insert()
		frappe.get_doc(
			doctype="User",
			email=self.user,
			first_name="Two Factor Login",
			username="twofactorlogin",
			mobile_no="+12025550143",
			new_password=self.password,
			send_welcome_email=0,
			roles=[{"role": self.role}],
		).insert()
		self.secret = get_otpsecret_for_(self.user)
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit

	def test_otp_app_enrollment(self):
		tmp_id = self.start_login()
		response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.TOTP(self.secret).now()})
		self.assert_logged_in(response)
		self.assertTrue(get_default(self.user + "_otplogin"))

	def test_concurrent_otp_app_setup(self):
		key = self.user + "_otpsecret"
		clear_default(key)
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		site = frappe.local.site
		both_ready = Barrier(2, timeout=15)
		sqlite = frappe.db.db_type == "sqlite"

		def read_default(name):
			value = get_default(name)
			if name == key and not sqlite:
				both_ready.wait()
			return value

		def login():
			# SQLite serializes POSTs before they can read the defaults.
			if sqlite:
				both_ready.wait()
			with get_test_client(use_cookies=False).post(
				"/api/method/login",
				headers={"X-Frappe-Site-Name": site},
				data={"usr": self.user, "pwd": self.password},
			) as response:
				self.assertEqual(response.status_code, 200)
				return response.json["tmp_id"]

		with patch("frappe.twofactor.get_default", read_default), ThreadPoolExecutor(2) as pool:
			requests = [pool.submit(login) for _ in range(2)]
			self.tmp_ids.extend(request.result() for request in requests)

		self.assertEqual(frappe.db.count("DefaultValue", {"parent": "__2fa", "defkey": key}), 1)
		secret = get_otpsecret_for_(self.user)
		for tmp_id in self.tmp_ids:
			self.assertEqual(frappe.cache.get_value(tmp_id + "_otp_secret", use_local_cache=False), secret)

	def test_enrolled_otp_app_with_stale_defaults(self):
		set_default(self.user + "_otplogin", 1)
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		# Another request cached the defaults from a snapshot taken before enrollment.
		frappe.client_cache.set_value("defaults::__2fa", frappe._dict())

		tmp_id = self.start_login(method="OTP App")
		response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.TOTP(self.secret).now()})
		self.assert_logged_in(response)
		self.assertEqual(get_otpsecret_for_(self.user), self.secret)

	def test_enrolled_otp_app_with_only_secret_cached(self):
		defaults = frappe.defaults.get_defaults_for("__2fa")
		set_default(self.user + "_otplogin", 1)
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		# Another request cached the secret before the setup flag was committed.
		frappe.client_cache.set_value("defaults::__2fa", defaults)

		tmp_id = self.start_login(method="OTP App")
		response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.TOTP(self.secret).now()})
		self.assert_logged_in(response)
		self.assertTrue(get_default(self.user + "_otplogin"))

	def test_reset_otp_app_with_stale_defaults(self):
		set_default(self.user + "_otplogin", 1)
		defaults = frappe.defaults.get_defaults_for("__2fa")
		with self.set_user(self.user), patch("frappe.twofactor.enqueue"):
			reset_otp_secret(self.user)
		frappe.db.commit()  # Make the reset visible to the login request.  # nosemgrep
		# Another request cached the defaults from a snapshot taken before the reset.
		frappe.client_cache.set_value("defaults::__2fa", defaults)

		self.start_login(method="Email")
		self.assertNotEqual(get_otpsecret_for_(self.user), self.secret)

	def test_enrolled_otp_app_login(self):
		set_default(self.user + "_otplogin", 1)
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		tmp_id = self.start_login(method="OTP App")
		response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.TOTP(self.secret).now()})
		self.assert_logged_in(response)

	def test_pending_login_runs_no_cmd(self):
		frappe.client_cache.delete_value("installed_app_modules")
		response = self.post_login(
			{"usr": self.user, "pwd": self.password, "cmd": "frappe.auth.get_logged_user"}
		)
		self.assertEqual(response.status_code, 200)
		self.assertIn("verification", response.json)
		self.assertNotIn("message", response.json)

	def test_login_with_cmd_in_the_body(self):
		set_default(self.user + "_otplogin", 1)
		frappe.db.set_value("User", self.user, "last_password_reset_date", add_days(today(), -2))
		with self.change_settings("System Settings", {"force_user_to_reset_password": 1}, commit=True):
			response = self.post_login({"cmd": "login", "usr": self.user, "pwd": self.password}, "/")
			self.assertEqual(response.json["verification"]["method"], "OTP App")

			otp = pyotp.TOTP(self.secret).now()
			response = self.post_login({"cmd": "login", "tmp_id": response.json["tmp_id"], "otp": otp}, "/")
			self.assertEqual(response.json["message"], "Password Reset")
			self.assertIn("sid=Guest;", response.headers.get("Set-Cookie", ""))

	def test_login_link_with_sms_when_password_login_is_disabled(self):
		from frappe.www.login import _generate_temporary_login_link

		settings = {"two_factor_method": "SMS", "disable_user_pass_login": 1, "login_with_email_link": 1}
		with (
			self.change_settings("System Settings", settings, commit=True),
			patch("frappe.twofactor.send_token_via_sms", return_value=True) as send_sms,
		):
			self.client = get_test_client()
			link = urlsplit(_generate_temporary_login_link(self.user, 10, redirect_to="/desk/todo"))
			response = make_request(
				target=self.client.get,
				args=(f"{link.path}?{link.query}",),
				kwargs={"environ_overrides": {"REMOTE_ADDR": "192.0.2.42"}},
				site=frappe.local.site,
			)
			self.assertEqual(response.location, "/login?redirect-to=%2Fdesk%2Ftodo")
			send_sms.assert_called_once()
			code = pyotp.HOTP(self.secret).at(send_sms.call_args.kwargs["token"])
			self.assert_logged_in(self.post_login({"otp": code}))

	def test_email_login(self):
		with self.change_settings("System Settings", {"two_factor_method": "Email"}, commit=True):
			tmp_id = self.start_login()
			response = self.post_login({"tmp_id": tmp_id, "otp": self.email_code(tmp_id)})
			self.assert_logged_in(response)

	def test_email_login_with_generated_user_id(self):
		with (
			self.change_settings("System Settings", {"two_factor_method": "Email"}, commit=True),
			test_user(roles=[self.role], generated_id=True, commit=True) as user,
		):
			self.addCleanup(clear_default, user.name + "_otpsecret")
			update_password(user.name, self.password)
			secret = get_otpsecret_for_(user.name)
			frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit

			response = self.post_login({"usr": user.email, "pwd": self.password})
			tmp_id = response.json["tmp_id"]
			token = frappe.cache.get_value(tmp_id + "_token", use_local_cache=False)
			response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.HOTP(secret).at(token)})
			self.assert_logged_in(response)

	def test_code_step_without_its_user_is_expired(self):
		with self.change_settings("System Settings", {"two_factor_method": "Email"}, commit=True):
			tmp_id = self.start_login()
			frappe.cache.delete_value(tmp_id + "_user")
			response = self.post_login({"tmp_id": tmp_id, "otp": self.email_code(tmp_id)})
			self.assertEqual(response.json.get("exc_type"), "ExpiredLoginException")
			self.assertIn("Login session expired", response.json["_server_messages"])
			self.assertNotIn("sid", response.headers.get("Set-Cookie", ""))

	def test_code_step_after_login_by_user_name_and_mobile(self):
		settings = {
			"two_factor_method": "Email",
			"allow_login_using_user_name": 1,
			"allow_login_using_mobile_number": 1,
		}
		with self.change_settings("System Settings", settings, commit=True):
			for usr in ("twofactorlogin", "+12025550143"):
				with self.subTest(usr=usr):
					response = self.post_login({"usr": usr, "pwd": self.password})
					tmp_id = response.json["tmp_id"]
					self.assert_logged_in(self.post_login({"tmp_id": tmp_id, "otp": self.email_code(tmp_id)}))

	def test_ldap_code_step(self):
		from frappe.integrations.doctype.ldap_settings.ldap_settings import LDAPSettings

		path = "/api/method/frappe.integrations.doctype.ldap_settings.ldap_settings.login"
		credentials = {"usr": "directory-user", "pwd": self.password}
		with (
			self.change_settings("System Settings", {"two_factor_method": "Email"}, commit=True),
			patch.object(LDAPSettings, "authenticate", return_value=frappe.get_doc("User", self.user)),
		):
			tmp_id = self.post_login(credentials, path).json["tmp_id"]
			response = self.post_login(
				{**credentials, "tmp_id": tmp_id, "otp": self.email_code(tmp_id)}, path
			)
			self.assert_logged_in(response)

	def test_email_login_with_zero_token(self):
		with self.change_settings("System Settings", {"two_factor_method": "Email"}, commit=True):
			with patch("pyotp.TOTP.now", return_value="000000"):
				tmp_id = self.start_login()
			self.assertEqual(frappe.cache.get_value(tmp_id + "_token", expires=True), 0)
			response = self.post_login({"tmp_id": tmp_id, "otp": self.email_code(tmp_id)})
			self.assert_logged_in(response)
			self.assertIsNone(frappe.cache.get_value(tmp_id + "_token", expires=True))

	def test_incomplete_login_preserves_pending_logins(self):
		tmp_id = self.start_login()
		response = self.post_login({})
		self.assertEqual(response.status_code, 401)
		response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.TOTP(self.secret).now()})
		self.assert_logged_in(response)

	def test_otp_attempt_limit_survives_login_restarts(self):
		tmp_id = self.start_login()
		code = pyotp.TOTP(self.secret).now()
		for credentials in (
			{"usr": self.user, "pwd": self.password},
			{"usr": self.user, "tmp_id": tmp_id},
			{"tmp_id": tmp_id},
		):
			response = self.post_login(credentials)
			self.assertEqual(response.status_code, 200)
			response = self.post_login({"tmp_id": tmp_id, "otp": "wrong-code"})
			self.assertEqual(response.status_code, 401)

		for credentials in ({"tmp_id": tmp_id, "otp": code}, {"usr": self.user, "pwd": self.password}):
			response = self.post_login(credentials)
			self.assertEqual(response.status_code, 429)
			self.assertEqual(response.json.get("exc_type"), "SecurityException")

	def test_otp_success_resets_attempt_limit(self):
		tmp_id = self.start_login()
		response = self.post_login({"tmp_id": tmp_id, "otp": "wrong-code"})
		self.assertEqual(response.status_code, 401)
		tracker = get_login_attempt_tracker(self.user)
		self.assertEqual(tracker.login_failed_count, 1)
		response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.TOTP(self.secret).now()})
		self.assert_logged_in(response)
		self.assertFalse(tracker.login_failed_count)

	def test_password_login_resets_attempt_limit_without_2fa(self):
		with self.change_settings("System Settings", {"enable_two_factor_auth": 0}, commit=True):
			response = self.post_login({"usr": self.user, "pwd": "wrong-password"})
			self.assertEqual(response.status_code, 401)
			tracker = get_login_attempt_tracker(self.user)
			self.assertEqual(tracker.login_failed_count, 1)
			response = self.post_login({"usr": self.user, "pwd": self.password})
			self.assert_logged_in(response)
			self.assertFalse(tracker.login_failed_count)

	def start_login(self, method="Email"):
		response = self.post_login({"usr": self.user, "pwd": self.password})
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json["verification"]["method"], method)
		self.assertNotIn("otp_secret", response.json["verification"])
		return response.json["tmp_id"]

	def post_login(self, data, path="/api/method/login"):
		response = make_request(
			target=self.client.post,
			args=(path,),
			kwargs={"data": data},
			site=frappe.local.site,
		)
		frappe.db.rollback()
		frappe.local.cache = {}
		if tmp_id := response.json.get("tmp_id"):
			self.tmp_ids.append(tmp_id)
		return response

	def email_code(self, tmp_id):
		token = frappe.cache.get_value(tmp_id + "_token", use_local_cache=False)
		return pyotp.HOTP(self.secret).at(token)

	def assert_logged_in(self, response):
		self.assertEqual(response.status_code, 200)
		self.assertIn(response.json.get("message"), ("Logged In", "No App"))
		self.assertTrue(any(cookie.startswith("sid=") for cookie in response.headers.getlist("Set-Cookie")))

	def cleanup_login(self):
		frappe.db.rollback()
		for suffix in ("_otpsecret", "_otplogin"):
			clear_default(self.user + suffix)
		get_login_attempt_tracker(self.user, raise_locked_exception=False).add_success_attempt()
		frappe.cache.delete_keys(f"2fa_used_totp:{self.user}:")
		for tmp_id in self.tmp_ids:
			frappe.cache.delete_value(
				[tmp_id + suffix for suffix in ("_user", "_usr", "_pwd", "_otp_secret", "_token")]
			)
		for doctype, name in (("User", self.user), ("Role", self.role)):
			if frappe.db.exists(doctype, name):
				frappe.delete_doc(doctype, name, force=True)
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
