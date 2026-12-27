# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import contextlib

# imports - standard imports
import gzip
import os
import shlex
import sqlite3
import stat
import sys
import tarfile
import tempfile
from calendar import timegm
from collections.abc import Callable, Iterator
from datetime import datetime
from glob import glob
from pathlib import Path
from shutil import copyfileobj, which

# imports - third party imports
import click
from cryptography.fernet import Fernet

# imports - module imports
import frappe
import frappe.utils
from frappe import _, conf
from frappe.utils import cint, get_file_size, get_url, now, now_datetime

# backup variable for backwards compatibility
verbose = False
compress = False
_verbose = verbose
base_tables = ["__Auth", "__global_search", "__UserSettings"]
# A site makes a new signing key when it has none, so a lost key is easy to replace.
NEVER_BACKED_UP_TABLES = ("__OAuthSigningKey",)

BACKUP_ENCRYPTION_CONFIG_KEY = "backup_encryption_key"
REMOTE_BLOB_BATCH_SIZE = 1000


def backup_sqlite_database(database_path: str | os.PathLike, backup_path: str | os.PathLike) -> None:
	"""Write a compressed, transactionally consistent snapshot of a live SQLite database."""
	database_uri = f"{Path(database_path).resolve().as_uri()}?mode=ro"
	with tempfile.TemporaryDirectory(prefix="frappe-sqlite-backup-") as temp_directory:
		snapshot_path = Path(temp_directory) / "snapshot.db"
		with (
			contextlib.closing(sqlite3.connect(database_uri, uri=True, timeout=15)) as source,
			contextlib.closing(sqlite3.connect(snapshot_path)) as snapshot,
		):
			source.backup(snapshot)
			delete_never_backed_up_rows(snapshot)

		# This path is created inside our private temporary directory; it contains no user input.
		with (
			open(snapshot_path, "rb") as snapshot,  # nosemgrep: frappe-security-file-traversal
			gzip.open(backup_path, "wb") as compressed_backup,
		):
			copyfileobj(snapshot, compressed_backup)


def delete_never_backed_up_rows(snapshot: sqlite3.Connection) -> None:
	existing_tables = {
		name for (name,) in snapshot.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
	}
	for table in NEVER_BACKED_UP_TABLES:
		if table in existing_tables:
			snapshot.execute(f'DELETE FROM "{table}"')
	snapshot.commit()
	# SQLite keeps deleted rows readable in free pages, also rows the site deleted before this backup
	snapshot.execute("VACUUM")


def get_remote_blob_filters(is_private: bool) -> dict:
	"""File Blob filters for blobs that are not on local disk."""
	return {"driver": ("!=", "local"), "status": "Ready", "is_private": is_private}


class BackupGenerator:
	"""
	This class contains methods to perform On Demand Backup

	To initialize, specify (db_name, user, password, db_file_name=None, db_host="127.0.0.1")
	If specifying db_file_name, also append ".sql.gz"
	"""

	def __init__(
		self,
		db_name,
		user,
		password,
		backup_path=None,
		backup_path_db=None,
		backup_path_files=None,
		backup_path_private_files=None,
		db_socket=None,
		db_host=None,
		db_port=None,
		db_type=None,
		backup_path_conf=None,
		ignore_conf=False,
		compress_files=False,
		include_doctypes="",
		exclude_doctypes="",
		verbose=False,
		old_backup_metadata=False,
		rollback_callback=None,
		for_mariadb=False,
	):
		global _verbose
		self.compress_files = compress_files or compress
		self.db_socket = db_socket
		self.db_host = db_host
		self.db_port = db_port
		self.db_name = db_name
		self.db_type = db_type
		self.user = user
		self.password = password
		self.backup_path = backup_path
		self.backup_path_conf = backup_path_conf
		self.backup_path_db = backup_path_db
		self.backup_path_files = backup_path_files
		self.backup_path_private_files = backup_path_private_files
		self.ignore_conf = ignore_conf
		self.include_doctypes = include_doctypes
		self.exclude_doctypes = exclude_doctypes
		self.partial = False
		self.old_backup_metadata = old_backup_metadata
		self.rollback_callback = rollback_callback
		self.for_mariadb = for_mariadb

		site = frappe.local.site or frappe.generate_hash(length=8)
		self.site_slug = site.replace(".", "_")
		self.verbose = verbose
		self.setup_backup_directory()
		self.setup_backup_tables()
		_verbose = verbose

	def setup_backup_directory(self):
		specified = (
			self.backup_path
			or self.backup_path_db
			or self.backup_path_files
			or self.backup_path_private_files
			or self.backup_path_conf
		)

		if not specified:
			backups_folder = get_backup_path()
			if not os.path.exists(backups_folder):
				os.makedirs(backups_folder, exist_ok=True)
		else:
			if self.backup_path:
				os.makedirs(self.backup_path, exist_ok=True)

			for file_path in {
				self.backup_path_files,
				self.backup_path_db,
				self.backup_path_private_files,
				self.backup_path_conf,
			}:
				if file_path:
					dir = os.path.dirname(file_path)
					os.makedirs(dir, exist_ok=True)

	def _set_existing_tables(self):
		"""Ensure self._existing_tables is set to the tables a backup may contain."""
		if not hasattr(self, "_existing_tables"):
			self._existing_tables = [
				table for table in frappe.db.get_tables() if table not in NEVER_BACKED_UP_TABLES
			]

	def setup_backup_tables(self):
		"""Set self.backup_includes, self.backup_excludes based on include_doctypes, exclude_doctypes"""
		self._set_existing_tables()

		requested_includes = [d.strip() for d in self.include_doctypes.split(",") if d.strip()]

		self.backup_includes = _get_tables(requested_includes, self._existing_tables)
		self.backup_excludes = _get_tables(self.exclude_doctypes.strip().split(","), self._existing_tables)

		if requested_includes and not self.backup_includes:
			# Every requested DocType is stored in the site's log database, which is
			# deliberately outside the scope of a site backup. Leaving the list empty would
			# read as "no subset was asked for" at `self.partial` below, and the generator
			# would quietly dump the entire primary database instead of the requested subset.
			frappe.throw(
				_(
					"Backup requested only for DocType(s) held in the log database: {0}. "
					"Log DocTypes are not included in site backups, so there is nothing to back up."
				).format(", ".join(requested_includes)),
				exc=frappe.ValidationError,
			)

		self.set_backup_tables_from_config()
		self.partial = bool(self.backup_includes or self.backup_excludes)

	def set_backup_tables_from_config(self):
		"""Set self.backup_includes, self.backup_excludes based on site config.

		Uses `strict=False` when resolving config entries: stale doctype
		names (e.g. from an uninstalled app) log a warning and are skipped
		rather than aborting the scheduled backup. If the config resolves
		to entirely-unknown doctypes, `_get_tables` takes a full backup with
		warning message.
		"""
		if self.ignore_conf:
			return

		backup_conf = frappe.conf.get("backup", {})
		self._set_existing_tables()
		if not self.backup_includes:
			if specified_tables := _get_tables(
				backup_conf.get("includes", []), self._existing_tables, strict=False
			):
				self.backup_includes = specified_tables + base_tables
			else:
				self.backup_includes = []

		if not self.backup_excludes:
			self.backup_excludes = _get_tables(
				backup_conf.get("excludes", []), self._existing_tables, strict=False
			)

	@property
	def site_config_backup_path(self):
		# For backwards compatibility
		click.secho(
			"BackupGenerator.site_config_backup_path has been deprecated in favour of"
			" BackupGenerator.backup_path_conf",
			fg="yellow",
		)
		return getattr(self, "backup_path_conf", None)

	def get_backup(self, older_than=24, ignore_files=False, force=False):
		"""
		Takes a new dump if existing file is old
		and sends the link to the file as email
		"""
		# Check if file exists and is less than a day old
		# If not Take Dump
		if not force and not self.for_mariadb:
			(
				last_db,
				last_file,
				last_private_file,
				site_config_backup_path,
			) = self.get_recent_backup(older_than)
		else:
			last_db, last_file, last_private_file, site_config_backup_path = (
				False,
				False,
				False,
				False,
			)

		if not (
			self.backup_path_conf
			and self.backup_path_db
			and self.backup_path_files
			and self.backup_path_private_files
		):
			self.set_backup_file_name()

		if not (last_db and last_file and last_private_file and site_config_backup_path):
			self.delete_if_step_fails(self.take_dump, self.backup_path_db)
			self.delete_if_step_fails(self.copy_site_config, self.backup_path_conf)
			if not ignore_files:
				self.delete_if_step_fails(
					self.backup_files, self.backup_path_files, self.backup_path_private_files
				)

			if frappe.get_system_settings("encrypt_backup"):
				self.backup_encryption()

		else:
			self.backup_path_files = last_file
			self.backup_path_db = last_db
			self.backup_path_private_files = last_private_file
			self.backup_path_conf = site_config_backup_path

	def set_backup_file_name(self):
		partial = "-partial" if self.partial else ""
		ext = "tgz" if self.compress_files else "tar"
		enc = "-enc" if frappe.get_system_settings("encrypt_backup") else ""
		self.todays_date = now_datetime().strftime("%Y%m%d_%H%M%S")

		for_conf = f"{self.todays_date}-{self.site_slug}-site_config_backup{enc}.json"
		export = "-mariadb" if self.for_mariadb and self.db_type == "sqlite" else ""
		for_db = f"{self.todays_date}-{self.site_slug}{partial}-database{export}{enc}.sql.gz"
		for_public_files = f"{self.todays_date}-{self.site_slug}-files{enc}.{ext}"
		for_private_files = f"{self.todays_date}-{self.site_slug}-private-files{enc}.{ext}"
		backup_path = self.backup_path or get_backup_path()

		if not self.backup_path_conf:
			self.backup_path_conf = os.path.join(backup_path, for_conf)
		if not self.backup_path_db:
			self.backup_path_db = os.path.join(backup_path, for_db)
		if not self.backup_path_files:
			self.backup_path_files = os.path.join(backup_path, for_public_files)
		if not self.backup_path_private_files:
			self.backup_path_private_files = os.path.join(backup_path, for_private_files)

	def backup_encryption(self):
		"""
		Encrypt all the backups created using gpg.
		"""
		if which("gpg") is None:
			click.secho("Please install `gpg` and ensure its available in your PATH", fg="red")
			sys.exit(1)
		paths = (self.backup_path_db, self.backup_path_files, self.backup_path_private_files)
		for path in paths:
			if os.path.exists(path):
				cmd_string = "gpg --yes --passphrase {passphrase} --pinentry-mode loopback -c {filelocation}"
				try:
					command = cmd_string.format(
						passphrase=shlex.quote(get_or_generate_backup_encryption_key()),
						filelocation=shlex.quote(path),
					)

					frappe.utils.execute_in_shell(command)
					os.rename(path + ".gpg", path)

				except Exception as err:
					print(err)
					click.secho(
						"Error occurred during encryption. Files are stored without encryption.", fg="red"
					)

	def get_recent_backup(self, older_than, partial=False):
		backup_path = get_backup_path()
		separator = suffix = ""
		if partial:
			separator = "*"

		if frappe.get_system_settings("encrypt_backup"):
			suffix = "-enc"

		file_type_slugs = {
			"database": f"*-{{}}-{separator}database{suffix}.sql.gz",
			"public": f"*-{{}}-files{suffix}.tar",
			"private": f"*-{{}}-private-files{suffix}.tar",
			"config": f"*-{{}}-site_config_backup{suffix}.json",
		}

		def backup_time(file_path):
			file_name = file_path.split(os.sep)[-1]
			file_timestamp = file_name.split("-", 1)[0]
			return timegm(datetime.strptime(file_timestamp, "%Y%m%d_%H%M%S").utctimetuple())

		def get_latest(file_pattern):
			file_pattern = os.path.join(backup_path, file_pattern.format(self.site_slug))
			file_list = glob(file_pattern)
			if file_list:
				# names only carry seconds, so mtime breaks same-second ties
				return max(file_list, key=lambda path: (backup_time(path), os.path.getmtime(path)))

		def old_enough(file_path):
			if file_path:
				if not os.path.isfile(file_path) or is_file_old(file_path, older_than):
					return None
				return file_path

		latest_backups = {file_type: get_latest(pattern) for file_type, pattern in file_type_slugs.items()}

		recent_backups = {file_type: old_enough(file_name) for file_type, file_name in latest_backups.items()}

		return (
			recent_backups.get("database"),
			recent_backups.get("public"),
			recent_backups.get("private"),
			recent_backups.get("config"),
		)

	def zip_files(self):
		# For backwards compatibility - pre v13
		click.secho(
			"BackupGenerator.zip_files has been deprecated in favour of BackupGenerator.backup_files",
			fg="yellow",
		)
		return self.backup_files()

	def get_summary(self):
		summary = {
			"config": {
				"path": self.backup_path_conf,
				"size": get_file_size(self.backup_path_conf, format=True),
			},
			"database": {
				"path": self.backup_path_db,
				"size": get_file_size(self.backup_path_db, format=True),
			},
		}

		if os.path.exists(self.backup_path_files) and os.path.exists(self.backup_path_private_files):
			summary.update(
				{
					"public": {
						"path": self.backup_path_files,
						"size": get_file_size(self.backup_path_files, format=True),
					},
					"private": {
						"path": self.backup_path_private_files,
						"size": get_file_size(self.backup_path_private_files, format=True),
					},
				}
			)

		return summary

	def print_summary(self):
		backup_summary = self.get_summary()
		print(f"Backup Summary for {frappe.local.site} at {now()}")

		title = max(len(x) for x in backup_summary)
		path = max(len(x["path"]) for x in backup_summary.values())

		for _type, info in backup_summary.items():
			template = f"{{0:{title}}}: {{1:{path}}} {{2}}"
			print(template.format(_type.title(), os.path.abspath(info["path"]), info["size"]))

	def backup_files(self):
		for folder in ("public", "private"):
			files_path = frappe.get_site_path(folder, "files")
			backup_path = self.backup_path_files if folder == "public" else self.backup_path_private_files
			is_private = folder == "private"
			# a streamed backup writes to a named pipe, which cannot be appended to
			is_pipe = os.path.exists(backup_path) and stat.S_ISFIFO(os.stat(backup_path).st_mode)
			should_add_blobs = not is_pipe and self.has_remote_blobs(is_private)
			archive_path = backup_path

			if self.compress_files and not should_add_blobs:
				cmd_string = "set -o pipefail; tar cf - {1} | gzip > {0}"
			else:
				cmd_string = "tar -cf {0} {1}"
				# a .tgz cannot be appended to; gzip runs after the blobs are added
				if self.compress_files:
					archive_path = backup_path.removesuffix(".tgz") + ".tar.part"

			try:
				try:
					frappe.utils.execute_in_shell(
						cmd_string.format(shlex.quote(archive_path), shlex.quote(files_path)),
						verbose=self.verbose,
						low_priority=True,
						check_exit_code=True,
					)
				except frappe.CommandFailedError as e:
					if e.err and "file changed as we read it" in e.err:
						click.secho(
							"Ignoring `tar: file changed as we read it` to prevent backup failure",
							fg="red",
						)
					else:
						raise e

				if should_add_blobs:
					self.add_blobs_to_archive(archive_path, files_path, is_private)
				if archive_path != backup_path:
					self.compress_archive(archive_path, backup_path)
			finally:
				if archive_path != backup_path and os.path.exists(archive_path):
					os.remove(archive_path)

	def has_remote_blobs(self, is_private: bool) -> bool:
		"""True when a Ready blob of this privacy lives on a driver other than ``local``."""
		return bool(frappe.db.exists("File Blob", get_remote_blob_filters(is_private)))

	def get_remote_blobs(self, is_private: bool) -> Iterator[frappe._dict]:
		"""Remote blob rows of one privacy, paged by name."""
		after_name = ""
		while True:
			rows = frappe.get_all(
				"File Blob",
				filters={**get_remote_blob_filters(is_private), "name": (">", after_name)},
				fields=["name", "key", "driver", "is_private", "file_size", "creation"],
				order_by="name asc",
				limit=REMOTE_BLOB_BATCH_SIZE,
			)
			if not rows:
				return
			yield from rows
			after_name = rows[-1].name

	def add_blobs_to_archive(self, archive_path: str, files_path: str, is_private: bool) -> None:
		"""Append remote blobs to a plain tar, at the path their cached copy would have."""
		from frappe.storage.cache import get_cache_key
		from frappe.storage.driver import get_driver

		with tarfile.open(archive_path, "a") as tar:
			for row in self.get_remote_blobs(is_private):
				info = tarfile.TarInfo(os.path.join(files_path, get_cache_key(row)))
				info.size = int(row.file_size)
				info.mtime = int(row.creation.timestamp())
				info.mode = 0o644
				try:
					stream = get_driver(row.driver).read(row.key, is_private=is_private)
				except FileNotFoundError:
					click.secho(f"Skipping blob {row.name}: its object is missing from storage", fg="red")
					continue
				with stream:
					tar.addfile(info, stream)

	def compress_archive(self, archive_path: str, backup_path: str) -> None:
		"""Gzip a plain tar into the backup path."""
		frappe.utils.execute_in_shell(
			f"gzip -c {shlex.quote(archive_path)} > {shlex.quote(backup_path)}",
			verbose=self.verbose,
			low_priority=True,
			check_exit_code=True,
		)

	def copy_site_config(self):
		site_config_backup_path = self.backup_path_conf
		site_config_path = os.path.join(frappe.get_site_path(), "site_config.json")

		with open(site_config_backup_path, "w") as n, open(site_config_path) as c:
			n.write(c.read())

	def get_dump_header(self) -> str:
		from frappe.utils.change_log import get_app_branch

		if self.old_backup_metadata:
			database_header_content = [
				f"Backup generated by Frappe {frappe.__version__} on branch {get_app_branch('frappe') or 'N/A'}",
				"",
			]
		else:
			database_header_content = [
				"begin frappe metadata",
				"[frappe]",
				f"version = {frappe.__version__}",
				f"branch = {get_app_branch('frappe') or 'N/A'}",
				"end frappe metadata",
				"",
			]

		if self.backup_includes:
			backup_info = ("Backing Up Tables: ", ", ".join(self.backup_includes))
		elif self.backup_excludes:
			backup_info = ("Skipping Tables: ", ", ".join(self.backup_excludes))

		if self.partial:
			if self.verbose:
				print("".join(backup_info), "\n")
			database_header_content.extend(
				[
					f"Partial Backup of Frappe Site {frappe.local.site}",
					("Backup contains: " if self.backup_includes else "Backup excludes: ") + backup_info[1],
					"",
				]
			)

		return "\n".join(f"-- {x}" for x in database_header_content) + "\n"

	def take_mariadb_dump(self, db_path: Path) -> None:
		from frappe.database.sqlite.mariadb_dump import MariaDBDumpWriter

		writer = MariaDBDumpWriter(
			db_path, self.backup_includes, [*self.backup_excludes, *NEVER_BACKED_UP_TABLES], self.verbose
		)
		writer.write(self.backup_path_db, self.get_dump_header())

	def take_dump(self):
		if self.db_type == "sqlite":
			db_path = Path(frappe.get_site_path()) / "db" / f"{self.db_name}.db"
			if self.for_mariadb:
				self.take_mariadb_dump(db_path)
			else:
				backup_sqlite_database(db_path, self.backup_path_db)
			return

		if self.for_mariadb and self.db_type != "mariadb":
			frappe.throw(_("A MariaDB-compatible backup can only be taken of a SQLite or MariaDB site."))
		if self.for_mariadb:
			click.echo("Site already uses MariaDB; ignoring --for-mariadb.")

		gzip_exc: str = which("gzip")
		if not gzip_exc:
			frappe.throw(
				_("gzip not found in PATH! This is required to take a backup."), exc=frappe.ExecutableNotFound
			)

		with gzip.open(self.backup_path_db, "wt") as f:
			f.write(self.get_dump_header())

		cmd = []
		extra = []
		if self.db_type == "mariadb":
			if self.backup_includes:
				extra.extend(self.backup_includes)
			else:
				extra.extend(
					f"--ignore-table={self.db_name}.{table}"
					for table in (*self.backup_excludes, *NEVER_BACKED_UP_TABLES)
				)

		elif self.db_type == "postgres":
			if self.backup_includes:
				extra.extend([f'--table=public."{table}"' for table in self.backup_includes])
			else:
				extra.extend(
					f'--exclude-table-data=public."{table}"'
					for table in (*self.backup_excludes, *NEVER_BACKED_UP_TABLES)
				)

		from frappe.database import get_command

		bin, args, bin_name = get_command(
			socket=self.db_socket,
			host=self.db_host,
			port=self.db_port,
			user=self.user,
			password=self.password,
			db_name=self.db_name,
			extra=extra,
			dump=True,
		)
		if not bin:
			frappe.throw(
				_("{} not found in PATH! This is required to take a backup.").format(bin_name),
				exc=frappe.ExecutableNotFound,
			)
		cmd.append(bin)
		cmd.append(shlex.join(args))

		command = " ".join(["set -o pipefail;", *cmd, "|", gzip_exc, ">>", shlex.quote(self.backup_path_db)])
		if self.verbose:
			print(command.replace(shlex.quote(self.password), "*" * 10) + "\n")

		frappe.utils.execute_in_shell(command, low_priority=True, check_exit_code=True)

	def send_email(self):
		"""
		Sends the link to backup file located at erpnext/backups
		"""
		from frappe.email import get_system_managers

		recipient_list = get_system_managers()
		db_backup_url = get_url(os.path.join("backups", os.path.basename(self.backup_path_db)))
		files_backup_url = get_url(os.path.join("backups", os.path.basename(self.backup_path_files)))

		msg = f"""Hello,

Your backups are ready to be downloaded.

1. [Click here to download the database backup]({db_backup_url})
2. [Click here to download the files backup]({files_backup_url})

This link will be valid for 24 hours. A new backup will be available for
download only after 24 hours."""

		datetime_str = datetime.fromtimestamp(os.stat(self.backup_path_db).st_ctime)
		subject = datetime_str.strftime("%d/%m/%Y %H:%M:%S") + """ - Backup ready to be downloaded"""

		frappe.sendmail(recipients=recipient_list, message=msg, subject=subject)
		return recipient_list

	def add_to_rollback(self, func: Callable) -> None:
		"""
		Adds the given callable to the rollback CallbackManager stack

		:param func: The callable to add to the rollback stack
		:return: Nothing
		"""
		if self.rollback_callback:
			self.rollback_callback.add(func)

	def delete_if_step_fails(self, step: Callable, *paths: str):
		"""
		Deletes the given path if the given step fails

		:param step: The step to execute
		:param paths: The paths to delete
		:return: Nothing
		"""
		try:
			step()
		except Exception as e:
			for path in paths:
				if os.path.exists(path):
					os.remove(path)
			raise e
		for path in paths:
			self.add_to_rollback(lambda: os.remove(path))


def _get_tables(doctypes: list[str], existing_tables: list[str], strict: bool = True) -> list[str]:
	"""Return tables for the given doctypes.

	`strict=True` (default; CLI / programmatic direct callers): raise
	    ValidationError if any input doctype doesn't resolve. Caller can
	    fix the input immediately.

	`strict=False` (site-config-driven paths): scheduled backups shouldn't
	    break on stale config left over from an app uninstall / doctype
	    rename, but we should also not silently take the wrong backup.
	    Two sub-cases, both warn explicitly so the admin sees what
	    happened:
	      - partial-resolve: some entries valid, some not → continue with
	        the valid subset, warn about the missing ones
	      - all-invalid:  no entries valid → return empty list (flows
	        through as a full backup) and warn LOUDLY that a full backup
	        is being taken as a fallback.
	"""
	from frappe.utils.logging import is_log_doctype

	tables = []
	missing = []
	for doctype in doctypes:
		doctype = (doctype or "").strip()
		if not doctype:
			continue
		if is_log_doctype(doctype):
			# A log DocType keeps its rows in the site's separate log database, so the
			# database being dumped holds no table for it. It is neither included nor
			# missing -- there is nothing here for a SQL dump to act on -- so drop it
			# rather than reporting it as an unknown DocType and aborting the backup.
			continue

		table = frappe.utils.get_table_name(doctype)
		if table in existing_tables:
			tables.append(table)
		else:
			missing.append(doctype)

	if missing:
		if strict:
			frappe.throw(
				_(
					"Backup requested for unknown DocType(s): {0}. "
					"Check for typos or use the exact DocType name (case-sensitive). "
					"Aborting to avoid taking a full backup instead of the requested subset."
				).format(", ".join(missing)),
				exc=frappe.ValidationError,
			)
		elif not tables:
			# All entries invalid. Fall back to full backup rather than
			# aborting the scheduled run — but warn LOUDLY so admin knows
			# the requested subset couldn't be produced.
			frappe.logger().warning(
				f"Backup: site config backup.includes/excludes references only "
				f"unknown DocType(s): {', '.join(missing)}. "
				f"Falling back to FULL BACKUP — no partial subset could be produced. "
				f"Fix the site config entries to restore partial backup behavior."
			)
		else:
			# Partial resolve — tolerated maintenance case. Warn about
			# skipped entries so admin knows the backup no longer covers
			# those doctypes.
			frappe.logger().warning(
				f"Backup: skipping unknown DocType(s) from site config: {', '.join(missing)}. "
				f"Continuing with {len(tables)} valid entries — the resulting backup "
				f"will NOT contain data for the skipped doctypes."
			)

	return tables


@frappe.whitelist(methods=["GET", "POST"])
def fetch_latest_backups(partial: bool = False) -> dict:
	"""Fetch paths of the latest backup taken in the last 30 days.

	Note: Only for System Managers

	Return:
	        dict: relative Backup Paths
	"""
	frappe.only_for("System Manager")
	odb = BackupGenerator(
		frappe.conf.db_name,
		frappe.conf.db_user,
		frappe.conf.db_password,
		db_socket=frappe.conf.db_socket,
		db_host=frappe.conf.db_host,
		db_port=frappe.conf.db_port,
		db_type=frappe.conf.db_type,
	)
	database, public, private, config = odb.get_recent_backup(older_than=24 * 30, partial=partial)

	return {"database": database, "public": public, "private": private, "config": config}


def scheduled_backup(
	older_than=6,
	ignore_files=False,
	backup_path=None,
	backup_path_db=None,
	backup_path_files=None,
	backup_path_private_files=None,
	backup_path_conf=None,
	ignore_conf=False,
	include_doctypes="",
	exclude_doctypes="",
	compress=False,
	force=False,
	verbose=False,
	old_backup_metadata=False,
	rollback_callback=None,
	for_mariadb=False,
):
	"""this function is called from scheduler
	deletes backups older than 7 days
	takes backup"""
	return new_backup(
		older_than=older_than,
		ignore_files=ignore_files,
		backup_path=backup_path,
		backup_path_db=backup_path_db,
		backup_path_files=backup_path_files,
		backup_path_private_files=backup_path_private_files,
		backup_path_conf=backup_path_conf,
		ignore_conf=ignore_conf,
		include_doctypes=include_doctypes,
		exclude_doctypes=exclude_doctypes,
		compress=compress,
		force=force,
		verbose=verbose,
		old_backup_metadata=old_backup_metadata,
		rollback_callback=rollback_callback,
		for_mariadb=for_mariadb,
	)


def new_backup(
	older_than=6,
	ignore_files=False,
	backup_path=None,
	backup_path_db=None,
	backup_path_files=None,
	backup_path_private_files=None,
	backup_path_conf=None,
	ignore_conf=False,
	include_doctypes="",
	exclude_doctypes="",
	compress=False,
	force=False,
	verbose=False,
	old_backup_metadata=False,
	rollback_callback=None,
	for_mariadb=False,
):
	delete_temp_backups()
	odb = BackupGenerator(
		frappe.conf.db_name,
		frappe.conf.db_user,
		frappe.conf.db_password,
		db_socket=frappe.conf.db_socket,
		db_host=frappe.conf.db_host,
		db_port=frappe.conf.db_port,
		db_type=frappe.conf.db_type,
		backup_path=backup_path,
		backup_path_db=backup_path_db,
		backup_path_files=backup_path_files,
		backup_path_private_files=backup_path_private_files,
		backup_path_conf=backup_path_conf,
		ignore_conf=ignore_conf,
		include_doctypes=include_doctypes,
		exclude_doctypes=exclude_doctypes,
		verbose=verbose,
		compress_files=compress,
		old_backup_metadata=old_backup_metadata,
		rollback_callback=rollback_callback,
		for_mariadb=for_mariadb,
	)
	odb.get_backup(older_than, ignore_files, force=force)
	return odb


def delete_temp_backups(older_than=23):
	"""
	Cleans up the backup_link_path directory by deleting older files
	"""
	older_than = cint(frappe.conf.keep_backups_for_hours) or older_than
	backup_path = get_backup_path()
	if os.path.exists(backup_path):
		file_list = os.listdir(get_backup_path())
		for this_file in file_list:
			this_file_path = os.path.join(get_backup_path(), this_file)
			if is_file_old(this_file_path, older_than):
				os.remove(this_file_path)


def is_file_old(file_path, older_than=24) -> bool:
	"""
	Return True if the path is older than specified hours. Also treat non-existent paths as "old".
	"""
	if os.path.exists(file_path):
		from datetime import timedelta

		# Get timestamp of the file
		file_datetime = datetime.fromtimestamp(os.stat(file_path).st_ctime)
		if datetime.today() - file_datetime >= timedelta(hours=older_than):
			if _verbose:
				print(f"File {file_path} is older than {older_than} hours")
			return True
		else:
			if _verbose:
				print(f"File {file_path} is recent")
			return False
	else:
		if _verbose:
			print(f"File {file_path} does not exist")
		return True


def get_backup_path():
	return frappe.utils.get_site_path(conf.get("backup_path", "private/backups"))


@frappe.whitelist(methods=["POST"])
def get_backup_encryption_key():
	frappe.only_for("System Manager")
	return get_or_generate_backup_encryption_key()


def get_or_generate_backup_encryption_key():
	from frappe.installer import update_site_config

	key = frappe.conf.get(BACKUP_ENCRYPTION_CONFIG_KEY)
	if key:
		return key

	key = Fernet.generate_key().decode()
	update_site_config(BACKUP_ENCRYPTION_CONFIG_KEY, key)

	return key


@contextlib.contextmanager
def decrypt_backup(file_path: str, passphrase: str):
	if which("gpg") is None:
		click.secho("Please install `gpg` and ensure its available in your PATH", fg="red")
		sys.exit(1)
	if not os.path.exists(file_path):
		print("Invalid path: ", file_path)
		return
	else:
		file_path_with_ext = file_path + ".gpg"
		os.rename(file_path, file_path_with_ext)

		cmd_string = "gpg --yes --passphrase {passphrase} --pinentry-mode loopback -o {decrypted_file} -d {file_location}"
		command = cmd_string.format(
			passphrase=shlex.quote(passphrase),
			file_location=shlex.quote(file_path_with_ext),
			decrypted_file=shlex.quote(file_path),
		)
	frappe.utils.execute_in_shell(command)
	try:
		yield
	finally:
		if os.path.exists(file_path_with_ext):
			if os.path.exists(file_path):
				os.remove(file_path)
			if os.path.exists(file_path.rstrip(".gz")):
				os.remove(file_path.rstrip(".gz"))
			os.rename(file_path_with_ext, file_path)


def backup(
	with_files=False,
	backup_path_db=None,
	backup_path_files=None,
	backup_path_private_files=None,
	backup_path_conf=None,
):
	"Backup"
	odb = scheduled_backup(
		ignore_files=not with_files,
		backup_path_db=backup_path_db,
		backup_path_files=backup_path_files,
		backup_path_private_files=backup_path_private_files,
		backup_path_conf=backup_path_conf,
		force=True,
	)
	return {
		"backup_path_db": odb.backup_path_db,
		"backup_path_files": odb.backup_path_files,
		"backup_path_private_files": odb.backup_path_private_files,
	}
