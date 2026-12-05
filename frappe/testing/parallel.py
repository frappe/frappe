import argparse
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

from .junit import merge_junit_fragments


def order_modules_lpt(
	modules: list[tuple[str, str, Path]], timings: dict[str, float] | None = None
) -> list[tuple[str, str]]:
	"""Sort discovered `(app, module, path)` entries longest-processing-time first."""
	timings = timings or {}

	def weight(entry: tuple[str, str, Path]) -> tuple[int, float, int, str]:
		_app, module, file_path = entry
		if module in timings:
			return (0, -float(timings[module]), 0, module)
		stem = module.rsplit(".", 1)[-1]
		if stem in timings:
			return (0, -float(timings[stem]), 0, module)
		try:
			test_count = file_path.read_text(encoding="utf-8", errors="ignore").count("def test_")
		except OSError:
			test_count = 0
		return (1, 0.0, -test_count, module)

	return [(app, module) for app, module, _path in sorted(modules, key=weight)]


def take_next_index(queue_path: Path, total: int) -> int | None:
	"""Atomically claim the next module index from a shared counter file."""
	with open(queue_path, "r+") as queue:
		fcntl.flock(queue, fcntl.LOCK_EX)
		idx = int(queue.read())
		if idx >= total:
			return None
		queue.seek(0)
		queue.truncate()
		queue.write(str(idx + 1))
		return idx


def _format_duration(seconds: float) -> str:
	minutes = int(seconds // 60)
	remaining = seconds - minutes * 60
	return f"{minutes}m {remaining:04.1f}s"


def run_worker(
	site: str,
	modules_file: Path,
	queue_file: Path,
	*,
	app: str | None = None,
	skip_before_tests: bool = False,
	failfast: bool = False,
	selected_categories: list[str] | None = None,
	coverage_file: Path | None = None,
	junit_file: Path | None = None,
) -> int:
	"""Execute dynamically claimed test modules on one site until the shared queue empties."""
	import frappe
	from frappe.testing import TestConfig, TestRunner, discover_module_tests
	from frappe.testing.environment import _cleanup_after_tests, _initialize_test_environment
	from frappe.tests.utils.generators import _clear_test_log

	wall_start = time.monotonic()
	cpu_start = os.times()
	cov = None
	if coverage_file is not None:
		from coverage import Coverage

		from frappe.coverage import FRAPPE_EXCLUSIONS, STANDARD_EXCLUSIONS

		target_app = app or "frappe"
		source_path = os.path.join(frappe.utils.get_bench_path(), "apps", target_app)
		omit = list(STANDARD_EXCLUSIONS)
		if target_app == "frappe":
			omit.extend(FRAPPE_EXCLUSIONS)
		cov = Coverage(source=[source_path], data_file=str(coverage_file))
		cov.set_option("run:omit", [*omit, *(cov.get_option("run:omit") or [])])
		cov.start()

	xml_output_file = None
	env_initialized = False
	passed = True
	timings: list[tuple[float, str]] = []
	setup_dt = 0.0

	try:
		frappe.init(site)
		_clear_test_log()
		test_config = TestConfig(
			failfast=failfast,
			skip_before_tests=skip_before_tests,
			selected_categories=selected_categories or [],
		)
		_initialize_test_environment(site, test_config)
		env_initialized = True

		runner = TestRunner(verbosity=1, tb_locals=True, cfg=test_config)
		prepared_categories: set[tuple[str, str]] = set()
		original_prepare = runner._prepare_category

		def prepare_once(category, suite, target_app):
			key = (target_app, category.lower())
			if key in prepared_categories:
				return
			prepared_categories.add(key)
			original_prepare(category, suite, target_app)

		runner._prepare_category = prepare_once

		if junit_file is not None:
			import xmlrunner

			xml_output_file = open(junit_file, "wb")
			exec_runner = xmlrunner.XMLTestRunner(output=xml_output_file)
		else:
			exec_runner = runner

		modules: list[list[str]] = json.loads(modules_file.read_text(encoding="utf-8"))
		total = len(modules)
		setup_dt = time.monotonic() - wall_start

		while (idx := take_next_index(queue_file, total)) is not None:
			mod_app, module = modules[idx]
			t0 = time.monotonic()
			ok = True
			try:
				runner.per_app_categories.clear()
				discover_module_tests([module], runner, mod_app)
				for _app, _category, suite in runner.iterRun():
					res = exec_runner.run(suite)
					if not res.wasSuccessful():
						ok = False
			except Exception:
				traceback.print_exc()
				ok = False
			finally:
				if getattr(frappe.local, "request", None) is not None:
					frappe.local.request = None
				if getattr(frappe.local, "db", None) is not None:
					frappe.db.rollback()
				timings.append((time.monotonic() - t0, module))
				passed = passed and ok
			if failfast and not ok:
				break
	finally:
		if env_initialized:
			try:
				_cleanup_after_tests()
			except Exception:
				traceback.print_exc()
		if xml_output_file is not None:
			xml_output_file.flush()
			xml_output_file.close()
		if cov is not None:
			cov.stop()
			cov.save()

	wall_total = time.monotonic() - wall_start
	cpu_end = os.times()
	timings.sort(reverse=True)
	top5 = ", ".join(f"{m.rsplit('.', 1)[-1]}={dt:.1f}s" for dt, m in timings[:5])
	print(
		f"[worker-summary] site={site} modules={len(timings)} "
		f"wall={_format_duration(wall_total)} setup={_format_duration(setup_dt)} "
		f"cpu={cpu_end.user - cpu_start.user:.1f}u+{cpu_end.system - cpu_start.system:.1f}s "
		f"top5=[{top5}]",
		flush=True,
	)
	return 0 if passed else 1


def run_parallel_workers(
	sites: list[str],
	app: str | None = None,
	*,
	skip_before_tests: bool = False,
	failfast: bool = False,
	selected_categories: list[str] | None = None,
	coverage: bool = False,
	junit_xml_output: str | None = None,
	timings_file: str | None = None,
) -> int:
	"""Run an app's test suite across multiple pre-created sites using a shared LPT work queue."""
	import frappe
	from frappe.testing.discovery import discover_app_test_modules

	frappe.init(sites[0])
	apps = [app] if app else frappe.get_installed_apps()
	discovered = discover_app_test_modules(apps)

	timings = json.loads(Path(timings_file).read_text(encoding="utf-8")) if timings_file else None
	ordered = order_modules_lpt(discovered, timings)

	with tempfile.TemporaryDirectory(prefix="frappe-parallel-tests-") as tmp:
		work_dir = Path(tmp)
		modules_file = work_dir / "modules.json"
		queue_file = work_dir / "queue"
		modules_file.write_text(json.dumps(ordered), encoding="utf-8")
		queue_file.write_text("0", encoding="utf-8")

		procs: list[tuple[str, subprocess.Popen, Path]] = []
		junit_fragments: list[Path] = []
		coverage_files: list[Path] = []

		for idx, site in enumerate(sites):
			cmd = [
				sys.executable,
				"-m",
				"frappe.testing.parallel",
				"--site",
				site,
				"--modules",
				str(modules_file),
				"--queue",
				str(queue_file),
			]
			if app:
				cmd.extend(["--app", app])
			if skip_before_tests:
				cmd.append("--skip-before-tests")
			if failfast:
				cmd.append("--failfast")
			for category in selected_categories or []:
				cmd.extend(["--category", category])
			if junit_xml_output:
				fragment = work_dir / f"junit-{idx}.xml"
				junit_fragments.append(fragment)
				cmd.extend(["--junit-file", str(fragment)])
			if coverage:
				cov_path = work_dir / f"coverage-{idx}"
				coverage_files.append(cov_path)
				cmd.extend(["--coverage-file", str(cov_path)])

			log_path = work_dir / f"worker-{idx}.log"
			log_handle = open(log_path, "wb")
			proc = subprocess.Popen(cmd, stdout=log_handle, stderr=subprocess.STDOUT)
			log_handle.close()
			procs.append((site, proc, log_path))

		exit_code = 0
		for _site, proc, log_path in procs:
			rc = proc.wait()
			output = log_path.read_text(encoding="utf-8", errors="replace")
			sys.stdout.write(output)
			sys.stdout.flush()
			if rc != 0:
				exit_code = 1

		if junit_xml_output:
			merge_junit_fragments(junit_fragments, Path(junit_xml_output))

		if coverage:
			from coverage import Coverage

			from frappe.coverage import FRAPPE_EXCLUSIONS, STANDARD_EXCLUSIONS

			target_app = app or "frappe"
			source_path = os.path.join(frappe.utils.get_bench_path(), "apps", target_app)
			omit = list(STANDARD_EXCLUSIONS)
			if target_app == "frappe":
				omit.extend(FRAPPE_EXCLUSIONS)
			existing = [str(path) for path in coverage_files if path.exists()]
			if existing:
				cov = Coverage(source=[source_path])
				cov.set_option("report:omit", [*omit, *(cov.get_option("report:omit") or [])])
				cov.combine(data_paths=existing)
				cov.xml_report(outfile="coverage.xml")

	return exit_code


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
	parser = argparse.ArgumentParser()
	parser.add_argument("--site", required=True)
	parser.add_argument("--modules", type=Path, required=True)
	parser.add_argument("--queue", type=Path, required=True)
	parser.add_argument("--app")
	parser.add_argument("--skip-before-tests", action="store_true")
	parser.add_argument("--failfast", action="store_true")
	parser.add_argument("--category", action="append", default=[])
	parser.add_argument("--coverage-file", type=Path)
	parser.add_argument("--junit-file", type=Path)
	return parser.parse_args(argv)


if __name__ == "__main__":
	args = _parse_args()
	code = run_worker(
		args.site,
		args.modules,
		args.queue,
		app=args.app,
		skip_before_tests=args.skip_before_tests,
		failfast=args.failfast,
		selected_categories=args.category,
		coverage_file=args.coverage_file,
		junit_file=args.junit_file,
	)
	sys.stdout.flush()
	sys.stderr.flush()
	os._exit(code)
