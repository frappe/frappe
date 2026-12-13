# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See LICENSE
"""
frappe.coverage
~~~~~~~~~~~~~~~~

Coverage settings for frappe
"""

STANDARD_INCLUSIONS = ["*.py"]

STANDARD_EXCLUSIONS = [
	"*.js",
	"*.xml",
	"*.pyc",
	"*.css",
	"*.less",
	"*.scss",
	"*.vue",
	"*.html",
	"*/test_*/*",
	# DocTypes that Web Form tests create and delete
	"*/doctype/webform_test_*/*",
	# DocTypes that the virtual DocType tests export and delete
	"*/doctype/virtualdoctypetest*/*",
	"*/node_modules/*",
	"*/doctype/*/*_dashboard.py",
	"*/patches/*",
	"*/.github/*",
]

# tested via commands' test suite
TESTED_VIA_CLI = [
	"*/frappe/installer.py",
	"*/frappe/utils/install.py",
	"*/frappe/utils/scheduler.py",
	"*/frappe/utils/doctor.py",
	"*/frappe/bundler.py",
	"*/frappe/database/__init__.py",
	"*/frappe/database/db_manager.py",
	"*/frappe/database/**/setup_db.py",
]

FRAPPE_EXCLUSIONS = [
	"*/tests/*",
	"*/commands/*",
	"*/frappe/change_log/*",
	"*/frappe/exceptions*",
	"*/frappe/desk/page/setup_wizard/setup_wizard.py",
	"*/frappe/coverage.py",
	"*frappe/setup.py",
	"*/doctype/*/*_dashboard.py",
	"*/patches/*",
	"*/frappe/database/postgres/*",
	"*/frappe/database/sqlite/*",
	*TESTED_VIA_CLI,
]


def create_coverage(
	app: str | None,
	data_file: str | None = None,
	data_suffix: bool = True,
	source_path: str | None = None,
):
	import os

	from coverage import Coverage

	app = app or "frappe"
	if source_path is None:
		from frappe.utils import get_bench_path

		source_path = os.path.join(get_bench_path(), "apps", app)
	omit = STANDARD_EXCLUSIONS[:]
	if app == "frappe":
		omit.extend(FRAPPE_EXCLUSIONS)

	kwargs = {
		"source": [source_path],
		"include": STANDARD_INCLUSIONS,
		"data_suffix": data_suffix,
	}
	if data_file is not None:
		kwargs["data_file"] = data_file

	cov = Coverage(**kwargs)
	cov.set_option("run:omit", omit + (cov.get_option("run:omit") or []))
	cov.set_option("report:omit", omit + (cov.get_option("report:omit") or []))
	if dynamic_context := os.environ.get("COVERAGE_DYNAMIC_CONTEXT"):
		cov.set_option("run:dynamic_context", dynamic_context)
	return cov


class CodeCoverage:
	"""
	Context manager for handling code coverage.

	This class sets up code coverage measurement for a specific app,
	applying the appropriate inclusion and exclusion patterns.
	"""

	def __init__(
		self,
		with_coverage,
		app,
		outfile="coverage.xml",
		data_file=None,
		generate_xml=True,
		source_path=None,
	):
		self.with_coverage = with_coverage
		self.app = app or "frappe"
		self.outfile = outfile
		self.data_file = data_file
		self.generate_xml = generate_xml
		self.source_path = source_path

	def __enter__(self):
		if self.with_coverage:
			self.coverage = create_coverage(
				self.app,
				data_file=self.data_file,
				data_suffix=self.data_file is None,
				source_path=self.source_path,
			)
			self.coverage.start()
		return self

	def __exit__(self, exc_type, exc_value, traceback):
		if self.with_coverage:
			self.coverage.stop()
			self.coverage.save()
			if self.generate_xml:
				self.coverage.xml_report(outfile=self.outfile)
				print("Saved Coverage")
