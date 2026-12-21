import time
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.patches.v17_0.drop_queued_pulse_events import execute as drop_queued_pulse_events
from frappe.tests import IntegrationTestCase
from frappe.utils.password import remove_encrypted_password
from frappe.utils.telemetry import capture_doc
from frappe.utils.telemetry.pulse import names
from frappe.utils.telemetry.pulse import utils as pulse_utils
from frappe.utils.telemetry.pulse.app_heartbeat_event import capture_app_heartbeat
from frappe.utils.telemetry.pulse.client import (
	EventQueue,
	boot_config,
	capture,
	is_enabled,
	public_names,
	send_queued_events,
)
from frappe.utils.telemetry.pulse.names import CUSTOM, app_name, name_of_app, public_name
from frappe.utils.telemetry.pulse.utils import (
	anonymize_user,
	create_site_secret,
	parse_interval,
	site_id,
)


@contextmanager
def website_flag(value=1, in_site_config=True):
	"""The site's config says `pulse_website_analytics`: `value`."""
	with (
		patch.dict(frappe.conf, {"pulse_website_analytics": value}),
		patch.object(pulse_utils, "_set_in_site_config", return_value=in_site_config),
	):
		yield


class TestPulseClient(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		# Clear any existing events from queue
		eq = EventQueue()
		while eq.length > 0:
			eq.collect(batch_size=1000)
		frappe.cache.delete_keys("pulse-client:")

	def tearDown(self):
		# Clean up after tests
		eq = EventQueue()
		while eq.length > 0:
			eq.collect(batch_size=1000)
		frappe.cache.delete_keys("pulse-client:")
		super().tearDown()


class TestEventQueue(TestPulseClient):
	def test_queue_operations(self):
		"""Test queue add, collect, and FIFO behavior"""
		eq = EventQueue()

		# Add events
		for i in range(10):
			event = {
				"event_name": f"test_event_{i}",
				"captured_at": "2026-01-01T00:00:00",
				"app": "frappe",
				"user": "test@example.com",
				"site": "test.localhost",
				"properties": {},
			}
			eq.add(event)

		self.assertEqual(eq.length, 10)

		# Collect events (FIFO order)
		events = eq.collect(batch_size=5)
		self.assertEqual(len(events), 5)
		self.assertEqual(eq.length, 5)
		self.assertEqual(events[0]["event_name"], "test_event_0")

	def test_queue_size_limit(self):
		"""Test that queue respects size limit"""
		eq = EventQueue()
		queue_size = eq.queue_size

		# Add more events than the queue size
		for i in range(queue_size + 100):
			event = {
				"event_name": f"test_event_{i}",
				"captured_at": "2026-01-01T00:00:00",
				"app": "frappe",
				"user": "test@example.com",
				"site": "test.localhost",
				"properties": {},
			}
			eq.add(event)

		# Queue should not exceed max size
		self.assertEqual(eq.length, queue_size)

	def test_requeue_events(self):
		"""Test requeueing events preserves order"""
		eq = EventQueue()

		# Add events
		event_names = ["event_1", "event_2", "event_3"]
		for name in event_names:
			event = {
				"event_name": name,
				"captured_at": "2026-01-01T00:00:00",
				"app": "frappe",
				"user": "test@example.com",
				"site": "test.localhost",
				"properties": {},
			}
			eq.add(event)

		# Collect and requeue
		events = eq.collect(batch_size=3)
		eq._requeue_events(events)

		# Check order is preserved
		requeued = eq.collect(batch_size=3)
		for i, event in enumerate(requeued):
			self.assertEqual(event["event_name"], event_names[i])

	def test_requeue_survives_a_full_queue(self):
		"""A failed batch requeued onto a full queue must not be trimmed away:
		overflow should shed the newest captures, not the events being retried."""
		eq = EventQueue()
		queue_size = eq.queue_size

		def make(name):
			return {
				"event_name": name,
				"captured_at": "2026-01-01T00:00:00",
				"app": "frappe",
				"user": "test@example.com",
				"site": "test.localhost",
				"properties": {},
			}

		# Ingest is down: this batch was collected and exhausted its retries.
		failed = [make(f"failed_{i}") for i in range(5)]
		# Meanwhile fresh captures refilled the queue to capacity.
		for i in range(queue_size):
			eq.add(make(f"fresh_{i}"))
		self.assertEqual(eq.length, queue_size)

		eq._requeue_events(failed)

		# Still bounded, and the failed batch sits at the consume end intact.
		self.assertEqual(eq.length, queue_size)
		drained = eq.collect(batch_size=len(failed))
		self.assertEqual([e["event_name"] for e in drained], [e["event_name"] for e in failed])


class TestRateLimiting(TestPulseClient):
	def test_ratelimit_basic(self):
		"""Test basic rate limiting functionality"""
		eq = EventQueue()

		event = {
			"event_name": "test_event",
			"captured_at": "2026-01-01T00:00:00",
			"app": "frappe",
			"user": "test@example.com",
			"site": "test.localhost",
			"properties": {},
		}

		# First event should be added
		eq.add(event, interval="5s")
		self.assertEqual(eq.length, 1)

		# Second event should be rate-limited
		eq.add(event, interval="5s")
		self.assertEqual(eq.length, 1)

	def test_ratelimit_different_events(self):
		"""Test that rate limiting is per-event"""
		eq = EventQueue()

		event1 = {
			"event_name": "event_1",
			"captured_at": "2026-01-01T00:00:00",
			"app": "frappe",
			"user": "test@example.com",
			"site": "test.localhost",
			"properties": {},
		}

		event2 = {
			"event_name": "event_2",
			"captured_at": "2026-01-01T00:00:00",
			"app": "frappe",
			"user": "test@example.com",
			"site": "test.localhost",
			"properties": {},
		}

		# Both events should be added as they are different
		eq.add(event1, interval="5s")
		eq.add(event2, interval="5s")
		self.assertEqual(eq.length, 2)

	def test_ratelimit_expiry(self):
		"""Test that rate limit expires after interval"""
		eq = EventQueue()

		event = {
			"event_name": "test_event",
			"captured_at": "2026-01-01T00:00:00",
			"app": "frappe",
			"user": "test@example.com",
			"site": "test.localhost",
			"properties": {},
		}

		# Add event with short interval
		eq.add(event, interval="1s")
		self.assertEqual(eq.length, 1)

		# Wait for interval to expire
		time.sleep(1.1)

		# Event should be added again
		eq.add(event, interval="1s")
		self.assertEqual(eq.length, 2)


class TestBatchProcessing(TestPulseClient):
	def test_batch_process_success(self):
		"""Test successful batch processing"""
		eq = EventQueue()
		processed = []

		def process_fn(events):
			processed.extend(events)

		# Add events
		for i in range(15):
			event = {
				"event_name": f"test_event_{i}",
				"captured_at": "2026-01-01T00:00:00",
				"app": "frappe",
				"user": "test@example.com",
				"site": "test.localhost",
				"properties": {},
			}
			eq.add(event)

		# Process in batches
		eq.batch_process(process_fn, batch_size=10, max_batches=2)

		# All events should be processed
		self.assertEqual(len(processed), 15)
		self.assertEqual(eq.length, 0)

	def test_batch_process_with_failure_and_retry(self):
		"""Test batch processing with failure and retry"""
		eq = EventQueue()
		call_count = 0

		def failing_fn(events):
			nonlocal call_count
			call_count += 1
			if call_count < 3:
				raise Exception("Temporary failure")
			return True

		# Add events
		for i in range(5):
			event = {
				"event_name": f"test_event_{i}",
				"captured_at": "2026-01-01T00:00:00",
				"app": "frappe",
				"user": "test@example.com",
				"site": "test.localhost",
				"properties": {},
			}
			eq.add(event)

		# Process with retries
		eq.batch_process(failing_fn, batch_size=10, max_retries=5, backoff_seconds=0.1)

		# Should succeed after retries
		self.assertGreaterEqual(call_count, 3)
		self.assertEqual(eq.length, 0)

	def test_batch_process_max_retries_exceeded(self):
		"""Test batch processing when max retries is exceeded"""
		eq = EventQueue()

		def always_failing_fn(events):
			raise Exception("Always fails")

		# Add events
		for i in range(5):
			event = {
				"event_name": f"test_event_{i}",
				"captured_at": "2026-01-01T00:00:00",
				"app": "frappe",
				"user": "test@example.com",
				"site": "test.localhost",
				"properties": {},
			}
			eq.add(event)

		# Process with limited retries
		eq.batch_process(always_failing_fn, batch_size=10, max_retries=2, backoff_seconds=0.1)

		# Events should be requeued
		self.assertEqual(eq.length, 5)


class TestTelemetryGate(TestPulseClient):
	"""is_enabled() is the privacy gate; boot_config() is the public endpoint that
	must stay shut when the gate is off. Exercised together through real config."""

	def _conf(self, **overrides):
		conf = {"pulse_api_key": "k", "developer_mode": 0, "pulse_force_enabled": 0}
		conf.update(overrides)
		return patch.dict(frappe.conf, conf)

	def test_off_by_default_and_endpoint_leaks_nothing(self):
		with self._conf(pulse_api_key=None), patch("frappe.get_system_settings", return_value=True):
			self.assertFalse(is_enabled())
			self.assertEqual(boot_config(), {"enabled": False})  # public endpoint stays shut

	def test_enabled_when_configured(self):
		with (
			self._conf(pulse_host="https://pulse.example.com"),
			patch("frappe.get_system_settings", return_value=True),
		):
			self.assertTrue(is_enabled())
			cfg = boot_config()

		self.assertEqual(cfg["key"], "k")
		self.assertEqual(cfg["client_url"], "https://pulse.example.com/assets/pulse/js/pulse_client.js")

	def test_force_enabled_overrides(self):
		# Escape hatch: on despite dev mode / telemetry off, but still requires an ingest key.
		with (
			self._conf(pulse_force_enabled=1, pulse_api_key="k", developer_mode=1),
			patch("frappe.get_system_settings", return_value=False),
		):
			self.assertTrue(is_enabled())

	def test_boot_config_user_identity(self):
		with self._conf(), patch("frappe.get_system_settings", return_value=True):
			# Guests have no server-known identity → null; the client mints its own anon id.
			# They only get a config on a public website.
			with (
				patch.dict(frappe.session, {"user": "Guest"}),
				website_flag(1),
			):
				self.assertIsNone(boot_config()["user"])
			# Known users → the site-salted anonymized id.
			with patch.dict(frappe.session, {"user": "priya@example.com"}):
				self.assertEqual(boot_config()["user"], anonymize_user("priya@example.com"))

	def test_boot_config_includes_site_age(self):
		# Exposed so frappe-ui apps can gate onboarding-only tracking the way desk does.
		with (
			self._conf(),
			patch("frappe.get_system_settings", return_value=True),
			patch("frappe.utils.telemetry.site_age", return_value=3),
		):
			self.assertEqual(boot_config()["site_age"], 3)

	def test_client_url_is_absolute_when_host_lacks_scheme(self):
		# A scheme-less pulse_host must still yield an absolute client_url, else the
		# browser resolves the import against the Frappe origin and telemetry never loads.
		with (
			self._conf(pulse_host="pulse.example.com"),
			patch("frappe.get_system_settings", return_value=True),
		):
			cfg = boot_config()

		self.assertEqual(cfg["host"], "https://pulse.example.com")
		self.assertEqual(cfg["client_url"], "https://pulse.example.com/assets/pulse/js/pulse_client.js")


class TestCapture(TestPulseClient):
	@patch("frappe.utils.telemetry.pulse.client.is_enabled")
	def test_capture_when_disabled(self, mock_enabled):
		"""Test that capture does nothing when disabled"""
		mock_enabled.return_value = False
		eq = EventQueue()

		capture("test_event", app="frappe")

		self.assertEqual(eq.length, 0)

	@patch("frappe.utils.telemetry.pulse.client.is_enabled")
	def test_capture_basic(self, mock_enabled):
		"""Test basic event capture"""
		mock_enabled.return_value = True
		eq = EventQueue()

		capture("test_event", app="frappe", properties={"key": "value"})

		self.assertEqual(eq.length, 1)
		events = eq.collect(batch_size=1)
		self.assertEqual(events[0]["event_name"], "test_event")
		self.assertEqual(events[0]["properties"]["key"], "value")

	@patch("frappe.utils.telemetry.pulse.client.is_enabled")
	def test_capture_anonymizes_the_user_passed(self, mock_enabled):
		mock_enabled.return_value = True
		eq = EventQueue()

		capture("test_event", app="frappe", user="fc_priya")

		events = eq.collect(batch_size=1)
		self.assertEqual(events[0]["user"], anonymize_user("fc_priya"))
		self.assertNotIn("fc_priya", frappe.as_json(events))

	@patch("frappe.utils.telemetry.pulse.client.is_enabled")
	def test_capture_defaults_user(self, mock_enabled):
		mock_enabled.return_value = True
		eq = EventQueue()

		capture("test_event", app="frappe")

		events = eq.collect(batch_size=1)
		self.assertEqual(events[0]["user"], anonymize_user(frappe.session.user))

	@patch("frappe.utils.telemetry.pulse.client.is_enabled")
	def test_capture_ignores_team_and_site(self, mock_enabled):
		"""Callers in other apps may still pass them; neither may leave the site."""
		mock_enabled.return_value = True
		eq = EventQueue()

		with patch.dict(frappe.conf, {"fc_team": "team_x"}):
			capture("test_event", app="frappe", team="team_priya", site="other.localhost")

		events = eq.collect(batch_size=1)
		self.assertEqual(events[0]["site"], site_id())
		self.assertNotIn("team", events[0])


class AnonymousPulse(TestPulseClient):
	"""A signed-in user on a site that sends to Pulse. No tests of its own."""

	EMAIL = "pulse-anonymity@example.com"
	TEAM = "TEAM-PULSE-00001"
	DOCNAME = "ACME-SECRET-0001"

	def setUp(self):
		super().setUp()
		if not frappe.db.get_value("User", {"email": self.EMAIL}):
			frappe.get_doc({"doctype": "User", "email": self.EMAIL, "first_name": "Priya"}).insert(
				ignore_permissions=True
			)
		frappe.set_user(self.EMAIL)
		# the session's user ID, which need not be the email
		self.user = frappe.session.user
		conf = patch.dict(frappe.conf, {"pulse_api_key": "k", "pulse_force_enabled": 1, "fc_team": self.TEAM})
		conf.start()
		self.addCleanup(conf.stop)
		for target, value in (
			("frappe.utils.telemetry.site_age", 1),
			("frappe.utils.telemetry.pulse.app_heartbeat_event.get_app_version", "1.0.0"),
		):
			patcher = patch(target, return_value=value)
			patcher.start()
			self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _capture_everything(self):
		"""Every server path to Pulse; returns the queued events and the bodies posted."""
		capture("test_event", app="frappe", properties={"doctype": "ToDo"})
		capture("test_event_for", app="frappe", user=self.EMAIL)
		capture_doc(frappe.get_doc({"doctype": "ToDo", "name": self.DOCNAME}), "Submit")
		capture_app_heartbeat("test_app")

		queued = EventQueue().get_events()
		bodies = []

		def post(url, data=None, timeout=None):
			bodies.append(data)
			return frappe._dict(status_code=200)

		with patch("frappe.utils.telemetry.pulse.transport.PulseHTTP._session") as session:
			session.return_value.post = post
			send_queued_events()

		return queued, bodies

	def _assert_names_nobody(self, payload):
		for secret in (frappe.local.site, self.EMAIL, self.user, self.TEAM, self.DOCNAME, "Priya"):
			self.assertNotIn(secret, payload)


class TestAnonymity(AnonymousPulse):
	"""No event can say who sent it: see what is queued and what goes over the wire."""

	def test_nothing_sent_names_the_site_user_team_or_document(self):
		queued, bodies = self._capture_everything()

		self.assertCountEqual(
			[e["event_name"] for e in queued],
			["test_event", "test_event_for", "document_modified", "app_heartbeat"],
		)
		self.assertTrue(bodies)
		for payload in (frappe.as_json(queued), *bodies, frappe.as_json(boot_config())):
			self._assert_names_nobody(payload)

		sent = {e["event_name"]: e for e in frappe.parse_json(bodies[0])["events"]}
		self.assertEqual({e["site"] for e in sent.values()}, {site_id()})
		self.assertEqual(sent.pop("test_event_for")["user"], anonymize_user(self.EMAIL))
		self.assertEqual({e["user"] for e in sent.values()}, {anonymize_user(self.user)})

	def test_ids_are_stable_on_a_site_and_different_on_another(self):
		site, user = site_id(), anonymize_user(self.user)

		# a new worker reads the same secret back
		pulse_utils._site_secrets.clear()
		self.assertEqual((site_id(), anonymize_user(self.user)), (site, user))
		self.assertEqual(boot_config()["site"], site)
		self.assertEqual(boot_config()["user"], user)

		# another site has its own secret; the rollback after this class restores ours
		remove_encrypted_password("System Settings", "System Settings", "pulse_secret")
		create_site_secret()
		pulse_utils._site_secrets.clear()
		self.addCleanup(pulse_utils._site_secrets.clear)
		self.assertNotEqual(site_id(), site)
		self.assertNotEqual(anonymize_user(self.user), user)

	def test_guest_gets_no_config_and_so_no_site_id(self):
		self.assertEqual(boot_config()["site"], site_id())
		self.assertRegex(site_id(), r"^site_[a-f0-9]{16}$")

		frappe.set_user("Guest")

		self.assertEqual(boot_config(), {"enabled": False})

	def test_a_public_website_sends_its_real_name(self):
		with website_flag(1):
			frappe.set_user("Guest")
			cfg = boot_config()
			self.assertEqual(cfg["site"], frappe.local.site)
			self.assertIsNone(cfg["user"])

			frappe.set_user(self.user)
			cfg = boot_config()
			self.assertEqual(cfg["site"], frappe.local.site)
			self.assertEqual(cfg["user"], anonymize_user(self.user))

			capture("server_event", "frappe")
			self.assertEqual(EventQueue().get_events()[-1]["site"], frappe.local.site)

	def test_a_copy_of_the_site_gets_its_own_ids(self):
		# a restored backup has the same secret under another name
		site, user = site_id(), anonymize_user(self.user)
		name = frappe.local.site
		self.addCleanup(setattr, frappe.local, "site", name)
		frappe.local.site = "staging.example.com"

		self.assertNotEqual(site_id(), site)
		self.assertNotEqual(anonymize_user(self.user), user)

	def test_off_until_the_site_has_a_secret(self):
		remove_encrypted_password("System Settings", "System Settings", "pulse_secret")
		pulse_utils._site_secrets.clear()
		self.addCleanup(pulse_utils._site_secrets.clear)

		self.assertEqual(boot_config(), {"enabled": False})
		capture("test_event", app="frappe")
		self.assertEqual(EventQueue().length, 0)

		create_site_secret()
		made = site_id()
		create_site_secret()
		pulse_utils._site_secrets.clear()
		self.assertEqual(site_id(), made)

	def test_upgrade_drops_events_queued_with_names(self):
		EventQueue().add({"event_name": "old_event", "site": frappe.local.site, "team": self.TEAM})

		drop_queued_pulse_events()

		self.assertEqual(EventQueue().length, 0)


class TestNames(AnonymousPulse):
	"""A name goes out only if a public app ships it; the rest is `custom`."""

	DOCTYPE = "Acme Vendor Visit"
	REPORT = "Acme Secret Report"
	PRIVATE_APP = "acme_integrations"

	def setUp(self):
		super().setUp()
		names.shipped.clear_cache()
		self.addCleanup(names.shipped.clear_cache)
		# the row alone: a real doctype would make a table, and that commits
		doctype = frappe.new_doc("DocType")
		doctype.update({"name": self.DOCTYPE, "custom": 1, "module": "Custom"})
		doctype.db_insert()
		frappe.get_doc(
			{
				"doctype": "Report",
				"report_name": self.REPORT,
				"ref_doctype": "ToDo",
				"report_type": "Report Builder",
				"is_standard": "No",
			}
		).insert(ignore_permissions=True)

	def _queued(self, event="test_event", **kwargs):
		capture(event, **kwargs)
		return next(e for e in EventQueue().get_events() if e["event_name"] == event)

	def test_names_a_public_app_ships_stay(self):
		self.assertEqual(public_name("doctypes", "ToDo"), "ToDo")
		self.assertEqual(
			public_name("reports", "Permitted Documents For User"), "Permitted Documents For User"
		)
		self.assertEqual(public_name("pages", "setup-wizard"), "setup-wizard")
		self.assertEqual(public_name("apps", "frappe"), "frappe")

	def test_the_public_apps_that_send_events_are_public(self):
		# every app of the frappe organisation that calls `capture` today, by the name it passes
		for app in (
			"erpnext hrms crm helpdesk lms insights builder gameplan wiki raven lending "
			"india_payroll taxjar_integration"
		).split():
			self.assertTrue(names.is_public_app(app), app)

	def test_the_opt_in_hook_is_read_by_its_value(self):
		for value, expected in (([1], True), (["1"], True), ([0], False), ([False], False), ([], False)):
			with patch("frappe.get_hooks", return_value=value):
				self.assertEqual(names.is_public_app("acme_integrations"), expected, value)

	def test_the_names_a_private_app_chose_are_custom(self):
		with (
			patch("frappe.get_installed_apps", return_value=["frappe", self.PRIVATE_APP]),
			patch.object(names, "is_public_app", lambda app: app == "frappe"),
		):
			names.shipped.clear_cache()
			self.assertEqual(name_of_app("frappe", "make_demo"), "make_demo")
			self.assertEqual(name_of_app(self.PRIVATE_APP, "connect_acme_erp"), CUSTOM)

	def test_public_names_can_be_asked_for_with_get_and_post(self):
		# a frappe-ui app calls it with POST, Desk with GET
		self.assertIn("POST", frappe.allowed_http_methods_for_whitelisted_func[public_names])
		self.assertIn("GET", frappe.allowed_http_methods_for_whitelisted_func[public_names])

	def test_user_made_records_are_custom(self):
		self.assertEqual(public_name("doctypes", self.DOCTYPE), CUSTOM)
		self.assertEqual(public_name("reports", self.REPORT), CUSTOM)
		self.assertEqual(public_name("pages", "acme-dashboard"), CUSTOM)
		self.assertEqual(public_name("workspaces", None), CUSTOM)

	def test_a_private_app_is_custom_and_a_public_one_that_opts_in_is_not(self):
		with patch("frappe.get_installed_apps", return_value=["frappe", self.PRIVATE_APP]):
			with patch.object(names, "is_public_app", lambda app: app == "frappe"):
				names.shipped.clear_cache()
				self.assertEqual(app_name(self.PRIVATE_APP), CUSTOM)
				self.assertEqual(app_name("frappe"), "frappe")

			with patch.object(names, "is_public_app", lambda app: True):
				names.shipped.clear_cache()
				self.assertEqual(app_name(self.PRIVATE_APP), self.PRIVATE_APP)

	def test_pseudo_apps_are_the_callers_own(self):
		self.assertEqual(app_name("frappe_onboarding"), "frappe_onboarding")
		self.assertEqual(app_name(None), CUSTOM)

	def test_capture_sends_custom_for_what_only_this_site_has(self):
		with (
			patch("frappe.get_installed_apps", return_value=["frappe", self.PRIVATE_APP]),
			patch.object(names, "is_public_app", lambda app: app == "frappe"),
		):
			names.shipped.clear_cache()
			event = self._queued(
				"test_event",
				app="frappe",
				properties={
					"doctype": self.DOCTYPE,
					"app": self.PRIVATE_APP,
					"apps": ["frappe", self.PRIVATE_APP],
				},
			)

		self.assertEqual(event["app"], "frappe")
		self.assertEqual(event["properties"], {"doctype": CUSTOM, "app": CUSTOM, "apps": ["frappe", CUSTOM]})

		event = self._queued("public_event", app="frappe", properties={"doctype": "ToDo"})
		self.assertEqual(event["properties"], {"doctype": "ToDo"})

	def test_capture_doc_of_a_custom_doctype(self):
		capture_doc(frappe.get_doc({"doctype": self.DOCTYPE, "title": "x", "name": "x"}), "Submit")

		self.assertEqual(EventQueue().get_events()[-1]["properties"], {"doctype": CUSTOM, "action": "Submit"})

	def test_a_private_apps_heartbeat_has_no_name_and_no_version(self):
		with (
			patch("frappe.get_installed_apps", return_value=["frappe", self.PRIVATE_APP]),
			patch.object(names, "is_public_app", lambda app: app == "frappe"),
			patch("frappe.utils.telemetry.pulse.app_heartbeat_event.get_app_version", return_value="9.9.9"),
		):
			names.shipped.clear_cache()
			capture_app_heartbeat(self.PRIVATE_APP)

		event = EventQueue().get_events()[-1]
		self.assertEqual(event["app"], CUSTOM)
		self.assertIsNone(event["properties"]["app_version"])
		self.assertNotIn(self.PRIVATE_APP, frappe.as_json(event))

	def test_an_onboarding_and_its_steps_are_public_only_with_a_file_in_a_public_app(self):
		onboarding = frappe.new_doc("Module Onboarding")
		onboarding.update({"name": "Acme Onboarding", "module": "Core", "title": "Acme"})
		onboarding.db_insert()
		step_map = frappe.new_doc("Onboarding Step Map")
		step_map.update(
			{
				"name": "acme-step-map",
				"parent": onboarding.name,
				"parenttype": "Module Onboarding",
				"parentfield": "steps",
				"step": "Acme Step",
			}
		)
		step_map.db_insert()

		names.shipped.clear_cache()
		self.assertEqual(public_name("onboardings", "Acme Onboarding"), CUSTOM)
		self.assertEqual(public_name("steps", "Acme Step"), CUSTOM)

		with patch.object(names.os.path, "exists", return_value=True):
			names.shipped.clear_cache()
			self.assertEqual(public_name("onboardings", "Acme Onboarding"), "Acme Onboarding")
			self.assertEqual(public_name("steps", "Acme Step"), "Acme Step")

	def test_an_event_of_a_private_app_is_not_sent_unless_the_framework_sends_it(self):
		with (
			patch("frappe.get_installed_apps", return_value=["frappe", self.PRIVATE_APP]),
			patch.object(names, "is_public_app", lambda app: app == "frappe"),
		):
			names.shipped.clear_cache()
			# an app that is not installed on this site names itself just the same
			for app in (self.PRIVATE_APP, "acme_portal"):
				capture("acme_invoice_sent", app=app)
				self.assertEqual([e for e in EventQueue().get_events() if e["app"] == app], [])
			self.assertFalse([e for e in EventQueue().get_events() if e["event_name"] == "acme_invoice_sent"])

			event = self._queued("pageview", app=self.PRIVATE_APP)
			self.assertEqual(event["app"], CUSTOM)

		for app in ("frappe", "frappe_onboarding", "setup", "frappe_ui_tours"):
			self.assertEqual(self._queued(f"event_of_{app}", app=app)["app"], app)

	def test_an_event_with_no_app_is_not_sent_unless_the_framework_sends_it(self):
		capture("acme_invoice_sent", properties={"customer": "ACME Ltd"})
		self.assertFalse([e for e in EventQueue().get_events() if e["event_name"] == "acme_invoice_sent"])

		event = self._queued("pageview", properties={"route": "acme/board", "customer": "ACME Ltd"})
		self.assertEqual(event["app"], CUSTOM)
		self.assertEqual(event["properties"], {"route": CUSTOM})

	def test_a_framework_event_of_a_private_app_has_only_its_own_properties(self):
		with (
			patch("frappe.get_installed_apps", return_value=["frappe", self.PRIVATE_APP]),
			patch.object(names, "is_public_app", lambda app: app == "frappe"),
		):
			names.shipped.clear_cache()
			event = self._queued(
				"document_created",
				app=self.PRIVATE_APP,
				properties={"doctype": "ToDo", "action": "Insert", "customer": "ACME Ltd"},
			)

		self.assertEqual(event["properties"], {"doctype": "ToDo", "action": "Insert"})

	def test_a_form_tour_event_is_named_by_the_tour_and_not_by_what_the_request_says(self):
		from frappe.desk.doctype.form_tour.form_tour import update_user_status

		with (
			patch.object(names, "public_name", return_value="Some Tour"),
			patch("frappe.db.get_value", return_value=3),
		):
			update_user_status(
				frappe.as_json({"is_completed": False}),
				frappe.as_json({"parent": "Some Tour", "title": "Acme Ltd steps"}),
			)

		event = EventQueue().get_events()[-1]
		self.assertEqual(event["event_name"], "form_tour_step")
		self.assertEqual(event["properties"], {"tour": "Some Tour", "step": 3, "is_completed": False})
		self.assertNotIn("Acme", frappe.as_json(event))

	def test_a_record_flagged_as_shipped_without_a_folder_in_an_app_is_custom(self):
		# standard and module are fields: a user with a role can set them on a record of their own
		workspace = frappe.new_doc("Workspace")
		workspace.update(
			{"name": "Acme Corp Sales", "label": "Acme Corp Sales", "standard": 1, "module": "Core"}
		)
		workspace.db_insert()

		names.shipped.clear_cache()
		self.assertEqual(public_name("workspaces", "Acme Corp Sales"), CUSTOM)
		self.assertNotIn("Acme Corp Sales", public_names()["workspaces"])

		with patch.object(names, "_folders", return_value={"acme_corp_sales"}):
			names.shipped.clear_cache()
			self.assertEqual(public_name("workspaces", "Acme Corp Sales"), "Acme Corp Sales")

	def test_only_the_site_own_config_turns_the_website_flag_on(self):
		anonymous = site_id()
		# a common_site_config.json value shows in frappe.conf, but not in the site's own file
		with website_flag(1, in_site_config=False):
			self.assertEqual(site_id(), anonymous)
			frappe.set_user("Guest")
			self.assertEqual(boot_config(), {"enabled": False})

		for in_file, expected in (({"pulse_website_analytics": 1}, True), ({}, False)):
			with (
				patch.object(pulse_utils, "get_file_json", return_value=in_file),
				patch.dict(frappe.conf, {"pulse_website_analytics": 1}),
			):
				pulse_utils._set_in_site_config.clear_cache()
				self.assertEqual(pulse_utils.website_analytics(), expected)
		pulse_utils._set_in_site_config.clear_cache()

	def test_public_names_are_for_signed_in_users_and_hold_no_custom_name(self):
		listed = public_names()

		self.assertIn("ToDo", listed["doctypes"])
		self.assertIn("frappe", listed["apps"])
		self.assertEqual(listed["doctypes"], sorted(listed["doctypes"]))
		self.assertNotIn(self.DOCTYPE, frappe.as_json(listed))
		self.assertNotIn(self.REPORT, frappe.as_json(listed))
		frappe.is_whitelisted(public_names)  # a portal user may ask

		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			frappe.is_whitelisted(public_names)

	def test_a_website_does_not_share_user_ids_with_its_anonymous_series(self):
		anonymous = anonymize_user(self.user)
		with website_flag(1):
			self.assertNotEqual(anonymize_user(self.user), anonymous)
			self.assertEqual(site_id(), frappe.local.site)
		with website_flag("False"):
			self.assertEqual(anonymize_user(self.user), anonymous)
			self.assertEqual(site_id(), site_id())
			self.assertRegex(site_id(), r"^site_[a-f0-9]{16}$")


class TestUtils(TestPulseClient):
	def test_parse_interval(self):
		"""Test parsing various interval formats"""
		# Seconds
		self.assertEqual(parse_interval(60), 60)
		self.assertEqual(parse_interval("60"), 60)

		# Minutes, hours, days, weeks
		self.assertEqual(parse_interval("1m"), 60)
		self.assertEqual(parse_interval("1h"), 3600)
		self.assertEqual(parse_interval("1d"), 86400)
		self.assertEqual(parse_interval("1w"), 604800)

		# Invalid formats
		with self.assertRaises(ValueError):
			parse_interval("1x")

	def test_anonymize_user(self):
		"""Test user anonymization"""
		user = "test@example.com"
		anon_user = anonymize_user(user)

		# Should be anonymized and consistent
		self.assertNotEqual(anon_user, user)
		self.assertRegex(anon_user, r"^user_[a-f0-9]{16}$")
		self.assertEqual(anonymize_user(user), anon_user)
		# already anonymized ids pass through
		self.assertEqual(anonymize_user(anon_user), anon_user)

		# Standard users not anonymized
		for standard_user in frappe.STANDARD_USERS:
			self.assertEqual(anonymize_user(standard_user), standard_user)


class TestEventQueueDecoding(TestPulseClient):
	def test_decode_valid_event(self):
		"""Test decoding valid event JSON"""
		eq = EventQueue()

		event = {
			"event_name": "test_event",
			"captured_at": "2026-01-01T00:00:00",
			"app": "frappe",
			"user": "test@example.com",
			"site": "test.localhost",
			"properties": {},
		}

		# Add and retrieve
		eq.add(event)
		event_json = frappe.cache.rpop(eq.queue)

		decoded = eq._decode_event(event_json)
		self.assertIsNotNone(decoded)
		self.assertEqual(decoded["event_name"], "test_event")

	def test_decode_invalid_json(self):
		"""Test decoding invalid JSON"""
		eq = EventQueue()

		# Invalid JSON should return None
		decoded = eq._decode_event(b"invalid json{")
		self.assertIsNone(decoded)


class TestEventKey(TestPulseClient):
	def test_event_key_generation_and_uniqueness(self):
		"""Test event key generation and uniqueness for rate limiting"""
		eq = EventQueue()

		event1 = {
			"event_name": "event_1",
			"app": "frappe",
			"user": "user1@example.com",
			"site": "test.localhost",
		}

		event2 = {
			"event_name": "event_2",
			"app": "frappe",
			"user": "user1@example.com",
			"site": "test.localhost",
		}

		# Test key composition
		key1 = eq._get_event_key(event1)
		self.assertIn("event_1", key1)
		self.assertIn("test.localhost", key1)
		self.assertIn("frappe", key1)

		# Test uniqueness
		key2 = eq._get_event_key(event2)
		self.assertNotEqual(key1, key2)
