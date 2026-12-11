import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch

import click
from click.testing import CliRunner

import frappe
from frappe.commands.testing import _parse_shard, run_tests
from frappe.testing.config import TestParameters
from frappe.testing.discovery import TestRunnerError
from frappe.testing.parallel import (
	ModuleTarget,
	WorkerSite,
	WorkerSpec,
	WorkQueue,
	_check_xmlrunner,
	_filter_mariadb_dump,
	_load_lightmode_module_suite,
	_sqlite_shm_root,
	apply_module_timings,
	cleanup_worker_sites,
	clone_sqlite_worker_site,
	discover_app_test_modules,
	discover_doctype_test_modules,
	load_module_list,
	load_module_timings,
	merge_junit_xml,
	provision_worker_sites,
	retry_failed_tests,
	run_parallel,
	run_worker,
	select_shard,
	write_module_timings,
)
from frappe.tests import UnitTestCase
from frappe.utils.bench_helper import CliCtxObj


def _make_site(sites_path: Path, name: str, cfg: dict) -> Path:
	site_dir = sites_path / name
	site_dir.mkdir(parents=True, exist_ok=True)
	(site_dir / "site_config.json").write_text(json.dumps(cfg), encoding="utf-8")
	return site_dir


class TestParallelTests(UnitTestCase):
	def test_work_queue_distributes_each_module_once_and_honors_stop(self):
		with tempfile.TemporaryDirectory() as tmp:
			queue = WorkQueue(Path(tmp))
			targets = [ModuleTarget(app="frappe", module=f"frappe.tests.test_{i}") for i in range(40)]
			queue.initialize(targets)
			loaded = queue.load_targets()

			def drain():
				claimed = []
				while (item := queue.take_next(loaded)) is not None:
					claimed.append(item["module"])
				return claimed

			with ThreadPoolExecutor(max_workers=4) as pool:
				results = [f.result() for f in [pool.submit(drain) for _ in range(4)]]

			all_claimed = [m for batch in results for m in batch]
			self.assertEqual((len(all_claimed), len(set(all_claimed))), (40, 40))

			queue.initialize(targets)
			self.assertEqual(queue.take_next(loaded)["module"], "frappe.tests.test_0")
			queue.signal_stop()
			self.assertIsNone(queue.take_next(loaded))

	def test_discover_app_test_modules_filters_and_sorts_largest_first(self):
		with tempfile.TemporaryDirectory() as tmp:
			app_dir = Path(tmp) / "sample_app" / "sample_app"
			for rel, content in [
				("tests/test_small.py", "x = 1\n"),
				("tests/test_large.py", "x = 1\n" * 200),
				("tests/test_runner.py", "x = 1\n"),
				("tests/helper.py", "x = 1\n"),
				("node_modules/test_ignored.py", "x = 1\n"),
				("public/test_ignored.py", "x = 1\n"),
				(".hidden/test_ignored.py", "x = 1\n"),
				("doctype/doctype/boilerplate/test_ignored.py", "x = 1\n"),
			]:
				path = app_dir / rel
				path.parent.mkdir(parents=True, exist_ok=True)
				path.write_text(content, encoding="utf-8")

			with patch.object(frappe, "get_app_path", return_value=str(app_dir)):
				discovered = discover_app_test_modules(["sample_app"])

			self.assertEqual(
				[item.module for item in discovered],
				["sample_app.tests.test_large", "sample_app.tests.test_small"],
			)

	def test_discover_doctype_test_modules_rejects_app_mismatch(self):
		fake_db = MagicMock()
		fake_db.get_value.side_effect = ["Core", "frappe"]
		original_db = getattr(frappe.local, "db", None)
		frappe.local.db = fake_db
		try:
			with self.assertRaises(TestRunnerError):
				discover_doctype_test_modules(["User"], app="erpnext")
		finally:
			frappe.local.db = original_db

	def test_clone_sqlite_worker_site_uses_temp_sites_path_and_skips_files(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp)
			live_sites, temp_sites = root / "live_sites", root / "temp_sites"
			source_dir = _make_site(
				live_sites,
				"primary.localhost",
				{"db_type": "sqlite", "db_name": "primary_db", "allow_tests": True},
			)
			for rel, data in [
				("public/files/large.bin", b"secret"),
				("private/backups/old.sql", b"dump"),
			]:
				p = source_dir / rel
				p.parent.mkdir(parents=True, exist_ok=True)
				p.write_bytes(data)
			(live_sites / "common_site_config.json").write_text("{}", encoding="utf-8")
			(live_sites / "apps.txt").write_text("frappe\n", encoding="utf-8")

			source_db = source_dir / "db" / "primary_db.db"
			source_db.parent.mkdir(parents=True)
			with closing(sqlite3.connect(source_db)) as writer:
				writer.execute("PRAGMA journal_mode=WAL")
				writer.execute("PRAGMA wal_autocheckpoint=0")
				writer.execute("CREATE TABLE items (name TEXT)")
				writer.execute("INSERT INTO items VALUES ('from-wal')")
				writer.commit()
				mtime_before = source_db.stat().st_mtime_ns
				worker_site = clone_sqlite_worker_site(live_sites, temp_sites, "primary.localhost", 2)
				self.assertEqual(source_db.stat().st_mtime_ns, mtime_before)

			self.assertEqual(worker_site.sites_path, temp_sites)
			self.assertTrue((temp_sites.parent / "logs").is_dir())
			self.assertEqual(list(live_sites.glob("primary.localhost-worker-*")), [])
			self.assertTrue((temp_sites / "common_site_config.json").is_symlink())
			self.assertTrue((temp_sites / "apps.txt").is_symlink())

			cloned_dir = temp_sites / worker_site.name
			self.assertFalse((cloned_dir / "public" / "files" / "large.bin").exists())
			self.assertFalse((cloned_dir / "private" / "backups" / "old.sql").exists())

			cloned_cfg = json.loads((cloned_dir / "site_config.json").read_text(encoding="utf-8"))
			self.assertNotEqual(cloned_cfg["db_name"], "primary_db")
			with closing(sqlite3.connect(cloned_dir / "db" / f"{cloned_cfg['db_name']}.db")) as reader:
				self.assertEqual(reader.execute("SELECT name FROM items").fetchall(), [("from-wal",)])

			shm_dir = worker_site.shm_dir
			if shm_dir is not None:
				self.assertTrue((cloned_dir / "db").is_symlink())
				self.assertTrue(shm_dir.is_dir())
			cleanup_worker_sites([worker_site], live_sites, "primary.localhost")
			if shm_dir is not None:
				self.assertFalse(shm_dir.exists())

			self.assertIsNone(_sqlite_shm_root(temp_sites, min_free_bytes=10**18))

	def test_provision_worker_sites_validation_and_backends(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp)
			sites_path, temp_sites = root / "sites", root / "temp_sites"
			_make_site(
				sites_path,
				"mariadb1.local",
				{"db_type": "mariadb", "db_name": "m1", "db_password": "pw", "allow_tests": True},
			)
			_make_site(
				sites_path,
				"pg1.local",
				{
					"db_type": "postgres",
					"db_name": "p1",
					"db_password": "pw",
					"db_port": 5432,
					"allow_tests": True,
				},
			)
			_make_site(
				sites_path, "disabled.local", {"db_type": "mariadb", "db_name": "m3", "allow_tests": False}
			)
			sqlite_dir = _make_site(
				sites_path, "sqlite1.local", {"db_type": "sqlite", "db_name": "s1", "allow_tests": True}
			)
			(sqlite_dir / "db").mkdir()
			with closing(sqlite3.connect(sqlite_dir / "db" / "s1.db")) as conn:
				conn.execute("CREATE TABLE t (id INTEGER)")
				conn.commit()

			redis_procs = []

			def fake_start_redis():
				proc = MagicMock()
				proc.poll.side_effect = [None, None, 0]
				redis_procs.append(proc)
				return f"redis://127.0.0.1:{14000 + len(redis_procs)}", proc

			with (
				patch("frappe.testing.parallel._start_ephemeral_redis", side_effect=fake_start_redis),
				patch.dict(os.environ, {}, clear=False),
			):
				os.environ.pop("CI", None)
				with self.assertRaises(click.UsageError):
					provision_worker_sites("missing.local", 2, sites_path, temp_sites, root, [], {})
				with self.assertRaises(click.UsageError):
					provision_worker_sites("disabled.local", 2, sites_path, temp_sites, root, [], {})

				sqlite_workers: list[WorkerSite] = []
				with patch("frappe.testing.parallel._preseed_test_database") as preseed_mock:
					provision_worker_sites(
						"sqlite1.local",
						1,
						sites_path,
						temp_sites,
						root,
						[],
						{},
						preseed_apps=["frappe"],
					)
					preseed_mock.assert_not_called()

					provision_worker_sites(
						"sqlite1.local",
						3,
						sites_path,
						temp_sites,
						root,
						sqlite_workers,
						{},
						preseed_apps=["frappe"],
					)
					preseed_mock.assert_called_once_with("sqlite1.local", sites_path, ["frappe"])
				self.assertEqual(len(sqlite_workers), 3)
				self.assertFalse(sqlite_workers[0].is_ephemeral)
				self.assertIsNone(sqlite_workers[0].redis_process)
				self.assertTrue(
					all(
						ws.is_ephemeral and ws.sites_path == temp_sites and ws.redis_process is not None
						for ws in sqlite_workers[1:]
					)
				)
				worker_redis_urls = [
					json.loads((temp_sites / ws.name / "site_config.json").read_text(encoding="utf-8"))[
						"redis_cache"
					]
					for ws in sqlite_workers[1:]
				]
				self.assertEqual(len(set(worker_redis_urls)), 2)
				cleanup_worker_sites(sqlite_workers, sites_path, "sqlite1.local")
				self.assertTrue(all(p.terminate.called for p in redis_procs))

			fake_dbman = MagicMock()
			fake_dump_proc = MagicMock(
				stdout=io.BytesIO(
					b"/*M!999999\\- enable the sandbox mode */\nCREATE DEFINER=`root`@`localhost` VIEW v AS SELECT 1;\n"
				)
			)
			fake_dump_proc.wait.return_value = 0
			fake_dump_proc.poll.return_value = 0
			mariadb_workers: list[WorkerSite] = []
			mariadb_creds: dict[str, str | None] = {}
			with (
				patch("frappe.testing.parallel._start_ephemeral_redis", side_effect=fake_start_redis),
				patch(
					"frappe.testing.parallel._find_binary",
					side_effect=["/usr/bin/mariadb-dump", "/usr/bin/mariadb"],
				),
				patch("frappe.testing.parallel.subprocess.Popen", return_value=fake_dump_proc),
				patch("frappe.testing.parallel.subprocess.run") as run_mock,
				patch("frappe.database.mariadb.setup_db.get_root_connection", return_value=MagicMock()),
				patch("frappe.database.db_manager.DbManager", return_value=fake_dbman),
				patch.object(frappe, "init"),
				patch.object(frappe, "destroy"),
			):
				provision_worker_sites(
					"mariadb1.local", 3, sites_path, temp_sites, root, mariadb_workers, mariadb_creds
				)
				self.assertEqual(
					(len(mariadb_workers), fake_dbman.create_database.call_count, run_mock.call_count),
					(3, 2, 2),
				)
				dump_bytes = (root / "source.sql").read_bytes()
				self.assertNotIn(b"sandbox mode", dump_bytes)
				self.assertNotIn(b"DEFINER=", dump_bytes)

				unsafe = WorkerSite("unsafe", temp_sites, "mariadb", "production_db", "production_db", True)
				cleanup_worker_sites(
					[*mariadb_workers, unsafe], sites_path, "mariadb1.local", root_creds=mariadb_creds
				)
				self.assertEqual(fake_dbman.drop_database.call_count, 2)

			fake_pg_conn, fake_pg_drop, fake_pg_owner = MagicMock(), MagicMock(), MagicMock()
			fake_pg_setup = ModuleType("frappe.database.postgres.setup_db")
			fake_pg_setup.get_root_connection = lambda: fake_pg_conn
			fake_pg_setup._get_server_version = lambda _conn: 160000
			fake_pg_setup._drop_database = fake_pg_drop
			fake_pg_setup._set_database_owner = fake_pg_owner
			fake_psycopg = ModuleType("psycopg")
			fake_psycopg.sql = MagicMock()
			pg_workers: list[WorkerSite] = []
			pg_creds: dict[str, str | None] = {}
			with (
				patch("frappe.testing.parallel._start_ephemeral_redis", side_effect=fake_start_redis),
				patch.dict(
					sys.modules, {"psycopg": fake_psycopg, "frappe.database.postgres.setup_db": fake_pg_setup}
				),
				patch.object(frappe, "init"),
				patch.object(frappe, "destroy"),
			):
				provision_worker_sites("pg1.local", 3, sites_path, temp_sites, root, pg_workers, pg_creds)
				self.assertEqual(
					(len(pg_workers), fake_pg_conn.execute_query.call_count, fake_pg_owner.call_count),
					(3, 2, 2),
				)
				self.assertTrue(all(ws.db_user is None for ws in pg_workers[1:]))
				cleanup_worker_sites(pg_workers, sites_path, "pg1.local", root_creds=pg_creds)
				self.assertEqual(fake_pg_drop.call_count, 2)

	def test_filter_mariadb_dump_strips_sandbox_and_definer(self):
		src = io.BytesIO(
			b"/*M!999999\\- enable the sandbox mode */\n"
			b"CREATE DEFINER=`_abc`@`%` TRIGGER t BEFORE INSERT ON x FOR EACH ROW BEGIN END;\n"
			b"INSERT INTO x VALUES (1);\n"
		)
		dst = io.BytesIO()
		_filter_mariadb_dump(src, dst)
		self.assertEqual(
			dst.getvalue(),
			b"CREATE TRIGGER t BEFORE INSERT ON x FOR EACH ROW BEGIN END;\nINSERT INTO x VALUES (1);\n",
		)

	def test_merge_junit_xml_combines_concatenated_worker_fragments(self):
		with tempfile.TemporaryDirectory() as tmp:
			tmp_dir = Path(tmp)
			part1, part2, output = tmp_dir / "w0.xml", tmp_dir / "w1.xml", tmp_dir / "merged.xml"
			part1.write_text(
				'<?xml version="1.0" encoding="UTF-8"?><testsuite name="suite_a" tests="1"/>'
				'<?xml version="1.0" encoding="UTF-8"?><testsuite name="suite_b" tests="1"/>',
				encoding="utf-8",
			)
			part2.write_text(
				'<?xml version="1.0" encoding="UTF-8"?><testsuites><testsuite name="suite_c" tests="1"/></testsuites>',
				encoding="utf-8",
			)
			merge_junit_xml([part1, part2, tmp_dir / "missing.xml"], output)
			root = ET.parse(output).getroot()
			self.assertEqual(root.tag, "testsuites")
			self.assertEqual([c.attrib["name"] for c in root], ["suite_a", "suite_b", "suite_c"])

	def test_check_xmlrunner_warns_and_disables_when_missing(self):
		with patch.dict(sys.modules, {"xmlrunner": None}):
			self.assertIsNone(_check_xmlrunner("/tmp/out.xml"))

	def test_lightmode_module_suite_filters_single_module_with_tests(self):
		mod = ModuleType("frappe.tests._fake_lightmode_mod")

		class SampleCase(unittest.TestCase):
			def test_one(self):
				pass

			def test_two(self):
				pass

		SampleCase.__module__ = mod.__name__
		mod.SampleCase = SampleCase
		params = TestParameters(app="frappe", module=mod.__name__, tests=("test_one",))
		with patch.dict(sys.modules, {mod.__name__: mod}):
			self.assertEqual(_load_lightmode_module_suite(mod.__name__, params).countTestCases(), 1)

	def test_run_tests_cli_workers_flag_auto_and_fallback(self):
		context = CliCtxObj(sites=["test.local"], force=False, profile=False, verbose=False)
		with (
			patch.object(frappe, "init"),
			patch.object(frappe, "conf", frappe._dict(allow_tests=True)),
			patch("frappe.testing.parallel.run_parallel", return_value=True) as parallel_runner,
			patch("frappe.commands.testing.main") as single_main,
			patch("frappe.coverage.CodeCoverage") as code_coverage,
			patch("frappe.commands.testing.os.cpu_count", return_value=4),
		):
			self.assertNotEqual(
				CliRunner().invoke(run_tests, ["--workers", "2", "--debug"], obj=context).exit_code, 0
			)
			self.assertNotEqual(CliRunner().invoke(run_tests, ["--workers", "0"], obj=context).exit_code, 0)

			ok = CliRunner().invoke(
				run_tests, ["--app", "frappe", "--workers", "auto", "--coverage"], obj=context
			)
			self.assertEqual(ok.exit_code, 0, ok.output)
			self.assertEqual(parallel_runner.call_args.kwargs["workers"], 4)
			self.assertTrue(parallel_runner.call_args.kwargs["coverage"])
			single_main.assert_not_called()
			code_coverage.assert_not_called()

		with (
			patch.object(frappe, "init"),
			patch.object(frappe, "conf", frappe._dict(allow_tests=True)),
			patch("frappe.testing.parallel.run_parallel", return_value=False),
			patch("frappe.commands.testing.main") as single_main,
		):
			self.assertEqual(
				CliRunner().invoke(run_tests, ["--app", "frappe", "--workers", "2"], obj=context).exit_code, 0
			)
			single_main.assert_called_once()

	def test_run_parallel_rejects_force_and_falls_back_on_case(self):
		with self.assertRaises(click.UsageError):
			run_parallel(site="test.local", workers=2, force=True)
		self.assertFalse(run_parallel(site="test.local", workers=2, case="SomeTestCase"))

	def test_run_worker_inits_before_clear_log_prepares_once_and_honors_failfast(self):
		class PassingTest(unittest.TestCase):
			def test_ok(self):
				frappe.local.request = object()
				frappe.local.system_settings = object()
				frappe.local.role_permissions = {"User": []}

		class FailingTest(unittest.TestCase):
			def test_fail(self):
				self.fail("boom")

		suites = {
			"sample.test_one": unittest.TestLoader().loadTestsFromTestCase(PassingTest),
			"sample.test_two": unittest.TestLoader().loadTestsFromTestCase(FailingTest),
			"sample.test_three": unittest.TestLoader().loadTestsFromTestCase(PassingTest),
		}
		call_order = []

		with tempfile.TemporaryDirectory() as tmp:
			tmp_dir = Path(tmp)
			queue = WorkQueue(tmp_dir)
			queue.initialize([ModuleTarget(app="sample", module=m) for m in suites])
			summary_file = tmp_dir / "summary.json"
			spec = WorkerSpec(
				worker_id=0,
				site=frappe.local.site,
				sites_path=tmp,
				queue_dir=tmp,
				app="sample",
				failfast=True,
				summary_file=str(summary_file),
			)
			fake_db = MagicMock()
			original_db = getattr(frappe.local, "db", None)
			frappe.local.db = fake_db
			try:
				with (
					patch.object(frappe, "init", side_effect=lambda *a, **kw: call_order.append("init")),
					patch.object(frappe, "clear_cache") as clear_cache_mock,
					patch(
						"frappe.tests.utils.generators._clear_test_log",
						side_effect=lambda: call_order.append("clear_log"),
					),
					patch("frappe.testing.environment._initialize_test_environment"),
					patch("frappe.testing.environment._cleanup_after_tests"),
					patch(
						"frappe.testing.discover_module_tests",
						side_effect=lambda mods, r, a: [
							r.per_app_categories[a]["integration"].addTest(suites[m]) for m in mods
						],
					),
					patch("frappe.testing.runner.IntegrationTestPreparation.__call__") as prepare_call,
				):
					exit_code = run_worker(spec)
			finally:
				frappe.local.db = original_db

			self.assertEqual(
				(call_order, exit_code, prepare_call.call_count, fake_db.rollback.call_count),
				(["init", "clear_log"], 1, 1, 2),
			)
			clear_cache_mock.assert_not_called()
			self.assertFalse(hasattr(frappe.local, "request"))
			self.assertFalse(hasattr(frappe.local, "system_settings"))
			self.assertEqual(frappe.local.role_permissions, {})
			self.assertTrue(queue.stop_path.exists())
			summary = json.loads(summary_file.read_text(encoding="utf-8"))
			self.assertEqual(
				(summary["modules_run"], summary["tests_run"], summary["failures"], summary["passed"]),
				(2, 2, 1, False),
			)

	def test_parse_shard(self):
		self.assertIsNone(_parse_shard(None, None, None))
		self.assertEqual(_parse_shard(None, None, "1/2"), (1, 2))
		self.assertEqual(_parse_shard(None, None, "3/3"), (3, 3))
		for bad in ("0/2", "3/2", "1/0", "abc", "1"):
			with self.assertRaises(click.BadParameter):
				_parse_shard(None, None, bad)

	def test_select_shard_partitions_all_targets_balanced(self):
		targets = [
			ModuleTarget(app="frappe", module="frappe.tests.test_a", size=100),
			ModuleTarget(app="frappe", module="frappe.tests.test_b", size=80),
			ModuleTarget(app="frappe", module="frappe.tests.test_c", size=60),
			ModuleTarget(app="frappe", module="frappe.tests.test_d", size=40),
		]
		shard1 = select_shard(targets, 1, 2)
		shard2 = select_shard(targets, 2, 2)
		self.assertEqual([t.module for t in shard1], ["frappe.tests.test_a", "frappe.tests.test_d"])
		self.assertEqual([t.module for t in shard2], ["frappe.tests.test_b", "frappe.tests.test_c"])
		self.assertEqual(select_shard(targets[:1], 2, 2), [])

	def test_module_timings_load_apply_shard_and_write(self):
		with tempfile.TemporaryDirectory() as tmp:
			tmp_dir = Path(tmp)
			json_path = tmp_dir / "timings.json"
			json_path.write_text(
				json.dumps({"frappe.tests.test_small": 200.0, "frappe.tests.test_mid": 100.0}),
				encoding="utf-8",
			)
			self.assertEqual(load_module_timings(tmp_dir / "missing.json"), {})
			self.assertEqual(
				load_module_timings(json_path),
				{"frappe.tests.test_small": 200.0, "frappe.tests.test_mid": 100.0},
			)

			xml_path = tmp_dir / "junit.xml"
			xml_path.write_text(
				'<testsuites><testsuite name="s">'
				'<testcase classname="frappe.tests.test_a.TestA" name="t1" time="1.5"/>'
				'<testcase classname="frappe.tests.test_a.TestA" name="t2" time="2.5"/>'
				"</testsuite></testsuites>",
				encoding="utf-8",
			)
			self.assertEqual(load_module_timings(xml_path), {"frappe.tests.test_a": 4.0})

			targets = [
				ModuleTarget(app="frappe", module="frappe.tests.test_big_fast", size=100_000),
				ModuleTarget(app="frappe", module="frappe.tests.test_small", size=100),
				ModuleTarget(app="frappe", module="frappe.tests.test_mid", size=500),
			]
			weighted = apply_module_timings(targets, load_module_timings(json_path))
			self.assertEqual(
				[t.module for t in weighted],
				["frappe.tests.test_small", "frappe.tests.test_big_fast", "frappe.tests.test_mid"],
			)
			shard1 = select_shard(weighted, 1, 2)
			shard2 = select_shard(weighted, 2, 2)
			self.assertEqual([t.module for t in shard1], ["frappe.tests.test_small"])
			self.assertEqual(
				[t.module for t in shard2],
				["frappe.tests.test_big_fast", "frappe.tests.test_mid"],
			)

			s1, s2, out = tmp_dir / "w0.json", tmp_dir / "w1.json", tmp_dir / "out.json"
			s1.write_text(json.dumps({"module_timings": {"frappe.tests.test_a": 1.25}}), encoding="utf-8")
			s2.write_text(json.dumps({"module_timings": {"frappe.tests.test_b": 3.5}}), encoding="utf-8")
			write_module_timings([s1, s2], out)
			self.assertEqual(
				json.loads(out.read_text(encoding="utf-8")),
				{"frappe.tests.test_a": 1.25, "frappe.tests.test_b": 3.5},
			)

	def test_load_module_list_normalizes_paths_and_deduplicates(self):
		with tempfile.TemporaryDirectory() as tmp:
			list_path = Path(tmp) / "modules.txt"
			list_path.write_text(
				"\n# comment\nfrappe/tests/test_api.py\n./frappe/tests/test_api.py\nfrappe.tests.test_seen\n",
				encoding="utf-8",
			)
			targets = load_module_list(str(list_path), app="frappe")
			self.assertEqual(
				{t.module for t in targets},
				{"frappe.tests.test_api", "frappe.tests.test_seen"},
			)
			self.assertTrue(all(t.app == "frappe" for t in targets))

	def test_retry_failed_tests_recovers_flaky_test(self):
		attempts = {"count": 0}

		class FlakyCase(unittest.TestCase):
			def test_flaky(self):
				attempts["count"] += 1
				if attempts["count"] == 1:
					self.fail("transient failure")

		initial = unittest.TestResult()
		FlakyCase("test_flaky")(initial)
		self.assertFalse(initial.wasSuccessful())

		with (
			patch("unittest.TestLoader.loadTestsFromNames", return_value=FlakyCase("test_flaky")),
			patch("frappe.parallel_test_runner.report_flaky") as report_flaky,
			patch("frappe.testing.parallel.click.secho"),
			redirect_stderr(io.StringIO()),
		):
			final = retry_failed_tests(initial, retries=1)

		self.assertTrue(final.wasSuccessful())
		report_flaky.assert_called_once()

	def test_worker_coverage_bootstrap_starts_before_importing_frappe(self):
		import subprocess

		try:
			from coverage import CoverageData
		except ImportError:
			self.skipTest("coverage is not installed")

		from frappe.testing.parallel import _worker_command

		with tempfile.TemporaryDirectory() as tmp:
			tmp_dir = Path(tmp)
			WorkQueue(tmp_dir).initialize([])
			cov_file = tmp_dir / ".coverage.worker"
			spec_path = tmp_dir / "worker.spec.json"
			spec_path.write_text(
				json.dumps(
					{
						"worker_id": 0,
						"site": frappe.local.site,
						"sites_path": str(Path(frappe.local.sites_path).resolve()),
						"queue_dir": str(tmp_dir),
						"app": "frappe",
						"coverage": True,
						"coverage_file": str(cov_file),
					}
				),
				encoding="utf-8",
			)

			cmd = _worker_command(spec_path, "frappe", coverage=True)
			proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
			self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
			self.assertTrue(cov_file.is_file())

			data = CoverageData(basename=str(cov_file))
			data.read()
			measured = {Path(p).resolve() for p in data.measured_files()}
			frappe_init = Path(frappe.__file__).resolve()
			self.assertIn(frappe_init, measured)
			self.assertTrue(data.lines(str(frappe_init)))
