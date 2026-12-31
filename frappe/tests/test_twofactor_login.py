import datetime
from unittest.mock import patch

import pyotp
from werkzeug.test import Client

import frappe
from frappe.app import application
from frappe.auth import get_login_attempt_tracker
from frappe.tests.test_api import make_request
from frappe.tests.utils import FrappeTestCase, change_settings
from frappe.twofactor import clear_default, get_default, get_otpsecret_for_, set_default


class TestTwoFactorLogin(FrappeTestCase):
	"""HTTP requests use separate database connections, so fixtures and cleanup require commits."""

	user = "twofactor-login@example.com"
	password = "TwoFactor-login-43A1W"
	role = "_Test Two Factor Login"

	def setUp(self):
		super().setUp()
		self.enter_context(patch("frappe.sendmail", return_value=True))
		self.enter_context(self.freeze_time(datetime.datetime.now()))
		self.enter_context(
			change_settings(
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
		self.client = Client(application, use_cookies=False)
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

	def test_enrolled_otp_app_login(self):
		set_default(self.user + "_otplogin", 1)
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
		tmp_id = self.start_login(method="OTP App")
		response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.TOTP(self.secret).now()})
		self.assert_logged_in(response)

	def test_email_login(self):
		with change_settings("System Settings", {"two_factor_method": "Email"}, commit=True):
			tmp_id = self.start_login()
			response = self.post_login({"tmp_id": tmp_id, "otp": self.email_code(tmp_id)})
			self.assert_logged_in(response)

	def test_code_step_without_its_user_starts_no_session(self):
		with change_settings("System Settings", {"two_factor_method": "Email"}, commit=True):
			tmp_id = self.start_login()
			frappe.cache().delete_value(tmp_id + "_usr")
			response = self.post_login(
				{"usr": self.user, "pwd": self.password, "tmp_id": tmp_id, "otp": self.email_code(tmp_id)}
			)
			self.assertGreaterEqual(response.status_code, 400)
			self.assertFalse(
				any(cookie.startswith("sid=") for cookie in response.headers.getlist("Set-Cookie"))
			)

	def test_code_step_after_login_by_user_name_and_mobile(self):
		settings = {
			"two_factor_method": "Email",
			"allow_login_using_user_name": 1,
			"allow_login_using_mobile_number": 1,
		}
		with change_settings("System Settings", settings, commit=True):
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
			change_settings("System Settings", {"two_factor_method": "Email"}, commit=True),
			patch.object(LDAPSettings, "authenticate", return_value=frappe.get_doc("User", self.user)),
		):
			tmp_id = self.post_login(credentials, path).json["tmp_id"]
			response = self.post_login(
				{**credentials, "tmp_id": tmp_id, "otp": self.email_code(tmp_id)}, path
			)
			self.assert_logged_in(response)

	def test_email_login_with_zero_token(self):
		with change_settings("System Settings", {"two_factor_method": "Email"}, commit=True):
			with patch("pyotp.TOTP.now", return_value="000000"):
				tmp_id = self.start_login()
			self.assertEqual(frappe.cache().get_value(tmp_id + "_token", expires=True), 0)
			response = self.post_login({"tmp_id": tmp_id, "otp": self.email_code(tmp_id)})
			self.assert_logged_in(response)
			self.assertIsNone(frappe.cache().get_value(tmp_id + "_token", expires=True))

	def test_incomplete_login_preserves_pending_logins(self):
		tmp_id = self.start_login()
		response = self.post_login({})
		self.assertEqual(response.status_code, 401)
		response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.TOTP(self.secret).now()})
		self.assert_logged_in(response)

	def test_login_restarted_with_tmp_id(self):
		response = self.post_login({"tmp_id": self.start_login()})
		self.assertEqual(response.status_code, 200)
		tmp_id = response.json["tmp_id"]
		response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.TOTP(self.secret).now()})
		self.assert_logged_in(response)

	def test_otp_attempt_limit_survives_login_restarts(self):
		for _ in range(3):
			tmp_id = self.start_login()
			response = self.post_login({"tmp_id": tmp_id, "otp": "wrong-code"})
			self.assertEqual(response.status_code, 401)

		response = self.post_login({"tmp_id": tmp_id, "otp": pyotp.TOTP(self.secret).now()})
		self.assertEqual(response.json.get("exc_type"), "SecurityException")
		response = self.post_login({"usr": self.user, "pwd": self.password})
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
		with change_settings("System Settings", {"enable_two_factor_auth": 0}, commit=True):
			response = self.post_login({"usr": self.user, "pwd": "wrong-password"})
			self.assertEqual(response.status_code, 401)
			tracker = get_login_attempt_tracker(self.user)
			self.assertEqual(tracker.login_failed_count, 1)
			response = self.post_login({"usr": self.user, "pwd": self.password})
			self.assert_logged_in(response)
			self.assertFalse(tracker.login_failed_count)

	def enter_context(self, context_manager):
		# unittest.TestCase.enterContext needs Python 3.11
		context_manager.__enter__()
		self.addCleanup(context_manager.__exit__, None, None, None)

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
		)
		frappe.db.rollback()
		frappe.local.cache = {}
		if tmp_id := response.json.get("tmp_id"):
			self.tmp_ids.append(tmp_id)
		return response

	def email_code(self, tmp_id):
		token = frappe.cache().get_value(tmp_id + "_token", expires=True)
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
		for tmp_id in self.tmp_ids:
			frappe.cache().delete_value(
				[tmp_id + suffix for suffix in ("_usr", "_pwd", "_otp_secret", "_token")]
			)
		for doctype, name in (("User", self.user), ("Role", self.role)):
			if frappe.db.exists(doctype, name):
				frappe.delete_doc(doctype, name, force=True)
		frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
