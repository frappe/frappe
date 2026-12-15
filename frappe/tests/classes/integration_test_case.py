import copy
import faulthandler
import itertools
import logging
import sys
from contextlib import AbstractContextManager, contextmanager
from types import MappingProxyType

import frappe
from frappe.cache_manager import _flush_pending_doctype_cache_clears, clear_defaults_cache
from frappe.database.utils import get_query_type
from frappe.model.document import _flush_pending_document_cache_clears
from frappe.utils import CallbackManager, cint

from ..utils.generators import get_missing_records_module_overrides, make_test_records
from .unit_test_case import UnitTestCase

logger = logging.Logger(__file__)

STUCK_TEST_THRESHOLD = 5 * 60


class IntegrationTestCase(UnitTestCase):
	"""Integration test class for Frappe tests.

	Key features:
	- Automatic database setup and teardown
	- Utilities for managing database connections
	- Context managers for query counting and Redis call monitoring
	- Lazy loading of test record dependencies

	Note: If you override `setUpClass`, make sure to call `super().setUpClass()`
	to maintain the functionality of this base class.

	Each test's uncommitted writes are rolled back after its cleanups run, back to the state
	`setUpClass` left. Uncommitted class fixtures are rolled back when the class ends.
	"""

	TEST_SITE = "test_site"

	SHOW_TRANSACTION_COMMIT_WARNINGS = False
	maxDiff = 10_000  # prints long diffs but useful in CI

	@classmethod
	def setUpClass(cls) -> None:
		if getattr(cls, "_integration_test_case_class_setup_done", None):
			return
		super().setUpClass()

		# Site initialization
		cls.TEST_SITE = getattr(frappe.local, "site", None) or cls.TEST_SITE
		frappe.init(cls.TEST_SITE)
		cls.ADMIN_PASSWORD = frappe.get_conf(cls.TEST_SITE).admin_password

		cls._primary_connection = frappe.local.db
		cls._secondary_connection = None

		# Create test record dependencies
		cls._newly_created_test_records = []
		if cls.doctype and cls.doctype not in frappe.local.test_objects:
			cls._newly_created_test_records += make_test_records(cls.doctype)
		elif not cls.doctype:
			to_add, ignore = get_missing_records_module_overrides(cls.module)
			if ignore:
				raise NotImplementedError(
					f"IGNORE_TEST_RECORD_DEPENDENCIES is only implement for test modules within a doctype folder {cls.module} {cls.doctype}"
				)
			for doctype in to_add:
				cls._newly_created_test_records += make_test_records(doctype)
		# flush changes done so far to avoid flake
		frappe.db.commit()
		cls.globalTestRecords = MappingProxyType(frappe.local.test_objects)
		if cls.SHOW_TRANSACTION_COMMIT_WARNINGS:
			frappe.db.before_commit.add(_commit_watcher)

		# enqueue teardown actions (executed in LIFO order)
		cls.addClassCleanup(_restore_ctx_locals, copy.deepcopy(frappe.local.flags))
		cls.addClassCleanup(_rollback_db)
		cls._integration_test_case_class_setup_done = True

	@classmethod
	def tearDownClass(cls) -> None:
		# Add any necessary teardown code here
		super().tearDownClass()

	def setUp(self) -> None:
		faulthandler.dump_traceback_later(STUCK_TEST_THRESHOLD, file=sys.__stderr__)
		self.addCleanup(faulthandler.cancel_dump_traceback_later)
		super().setUp()
		# Add any per-test setup code here

	def tearDown(self) -> None:
		# Add any per-test teardown code here
		super().tearDown()

	def run(self, result=None):
		# a test can run another test inside it, so each run needs its own savepoint
		self._savepoint = f"{_TEST_SAVEPOINT}_{next(_savepoint_ids)}"
		frappe.db.savepoint(self._savepoint)
		self._queued_callbacks = {name: len(getattr(frappe.db, name)) for name in _TRANSACTION_CALLBACKS}
		self._webhook_queue_length = len(getattr(frappe.local, "_webhook_queue", None) or [])
		return super().run(result)

	def doCleanups(self) -> bool:
		try:
			return super().doCleanups()
		finally:
			_rollback_test(
				self._savepoint,
				getattr(self, "_queued_callbacks", None),
				getattr(self, "_webhook_queue_length", 0),
			)
			frappe.local.request_cache.clear()

	@contextmanager
	def primary_connection(self) -> AbstractContextManager[None]:
		"""Switch to primary DB connection

		This is used for simulating multiple users performing actions by simulating two DB connections"""
		try:
			current_conn = frappe.local.db
			frappe.local.db = self._primary_connection
			yield
		finally:
			frappe.local.db = current_conn

	@contextmanager
	def secondary_connection(self) -> AbstractContextManager[None]:
		"""Switch to secondary DB connection."""
		# read before connect(), which rebinds frappe.local.db
		current_conn = frappe.local.db
		if self._secondary_connection is None:
			frappe.connect()  # get second connection
			self._secondary_connection = frappe.local.db

		try:
			frappe.local.db = self._secondary_connection
			yield
		finally:
			frappe.local.db = current_conn
			self.addCleanup(self._rollback_connections)

	def _rollback_connections(self) -> None:
		self._primary_connection.rollback()
		self._secondary_connection.rollback()

	@contextmanager
	def assertQueryCount(self, count: int, query_type: tuple[str] | None = None):
		queries = []

		def _sql_with_count(*args, **kwargs):
			ret = orig_sql(*args, **kwargs)
			queries.append(str(args[0].last_query))
			return ret

		try:
			orig_sql = frappe.db.__class__.sql
			frappe.db.__class__.sql = _sql_with_count
			yield
			if query_type:
				queries = [q for q in queries if get_query_type(q) in query_type]
			self.assertLessEqual(len(queries), count, msg="Queries executed: \n" + "\n\n".join(queries))
		finally:
			frappe.db.__class__.sql = orig_sql

	@contextmanager
	def assertRedisCallCounts(self, count: int, *, exact=False) -> AbstractContextManager[None]:
		from frappe.utils.redis_wrapper import RedisWrapper

		commands = []

		def execute_command_and_count(*args, **kwargs):
			ret = orig_execute(*args, **kwargs)
			key_len = 2
			if "H" in args[1]:
				key_len = 3
			commands.append((args)[1 : key_len + 1])
			return ret

		try:
			orig_execute = RedisWrapper.execute_command
			RedisWrapper.execute_command = execute_command_and_count
			yield
			msg = "commands executed: \n" + "\n".join(str(c) for c in commands)
			if exact:
				self.assertEqual(len(commands), count, msg=msg)
			else:
				self.assertLessEqual(len(commands), count, msg=msg)
		finally:
			RedisWrapper.execute_command = orig_execute

	@contextmanager
	def assertRowsRead(self, count: int) -> AbstractContextManager[None]:
		rows_read = 0

		def _sql_with_count(*args, **kwargs):
			nonlocal rows_read

			ret = orig_sql(*args, **kwargs)
			# count of last touched rows as per DB-API 2.0 https://peps.python.org/pep-0249/#rowcount
			rows_read += cint(frappe.db._cursor.rowcount)
			return ret

		try:
			orig_sql = frappe.db.sql
			frappe.db.sql = _sql_with_count
			yield
			self.assertLessEqual(rows_read, count, msg="Queries read more rows than expected")
		finally:
			# assigning the original back would keep `sql` on the instance and hide patches on the class
			vars(frappe.db).pop("sql", None)


def _commit_watcher():
	import traceback

	logger.warning("Transaction committed during tests.")
	traceback.print_stack(limit=10)


_TEST_SAVEPOINT = "integration_test"
_savepoint_ids = itertools.count()
_TRANSACTION_CALLBACKS = ("before_commit", "after_commit", "before_rollback", "after_rollback")
_PENDING_CACHE_CLEARS = (
	("_pending_doctype_cache_clears", _flush_pending_doctype_cache_clears),
	("_pending_doc_cache_clears", _flush_pending_document_cache_clears),
)


def _rollback_test(savepoint, queued_callbacks, webhook_queue_length=0):
	"""Undo the test's uncommitted writes, keeping what `setUpClass` left uncommitted.

	Runs the rollback callbacks the test queued, which clear caches and remove written files, and
	drops its commit callbacks. A commit or a full rollback during the test releases the savepoint,
	so roll back fully then.
	"""
	queued_callbacks = queued_callbacks or dict.fromkeys(_TRANSACTION_CALLBACKS, 0)
	added = {name: getattr(frappe.db, name).cut(queued_callbacks[name]) for name in _TRANSACTION_CALLBACKS}
	try:
		_run_callbacks(added["before_rollback"])
		frappe.db.rollback(save_point=savepoint)
		# rolling back keeps the savepoint, and each one held open is a subtransaction on Postgres
		frappe.db.release_savepoint(savepoint)
	except Exception:
		_rollback_db()
		rolled_back_fully = True
	else:
		frappe.db.value_cache.clear()
		rolled_back_fully = False
	_run_callbacks(added["after_rollback"])
	# a cache clear queued before the test, such as by `setUpClass`, also covers what the test
	# changed and was not cut above; run it now and keep it pending for the end of the class
	for pending, flush in _PENDING_CACHE_CLEARS:
		items = getattr(frappe.db, pending, None)
		flush()
		setattr(frappe.db, pending, items)
	# the flush of the webhooks the test queued was dropped above, and is queued again only once
	# the queue is empty
	if getattr(frappe.local, "_webhook_queue", None):
		keep = 0 if rolled_back_fully else webhook_queue_length
		frappe.local._webhook_queue = frappe.local._webhook_queue[:keep]
	# defaults are cached outside the database, so a rolled back change would stay cached; read them
	# again, as code that runs before connecting, like a job's init, expects them cached
	clear_defaults_cache()
	for parent in ("__default", "__global"):
		frappe.defaults.get_defaults_for(parent)
	if rolled_back_fully:
		# end the read above, so the next test starts its own snapshot
		frappe.db.rollback()


def _run_callbacks(functions):
	callbacks = CallbackManager()
	for function in functions:
		callbacks.add(function)
	frappe.db.run_after_transaction_callbacks(callbacks)


def _rollback_db():
	frappe.db.value_cache.clear()
	frappe.db.rollback()


def _restore_ctx_locals(flags):
	frappe.local.flags = flags
	frappe.local.error_log = []
	frappe.local.message_log = []
	frappe.local.debug_log = []
	frappe.local.conf = frappe._dict(frappe.get_site_config())
	frappe.local.response = frappe._dict({"docs": []})
	frappe.local.cache = {}
	frappe.local.lang = "en"
	frappe.local.preload_assets = {"style": [], "script": [], "icons": []}

	if hasattr(frappe.local, "request"):
		delattr(frappe.local, "request")
