# Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

from datetime import datetime
from unittest.mock import patch

import frappe
import frappe.monitor
from frappe.auth import CookieManager, LoginManager, validate_auth
from frappe.core.doctype.user.user import generate_keys
from frappe.monitor import MONITOR_REDIS_KEY, MONITOR_TIMESTAMP_FORMAT, get_trace_id
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, get_user_by_email, now_datetime, set_request
from frappe.utils.password import update_password
from frappe.utils.response import build_response


class TestMonitor(IntegrationTestCase):
	def setUp(self):
		frappe.conf.monitor = 1
		frappe.cache.delete_value(MONITOR_REDIS_KEY)

	def tearDown(self):
		frappe.conf.monitor = 0
		frappe.cache.delete_value(MONITOR_REDIS_KEY)

	def test_enable_monitor(self):
		set_request(method="GET", path="/api/method/frappe.ping")
		response = build_response("json")

		frappe.monitor.start()
		frappe.monitor.stop(response)

		logs = frappe.cache.lrange(MONITOR_REDIS_KEY, 0, -1)
		self.assertEqual(len(logs), 1)

		log = frappe.parse_json(logs[0].decode())
		self.assertTrue(log.duration)
		self.assertTrue(log.site)
		datetime.strptime(log.timestamp, MONITOR_TIMESTAMP_FORMAT)
		self.assertTrue(log.uuid)
		self.assertTrue(log.request)
		self.assertEqual(log.transaction_type, "request")
		self.assertEqual(log.request["method"], "GET")

	def test_no_response(self):
		set_request(method="GET", path="/api/method/frappe.ping")

		frappe.monitor.start()
		frappe.monitor.stop(response=None)

		logs = frappe.cache.lrange(MONITOR_REDIS_KEY, 0, -1)
		self.assertEqual(len(logs), 1)

		log = frappe.parse_json(logs[0].decode())
		self.assertEqual(log.request["status_code"], 500)
		self.assertEqual(log.transaction_type, "request")
		self.assertEqual(log.request["method"], "GET")

	def test_job(self):
		frappe.utils.background_jobs.execute_job(
			frappe.local.site, "frappe.ping", None, None, {}, is_async=False
		)

		logs = frappe.cache.lrange(MONITOR_REDIS_KEY, 0, -1)
		self.assertEqual(len(logs), 1)
		log = frappe.parse_json(logs[0].decode())
		self.assertEqual(log.transaction_type, "job")
		self.assertTrue(log.job)
		self.assertEqual(log.job["method"], "frappe.ping")
		self.assertEqual(log.job["scheduled"], False)
		self.assertEqual(log.job["wait"], 0)

	def test_flush(self):
		set_request(method="GET", path="/api/method/frappe.ping")
		response = build_response("json")
		frappe.monitor.start()
		frappe.monitor.stop(response)

		open(frappe.monitor.log_file(), "w").close()
		frappe.monitor.flush()

		with open(frappe.monitor.log_file()) as f:
			logs = f.readlines()

		self.assertEqual(len(logs), 1)
		log = frappe.parse_json(logs[0])
		self.assertEqual(log.transaction_type, "request")

	def test_flush_clears_redis(self):
		set_request(method="GET", path="/api/method/frappe.ping")
		response = build_response("json")

		for _ in range(3):
			frappe.monitor.start()
			frappe.monitor.stop(response)

		self.assertEqual(frappe.cache.llen(MONITOR_REDIS_KEY), 3)

		open(frappe.monitor.log_file(), "w").close()
		frappe.monitor.flush()

		self.assertEqual(frappe.cache.llen(MONITOR_REDIS_KEY), 0)

		frappe.monitor.flush()
		with open(frappe.monitor.log_file()) as f:
			logs = f.readlines()
		self.assertEqual(len(logs), 3)

	def test_trace_ids(self):
		set_request(method="GET", path="/api/method/frappe.ping")
		response = build_response("json")
		frappe.monitor.start()
		frappe.db.sql("select 1")
		self.assertIn(get_trace_id(), str(frappe.db.last_query))
		frappe.monitor.stop(response)

	def test_trace_id_rejects_unsafe_header(self):
		"""A request ID that doesn't match the expected format must be ignored."""
		malformed = "*/ or sleep(0) -- "
		set_request(method="GET", path="/api/method/frappe.ping", headers={"X-Frappe-Request-Id": malformed})
		response = build_response("json")
		frappe.monitor.start()
		frappe.db.sql("select 1")

		self.assertNotIn(malformed, str(frappe.db.last_query))
		self.assertTrue(frappe.monitor.TRACE_ID_PATTERN.fullmatch(get_trace_id()))
		frappe.monitor.stop(response)

	def test_trace_id_accepts_valid_header(self):
		"""A request ID matching the expected format is passed through as-is."""
		request_id = "7f037421-6b54-4ee6-8c8a-e7698f67b7a5"
		set_request(method="GET", path="/api/method/frappe.ping", headers={"X-Frappe-Request-Id": request_id})
		response = build_response("json")
		frappe.monitor.start()
		frappe.db.sql("select 1")

		self.assertEqual(get_trace_id(), request_id)
		self.assertIn(request_id, str(frappe.db.last_query))
		frappe.monitor.stop(response)


class TestMonitorAuthMethod(IntegrationTestCase):
	"""Each request log says how the request signed in, without the credentials."""

	def setUp(self):
		# a new session commits, which would keep the test's user, password and OAuth records
		self.enterContext(patch.object(frappe.db, "commit"))
		self.addCleanup(self._restore, frappe.conf.monitor, getattr(frappe.local, "login_manager", None))
		frappe.conf.monitor = 1
		frappe.cache.delete_value(MONITOR_REDIS_KEY)

		self.email = "monitor.auth@example.com"
		self.user = get_user_by_email(self.email) or (
			frappe.get_doc(doctype="User", email=self.email, first_name="Monitor Auth", send_welcome_email=0)
			.insert()
			.name
		)

	def _restore(self, monitor, login_manager):
		frappe.set_user("Administrator")
		frappe.conf.monitor = monitor
		frappe.local.login_manager = login_manager
		frappe.cache.delete_value(MONITOR_REDIS_KEY)

	def _log_request(self, session_user="Guest", authorization=None, credentials=None, handler=None):
		headers = {"Authorization": authorization} if authorization else {}
		path = "/api/method/login" if credentials else "/api/method/frappe.ping"
		set_request(method="GET", path=path, headers=headers)
		frappe.set_user("Guest")
		frappe.form_dict.update(credentials or {})
		frappe.local.request_ip = "127.0.0.1"
		frappe.local.cookie_manager = CookieManager()
		frappe.local.login_manager = LoginManager()
		if session_user != "Guest":
			frappe.set_user(session_user)
			frappe.local.login_manager.user = session_user

		frappe.monitor.start()
		validate_auth()
		if handler:
			handler()
		frappe.monitor.stop(build_response("json"))

		self.raw_log = frappe.cache.lrange(MONITOR_REDIS_KEY, 0, -1)[-1].decode()
		return frappe.parse_json(self.raw_log)

	def _api_key_header(self):
		keys = generate_keys(self.user)
		self.api_key, self.api_secret = keys["api_key"], keys["api_secret"]
		return f"token {self.api_key}:{self.api_secret}"

	def test_guest(self):
		log = self._log_request()
		self.assertEqual(log.user, "Guest")
		self.assertNotIn("auth_method", log)

	def test_session(self):
		log = self._log_request(session_user=self.user)
		self.assertEqual((log.user, log.auth_method), (self.user, "session"))
		self.assertNotIn("impersonated_by", log)

	def test_password_login(self):
		password = frappe.generate_hash()
		update_password(self.user, password)
		log = self._log_request(credentials={"usr": self.email, "pwd": password})
		self.assertEqual((log.user, log.auth_method), (self.user, "login"))
		self.assertNotIn(password, self.raw_log)

	def test_login_in_handler(self):
		log = self._log_request(handler=lambda: frappe.local.login_manager.login_as(self.user))
		self.assertEqual((log.user, log.auth_method), (self.user, "login"))
		self.assertNotIn(frappe.session.sid, self.raw_log)

	def test_guest_session_is_not_a_login(self):
		log = self._log_request(handler=lambda: frappe.local.login_manager.login_as_guest())
		self.assertEqual(log.user, "Guest")
		self.assertNotIn("auth_method", log)

	def test_switch_of_user_is_not_a_login(self):
		other_user = get_user_by_email("test@example.com")
		log = self._log_request(
			session_user=self.user, handler=lambda: frappe.local.login_manager.login_as(other_user)
		)
		self.assertEqual((log.user, log.auth_method), (other_user, "session"))

	def test_impersonation(self):
		log = self._log_request(
			session_user="Administrator",
			handler=lambda: frappe.local.login_manager.impersonate(self.user),
		)
		self.assertEqual((log.user, log.impersonated_by), (self.user, "Administrator"))

	def test_api_key(self):
		log = self._log_request(authorization=self._api_key_header())
		self.assertEqual((log.user, log.auth_method), (self.user, "api_key"))
		self.assertEqual(log.api_key_suffix, self.api_key[-4:])
		self.assertNotIn(self.api_key, self.raw_log)
		self.assertNotIn(self.api_secret, self.raw_log)

	def test_session_wins_over_api_key(self):
		session_user = get_user_by_email("test@example.com")
		log = self._log_request(session_user=session_user, authorization=self._api_key_header())
		self.assertEqual((log.user, log.auth_method), (session_user, "session"))
		self.assertNotIn("api_key_suffix", log)

	def test_oauth(self):
		client = frappe.get_doc(
			doctype="OAuth Client",
			app_name="Monitor Test",
			redirect_uris="https://example.com/callback",
			default_redirect_uri="https://example.com/callback",
			scopes="all openid",
		).insert()
		token = frappe.generate_hash()
		frappe.get_doc(
			doctype="OAuth Bearer Token",
			client=client.name,
			user=self.user,
			scopes="all openid",
			access_token=token,
			expiration_time=add_to_date(now_datetime(), hours=1),
			expires_in=3600,
			status="Active",
		).insert()

		log = self._log_request(authorization=f"Bearer {token}")
		self.assertEqual((log.user, log.auth_method), (self.user, "oauth"))
		self.assertEqual(log.oauth_client, client.name)
		self.assertNotIn(token, self.raw_log)

	def test_auth_hook(self):
		hook = "frappe.tests.test_hooks.custom_auth"
		with self.patch_hooks({"auth_hooks": [hook]}):
			log = self._log_request(authorization="Bearer set_test_example_user")
		self.assertEqual((log.auth_method, log.auth_hook), ("hook", hook))
