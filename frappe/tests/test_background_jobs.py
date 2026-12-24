import io
import json
import logging
import os
import signal
import time
from contextlib import contextmanager
from contextvars import copy_context
from threading import Timer
from unittest.mock import patch

from redis.exceptions import ConnectionError
from rq import Queue
from rq.job import Job
from werkzeug.local import Local

import frappe
from frappe.core.doctype.rq_job.rq_job import remove_failed_jobs
from frappe.core.doctype.rq_worker.rq_worker import RQWorker
from frappe.tests import IntegrationTestCase
from frappe.tests.utils.test_capabilities import TestService, requires_test_service
from frappe.utils.background_jobs import (
	RQ_JOB_FAILURE_TTL,
	RQ_RESULTS_TTL,
	FrappeBaseWorker,
	create_job_id,
	execute_job,
	generate_qname,
	get_jobs,
	get_queue,
	get_queues_timeout,
	get_redis_conn,
	log_rq_as_json,
)


@contextmanager
def keep_signal_handlers():
	"""Put back the handlers a worker replaces when it runs in the process of the test."""
	handlers = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
	try:
		yield
	finally:
		for number, handler in handlers.items():
			signal.signal(number, handler)


class TestBackgroundJobs(IntegrationTestCase):
	@requires_test_service(TestService.BACKGROUND_WORKER)
	def test_remove_failed_jobs(self):
		frappe.enqueue(method="frappe.tests.test_background_jobs.fail_function", queue="short")
		# wait for enqueued job to execute
		time.sleep(2)
		conn = get_redis_conn()
		queues = Queue.all(conn)

		for queue in queues:
			if queue.name == generate_qname("short"):
				fail_registry = queue.failed_job_registry
				self.assertGreater(fail_registry.count, 0)

		remove_failed_jobs()

		for queue in queues:
			if queue.name == generate_qname("short"):
				fail_registry = queue.failed_job_registry
				self.assertEqual(fail_registry.count, 0)

	def test_get_queues_timeout_tolerates_invalid_workers_config(self):
		builtin = {"short", "default", "long"}
		self.addCleanup(get_queues_timeout.cache_clear)

		with patch("frappe.get_conf", return_value={"workers": 8}):
			get_queues_timeout.cache_clear()
			timeouts = get_queues_timeout()
		self.assertEqual(set(timeouts), builtin)

		with patch("frappe.get_conf", return_value={"workers": {"long": 999, "custom": {"timeout": 5000}}}):
			get_queues_timeout.cache_clear()
			timeouts = get_queues_timeout()
		self.assertEqual(timeouts["custom"], 5000)
		self.assertEqual(timeouts["long"], 1500)
		self.assertLessEqual(builtin, set(timeouts))

	def test_rq_job_failure_is_one_json_line_without_arguments(self):
		rq_logger = logging.getLogger("rq")
		handlers = rq_logger.handlers[:]
		rq_logger.handlers.clear()
		self.addCleanup(setattr, rq_logger, "handlers", handlers)
		self.addCleanup(setattr, rq_logger, "propagate", rq_logger.propagate)

		log_rq_as_json()
		log_rq_as_json()
		(handler,) = rq_logger.handlers
		stream = io.StringIO()
		handler.setStream(stream)

		logging.getLogger("rq.worker").error(
			"job %s: exception raised while executing\n%s",
			"job-id",
			"Traceback (most recent call last):\nValueError: boom",
			extra={
				"func": "frappe.ping",
				"arguments": ("arg-secret",),
				"kwargs": {"password": "kwarg-secret"},
			},
		)

		(line,) = stream.getvalue().splitlines()
		record = json.loads(line)
		self.assertEqual(record["logger"], "rq")
		self.assertEqual(record["func"], "frappe.ping")
		self.assertIn("ValueError: boom", record["message"])
		self.assertNotIn("secret", line)
		self.assertFalse(rq_logger.propagate)

	def test_worker_reregisters_after_its_key_expires(self):
		conn = get_redis_conn()
		worker = FrappeBaseWorker([get_queue("short")], connection=conn)
		worker.register_birth()
		# What RQ leaves once the worker key has expired.
		conn.delete(worker.key)
		conn.hset(worker.key, "state", "idle")

		# Short TTL so this worker does not show up in later worker checks.
		worker.heartbeat(timeout=5)

		self.assertIn(worker.name, [w.name for w in RQWorker.get_list()])

	def test_a_stop_does_not_drop_a_job_the_worker_has_just_taken(self):
		"""RQ calls the worker idle until the job starts."""
		queue = Queue(generate_qname("stop"), connection=get_redis_conn())
		self.addCleanup(queue.delete)
		job = queue.enqueue("frappe.ping")
		worker, ran = FrappeBaseWorker([queue], connection=queue.connection), []

		def stop(*args, **kwargs):
			os.kill(os.getpid(), signal.SIGTERM)

		with (
			keep_signal_handlers(),
			patch.object(worker, "reorder_queues", stop),
			patch.object(worker, "execute_job", lambda job, queue: ran.append(job.id)),
		):
			worker.work(with_scheduler=False)

		self.assertEqual(ran, [job.id])
		self.assertEqual(len(queue), 0)

	def test_an_idle_worker_stops_after_one_poll(self):
		queue = Queue(generate_qname("stop"), connection=get_redis_conn())
		self.addCleanup(queue.delete)
		worker = FrappeBaseWorker([queue], connection=queue.connection)
		timer = Timer(0.3, os.kill, (os.getpid(), signal.SIGTERM))

		with keep_signal_handlers(), patch("frappe.utils.background_jobs.JOB_POLL_SECONDS", 1):
			started = time.monotonic()
			timer.start()
			worker.work(with_scheduler=False)

		self.assertLess(time.monotonic() - started, 5)

	def test_enqueue_at_front(self):
		kwargs = {
			"method": "frappe.handler.ping",
			"queue": "short",
		}

		# give worker something to work on first so that get_position doesn't return None
		frappe.enqueue(**kwargs)

		# test enqueue with at_front=True
		low_priority_job = frappe.enqueue(**kwargs)
		high_priority_job = frappe.enqueue(**kwargs, at_front=True)

		# lesser is earlier
		self.assertTrue(high_priority_job.get_position() < low_priority_job.get_position())

	def test_deduplicated_enqueue_runs_directly_in_migrate_without_redis(self):
		calls = []
		with (
			patch("frappe.utils.background_jobs.get_redis_conn", side_effect=ConnectionError),
			patch.dict(frappe.local.flags, in_migrate=True),
			patch("frappe.call", side_effect=lambda method, **kwargs: calls.append(method)),
		):
			frappe.enqueue("frappe.ping", job_id="test-dedup-without-redis", deduplicate=True)
		self.assertEqual(calls, ["frappe.ping"])

		with (
			patch("frappe.utils.background_jobs.get_redis_conn", side_effect=ConnectionError),
			self.assertRaises(ConnectionError),
		):
			frappe.enqueue("frappe.ping", job_id="test-dedup-without-redis", deduplicate=True)

	def test_enqueue_passes_retry_kwarg_to_method(self):
		job = frappe.enqueue("frappe.tests.test_background_jobs.echo_retry", queue="short", retry=3)
		self.assertEqual(job.kwargs["kwargs"]["retry"], 3)
		self.assertIsNone(job.retries_left)

	def test_get_jobs_skips_job_with_renamed_method(self):
		job = frappe.enqueue(method=echo_retry, queue="short")
		stale_job = Job.fetch(job.id, connection=get_redis_conn())
		with (
			patch.dict(globals()),
			patch("frappe.utils.background_jobs.get_running_jobs_in_queue", return_value=[stale_job]),
		):
			del globals()["echo_retry"]
			jobs = get_jobs(site=frappe.local.site, queue="short")
		self.assertNotIn(echo_retry, jobs[frappe.local.site])

	def test_job_translation_resolves_user_language(self):
		real_get_cached_value = frappe.get_cached_value

		def user_language_de(doctype, name, fieldname=None, *args, **kwargs):
			if doctype == "User" and fieldname == "language":
				return "de"
			return real_get_cached_value(doctype, name, fieldname, *args, **kwargs)

		frappe.local.job = frappe._dict(user="Administrator")
		self.addCleanup(delattr, frappe.local, "job")
		original_lang = frappe.local.lang
		self.addCleanup(setattr, frappe.local, "lang", original_lang)
		frappe.local.lang = "en"

		with patch("frappe.get_cached_value", side_effect=user_language_de):
			frappe._("Home")

		self.assertEqual(frappe.local.lang, "de")

	def test_job_hooks(self):
		self.addCleanup(lambda: _test_JOB_HOOK.clear())
		with (
			freeze_local() as locals,
			frappe.init_site(locals.site),
			patch("frappe.get_hooks", patch_job_hooks),
		):
			frappe.connect()
			self.assertIsNone(_test_JOB_HOOK.get("before_job"))
			r = execute_job(
				site=frappe.local.site,
				user="Administrator",
				method="frappe.handler.ping",
				event=None,
				job_name="frappe.handler.ping",
				is_async=True,
				kwargs={},
			)
			self.assertEqual(r, "pong")
			self.assertLess(_test_JOB_HOOK.get("before_job"), _test_JOB_HOOK.get("after_job"))

	def test_async_job_flushes_sentry_events(self):
		with (
			freeze_local() as locals,
			frappe.init_site(locals.site),
			patch.dict(os.environ, {"FRAPPE_SENTRY_DSN": "https://publickey@sentry.example.com/1"}),
			patch("sentry_sdk.flush") as flush_sentry,
		):
			frappe.connect()
			execute_job(
				site=frappe.local.site,
				method="frappe.handler.ping",
				event=None,
				job_name="frappe.handler.ping",
				is_async=True,
				kwargs={},
			)

		flush_sentry.assert_called_once_with()

	def test_job_retries_framework_deadlock_errors(self):
		attempts = 0

		def locked_once():
			nonlocal attempts
			attempts += 1
			if attempts == 1:
				raise frappe.QueryDeadlockError("database is locked")
			return "completed"

		with (
			patch.object(frappe.db, "rollback") as rollback,
			patch.object(frappe.db, "commit") as commit,
			patch("frappe.utils.background_jobs.time.sleep") as sleep,
			patch("frappe.utils.background_jobs.frappe.destroy"),
			patch("frappe.utils.background_jobs.frappe.get_hooks", return_value=[]),
		):
			result = execute_job(
				site=frappe.local.site,
				method=locked_once,
				event=None,
				job_name="locked-once",
				kwargs={},
				is_async=False,
			)

		self.assertEqual(result, "completed")
		self.assertEqual(attempts, 2)
		rollback.assert_called_once_with(chain=True)
		commit.assert_called_once_with(chain=True)
		sleep.assert_called_once_with(1)

	def test_async_job_retry_keeps_cleanup_context(self):
		attempts = 0
		after_job_calls = 0
		database_class = type(frappe.local.db)
		site = frappe.local.site

		def record_after_job():
			nonlocal after_job_calls
			after_job_calls += 1

		def locked_once():
			nonlocal attempts
			attempts += 1
			if attempts == 1:
				raise frappe.QueryDeadlockError("database is locked")
			frappe.local.job.after_job.add(record_after_job)
			return "completed"

		with (
			patch.object(database_class, "rollback"),
			patch.object(database_class, "commit"),
			patch("frappe.utils.background_jobs.time.sleep"),
			patch("frappe.utils.background_jobs.frappe.get_hooks", return_value=[]),
		):
			result = copy_context().run(
				execute_job,
				site,
				locked_once,
				None,
				"async-locked-once",
				{},
				is_async=True,
			)

		self.assertEqual(result, "completed")
		self.assertEqual(attempts, 2)
		self.assertEqual(after_job_calls, 1)

	def test_job_retry_preserves_user(self):
		def locked_once():
			raise frappe.QueryDeadlockError("database is locked")

		with (
			patch("frappe.utils.background_jobs.execute_job", return_value="completed") as retry_job,
			patch("frappe.utils.background_jobs.time.sleep"),
			patch("frappe.utils.background_jobs.frappe.destroy"),
			patch("frappe.utils.background_jobs.frappe.get_hooks", return_value=[]),
		):
			result = execute_job(
				site=frappe.local.site,
				user="test@example.com",
				method=locked_once,
				event=None,
				job_name="locked-once-as-user",
				is_async=False,
				kwargs={},
			)

		self.assertEqual(result, "completed")
		retry_job.assert_called_once_with(
			frappe.local.site,
			locked_once,
			None,
			"locked-once-as-user",
			{},
			user="test@example.com",
			is_async=False,
			retry=1,
		)

	def test_sync_job_does_not_leave_job_context_behind(self):
		with self.set_user("test@example.com"):
			execute_job(frappe.local.site, "frappe.ping", None, "ping", {}, is_async=False)
			self.assertFalse(hasattr(frappe.local, "job"))

			with (
				patch("frappe.get_hooks", return_value=["frappe.tests.test_background_jobs.fail_function"]),
				self.assertRaises(ZeroDivisionError),
			):
				execute_job(frappe.local.site, "frappe.ping", None, "ping", {}, is_async=False)
			self.assertFalse(hasattr(frappe.local, "job"))


def echo_retry(retry=None):
	return retry


def fail_function():
	return 1 / 0


_test_JOB_HOOK = {}


def before_job(*args, **kwargs):
	_test_JOB_HOOK["before_job"] = time.time()


def after_job(*args, **kwargs):
	_test_JOB_HOOK["after_job"] = time.time()


@contextmanager
def freeze_local():
	locals = frappe.local
	frappe.local = Local()
	try:
		yield locals
	finally:
		# without the restore, every test running after this one in the same
		# process sees an unbound frappe.local and fails
		frappe.local = locals


_real_get_hooks = frappe.get_hooks


def patch_job_hooks(event: str, *args, **kwargs):
	test_hooks = {
		"before_job": ["frappe.tests.test_background_jobs.before_job"],
		"after_job": ["frappe.tests.test_background_jobs.after_job"],
	}
	if event in test_hooks:
		return test_hooks[event]
	# anything else the job execution looks up (e.g. typing_validations'
	# require_type_annotated_api_methods) must behave as usual
	return _real_get_hooks(event, *args, **kwargs)
