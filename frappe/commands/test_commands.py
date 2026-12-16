# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import gzip
import importlib
import json
import os
import secrets
import shlex
import signal
import string
import subprocess
import sys
import time
import types
import unittest
from contextlib import contextmanager
from functools import wraps
from glob import glob
from unittest.case import skipIf
from unittest.mock import patch

import click
import psutil
import requests
from click import Command
from click.testing import CliRunner, Result
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_fixed

import frappe
import frappe.commands.scheduler
import frappe.commands.site
import frappe.commands.utils
import frappe.recorder
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.installer import add_to_installed_apps, remove_app
from frappe.modules.import_file import import_doc
from frappe.query_builder.utils import db_type_is
from frappe.tests import IntegrationTestCase, timeout
from frappe.tests.test_query_builder import run_only_if
from frappe.tests.utils import delete_committed_docs, drop_test_doctypes
from frappe.tests.utils.test_capabilities import TestService, requires_test_service
from frappe.utils import (
	add_to_date,
	execute_in_shell,
	get_bench_path,
	get_bench_relative_path,
	get_user_by_email,
	now,
)
from frappe.utils.backups import BackupGenerator, fetch_latest_backups
from frappe.utils.logging import get_log_db

_result: Result | None = None
TEST_SITE = "commands-site-O4PN2QK.test"  # added random string tag to avoid collisions
CLI_CONTEXT = frappe._dict(sites=[TEST_SITE])
uninstall_hook_calls = []


def record_uninstall_hook(*args):
	uninstall_hook_calls.append(args)


def clean(value) -> str:
	"""Strip and convert bytes to str."""
	if isinstance(value, bytes):
		value = value.decode()
	if isinstance(value, str):
		value = value.strip()
	return value


def missing_in_backup(doctypes: list, file: os.PathLike) -> list:
	"""Return list of missing doctypes in the backup.

	Args:
			doctypes (list): List of DocTypes to be checked
			file (str): Path of the database file

	Return:
			doctypes(list): doctypes that are missing in backup
	"""
	predicate = 'COPY public."tab{}"' if frappe.conf.db_type == "postgres" else "CREATE TABLE `tab{}`"
	with gzip.open(file, "rb") as f:
		content = f.read().decode("utf8").lower()

	return [doctype for doctype in doctypes if predicate.format(doctype).lower() not in content]


def exists_in_backup(doctypes: list, file: os.PathLike) -> bool:
	"""Check if the list of doctypes exist in the database.sql.gz file supplied.

	Args:
			doctypes (list): List of DocTypes to be checked
			file (str): Path of the database file

	Return True if all tables exist.
	"""
	missing_doctypes = missing_in_backup(doctypes, file)
	return len(missing_doctypes) == 0


@contextmanager
def maintain_locals():
	pre_site = frappe.local.site
	pre_flags = frappe.local.flags.copy()
	pre_db = frappe.local.db

	try:
		yield
	finally:
		post_site = getattr(frappe.local, "site", None)
		if not post_site or post_site != pre_site:
			frappe.init(pre_site)
			frappe.local.db = pre_db
			frappe.local.flags.update(pre_flags)


def pass_test_context(f):
	@wraps(f)
	def decorated_function(*args, **kwargs):
		return f(CLI_CONTEXT, *args, **kwargs)

	return decorated_function


@contextmanager
def cli(cmd: Command, args: list | None = None):
	with maintain_locals():
		global _result

		patch_ctx = patch("frappe.commands.pass_context", pass_test_context)
		_module = cmd.callback.__module__
		_cmd = cmd.callback.__qualname__

		__module = importlib.import_module(_module)
		patch_ctx.start()
		importlib.reload(__module)
		click_cmd = getattr(__module, _cmd)

		try:
			_result = CliRunner().invoke(click_cmd, args=args)
			_result.command = str(cmd)
			yield _result
		finally:
			patch_ctx.stop()
			__module = importlib.import_module(_module)
			importlib.reload(__module)
			importlib.invalidate_caches()


def restore_single_value(doctype, fieldname, value):
	# looked up at cleanup time: running a command in process leaves frappe.db on a new connection
	frappe.db.set_single_value(doctype, fieldname, value)
	frappe.db.commit()  # the command changed it on its own connection; nosemgrep


class BaseTestCommands(IntegrationTestCase):
	@classmethod
	def setUpClass(cls) -> None:
		super().setUpClass()
		cls.setup_test_site()

	@classmethod
	def execute(self, command, kwargs=None):
		# tests might have written to DB which wont be visible to commands until we end current transaction
		frappe.db.commit()  # nosemgrep

		site = {"site": frappe.local.site}
		cmd_input = None
		if kwargs:
			cmd_input = kwargs.get("cmd_input", None)
			if cmd_input:
				if not isinstance(cmd_input, bytes):
					raise Exception(f"The input should be of type bytes, not {type(cmd_input).__name__}")

				del kwargs["cmd_input"]
			kwargs.update(site)
		else:
			kwargs = site

		self.command = " ".join(command.split()).format(**kwargs)
		click.secho(self.command, fg="bright_black")

		command = shlex.split(self.command)
		self._proc = subprocess.run(command, input=cmd_input, capture_output=True)
		self.stdout = clean(self._proc.stdout)
		self.stderr = clean(self._proc.stderr)
		self.returncode = clean(self._proc.returncode)

		# Commands might have written to DB which wont be visible until we end current transaction
		frappe.db.rollback()

	@classmethod
	def setup_test_site(cls):
		cmd_config = {
			"test_site": TEST_SITE,
			"admin_password": frappe.conf.admin_password,
			"db_type": frappe.conf.db_type,
			"db_root_username": frappe.conf.root_login,
			"db_root_password": frappe.conf.root_password,
		}

		if not os.path.exists(os.path.join(TEST_SITE, "site_config.json")):
			cls.execute(
				"bench new-site {test_site} "
				"--admin-password {admin_password} "
				"--db-root-username {db_root_username} "
				"--db-root-password {db_root_password} "
				"--db-type {db_type}",
				cmd_config,
			)

	def _formatMessage(self, msg, standardMsg):
		output = super()._formatMessage(msg, standardMsg)

		if not hasattr(self, "command") and _result:
			command = _result.command
			stdout = _result.stdout_bytes.decode() if _result.stdout_bytes else None
			stderr = _result.stderr_bytes.decode() if _result.stderr_bytes else None
			returncode = _result.exit_code
		else:
			command = self.command
			stdout = self.stdout
			stderr = self.stderr
			returncode = self.returncode

		cmd_execution_summary = "\n".join(
			[
				"-" * 70,
				"Last Command Execution Summary:",
				f"Command: {command}" if command else "",
				f"Standard Output: {stdout}" if stdout else "",
				f"Standard Error: {stderr}" if stderr else "",
				f"Return Code: {returncode}" if returncode else "",
			]
		).strip()

		return f"{output}\n\n{cmd_execution_summary}"


class TestCommands(BaseTestCommands):
	def test_browse_sid(self):
		self.setup_test_site()

		with patch("webbrowser.open") as launch:
			with cli(frappe.commands.site.browse, ["--user", "Administrator", "--sid"]) as result:
				self.assertEqual(result.exit_code, 0)
				self.assertTrue(result.output.strip())
				self.assertNotIn("URL:", result.output)
				launch.assert_not_called()

	def test_browse_prints_and_opens_site_url(self):
		site = frappe.local.site
		with patch.dict(os.environ), patch("webbrowser.open") as launch:
			os.environ.pop("SSH_CONNECTION", None)
			with cli(frappe.commands.site.browse, [site, "--user", "Administrator"]) as result:
				self.assertEqual(result.exit_code, 0)
				url = result.output.strip().removeprefix("URL: ")
				self.assertIn(f"//{site}", url)
				self.assertIn("?sid=", url)
				launch.assert_called_once_with(url)

	def test_browse_skips_browser_over_ssh(self):
		with patch.dict(os.environ, {"SSH_CONNECTION": "10.0.0.1 22 10.0.0.2 22"}):
			with patch("webbrowser.open") as launch:
				with cli(
					frappe.commands.site.browse, [frappe.local.site, "--user", "Administrator"]
				) as result:
					self.assertEqual(result.exit_code, 0)
					self.assertIn("URL: ", result.output)
					launch.assert_not_called()

	def test_browse_website_user_lands_on_home_page(self):
		user = self.make_browse_website_user()
		with patch.dict(frappe.conf, {"developer_mode": 1}), patch("webbrowser.open"):
			with cli(frappe.commands.site.browse, [frappe.local.site, "--user", user]) as result:
				self.assertEqual(result.exit_code, 0)
				self.assertIn("/me?sid=", result.output)

	def test_browse_keeps_query_and_fragment_of_home_page(self):
		user = self.make_browse_website_user()
		original = frappe.db.get_single_value("Website Settings", "home_page")
		frappe.db.set_single_value("Website Settings", "home_page", "me?view=list#tab")
		frappe.db.commit()  # the command reads it on a new connection; nosemgrep
		self.addCleanup(restore_single_value, "Website Settings", "home_page", original)
		frappe.cache.hdel("home_page", user)
		with patch.dict(frappe.conf, {"developer_mode": 1}), patch("webbrowser.open"):
			with cli(frappe.commands.site.browse, [frappe.local.site, "--user", user]) as result:
				self.assertEqual(result.exit_code, 0)
				self.assertRegex(result.output, r"/me\?view=list&sid=[^&#\s]+#tab")

	def test_browse_refuses_non_admin_without_developer_mode(self):
		user = self.make_browse_website_user()
		with patch.dict(frappe.conf, {"developer_mode": 0}), patch("webbrowser.open") as launch:
			with cli(frappe.commands.site.browse, [frappe.local.site, "--user", user]) as result:
				self.assertEqual(result.exit_code, 1)
				self.assertIn("Only browsing as Administrator is supported", result.output)
				self.assertNotIn("URL:", result.output)
				launch.assert_not_called()

	def test_browse_site_argument_takes_priority(self):
		context_site = CLI_CONTEXT.sites[0]
		self.assertIn(context_site, frappe.utils.get_sites())

		with patch("webbrowser.open") as launch:
			with cli(frappe.commands.site.browse, ["missing-browse-site.test"]) as result:
				self.assertEqual(
					result.exit_code,
					1,
					f"browse used the context site {context_site} instead of the argument",
				)
				self.assertIn("Site named missing-browse-site.test doesn't exist", result.output)
				self.assertNotIn(context_site, result.output)
				launch.assert_not_called()

	def test_browse_dev_forces_webserver_port(self):
		site = frappe.local.site
		config = {
			"host_name": None,
			"developer_mode": 0,
			"http_port": None,
			"webserver_port": 8123,
			"restart_supervisor_on_update": 1,
		}
		with patch.dict(frappe.conf, config), patch("webbrowser.open"):
			with cli(frappe.commands.site.browse, [site, "--dev"]) as result:
				self.assertEqual(result.exit_code, 0)
				self.assertIn(f"//{site}:8123", result.output)

	def test_get_user_id_finds_a_user_by_id_or_email(self):
		from frappe.core.doctype.user.test_user import test_user

		get_user_id = frappe.commands.site.get_user_id

		with test_user(roles=[], generated_id=True) as user:
			self.assertEqual(get_user_id(user.name), user.name)
			self.assertEqual(get_user_id(f" {user.email.upper()} "), user.name)

		self.assertEqual(get_user_id("Administrator"), "Administrator")

		admin_email = frappe.db.get_value("User", "Administrator", "email") or "admin@example.com"

		for value in (admin_email, "not_a_user"):
			with self.subTest(value=value), self.assertRaises(SystemExit):
				get_user_id(value)

	def make_browse_website_user(self):
		email = "browse-website-user@example.com"
		if not (user := get_user_by_email(email)):
			user = (
				frappe.get_doc(
					doctype="User",
					email=email,
					first_name="Browse",
					user_type="Website User",
					send_welcome_email=0,
				)
				.insert(ignore_permissions=True)
				.name
			)
			frappe.db.commit()  # the command looks the user up on a new connection; nosemgrep
		self.addCleanup(self.delete_browse_user, user)
		self.addCleanup(frappe.set_user, frappe.session.user)
		return user

	def delete_browse_user(self, user):
		delete_committed_docs("User", user)
		frappe.cache.hdel("home_page", user)
		frappe.sessions.clear_sessions(user, force=True)
		frappe.db.commit()  # the command committed these sessions, so clearing them must commit; nosemgrep

	def test_execute(self):
		# test 1: execute a command expecting a numeric output
		self.execute("bench --site {site} execute frappe.db.get_database_size")
		self.assertEqual(self.returncode, 0)
		self.assertIsInstance(float(self.stdout), float)

		# test 2: execute a command accessing a normal attribute
		self.execute("bench --site {site} execute frappe.local.site")
		self.assertEqual(self.returncode, 0)
		self.assertIsNotNone(self.stderr)

		# test 3: execute a command expecting an errored output as lacol won't exist
		self.execute("bench --site {site} execute frappe.lacol.site")
		self.assertEqual(self.returncode, 1)
		self.assertIsNotNone(self.stderr)

		# test 4: execute a command with kwargs
		self.execute(
			"bench --site {site} execute frappe.bold --kwargs '{put_here}'",
			{"put_here": '{"text": "DocType"}'},  # avoid escaping errors
		)
		self.assertEqual(self.returncode, 0)
		self.assertEqual(self.stdout, frappe.bold(text="DocType"))

		# test 5: execute a command with extra args
		self.execute("bench --site {site} execute frappe.bold DocType")
		self.assertEqual(self.returncode, 0)
		self.assertEqual(self.stdout, frappe.bold(text="DocType"))

		# test 6: execute a command with extra kwargs
		self.execute("bench --site {site} execute frappe.bold --text DocType")
		self.assertEqual(self.returncode, 0)
		self.assertEqual(self.stdout, frappe.bold(text="DocType"))

		# test 7: execute a command with extra args and kwargs
		self.execute("bench --site {site} execute frappe.utils.add_to_date '2024-01-01' --days 1")
		self.assertEqual(self.returncode, 0)
		self.assertEqual(self.stdout, "2024-01-02")

		# test 8: execute a command with extra args and kwargs with types
		self.execute("bench --site {site} execute frappe.utils.add_to_date --date '2024-01-01' --days 1")
		self.assertEqual(self.returncode, 0)
		self.assertEqual(self.stdout, "2024-01-02")

	@skipIf(
		frappe.conf.db_type == "sqlite",
		"Not for SQLite for now",
	)
	def test_restore(self):
		# step 0: create a site to run the test on
		global_config = {
			"admin_password": frappe.conf.admin_password,
			"root_login": frappe.conf.root_login,
			"root_password": frappe.conf.mariadb_root_password or frappe.conf.root_password,
			"db_type": frappe.conf.db_type,
		}
		site_data = {"test_site": TEST_SITE, **global_config}
		for key, value in global_config.items():
			if value:
				self.execute(f"bench set-config {key} {value} -g")

		with self.switch_site(TEST_SITE):
			public_file = frappe.new_doc(
				"File", file_name=f"test_{frappe.generate_hash()}", content=frappe.generate_hash()
			).insert()
			private_file = frappe.new_doc(
				"File", file_name=f"test_{frappe.generate_hash()}", content=frappe.generate_hash()
			).insert()

		# test 1: bench restore from full backup
		self.execute("bench --site {test_site} backup --ignore-backup-conf --with-files", site_data)
		self.execute(
			"bench --site {test_site} execute frappe.utils.backups.fetch_latest_backups",
			site_data,
		)
		# Destroy some data and files to verify that they are indeed being restored.
		with self.switch_site(TEST_SITE):
			public_file.delete_file_data_content()
			private_file.delete_file_data_content()
			frappe.db.sql_ddl("DROP TABLE IF EXISTS `tabToDo`")
			self.assertFalse(public_file.exists_on_disk())
			self.assertFalse(private_file.exists_on_disk())

		backup_data = json.loads(self.stdout)
		site_data.update(backup_data)
		self.execute(
			"bench --site {test_site} restore {database} --with-public-files {public} --with-private-files {private} ",
			site_data,
		)
		self.assertEqual(self.returncode, 0)

		with self.switch_site(TEST_SITE):
			self.assertTrue(frappe.db.table_exists("ToDo", cached=False))
			self.assertTrue(public_file.exists_on_disk())
			self.assertTrue(private_file.exists_on_disk())

		# test 2: restore from partial backup
		self.execute("bench --site {test_site} backup --exclude 'ToDo'", site_data)
		site_data.update({"kw": "\"{'partial':True}\""})
		self.execute(
			"bench --site {test_site} execute frappe.utils.backups.fetch_latest_backups --kwargs {kw}",
			site_data,
		)
		site_data.update({"database": json.loads(self.stdout)["database"]})
		self.execute("bench --site {test_site} restore {database}", site_data)
		self.assertEqual(self.returncode, 1)

	@skipIf(
		frappe.conf.db_type == "sqlite",
		"Not for SQLite for now",
	)
	def test_partial_restore(self):
		_now = now()
		todos = [
			frappe.get_doc(
				{
					"doctype": "ToDo",
					"date": add_to_date(_now, days=num),
					"description": frappe.mock("paragraph"),
				}
			)
			.insert()
			.name
			for num in range(10)
		]
		frappe.db.commit()
		self.addCleanup(delete_committed_docs, "ToDo", *todos)
		todo_count = frappe.db.count("ToDo")

		# check if todos exist, create a partial backup and see if the state is the same after restore
		self.assertIsNot(todo_count, 0)
		self.execute("bench --site {site} backup --only 'ToDo'")
		db_path = fetch_latest_backups(partial=True)["database"]
		self.assertTrue("partial" in db_path)

		frappe.db.sql_ddl("DROP TABLE IF EXISTS `tabToDo`")
		frappe.db.commit()

		self.execute("bench --site {site} partial-restore {path}", {"path": db_path})
		self.assertEqual(self.returncode, 0)
		self.assertEqual(frappe.db.count("ToDo"), todo_count)

	@skipIf(
		frappe.conf.db_type == "sqlite",
		"Not for SQLite for now",
	)
	def test_recorder(self):
		frappe.recorder.stop()

		self.execute("bench --site {site} start-recording")
		frappe.local.cache = {}
		self.assertEqual(frappe.recorder.status(), True)

		self.execute("bench --site {site} stop-recording")
		frappe.local.cache = {}
		self.assertEqual(frappe.recorder.status(), False)

	@unittest.skip("Poorly written, relied on app name being absent in apps.txt")
	def test_remove_from_installed_apps(self):
		app = "test_remove_app"
		add_to_installed_apps(app)

		# check: confirm that add_to_installed_apps added the app in the default
		self.execute("bench --site {site} list-apps")
		self.assertIn(app, self.stdout)

		# test 1: remove app from installed_apps global default
		self.execute("bench --site {site} remove-from-installed-apps {app}", {"app": app})
		self.assertEqual(self.returncode, 0)
		self.execute("bench --site {site} list-apps")
		self.assertNotIn(app, self.stdout)

	def test_list_apps(self):
		# test 1: sanity check for command
		self.execute("bench --site all list-apps")
		self.assertIsNotNone(self.returncode)
		self.assertIsInstance(self.stdout or self.stderr, str)

		# test 2: bare functionality for single site
		self.execute("bench --site {site} list-apps")
		self.assertEqual(self.returncode, 0)
		list_apps = {_x.split(maxsplit=1)[0] for _x in self.stdout.split("\n")}
		doctype = frappe.get_single("Installed Applications").installed_applications
		if doctype:
			installed_apps = {x.app_name for x in doctype}
		else:
			installed_apps = set(frappe.get_installed_apps())
		self.assertSetEqual(list_apps, installed_apps)

		# test 3: parse json format
		self.execute("bench --site {site} list-apps --format json")
		self.assertEqual(self.returncode, 0)
		self.assertIsInstance(json.loads(self.stdout), dict)

		self.execute("bench --site {site} list-apps -f json")
		self.assertEqual(self.returncode, 0)
		self.assertIsInstance(json.loads(self.stdout), dict)

	def test_show_config(self):
		# test 1: sanity check for command
		self.execute("bench --site all show-config")
		self.assertEqual(self.returncode, 0)

		# test 2: test keys in table text
		self.execute(
			"bench --site {site} set-config test_key '{second_order}' --parse",
			{"second_order": json.dumps({"test_key": "test_value"})},
		)
		self.execute("bench --site {site} show-config")
		self.assertEqual(self.returncode, 0)
		self.assertIn("test_key.test_key", self.stdout.split())
		self.assertIn("test_value", self.stdout.split())

		# test 3: parse json format
		self.execute("bench --site all show-config --format json")
		self.assertEqual(self.returncode, 0)
		self.assertIsInstance(json.loads(self.stdout), dict)

		self.execute("bench --site {site} show-config --format json")
		self.assertIsInstance(json.loads(self.stdout), dict)

		self.execute("bench --site {site} show-config -f json")
		self.assertIsInstance(json.loads(self.stdout), dict)

	def test_get_bench_relative_path(self):
		bench_path = get_bench_path()
		test1_path = os.path.join(bench_path, "test1.txt")
		test2_path = os.path.join(bench_path, "sites", "test2.txt")

		with open(test1_path, "w+") as test1:
			test1.write("asdf")
		with open(test2_path, "w+") as test2:
			test2.write("asdf")

		self.assertTrue("test1.txt" in get_bench_relative_path("test1.txt"))
		self.assertTrue("sites/test2.txt" in get_bench_relative_path("test2.txt"))
		with self.assertRaises(SystemExit):
			get_bench_relative_path("test3.txt")

		os.remove(test1_path)
		os.remove(test2_path)

	def test_frappe_site_env(self):
		os.putenv("FRAPPE_SITE", frappe.local.site)
		self.execute("bench execute frappe.ping")
		self.assertEqual(self.returncode, 0)
		self.assertIn("pong", self.stdout)

	def test_version(self):
		self.execute("bench version")
		self.assertEqual(self.returncode, 0)

		for output in ["legacy", "plain", "table", "json"]:
			self.execute(f"bench version -f {output}")
			self.assertEqual(self.returncode, 0)

		self.execute("bench version -f invalid")
		self.assertEqual(self.returncode, 2)

	def test_set_password(self):
		from frappe.utils.password import check_password

		self.execute("bench --site {site} set-password Administrator test1")
		self.assertEqual(self.returncode, 0)
		self.assertEqual(check_password("Administrator", "test1"), "Administrator")

		self.execute("bench --site {site} set-admin-password test2")
		self.assertEqual(self.returncode, 0)
		self.assertEqual(check_password("Administrator", "test2"), "Administrator")

		# Reset it back to original password
		original_password = frappe.conf.admin_password or "admin"
		self.execute("bench --site {{site}} set-admin-password {}".format(original_password))
		self.assertEqual(self.returncode, 0)
		self.assertEqual(check_password("Administrator", original_password), "Administrator")

	@skipIf(
		not (frappe.conf.root_password and frappe.conf.admin_password and frappe.conf.db_type != "sqlite"),
		"DB Root password and Admin password not set in config",
	)
	def test_force_install_app(self):
		app_name = "frappe"

		# set admin password in site_config as when frappe force installs, we don't have the conf
		self.execute(f"bench --site {TEST_SITE} set-config admin_password {frappe.conf.admin_password}")

		# try installing the frappe_docs app again on test site
		self.execute(f"bench --site {TEST_SITE} install-app {app_name}")
		self.assertIn(f"{app_name} already installed", self.stdout)
		self.assertEqual(self.returncode, 0)

		# force install frappe_docs app on the test site
		self.execute(f"bench --site {TEST_SITE} install-app {app_name} --force")
		self.assertIn(f"Installing {app_name}", self.stdout)
		self.assertEqual(self.returncode, 0)

	def test_set_global_conf(self):
		key = "answer"
		value = frappe.generate_hash()
		_ = frappe.get_site_config()
		self.execute(f"bench set-config {key} {value} -g")
		conf = frappe.get_site_config()

		self.assertEqual(conf[key], value)

	def test_set_config_parse_accepts_lowercase_boolean(self):
		"""ast.literal_eval only understands Python's capitalized True/False;
		JSON/JS-style lowercase true/false is special-cased ahead of it so this
		common input actually works, rather than erroring and telling the user
		to capitalize it."""
		key = "test_set_config_parse_value"

		def cleanup():
			from frappe.installer import get_site_config_path

			path = get_site_config_path()
			with open(path) as f:
				conf = json.load(f)
			conf.pop(key, None)
			with open(path, "w") as f:
				json.dump(conf, f, indent=1)
				f.write("\n")

		self.addCleanup(cleanup)

		self.execute(f"bench --site {{site}} set-config --parse {key} false")
		self.assertEqual(self.returncode, 0)
		conf = frappe.get_site_config()
		self.assertIs(conf[key], False)

		self.execute(f"bench --site {{site}} set-config --parse {key} TRUE")
		self.assertEqual(self.returncode, 0)
		conf = frappe.get_site_config()
		self.assertIs(conf[key], True)

	def test_set_config_parse_rejects_unparseable_value(self):
		self.execute("bench --site {site} set-config --parse test_set_config_parse_value disable")

		self.assertEqual(self.returncode, 2)  # click.BadParameter's exit code
		self.assertNotIn("Traceback", self.stdout)
		self.assertNotIn("Traceback", self.stderr)
		self.assertIn("not a valid Python literal", self.stdout + self.stderr)

	@skipIf(
		frappe.conf.db_type == "sqlite",
		"Not for SQLite for now",
	)
	def test_different_db_username(self):
		site = frappe.generate_hash()
		user = "".join(secrets.choice(string.ascii_letters) for _ in range(8))
		password = frappe.generate_hash()
		kwargs = {
			"new_site": site,
			"admin_password": frappe.conf.admin_password,
			"db_type": frappe.conf.db_type,
			"db_user": user,
			"db_password": password,
			"db_root_username": frappe.conf.root_login,
			"db_root_password": frappe.conf.root_password or "",
		}
		self.execute(
			"bench new-site {new_site} --force --verbose "
			"--admin-password {admin_password} "
			"--db-root-username {db_root_username} "
			"--db-root-password {db_root_password} "
			"--db-type {db_type} "
			"--db-user {db_user} "
			"--db-password {db_password}",
			kwargs,
		)
		self.assertEqual(self.returncode, 0)
		self.execute("bench --site {new_site} show-config --format json", kwargs)
		self.assertEqual(self.returncode, 0)
		config = json.loads(self.stdout)
		self.assertEqual(config[site]["db_user"], user)
		self.assertEqual(config[site]["db_password"], password)
		self.execute(
			"bench drop-site {new_site} --force "
			"--db-root-username {db_root_username} "
			"--db-root-password {db_root_password} ",
			kwargs,
		)
		self.assertEqual(self.returncode, 0)

		bench_path = get_bench_path()
		self.assertFalse(os.path.exists(os.path.join(bench_path, f"sites/{site}")))
		self.assertTrue(os.path.exists(os.path.join(bench_path, f"archived/sites/{site}")))

	@skipIf(
		frappe.conf.db_type == "sqlite",
		"Not for SQLite for now",
	)
	def test_existing_db_username(self):
		site = frappe.generate_hash()
		user = "".join(secrets.choice(string.ascii_letters) for _ in range(8))
		if frappe.conf.db_type == "mariadb":
			from frappe.database.mariadb.setup_db import get_root_connection

			root_conn = get_root_connection()
			root_conn.sql(f"CREATE USER '{user}'@'localhost'")
		else:
			from frappe.database.postgres.setup_db import get_root_connection

			root_conn = get_root_connection()
			root_conn.sql(f"CREATE USER {user}")
		password = frappe.generate_hash()
		kwargs = {
			"new_site": site,
			"admin_password": frappe.conf.admin_password,
			"db_type": frappe.conf.db_type,
			"db_user": user,
			"db_password": password,
			"db_root_username": frappe.conf.root_login,
			"db_root_password": frappe.conf.root_password,
		}
		self.execute(
			"bench new-site {new_site} --force --verbose "
			"--admin-password {admin_password} "
			"--db-type {db_type} "
			"--db-user {db_user} "
			"--db-password {db_password} "
			"--db-root-username {db_root_username} "
			"--db-root-password {db_root_password} ",
			kwargs,
		)
		self.assertEqual(self.returncode, 0)
		self.execute("bench --site {new_site} show-config --format json", kwargs)
		self.assertEqual(self.returncode, 0)
		config = json.loads(self.stdout)
		self.assertEqual(config[site]["db_user"], user)
		self.assertEqual(config[site]["db_password"], password)
		self.execute(
			"bench drop-site {new_site} --force "
			"--db-root-username {db_root_username} "
			"--db-root-password {db_root_password} ",
			kwargs,
		)
		self.assertEqual(self.returncode, 0)


class TestBackups(BaseTestCommands):
	backup_map = types.MappingProxyType(
		{
			"includes": {
				"includes": [
					"ToDo",
					"Note",
				]
			},
			# Only DocTypes the site database actually holds a table for. `test_dont_backup_conf`
			# asserts each of these appears in a full dump, which a log DocType never can:
			# Access Log and Activity Log keep their rows in the SQLite log database, which is
			# outside a site backup.
			"excludes": {"excludes": ["View Log"]},
		}
	)
	home = os.path.expanduser("~")
	site_backup_path = frappe.utils.get_site_path("private", "backups")

	def setUp(self):
		self.files_to_trash = []

	def tearDown(self):
		if self._testMethodName == "test_backup":
			for file in self.files_to_trash:
				os.remove(file)
				try:
					os.rmdir(os.path.dirname(file))
				except OSError:
					pass

	def test_backup_no_options(self):
		"""Take a backup without any options"""
		before_backup = fetch_latest_backups(partial=True)
		time.sleep(1)
		self.execute("bench --site {site} backup")
		after_backup = fetch_latest_backups(partial=True)

		self.assertEqual(self.returncode, 0)
		self.assertIn("successfully completed", self.stdout)
		self.assertNotEqual(before_backup["database"], after_backup["database"])

	def test_backup_fails_on_unknown_include_doctype(self):
		"""Regression: --include with an unknown doctype must abort, not
		silently take a full backup (which would be filed as if it were the
		requested partial subset)."""
		self.execute("bench --site {site} backup --include NonExistentDoctypeXYZ")
		self.assertEqual(self.returncode, 1)
		self.assertIn("NonExistentDoctypeXYZ", self.stderr + self.stdout)

	def test_backup_fails_on_unknown_exclude_doctype(self):
		"""Regression: --exclude with an unknown doctype must abort — same
		silent-full-backup class of bug as --include."""
		self.execute("bench --site {site} backup --exclude NonExistentDoctypeXYZ")
		self.assertEqual(self.returncode, 1)
		self.assertIn("NonExistentDoctypeXYZ", self.stderr + self.stdout)

	@skipIf(
		not (frappe.conf.db_type == "mariadb"),
		"Only for MariaDB",
	)
	def test_backup_extract_restore(self):
		"""Restore a backup after extracting"""
		self.execute("bench --site {site} backup")
		self.assertEqual(self.returncode, 0)
		backup = fetch_latest_backups()
		self.execute(f"gunzip {backup['database']}")
		self.assertEqual(self.returncode, 0)
		backup_sql = backup["database"].replace(".gz", "")
		assert os.path.isfile(backup_sql)
		self.execute(
			"bench --site {site} restore {backup_sql}",
			{
				"backup_sql": backup_sql,
			},
		)
		self.assertEqual(self.returncode, 0)

	@skipIf(
		not (frappe.conf.db_type == "mariadb"),
		"Only for MariaDB",
	)
	def test_old_backup_restore(self):
		"""Restore a backup after extracting"""
		self.execute("bench --site {site} backup --old-backup-metadata")
		self.assertEqual(self.returncode, 0)
		backup = fetch_latest_backups()
		self.execute(
			"bench --site {site} restore {database}",
			backup,
		)
		self.assertEqual(self.returncode, 0)

	@skipIf(
		frappe.conf.db_type == "sqlite",
		"Not for SQLite for now",
	)
	def test_backup_fails_with_exit_code(self):
		"""Provide incorrect options to check if exit code is 1"""
		odb = BackupGenerator(
			frappe.conf.db_name,
			frappe.conf.db_name,
			frappe.conf.db_password + "INCORRECT PASSWORD",
			db_socket=frappe.conf.db_socket,
			db_host=frappe.conf.db_host,
			db_port=frappe.conf.db_port,
			db_type=frappe.conf.db_type,
		)
		with self.assertRaises(Exception):
			odb.take_dump()

	def test_backup_with_files(self):
		"""Take a backup with files (--with-files)"""
		before_backup = fetch_latest_backups()
		self.execute("bench --site {site} backup --with-files")
		after_backup = fetch_latest_backups()

		self.assertEqual(self.returncode, 0)
		self.assertIn("successfully completed", self.stdout)
		self.assertIn("with files", self.stdout)
		self.assertNotEqual(before_backup, after_backup)
		self.assertIsNotNone(after_backup["public"])
		self.assertIsNotNone(after_backup["private"])

	def test_clear_log_table(self):
		# Error Log rows live in the site's log database, so the command has no table in the
		# primary database to back up, copy or swap -- it should delete the aged-out rows
		# from `sqlite.db` and leave the primary database's tables untouched.
		d = frappe.get_doc(doctype="Error Log", title="Something").insert()
		d.db_set("creation", "2010-01-01", update_modified=False)
		tables_before = frappe.db.get_tables(cached=False)

		self.execute("bench --site {site} clear-log-table --days=30 --doctype='Error Log'")
		self.assertEqual(self.returncode, 0)
		frappe.db.commit()  # end the transaction to see what the command changed; nosemgrep

		self.assertFalse(get_log_db().exists("Error Log", d.name))
		tables_after = frappe.db.get_tables(cached=False)
		self.assertEqual(set(tables_before), set(tables_after))

	def test_backup_with_custom_path(self):
		"""Backup to a custom path (--backup-path)"""
		backup_path = os.path.join(self.home, "backups")
		self.execute("bench --site {site} backup --backup-path {backup_path}", {"backup_path": backup_path})

		self.assertEqual(self.returncode, 0)
		self.assertTrue(os.path.exists(backup_path))
		self.assertGreaterEqual(len(os.listdir(backup_path)), 2)

	def test_backup_with_different_file_paths(self):
		"""Backup with different file paths (--backup-path-db, --backup-path-files, --backup-path-private-files, --backup-path-conf)"""
		kwargs = {
			key: os.path.join(self.home, key, value)
			for key, value in {
				"db_path": "database.sql.gz",
				"files_path": "public.tar",
				"private_path": "private.tar",
				"conf_path": "config.json",
			}.items()
		}

		self.execute(
			"""bench
			--site {site} backup --with-files
			--backup-path-db {db_path}
			--backup-path-files {files_path}
			--backup-path-private-files {private_path}
			--backup-path-conf {conf_path}""",
			kwargs,
		)

		self.assertEqual(self.returncode, 0)
		for path in kwargs.values():
			self.assertTrue(os.path.exists(path))

	def test_backup_compress_files(self):
		"""Take a compressed backup (--compress)"""
		self.execute("bench --site {site} backup --with-files --compress")
		self.assertEqual(self.returncode, 0)
		compressed_files = glob(f"{self.site_backup_path}/*.tgz")
		self.assertGreater(len(compressed_files), 0)

	def test_backup_verbose(self):
		"""Take a verbose backup (--verbose)"""
		self.execute("bench --site {site} backup --verbose")
		self.assertEqual(self.returncode, 0)

	@skipIf(
		frappe.conf.db_type == "sqlite",
		"Not for SQLite for now",
	)
	def test_backup_only_specific_doctypes(self):
		"""Take a backup with (include) backup options set in the site config `frappe.conf.backup.includes`"""
		self.execute(
			"bench --site {site} set-config backup '{includes}' --parse",
			{"includes": json.dumps(self.backup_map["includes"])},
		)
		self.execute("bench --site {site} backup --verbose")
		self.assertEqual(self.returncode, 0)
		database = fetch_latest_backups(partial=True)["database"]
		self.assertEqual([], missing_in_backup(self.backup_map["includes"]["includes"], database))

	@skipIf(
		frappe.conf.db_type == "sqlite",
		"Not for SQLite for now",
	)
	def test_backup_excluding_specific_doctypes(self):
		"""Take a backup with (exclude) backup options set (`frappe.conf.backup.excludes`, `--exclude`)"""
		# test 1: take a backup with frappe.conf.backup.excludes
		self.execute(
			"bench --site {site} set-config backup '{excludes}' --parse",
			{"excludes": json.dumps(self.backup_map["excludes"])},
		)
		self.execute("bench --site {site} backup --verbose")
		self.assertEqual(self.returncode, 0)
		database = fetch_latest_backups(partial=True)["database"]
		self.assertFalse(exists_in_backup(self.backup_map["excludes"]["excludes"], database))
		self.assertEqual([], missing_in_backup(self.backup_map["includes"]["includes"], database))

		# test 2: take a backup with --exclude
		self.execute(
			"bench --site {site} backup --exclude '{exclude}'",
			{"exclude": ",".join(self.backup_map["excludes"]["excludes"])},
		)
		self.assertEqual(self.returncode, 0)
		database = fetch_latest_backups(partial=True)["database"]
		self.assertFalse(exists_in_backup(self.backup_map["excludes"]["excludes"], database))

	@skipIf(
		frappe.conf.db_type == "sqlite",
		"Not for SQLite for now",
	)
	def test_selective_backup_priority_resolution(self):
		"""Take a backup with conflicting backup options set (`frappe.conf.excludes`, `--include`)"""
		self.execute(
			"bench --site {site} backup --include '{include}'",
			{"include": ",".join(self.backup_map["includes"]["includes"])},
		)
		self.assertEqual(self.returncode, 0)
		database = fetch_latest_backups(partial=True)["database"]
		self.assertEqual([], missing_in_backup(self.backup_map["includes"]["includes"], database))

	@skipIf(
		frappe.conf.db_type == "sqlite",
		"Not for SQLite for now",
	)
	def test_dont_backup_conf(self):
		"""Take a backup ignoring frappe.conf.backup settings (with --ignore-backup-conf option)"""
		self.execute("bench --site {site} backup --ignore-backup-conf")
		self.assertEqual(self.returncode, 0)
		database = fetch_latest_backups()["database"]
		self.assertEqual([], missing_in_backup(self.backup_map["excludes"]["excludes"], database))


@contextmanager
def fake_app_without_hooks(app):
	real_get_hooks = frappe.get_hooks
	real_get_all_apps = frappe.get_all_apps

	def get_hooks(hook=None, default="_KEEP_DEFAULT_LIST", app_name=None):
		if app_name == app:
			return [] if hook else frappe._dict()
		return real_get_hooks(hook, default, app_name)

	def get_all_apps(*args, **kwargs):
		return [*real_get_all_apps(*args, **kwargs), app]

	with patch.object(frappe, "get_hooks", get_hooks), patch.object(frappe, "get_all_apps", get_all_apps):
		yield


@contextmanager
def drop_table_times_out(on_attempt):
	real_sql = frappe.db.sql
	attempts = 0

	def sql(query, *args, **kwargs):
		nonlocal attempts
		if isinstance(query, str) and query.startswith("DROP TABLE"):
			attempts += 1
			if attempts == on_attempt:
				raise frappe.QueryTimeoutError
		return real_sql(query, *args, **kwargs)

	with patch.object(frappe.db, "sql", sql):
		yield


@contextmanager
def deleting_doctype_times_out(doctype):
	real_delete_doc = frappe.delete_doc

	def delete_doc(*args, **kwargs):
		if args[:2] == ("DocType", doctype):
			raise frappe.QueryTimeoutError
		return real_delete_doc(*args, **kwargs)

	with patch.object(frappe, "delete_doc", delete_doc):
		yield


APP_SIDEBAR = "Abc Test Uninstall Sidebar"
SITE_SIDEBAR = "Abc Test Uninstall Site Sidebar"
FRAPPE_SIDEBAR = "Abc Test Frappe Sidebar"
APP_TYPE = "Abc Test Uninstall Type"


class TestRemoveApp(IntegrationTestCase):
	def test_uninstall_that_failed_on_a_drop_can_be_finished(self):
		self.assert_failed_uninstall_can_be_finished(drop_table_times_out(on_attempt=2))

	def test_uninstall_that_failed_after_a_drop_can_be_finished(self):
		self.assert_failed_uninstall_can_be_finished(deleting_doctype_times_out("Abc Test Uninstall One"))

	def assert_failed_uninstall_can_be_finished(self, failure):
		from frappe.installer import get_app_owned_modules, remove_from_installed_apps

		app = "abc_test_uninstall_app"
		module = "Abc Test Uninstall Module"
		doctypes = ["Abc Test Uninstall One", "Abc Test Uninstall Two"]
		self.addCleanup(self.delete_uninstall_leftovers, module, doctypes)
		self.addCleanup(remove_from_installed_apps, app)
		self.make_app_module(app, module, doctypes)
		add_to_installed_apps(app)

		with fake_app_without_hooks(app), self.set_user("test@example.com"):
			with failure, self.assertRaises(frappe.QueryTimeoutError):
				remove_app(app, yes=True, no_backup=True)
			frappe.db.rollback()
			frappe.flags.in_uninstall = False

			self.assertIn(app, frappe.get_installed_apps())
			self.assertEqual(get_app_owned_modules(app), [module])

			remove_app(app, yes=True, no_backup=True)

		self.assertNotIn(app, frappe.get_installed_apps())
		for doctype in doctypes:
			self.assertFalse(frappe.db.exists("DocType", doctype))
			self.assertFalse(frappe.db.table_exists(doctype, cached=False))
		self.assertFalse(frappe.db.exists("Module Def", module))

	def test_uninstall_removes_the_apps_sidebars_types_and_layers(self):
		"""A sidebar the app ships with no module names the app only in `app`, so the module sweep
		alone left it and its layers behind. A site's own sidebar naming the app stays, released, and
		another app's sidebar stays as it was."""
		from frappe.desk.doctype.sidebar_item_type.sidebar_item_type import get_item_types
		from frappe.installer import remove_from_installed_apps

		app = "abc_test_uninstall_app"
		module = "Abc Test Uninstall Module"
		self.addCleanup(self.delete_uninstall_leftovers, module, [])
		self.addCleanup(self.delete_sidebars, [APP_SIDEBAR, SITE_SIDEBAR, FRAPPE_SIDEBAR])
		self.addCleanup(delete_committed_docs, "Sidebar Item Type", APP_TYPE)
		self.addCleanup(remove_from_installed_apps, app)
		self.make_app_module(app, module, [])
		add_to_installed_apps(app)

		import_doc(
			{
				"doctype": "Sidebar Item Type",
				"name": APP_TYPE,
				"type_name": APP_TYPE,
				"module": module,
				"permission_rule": "Always Visible",
				"addable": 1,
			}
		)
		app_layers = self.make_sidebar(APP_SIDEBAR, app, APP_TYPE)
		self.addCleanup(delete_committed_docs, "Custom Sidebar", *app_layers)
		site_layers = self.make_sidebar(SITE_SIDEBAR, app, "DocType", standard=0)
		frappe_layers = self.make_sidebar(FRAPPE_SIDEBAR, "frappe", "DocType")

		with fake_app_without_hooks(app):
			remove_app(app, yes=True, no_backup=True)

		self.assertFalse(frappe.db.exists("Sidebar", APP_SIDEBAR))
		self.assertFalse(frappe.db.exists("Sidebar Item Type", APP_TYPE))
		self.assertNotIn(APP_TYPE, get_item_types())
		for layer in app_layers:
			self.assertFalse(frappe.db.exists("Custom Sidebar", layer))

		self.assertEqual(frappe.db.get_value("Sidebar", SITE_SIDEBAR, "app"), None)
		self.assertEqual(frappe.db.get_value("Sidebar", FRAPPE_SIDEBAR, "app"), "frappe")
		for layer in site_layers + frappe_layers:
			self.assertTrue(frappe.db.exists("Custom Sidebar", layer))

	def make_sidebar(self, title, app, item_type, standard=1):
		"""Import a module-less sidebar naming `app`, with a site layer and a user layer on it."""
		import_doc(
			{
				"doctype": "Sidebar",
				"name": title,
				"title": title,
				"app": app,
				"standard": standard,
				"items": [{"item_type": item_type, "link_doctype": "DocType", "link_to": "ToDo"}],
			}
		)
		return [
			frappe.get_doc({"doctype": "Custom Sidebar", "sidebar": title, "user": user})
			.insert(ignore_permissions=True)
			.name
			for user in ("", "test@example.com")
		]

	def delete_sidebars(self, titles):
		layers = frappe.get_all("Custom Sidebar", filters={"sidebar": ("in", titles)}, pluck="name")
		delete_committed_docs("Custom Sidebar", *layers)
		delete_committed_docs("Sidebar", *titles)

	def make_app_module(self, app, module, doctypes):
		# In developer mode a new Module Def gets a folder inside its app, and this app doesn't exist
		with patch.dict(frappe.conf, {"developer_mode": 0}):
			frappe.get_doc({"doctype": "Module Def", "module_name": module, "app_name": app}).insert()

		for doctype in doctypes:
			frappe.get_doc(
				{
					"doctype": "DocType",
					"name": doctype,
					"module": module,
					"custom": 1,
					"fields": [
						{
							"fieldname": "linked_module",
							"fieldtype": "Link",
							"options": "Module Def",
							"label": "Linked Module",
						}
					],
					"permissions": [{"role": "System Manager", "read": 1}],
				}
			).insert()

	def delete_uninstall_leftovers(self, module, doctypes):
		frappe.flags.in_uninstall = False
		drop_test_doctypes(*doctypes)
		delete_committed_docs("Module Def", module)

	def test_delete_modules(self):
		from frappe.installer import (
			_delete_doctypes,
			_delete_module_defs,
			_delete_modules,
			_get_module_linked_doctype_field_map,
		)

		self.addCleanup(delete_committed_docs, "Module Def", "RemoveThis")
		self.addCleanup(drop_test_doctypes, "Doctype linked with module def")
		test_module = frappe.new_doc("Module Def")

		test_module.update({"module_name": "RemoveThis", "app_name": "frappe"})
		# in developer mode a Module Def of an app is also written into that app's files
		with patch.dict(frappe.conf, {"developer_mode": 0}):
			test_module.save()

		module_def_linked_doctype = frappe.get_doc(
			{
				"doctype": "DocType",
				"name": "Doctype linked with module def",
				"module": "RemoveThis",
				"custom": 1,
				"fields": [
					{
						"label": "Modulen't",
						"fieldname": "notmodule",
						"fieldtype": "Link",
						"options": "Module Def",
					}
				],
			}
		).insert()

		doctype_to_link_field_map = _get_module_linked_doctype_field_map()

		self.assertIn("Report", doctype_to_link_field_map)
		self.assertIn(module_def_linked_doctype.name, doctype_to_link_field_map)
		self.assertEqual(doctype_to_link_field_map[module_def_linked_doctype.name], "notmodule")
		self.assertNotIn("DocType", doctype_to_link_field_map)

		doctypes_to_delete = _delete_modules([test_module.module_name], dry_run=False)
		self.assertEqual(len(doctypes_to_delete), 1)

		_delete_doctypes(doctypes_to_delete, dry_run=False)
		_delete_module_defs([test_module.module_name], dry_run=False)
		frappe.db.commit()  # nosemgrep
		self.assertFalse(frappe.db.exists("Module Def", test_module.module_name))
		self.assertFalse(frappe.db.exists("DocType", module_def_linked_doctype.name))

	def test_dry_run(self):
		"""A dry run must not call uninstall hooks, which can't tell it from a real uninstall."""
		real_get_hooks = frappe.get_hooks
		recorder = [f"{__name__}.record_uninstall_hook"]

		def fake_get_hooks(hook=None, default="_KEEP_DEFAULT_LIST", app_name=None):
			if hook in ("before_app_uninstall", "after_app_uninstall"):
				return recorder
			if app_name == "frappe" and not hook:
				return frappe._dict(before_uninstall=recorder, after_uninstall=recorder)
			return real_get_hooks(hook, default, app_name)

		uninstall_hook_calls.clear()
		with patch.object(frappe, "get_hooks", fake_get_hooks):
			remove_app("frappe", dry_run=True, yes=True, no_backup=True)

		self.assertEqual(uninstall_hook_calls, [])

	def test_app_missing_from_bench_does_not_block_other_uninstalls(self):
		from frappe.installer import remove_from_installed_apps

		app = "abc_test_uninstall_app"
		module = "Abc Test Uninstall Module"
		doctypes = ["Abc Test Uninstall One", "Abc Test Uninstall Two"]
		missing_app = "abc_test_missing_app"
		self.addCleanup(self.delete_uninstall_leftovers, module, doctypes)
		self.addCleanup(remove_from_installed_apps, missing_app)
		self.make_app_module(app, module, doctypes)
		add_to_installed_apps(missing_app)

		with fake_app_without_hooks(app), self.set_user("test@example.com"):
			remove_app(app, yes=True, no_backup=True, force=True)

		self.assertFalse(frappe.db.exists("Module Def", module))

	def test_app_missing_from_bench_is_uninstalled_only_with_force(self):
		from frappe.installer import remove_from_installed_apps
		from frappe.utils.password import set_encrypted_password

		app = "abc_test_missing_app"
		module = "Abc Test Uninstall Module"
		settings = "Abc Test Uninstall Settings"
		icon = "Abc Test Missing App"
		# removing the app deletes the icon and commits its deletion record
		self.addCleanup(delete_committed_docs, "Desktop Icon", icon)
		self.addCleanup(self.delete_uninstall_leftovers, module, [settings])
		self.addCleanup(frappe.db.delete, "Singles", {"doctype": settings})
		self.addCleanup(remove_from_installed_apps, app)
		self.make_app_module(app, module, [])
		frappe.get_doc(
			{
				"doctype": "DocType",
				"name": settings,
				"module": module,
				"custom": 1,
				"issingle": 1,
				"fields": [{"fieldname": "api_secret", "fieldtype": "Password", "label": "API Secret"}],
				"permissions": [{"role": "System Manager", "read": 1, "write": 1}],
			}
		).insert()
		# a standard doctype, so deleting its single has to import the missing app's controller
		frappe.db.set_value("DocType", settings, "custom", 0)
		frappe.db.set_single_value(settings, "api_secret", "*" * 6)
		set_encrypted_password(settings, settings, "secret", "api_secret")
		frappe.get_doc(
			{
				"doctype": "Desktop Icon",
				"label": icon,
				"icon_type": "App",
				"app": app,
				"link_type": "External",
			}
		).insert()
		add_to_installed_apps(app)

		remove_app(app, yes=True, no_backup=True)
		self.assertIn(app, frappe.get_installed_apps())

		remove_app(app, yes=True, no_backup=True, force=True)

		self.assertNotIn(app, frappe.get_installed_apps())
		self.assertFalse(frappe.db.exists("DocType", settings))
		self.assertEqual(frappe.db.count("Singles", {"doctype": settings}), 0)
		auth = frappe.qb.Table("__Auth")
		self.assertFalse(frappe.qb.from_(auth).select(auth.name).where(auth.doctype == settings).run())
		self.assertFalse(frappe.db.exists("Module Def", module))
		self.assertFalse(frappe.db.exists("Desktop Icon", icon))


class TestSiteMigration(BaseTestCommands):
	def test_migrate_cli(self):
		with cli(frappe.commands.site.migrate) as result:
			self.assertTrue(TEST_SITE in result.stdout)
			self.assertEqual(result.exit_code, 0)
			self.assertEqual(result.exception, None)

	def test_deprecated_skip_search_index_option(self):
		context = frappe._dict(sites=[TEST_SITE], profile=False)
		with patch("frappe.migrate.SiteMigration") as site_migration:
			result = CliRunner().invoke(
				frappe.commands.site.migrate,
				["--skip-search-index"],
				obj=context,
			)

		self.assertEqual(result.exit_code, 0, result.output)
		self.assertIn("--skip-search-index is deprecated and has no effect", result.stderr)
		site_migration.return_value.run.assert_called_once_with(site=TEST_SITE)


class TestAddNewUser(BaseTestCommands):
	def test_create_user(self):
		# a new address, so the cleanup cannot delete an account the test did not create
		email = f"add-user-{frappe.generate_hash(length=10)}@example.com"
		# in process, so the user's contact is created here and not by a worker racing the cleanup
		with patch("frappe.init"), patch("frappe.connect"), patch("frappe.destroy"):
			result = CliRunner().invoke(
				frappe.commands.site.add_user_for_sites,
				[
					email,
					*shlex.split(
						"--first-name test --last-name test --password 123 --user-type 'System User' --add-role 'Accounts User' --add-role 'Sales User'"
					),
				],
				obj=frappe._dict(sites=[frappe.local.site]),
			)
		if user_id := get_user_by_email(email):
			self.addCleanup(delete_committed_docs, "User", user_id)
		self.assertEqual(result.exit_code, 0, result.output)
		user = frappe.get_doc("User", user_id)
		roles = {r.role for r in user.roles}
		self.assertEqual({"Accounts User", "Sales User"}, roles)


class TestDBUtils(BaseTestCommands):
	@skipIf(
		not (frappe.conf.db_type == "mariadb"),
		"Only for MariaDB",
	)
	def test_db_add_index(self):
		field = "reset_password_key"
		index_name = frappe.db.get_index_name((field,))
		if not frappe.db.has_index("tabUser", index_name):
			self.addCleanup(drop_user_index, field, index_name)
		self.execute("bench --site {site} add-database-index --doctype User --column " + field, {})
		frappe.db.rollback()
		self.assertTrue(frappe.db.has_index("tabUser", index_name))
		meta = frappe.get_meta("User", cached=False)
		self.assertTrue(meta.get_field(field).search_index)


def drop_user_index(field, index_name):
	# the command commits the index and the property setter that keeps it
	delete_committed_docs("Property Setter", f"User-{field}-search_index")
	frappe.db.sql_ddl(f"ALTER TABLE `tabUser` DROP INDEX `{index_name}`")
	frappe.clear_cache(doctype="User")


class TestSchedulerUtils(BaseTestCommands):
	# Retry just in case there are stuck queued jobs
	@retry(
		retry=retry_if_exception_type(AssertionError),
		stop=stop_after_attempt(3),
		wait=wait_fixed(3),
		reraise=True,
	)
	def test_ready_for_migrate(self):
		with cli(frappe.commands.scheduler.ready_for_migration) as result:
			self.assertEqual(result.exit_code, 0)


def _run_console_session(site, cells, args):
	from IPython.terminal.embed import InteractiveShellEmbed

	entered = []

	def interact(shell):
		frappe.set_user("Guest")
		for cell in cells:
			shell.run_cell(cell).raise_error()
		entered.append(True)

	with patch.object(InteractiveShellEmbed, "interact", interact):
		result = CliRunner().invoke(frappe.commands.utils.console, args=args, obj=frappe._dict(sites=[site]))
	if result.exception:
		print(result.output)
		raise result.exception
	assert result.exit_code == 0, result.output
	assert entered, "The console did not enter its interactive shell"


class TestCommandUtils(IntegrationTestCase):
	def test_bench_helper(self):
		from frappe.utils.bench_helper import get_app_groups

		app_groups = get_app_groups()
		self.assertIn("frappe", app_groups)
		self.assertIsInstance(app_groups["frappe"], click.Group)

	def run_console(self, cells, autoreload=False):
		# Isolate IPython's singleton and the console's atexit cleanup from the test runner.
		result = subprocess.run(
			[
				sys.executable,
				"-c",
				"import json, sys, frappe; frappe.init(sys.argv[1]); "
				"from frappe.commands.test_commands import _run_console_session; "
				"_run_console_session(sys.argv[1], json.loads(sys.argv[2]), json.loads(sys.argv[3]))",
				frappe.local.site,
				json.dumps(cells),
				json.dumps(["--autoreload"] if autoreload else []),
			],
			capture_output=True,
			text=True,
			timeout=30,
		)
		self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

	def test_console_frappe_and_database(self):
		self.run_console(
			[
				"assert frappe.__name__ == 'frappe'",
				f"assert frappe.local.site == {frappe.local.site!r}",
				"assert frappe.session.user == 'Guest'",
				"assert frappe.db.get_value('User', 'Guest', 'name') == 'Guest'",
				"def query_guest(): return frappe.db.get_value('User', 'Guest', 'name')",
				"assert query_guest() == 'Guest'",
			]
		)

	def test_console_does_not_expose_command_locals(self):
		self.run_console(
			[
				"assert not {'context', 'site', 'autoreload', 'register', 'terminal', "
				"'all_apps', 'failed_to_import', 'app', 'InteractiveShellEmbed', 'ultratb'} "
				"& (set(locals()) | set(globals()))",
			]
		)

	def test_console_functions_share_namespace(self):
		for autoreload in (False, True):
			with self.subTest(autoreload=autoreload):
				self.run_console(
					[
						"value = 10",
						"def first(): return value",
						"def second(): return first()",
						"assert second() == 10",
						"value = 20",
						"assert second() == 20",
						"from collections import Counter",
						"def count_values(): return Counter(first() for _ in range(3))",
						"assert count_values() == {20: 3}",
						"assert [first() for _ in range(3)] == [20, 20, 20]",
					],
					autoreload=autoreload,
				)


class TestTrimDatabase(IntegrationTestCase):
	def test_ghost_tables_include_deleted_doctype_tables(self):
		doctype = new_doctype().insert().name
		self.addCleanup(drop_test_doctypes, doctype)
		frappe.db.delete("DocType", {"name": doctype})

		ghost_tables = frappe.commands.site.get_ghost_tables()

		self.assertIn(f"tab{doctype}", ghost_tables)
		self.assertNotIn("tabUser", ghost_tables)

	def test_ghost_tables_skip_truncated_doctype_tables(self):
		doctype = new_doctype("Test " + "x" * 56)
		doctype.db_insert()
		truncated_table = f"tab{doctype.name}"[: frappe.db.MAX_COLUMN_LENGTH]

		with patch("frappe.commands.site.get_base_tables", return_value=[truncated_table]):
			self.assertNotIn(truncated_table, frappe.commands.site.get_ghost_tables())


class TestDBCli(BaseTestCommands):
	@timeout(10)
	def test_db_cli(self):
		if frappe.conf.db_type == "sqlite":
			cmd_input = b".quit"
		else:
			cmd_input = rb"\q"
		self.execute("bench --site {site} db-console", kwargs={"cmd_input": cmd_input})
		self.assertEqual(self.returncode, 0)

	def test_db_cli_with_sql(self):
		if frappe.db.db_type == "postgres":
			self.execute("bench --site {site} db-console -c 'select 1'")
		elif frappe.db.db_type == "mariadb":
			self.execute("bench --site {site} db-console -e 'select 1'")
		else:
			self.execute("bench --site {site} db-console 'select 1'")
		self.assertEqual(self.returncode, 0)
		self.assertIn("1", self.stdout)


class TestSchedulerCLI(BaseTestCommands):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.enable_scheduler = frappe.db.get_single_value("System Settings", "enable_scheduler")

	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()
		frappe.db.set_single_value("System Settings", "enable_scheduler", cls.enable_scheduler)
		frappe.db.commit()  # the scheduler commands changed it in another process; nosemgrep

	def test_scheduler_status(self):
		self.execute("bench --site {site} scheduler status")
		self.assertEqual(self.returncode, 0)
		self.assertRegex(self.stdout, r"Scheduler is (disabled|enabled) for site .*")

		self.execute("bench --site {site} scheduler status -f json")
		parsed_output = frappe.parse_json(self.stdout)
		self.assertEqual(self.returncode, 0)
		self.assertIsInstance(parsed_output, dict)
		self.assertIn("status", parsed_output)
		self.assertIn("site", parsed_output)

	def test_scheduler_enable_disable(self):
		self.execute("bench --site {site} scheduler disable")
		self.assertEqual(self.returncode, 0)
		self.assertRegex(self.stdout, r"Scheduler is disabled for site .*")

		self.execute("bench --site {site} scheduler enable")
		self.assertEqual(self.returncode, 0)
		self.assertRegex(self.stdout, r"Scheduler is enabled for site .*")

	def test_scheduler_pause_resume(self):
		self.execute("bench --site {site} scheduler pause")
		self.assertEqual(self.returncode, 0)
		self.assertRegex(self.stdout, r"Scheduler is paused for site .*")

		self.execute("bench --site {site} scheduler resume")
		self.assertEqual(self.returncode, 0)
		self.assertRegex(self.stdout, r"Scheduler is resumed for site .*")


class TestCLIImplementation(BaseTestCommands):
	def test_missing_commands(self):
		self.execute("bench --site {site} migrat")
		self.assertNotEqual(self.returncode, 0)
		self.assertRegex(self.stderr, r"No such.*migrat.*migrate")


class TestGunicornWorker(IntegrationTestCase):
	port = 8005

	def spawn_gunicorn(self, args=None):
		self.handle = subprocess.Popen(
			[
				sys.executable,
				"-m",
				"gunicorn",
				"-b",
				f"127.0.0.1:{self.port}",
				"-w1",
				"frappe.app:application",
				"--preload",
				*(args or ()),
			],
		)
		time.sleep(1)  # let worker startup finish
		self.addCleanup(self.kill_gunicorn)

	def kill_gunicorn(self):
		time.sleep(2)
		self.handle.send_signal(signal.SIGTERM)
		try:
			self.handle.communicate(timeout=2)
		except subprocess.TimeoutExpired:
			pass

		time.sleep(2)
		execute_in_shell("pgrep gunicorn | xargs -L1 kill -9")

	@unittest.skip("Flaky test")
	def test_gunicorn_ping_sync(self):
		self.spawn_gunicorn()
		path = f"http://{self.TEST_SITE}:{self.port}/api/method/ping"
		self.assertEqual(requests.get(path).status_code, 200)

	@unittest.skip("Flaky test")
	def test_gunicorn_ping_gthread(self):
		self.spawn_gunicorn(["--threads=2"])
		path = f"http://{self.TEST_SITE}:{self.port}/api/method/ping"
		self.assertEqual(requests.get(path).status_code, 200)

	@unittest.skip("Flaky test")
	def test_gunicorn_idle_cpu_usage(self):
		def get_total_usage():
			process = psutil.Process(self.handle.pid)
			return sum(c.cpu_percent(1.0) for c in process.children(True)) + process.cpu_percent(1.0)

		usage_threshold = 10

		self.spawn_gunicorn(["--threads=2"])
		self.assertLessEqual(get_total_usage(), usage_threshold)

		# Wake up at least one thread, go idle and check again
		path = f"http://{self.TEST_SITE}:{self.port}/api/method/ping"
		self.assertEqual(requests.get(path).status_code, 200)
		self.assertLessEqual(get_total_usage(), usage_threshold)


@requires_test_service(TestService.BACKGROUND_WORKER)
class TestRQWorker(IntegrationTestCase):
	def spawn_rq(self, args=None, pool=False):
		self.handle = subprocess.Popen(
			["bench", "worker-pool" if pool else "worker", *(args or ())],
		)
		self.addCleanup(self.kill_rq)
		self.wait_for_worker()

	def wait_for_worker(self):
		from rq import Worker

		from frappe.utils.background_jobs import get_redis_conn

		process = psutil.Process(self.handle.pid)
		for _ in range(300):
			pids = {process.pid, *(child.pid for child in process.children(recursive=True))}
			if any(worker.pid in pids for worker in Worker.all(connection=get_redis_conn())):
				return
			time.sleep(0.1)
		self.fail("The RQ worker did not register within 30 seconds")

	def wait_for_jobs(self, jobs):
		for _ in range(300):
			if all(job.get_status(refresh=True) in ("finished", "failed") for job in jobs):
				return
			time.sleep(0.1)
		self.fail("The enqueued jobs did not finish within 30 seconds")

	def kill_rq(self):
		self.handle.send_signal(signal.SIGINT)
		try:
			self.handle.communicate(timeout=1)
		except subprocess.TimeoutExpired:
			self.handle.kill()

	def get_total_usage(self):
		process = psutil.Process(self.handle.pid)
		return sum(c.cpu_percent(1.0) for c in process.children(True)) + process.cpu_percent(1.0)

	def test_rq_idle_cpu_usage(self):
		self.spawn_rq()
		self.assertLessEqual(self.get_total_usage(), 2)

		self.wait_for_jobs([frappe.enqueue("frappe.ping") for _ in range(3)])
		self.assertLessEqual(self.get_total_usage(), 2)

	def test_rq_pool_idle_cpu_usage(self):
		self.spawn_rq(pool=True)
		self.assertLessEqual(self.get_total_usage(), 10)

		self.wait_for_jobs([frappe.enqueue("frappe.ping") for _ in range(3)])
		self.assertLessEqual(self.get_total_usage(), 10)
