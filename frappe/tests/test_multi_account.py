# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
from http.cookies import SimpleCookie

import frappe
from frappe.core.doctype.user.user import generate_keys
from frappe.installer import update_site_config
from frappe.multi_account import PARKED_COOKIE_PATH, PARKED_COOKIE_PREFIX
from frappe.sessions import delete_session, hash_sid
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.utils import get_test_client, get_user_by_email
from frappe.utils.password import update_password

ORIGIN = "http://localhost"


class Browser:
	"""One simulated browser: its own cookie jar, and every response it received."""

	def __init__(self):
		self.client = get_test_client()
		self.responses = []
		self.csrf_token = None

	def request(self, path, data=None, method="POST", headers=None):
		headers = {"Origin": ORIGIN, **(headers or {})}
		if self.csrf_token:
			headers.setdefault("X-Frappe-CSRF-Token", self.csrf_token)
		target = self.client.post if method == "POST" else self.client.get
		commit()
		response = make_request(target=target, args=(path,), kwargs={"data": data, "headers": headers})
		commit()
		self.responses.append(response)
		return response

	def call(self, name, data=None, **kwargs):
		return self.request(f"/api/method/frappe.multi_account.{name}", data, **kwargs)

	def login(self, user, password):
		email = frappe.db.get_value("User", user, "email")
		response = self.request("/api/method/login", {"usr": email, "pwd": password})
		assert response.status_code == 200, response.text
		self.csrf_token = None
		return response

	@property
	def user(self):
		response = self.request("/api/method/frappe.auth.get_logged_user", method="GET")
		return "Guest" if response.status_code in (401, 403) else response.json["message"]

	@property
	def sid(self):
		cookie = self.client.get_cookie("sid")
		return cookie and cookie.value

	@property
	def parked(self):
		return {
			int(key.removeprefix(PARKED_COOKIE_PREFIX)): cookie.value
			for key in [f"{PARKED_COOKIE_PREFIX}{n}" for n in range(10)]
			if (cookie := self.client.get_cookie(key, path=PARKED_COOKIE_PATH))
		}

	def accounts(self):
		response = self.call("list_accounts")
		assert response.status_code == 200, response.text
		return response.json["message"]

	def add_account(self, user, password):
		response = self.call("begin_add_account")
		assert response.status_code == 200, response.text
		self.csrf_token = None
		return self.login(user, password)

	def switch(self, n):
		response = self.call("switch_account", {"n": n})
		self.csrf_token = None
		return response

	def enable_csrf(self):
		"""Give the active session a CSRF token, as loading the desk does."""
		sid_hash = hash_sid(self.sid)
		data = frappe.cache.hget("session", sid_hash)
		data.csrf_token = self.csrf_token = frappe.generate_hash()
		frappe.cache.hset("session", sid_hash, data)


def commit():
	"""Test client requests run on their own database connection: commit around each one so both sides see
	the other's writes and the test never writes from a snapshot older than the request."""
	frappe.db.commit()  # nosemgrep


def set_cookie_headers(response, name):
	return [
		cookie
		for header in response.headers.getlist("Set-Cookie")
		if (cookie := SimpleCookie(header)) and name in cookie
	]


class TestMultiAccount(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.password = frappe.generate_hash()
		cls.users = {}
		cls.emails = {}
		for key, user_type in (("a", "System User"), ("b", "System User"), ("w", "Website User")):
			email = f"multi_account_{key}@example.com"
			if not (name := get_user_by_email(email)):
				user = frappe.get_doc(doctype="User", email=email, first_name=f"Multi {key.upper()}")
				user.insert(ignore_permissions=True)
				if user_type == "System User":
					user.add_roles("Prepared Report User")
				name = user.name
			cls.users[key] = name
			cls.emails[name] = email
		commit()

	def setUp(self):
		self.set_settings(allow_multiple_accounts=1, max_accounts_per_browser=5)
		for user in self.users.values():
			frappe.db.set_value(
				"User", user, {"enabled": 1, "simultaneous_sessions": 10, "restrict_ip": None}
			)
			update_password(user, self.password)
			for sid_hash in self.get_session_ids(user):
				delete_session(sid_hash=sid_hash)
		frappe.cache.delete_keys("rl:")
		commit()
		self.a, self.b, self.w = self.users["a"], self.users["b"], self.users["w"]

	def set_settings(self, **values):
		for key, value in values.items():
			frappe.db.set_single_value("System Settings", key, value)
		frappe.clear_cache()
		commit()

	def get_session_ids(self, user):
		sessions = frappe.qb.DocType("Sessions")
		return frappe.qb.from_(sessions).select(sessions.sid).where(sessions.user == user).run(pluck=True)

	def session_count(self, user):
		return len(self.get_session_ids(user))

	def browser_with_a_and_b(self):
		"""A browser signed in to A, which then added B."""
		browser = Browser()
		browser.login(self.a, self.password)
		browser.add_account(self.b, self.password)
		return browser

	def test_add_account(self):
		browser = self.browser_with_a_and_b()
		self.assertEqual(browser.user, self.b)
		accounts = browser.accounts()
		self.assertEqual([(row["user"], row["active"]) for row in accounts], [(self.b, 1), (self.a, 0)])
		self.assertEqual(accounts[1]["n"], 0)

	def test_add_account_leaves_browser_signed_out(self):
		browser = Browser()
		browser.login(self.a, self.password)
		response = browser.call("begin_add_account")
		self.assertEqual(response.status_code, 200, response.text)
		self.assertEqual(response.json["message"], "/login")
		sid_cookies = set_cookie_headers(response, "sid")
		self.assertEqual(len(sid_cookies), 1)
		self.assertEqual(sid_cookies[0]["sid"].value, "")
		self.assertEqual(browser.user, "Guest")
		self.assertEqual(self.session_count(self.a), 1)
		self.assertEqual([row["user"] for row in browser.accounts()], [self.a])

	def test_switch_account(self):
		browser = self.browser_with_a_and_b()
		response = browser.switch(0)
		self.assertEqual(response.status_code, 200, response.text)
		self.assertEqual(response.json["message"], "/login")
		self.assertEqual(browser.user, self.a)
		self.assertEqual(
			[(row["user"], row["active"]) for row in browser.accounts()], [(self.a, 1), (self.b, 0)]
		)
		self.assertEqual(self.session_count(self.a), 1)
		self.assertEqual(self.session_count(self.b), 1)

	def test_switch_back_and_forth(self):
		browser = self.browser_with_a_and_b()
		for i in range(10):
			self.assertEqual(browser.switch(0).status_code, 200)
			self.assertEqual(browser.user, self.a if i % 2 == 0 else self.b)
		self.assertEqual(self.session_count(self.a), 1)
		self.assertEqual(self.session_count(self.b), 1)
		self.assertEqual(len(browser.parked), 1)

	def test_landing_page_follows_the_account(self):
		browser = Browser()
		browser.login(self.w, self.password)
		browser.add_account(self.a, self.password)
		self.assertTrue(browser.request("/login", method="GET").location.endswith("/desk"))
		browser.switch(0)
		self.assertEqual(browser.user, self.w)
		self.assertFalse(browser.request("/login", method="GET").location.endswith("/desk"))

	def test_switch_account_page(self):
		browser = Browser()
		response = browser.request("/switch-account", method="GET")
		self.assertTrue(response.location.endswith("/login"))
		browser.login(self.a, self.password)
		self.assertEqual(browser.request("/switch-account", method="GET").status_code, 200)
		self.set_settings(allow_multiple_accounts=0)
		self.assertEqual(browser.request("/switch-account", method="GET").status_code, 404)

	def test_sign_out_parked_account(self):
		browser = self.browser_with_a_and_b()
		response = browser.call("sign_out", {"n": 0})
		self.assertEqual(response.status_code, 200, response.text)
		self.assertEqual(self.session_count(self.a), 0)
		self.assertEqual(browser.user, self.b)
		self.assertEqual(browser.parked, {})

	def test_sign_out_active_account(self):
		browser = self.browser_with_a_and_b()
		response = browser.call("sign_out")
		self.assertEqual([row["user"] for row in response.json["message"]], [self.a])
		self.assertEqual(browser.user, "Guest")
		self.assertEqual(self.session_count(self.b), 0)
		self.assertEqual([row["user"] for row in browser.accounts()], [self.a])
		self.assertEqual(browser.switch(0).status_code, 200)
		self.assertEqual(browser.user, self.a)
		self.assertEqual(browser.parked, {})

	def test_switch_from_expired_session(self):
		browser = self.browser_with_a_and_b()
		delete_session(sid=browser.sid)
		response = browser.switch(0)
		self.assertEqual(response.status_code, 200, response.text)
		(sid_cookie,) = set_cookie_headers(response, "sid")
		self.assertTrue(sid_cookie["sid"].value)
		self.assertEqual(browser.user, self.a)

	def test_sign_out_all(self):
		browser = self.browser_with_a_and_b()
		self.assertEqual(browser.call("sign_out_all").status_code, 200)
		self.assertEqual(self.session_count(self.a), 0)
		self.assertEqual(self.session_count(self.b), 0)
		self.assertEqual(browser.parked, {})
		self.assertEqual(browser.user, "Guest")

	def test_add_same_user_twice(self):
		browser = Browser()
		browser.login(self.a, self.password)
		browser.add_account(self.a, self.password)
		self.assertEqual([row["user"] for row in browser.accounts()], [self.a])
		self.assertEqual(self.session_count(self.a), 1)
		self.assertEqual(browser.parked, {})

	def test_max_accounts(self):
		self.set_settings(max_accounts_per_browser=2)
		browser = self.browser_with_a_and_b()
		sid, parked = browser.sid, browser.parked
		response = browser.call("begin_add_account")
		self.assertEqual(response.status_code, 417)
		self.assertFalse(set_cookie_headers(response, f"{PARKED_COOKIE_PREFIX}1"))
		self.assertEqual((browser.sid, browser.parked), (sid, parked))
		self.assertEqual(browser.user, self.b)

	def test_max_accounts_unset(self):
		self.set_settings(max_accounts_per_browser=0)
		browser = self.browser_with_a_and_b()
		self.assertEqual([row["user"] for row in browser.accounts()], [self.b, self.a])

	def test_max_accounts_minimum(self):
		settings = frappe.get_doc("System Settings")
		settings.allow_multiple_accounts = 1
		for value in (0, 1):
			settings.max_accounts_per_browser = value
			self.assertRaises(frappe.ValidationError, settings.validate_max_accounts_per_browser)
		settings.max_accounts_per_browser = 2
		settings.validate_max_accounts_per_browser()

	def test_forged_parked_cookies_are_capped(self):
		self.set_settings(max_accounts_per_browser=2)
		browser = Browser()
		for n, user in enumerate(self.users.values()):
			signed_in = Browser()
			signed_in.login(user, self.password)
			browser.client.set_cookie(f"{PARKED_COOKIE_PREFIX}{n}", signed_in.sid, path=PARKED_COOKIE_PATH)
		self.assertCountEqual([account["n"] for account in browser.accounts()], [0, 1])

	def test_switch_to_ended_session(self):
		browser = self.browser_with_a_and_b()
		delete_session(sid=browser.parked[0])
		response = browser.switch(0)
		self.assertEqual(response.status_code, 417)
		self.assertEqual(browser.user, self.b)
		self.assertEqual(browser.parked, {})

	def test_switch_to_disabled_user(self):
		browser = self.browser_with_a_and_b()
		frappe.db.set_value("User", self.a, "enabled", 0)
		self.assertEqual(browser.switch(0).status_code, 417)
		self.assertEqual(browser.user, self.b)
		self.assertEqual(browser.parked, {})

	def test_parked_account_restricted_to_another_ip(self):
		browser = self.browser_with_a_and_b()
		frappe.db.set_value("User", self.a, "restrict_ip", "192.168.255.254")
		response = browser.call("list_accounts")
		self.assertEqual([row["user"] for row in response.json["message"]], [self.b])
		self.assertNotIn("_server_messages", response.json)

	def test_forged_switch_is_refused(self):
		browser = self.browser_with_a_and_b()
		other = Browser()
		other.login(self.a, self.password)
		self.assertEqual(browser.switch(3).status_code, 417)
		forged = {"n": 3, f"{PARKED_COOKIE_PREFIX}3": other.sid, "user": self.a}
		self.assertEqual(browser.call("switch_account", forged).status_code, 417)
		self.assertEqual(browser.user, self.b)

	def test_get_is_refused(self):
		browser = self.browser_with_a_and_b()
		for method in ("list_accounts", "begin_add_account", "switch_account", "sign_out", "sign_out_all"):
			self.assertEqual(browser.call(method, method="GET").status_code, 403, method)
		self.assertEqual(browser.user, self.b)

	def test_csrf_token_is_required(self):
		browser = self.browser_with_a_and_b()
		browser.enable_csrf()
		other_port = {"Origin": f"{ORIGIN}:8443", "Sec-Fetch-Site": "same-site"}
		response = browser.call(
			"switch_account", {"n": 0}, headers={**other_port, "X-Frappe-CSRF-Token": "wrong"}
		)
		self.assertEqual(response.status_code, 400)
		self.assertEqual(browser.user, self.b)
		self.assertEqual(browser.call("switch_account", {"n": 0}, headers=other_port).status_code, 200)
		self.assertEqual(browser.user, self.a)

	def test_foreign_origin_is_refused(self):
		browser = self.browser_with_a_and_b()
		browser.call("sign_out")
		for method in ("list_accounts", "switch_account", "sign_out", "sign_out_all"):
			response = browser.call(method, {"n": 0}, headers={"Origin": "https://evil.example.com"})
			self.assertEqual(response.status_code, 400, method)
		for origin in ("", "http://[localhost"):
			response = browser.call("switch_account", {"n": 0}, headers={"Origin": origin})
			self.assertEqual(response.status_code, 400, origin)
		self.assertEqual(self.session_count(self.a), 1)

	def test_origin_port_is_ignored(self):
		browser = self.browser_with_a_and_b()
		response = browser.call("list_accounts", headers={"Origin": f"{ORIGIN}:8443"})
		self.assertEqual(response.status_code, 200)

	def test_api_key_is_refused(self):
		api_secret = generate_keys(self.a)["api_secret"]
		api_key = frappe.db.get_value("User", self.a, "api_key")
		browser = Browser()
		response = browser.call("list_accounts", headers={"Authorization": f"token {api_key}:{api_secret}"})
		self.assertEqual(response.status_code, 403)

	def test_password_change_signs_out_parked_account(self):
		browser = self.browser_with_a_and_b()
		elsewhere = Browser()
		elsewhere.login(self.a, self.password)
		response = elsewhere.request(
			"/api/method/frappe.core.doctype.user.user.update_password",
			{"new_password": frappe.generate_hash(), "old_password": self.password, "logout_all_sessions": 1},
		)
		self.assertEqual(response.status_code, 200, response.text)
		self.assertEqual([row["user"] for row in browser.accounts()], [self.b])
		self.assertEqual(browser.parked, {})

	def test_impersonated_session_is_refused(self):
		browser = Browser()
		browser.login(self.a, self.password)
		sid_hash = hash_sid(browser.sid)
		data = frappe.cache.hget("session", sid_hash)
		data.impersonated_by = "Administrator"
		frappe.cache.hset("session", sid_hash, data)
		self.assertEqual(browser.call("begin_add_account").status_code, 403)
		self.assertEqual(browser.parked, {})

	def test_cookie_flags(self):
		browser = Browser()
		browser.login(self.a, self.password)
		response = browser.call("begin_add_account")
		(cookie,) = set_cookie_headers(response, f"{PARKED_COOKIE_PREFIX}0")
		morsel = cookie[f"{PARKED_COOKIE_PREFIX}0"]
		self.assertTrue(morsel["httponly"])
		self.assertEqual(morsel["samesite"], "Strict")
		self.assertEqual(morsel["path"], PARKED_COOKIE_PATH)
		self.assertFalse(morsel["domain"])
		self.assertTrue(morsel["max-age"])

		browser.login(self.b, self.password)
		(deletion,) = set_cookie_headers(browser.call("sign_out", {"n": 0}), f"{PARKED_COOKIE_PREFIX}0")
		morsel = deletion[f"{PARKED_COOKIE_PREFIX}0"]
		self.assertEqual(morsel.value, "")
		self.assertEqual(morsel["path"], PARKED_COOKIE_PATH)
		self.assertEqual(morsel["max-age"], "0")

	def test_secure_session_cookie(self):
		self.addCleanup(update_site_config, "secure_session_cookie", "None")
		update_site_config("secure_session_cookie", 1)
		browser = Browser()
		browser.login(self.a, self.password)
		self.assertFalse(browser.sid)
		self.assertEqual(browser.user, self.a)
		browser.add_account(self.b, self.password)
		self.assertEqual(browser.user, self.b)
		self.assertEqual(browser.switch(0).status_code, 200)
		self.assertEqual(browser.user, self.a)

		other_cookie = Browser()
		other_cookie.client.set_cookie("sid", browser.client.get_cookie("__Host-sid").value)
		self.assertEqual(other_cookie.user, "Guest")

		browser.call("sign_out", {"n": 0})
		self.assertEqual([row["user"] for row in browser.accounts()], [self.a])
		self.assertEqual(browser.request("/api/method/logout").status_code, 200)
		self.assertEqual(browser.user, "Guest")
		self.assertFalse(browser.accounts())

		# A browser drops a `__Host-` cookie, or its deletion, without `Secure` or with another path or a domain.
		cookies = [
			morsel
			for response in browser.responses
			for header in response.headers.getlist("Set-Cookie")
			for morsel in SimpleCookie(header).values()
			if "sid" in morsel.key
		]
		self.assertEqual({cookie.key for cookie in cookies}, {"__Host-sid", "__Host-parked_sid_0"})
		for cookie in cookies:
			self.assertTrue(cookie["secure"])
			self.assertTrue(cookie["httponly"] or not cookie.value)
			self.assertEqual(cookie["path"], "/")
			self.assertFalse(cookie["domain"])

	def test_no_raw_sid_is_exposed(self):
		browser = self.browser_with_a_and_b()
		sids = {browser.sid, *browser.parked.values()}
		browser.switch(0)
		browser.accounts()
		browser.call("sign_out", {"n": 0})
		browser.call("sign_out_all")
		self.assertEqual(len(sids), 2)
		for response in browser.responses:
			for sid in sids:
				self.assertNotIn(sid, response.get_data(as_text=True))
		logs = frappe.get_all(
			"Activity Log", {"user": ("in", [self.a, self.b])}, ["subject", "full_name"], limit=50
		)
		self.assertTrue(logs)
		for sid in sids:
			self.assertNotIn(sid, frappe.as_json(logs))

	def test_switch_is_logged(self):
		browser = self.browser_with_a_and_b()
		browser.switch(0)
		log = frappe.get_last_doc("Activity Log", {"user": self.a, "operation": "Login"})
		self.assertIn("Multi B", log.subject)
		self.assertTrue(log.ip_address)

	def test_disabled_feature(self):
		browser = self.browser_with_a_and_b()
		self.set_settings(allow_multiple_accounts=0)
		for method in ("list_accounts", "begin_add_account", "switch_account", "sign_out", "sign_out_all"):
			self.assertEqual(browser.call(method, {"n": 0}).status_code, 403, method)
		self.assertEqual(browser.user, self.b)
		self.assertEqual(browser.request("/api/method/logout").status_code, 200)
		self.assertEqual(browser.user, "Guest")
		browser.login(self.a, self.password)
		self.assertEqual(browser.user, self.a)
