import logging
import os
import shutil
import time
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from functools import wraps
from unittest.mock import patch

import frappe
from frappe.modules.utils import get_doc_path

logger = logging.Logger(__file__)

from .generators import *


def whitelist_for_tests(**whitelist_kwargs):
	"""Decorator to whitelist test endpoints.

	Only allows access when running in test mode or running a development server with testing enabled.
	Supports all parameters that @frappe.whitelist() accepts.

	Usage:
		@whitelist_for_tests(allow_guest=True, methods=["GET"], rate_limit=None)
		def my_guest_test_endpoint():
			...
	"""

	def decorator(fn):
		@wraps(fn)
		def wrapper(*args, **kwargs):
			if not (
				frappe.in_test or (frappe._dev_server and frappe.conf.allow_tests) or os.environ.get("CI")
			):
				frappe.throw(  # nosemgrep: frappe-missing-translate-function-python
					'Test endpoints are only available when running in test mode or running a development server ("bench start") with the "allow_tests" site config enabled'
				)
			return fn(*args, **kwargs)

		return frappe.whitelist(**whitelist_kwargs)(wrapper)

	return decorator


def check_orpahned_doctypes():
	"""Check that all doctypes in DB actually exist after patch test"""
	from frappe.model.document import get_controller

	doctypes = frappe.get_all("DocType", {"custom": 0}, pluck="name")
	orpahned_doctypes = []

	for doctype in doctypes:
		try:
			get_controller(doctype)
		except ImportError:
			orpahned_doctypes.append(doctype)

	if orpahned_doctypes:
		frappe.throw(
			"Following doctypes exist in DB without controller.\n {}".format("\n".join(orpahned_doctypes))
		)


TEST_PBKDF2_ROUNDS = 1_000


def set_test_password_rounds(enable: bool) -> None:
	from frappe.utils import password

	rounds = TEST_PBKDF2_ROUNDS if enable else password.PBKDF2_ROUNDS
	password.passlibctx.update(pbkdf2_sha256__default_rounds=rounds, pbkdf2_sha256__min_rounds=rounds)
	password._placeholder_hash.cache_clear()


def toggle_test_mode(enable: bool):
	"""Enable or disable `frappe.in_test` (and related deprecated flag)"""
	frappe.in_test = enable
	frappe.local.flags.in_test = enable


def delete_committed_docs(doctype: str, *names: str) -> None:
	"""Delete documents a test committed, with the records their deletion writes.

	Deletes as Administrator. Deleting writes a "Deleted" comment and a Deleted Document row, also
	for documents deleted with it, such as a user's Notification Settings. The rows written here are
	removed, as are the deletion records and permission logs of these documents, also of ones that
	are already gone, such as ones a request deleted. So are the versions of their comments, and a deleted user's sessions and
	contacts. Rolls back the open transaction first and commits at the end, so register it as a
	cleanup.
	"""
	frappe.db.rollback()
	if frappe.db.db_type == "sqlite":
		# take the writer slot before delete reads, or a request that committed meanwhile
		# invalidates this connection's snapshot
		frappe.db.sql("DELETE FROM `tabDeleted Document` WHERE 1 = 0")
	# deleting a user unlinks its contact but keeps it
	contacts = (
		frappe.get_all("Contact", {"user": ("in", names)}, pluck="name")
		if doctype == "User" and names
		else []
	)
	comments = (
		frappe.get_all(
			"Comment", {"reference_doctype": doctype, "reference_name": ("in", names)}, pluck="name"
		)
		if names
		else []
	)
	with _as_administrator(), recording_audit_records() as written:
		for name in names:
			frappe.delete_doc(doctype, name, force=True, ignore_permissions=True, delete_permanently=True)
	delete_audit_records(written)
	delete_deletion_records(doctype, *names)
	if comments:
		# deleting a document deletes its comments directly, which keeps their versions
		frappe.db.delete("Version", {"ref_doctype": "Comment", "docname": ("in", comments)})
	if doctype == "User" and names:
		_delete_sessions(names)
	frappe.db.commit()  # a cleanup removes what the test committed; nosemgrep
	if contacts:
		delete_committed_docs("Contact", *contacts)


def delete_docs_if_committed(doctype: str, *names: str) -> None:
	"""Delete the documents among `names` that are still there after a rollback.

	For cleanups of documents that only some runs commit, such as those code under test saves before
	it commits. Skips the work of `delete_committed_docs` when nothing was committed.
	"""
	frappe.db.rollback()
	if names := [name for name in names if name and frappe.db.exists(doctype, name)]:
		delete_committed_docs(doctype, *names)


def _delete_sessions(users):
	# deleting a user logs it out only when a login manager is set, which a test cleanup lacks
	sessions = frappe.qb.DocType("Sessions")
	sids = frappe.qb.from_(sessions).select(sessions.sid).where(sessions.user.isin(users)).run(pluck=True)
	if sids:
		frappe.db.delete("Sessions", {"sid": ("in", sids)})
		frappe.cache.hdel("session", sids)


def drop_test_doctypes(*doctypes: str) -> None:
	"""Drop DocTypes a test created, with their tables, customizations and permission logs.

	Also removes the field and permission rows left when a test deleted only the DocType record,
	and the deletion records of documents of these DocTypes. Rolls back the open transaction first
	and commits at the end, so register it as a cleanup.
	"""
	frappe.db.rollback()
	for doctype in doctypes:
		frappe.db.delete("Custom Field", {"dt": doctype})
		frappe.db.delete("Property Setter", {"doc_type": doctype})
		frappe.db.delete("Custom DocPerm", {"parent": doctype})
		# links from other DocTypes to it, or their meta would fail to load
		for parent in frappe.get_all("DocType Link", {"link_doctype": doctype}, pluck="parent"):
			frappe.db.delete("DocType Link", {"parent": parent, "link_doctype": doctype})
			frappe.clear_cache(doctype=parent)
		with _as_administrator(), recording_audit_records() as written:
			frappe.delete_doc(
				"DocType", doctype, force=True, ignore_permissions=True, delete_permanently=True
			)
		delete_audit_records(written)
		for child in ("DocField", "DocPerm", "DocType Action", "DocType Link", "DocType State"):
			frappe.db.delete(child, {"parent": doctype, "parenttype": "DocType"})
		frappe.db.delete("Deleted Document", {"deleted_doctype": doctype})
		# comments on its documents, such as shares, and on the DocType, such as renames
		frappe.db.delete("Comment", {"reference_doctype": doctype})
		frappe.db.delete("Comment", {"reference_doctype": "DocType", "reference_name": doctype})
		frappe.db.delete("Singles", {"doctype": doctype})
		frappe.db.sql_ddl(f"DROP TABLE IF EXISTS `tab{doctype}`")
		if frappe.db.db_type != "sqlite":
			frappe.db.sql_ddl(f"DROP SEQUENCE IF EXISTS `{frappe.scrub(doctype)}_id_seq`")
	delete_deletion_records("DocType", *doctypes)
	frappe.db.commit()  # a cleanup removes what the test committed; nosemgrep


def drop_new_doctypes_on_cleanup(test_case) -> None:
	"""Drop the DocTypes this process creates or renames from now on when `test_case` ends.

	Creating a DocType runs DDL, which commits on MariaDB, so the rollback after a test does not
	remove it. DocTypes that existed before, such as ones a test reloads, or that other processes
	create meanwhile are kept. Pass the class from `setUpClass` to drop them when the class ends.
	"""
	from frappe.core.doctype.doctype.doctype import DocType

	doctypes = set(frappe.get_all("DocType", pluck="name"))
	renamed = set()
	# developer mode writes a folder for a DocType that is not custom, which stays when the DocType
	# is rolled back or deleted outside developer mode, and comes back with the next migrate
	exported = set()
	after_rename, export_doc = DocType.after_rename, DocType.export_doc

	def recording_after_rename(doc, old, new, *args, **kwargs):
		renamed.add(new)
		return after_rename(doc, old, new, *args, **kwargs)

	def recording_export_doc(doc):
		exported.add((doc.module, doc.name))
		return export_doc(doc)

	recorders = ExitStack()
	inserted = recorders.enter_context(recording_inserts("DocType"))["DocType"]
	recorders.enter_context(patch.object(DocType, "after_rename", recording_after_rename))
	recorders.enter_context(patch.object(DocType, "export_doc", recording_export_doc))
	add_cleanup = test_case.addClassCleanup if isinstance(test_case, type) else test_case.addCleanup
	add_cleanup(_drop_new_doctypes, doctypes, inserted, renamed, exported)
	add_cleanup(recorders.close)


def _drop_new_doctypes(doctypes_before, inserted, renamed, exported):
	created = (inserted | renamed) - doctypes_before
	for module, doctype in exported:
		if doctype in created:
			shutil.rmtree(get_doc_path(module, "DocType", doctype), ignore_errors=True)
	# drop_test_doctypes also drops the table and sequence of a DocType whose row was rolled back
	drop_test_doctypes(*created)


def drop_columns(doctype: str, *fieldnames: str) -> None:
	"""Drop columns a test added, such as the ones a deleted custom field keeps. Commits."""
	frappe.client_cache.delete_value(f"table_columns::tab{doctype}")
	for fieldname in fieldnames:
		if frappe.db.has_column(doctype, fieldname):
			frappe.db.sql_ddl(f"ALTER TABLE `tab{doctype}` DROP COLUMN `{fieldname}`")
	# sql_ddl commits before the statement; Postgres keeps the drop in the open transaction
	frappe.db.commit()  # nosemgrep
	frappe.clear_cache(doctype=doctype)


@contextmanager
def _as_administrator():
	# some on_trash hooks check the session user even when permissions are ignored
	user = frappe.session.user
	frappe.set_user("Administrator")  # nosemgrep
	try:
		yield
	finally:
		frappe.set_user(user)  # nosemgrep


_AUDIT_DOCTYPES = ("Comment", "Deleted Document", "Permission Log")


@contextmanager
def recording_inserts(*doctypes: str, keep=None):
	"""Record the names of the `doctypes` documents this process inserts inside the block.

	For cleanups of what code under test commits: rows other processes write meanwhile are left
	out, so the cleanup deletes only the test's own. `keep` filters the documents to record.
	"""
	from frappe.model.document import Document

	written: defaultdict[str, set[str]] = defaultdict(set)
	db_insert = Document.db_insert

	def recording_db_insert(doc, *args, **kwargs):
		inserted = db_insert(doc, *args, **kwargs)
		if doc.doctype in doctypes and (keep is None or keep(doc)):
			written[doc.doctype].add(doc.name)
		return inserted

	with patch.object(Document, "db_insert", recording_db_insert):
		yield written


def recording_audit_records():
	"""Record the deletion records and permission logs this process writes inside the block.

	For tests that cannot roll back because the code they call commits: the deletions and role
	changes they make are committed with the audit records they write. Pass the recorded rows to
	`delete_audit_records`.
	"""
	return recording_inserts(
		*_AUDIT_DOCTYPES, keep=lambda doc: doc.doctype != "Comment" or doc.comment_type == "Deleted"
	)


def delete_audit_records_on_cleanup(test_case) -> None:
	"""Delete the deletion records and permission logs the test writes, once it ends.

	For tests where a commit, such as the one DDL makes on MariaDB, keeps them. Pass the class from
	`setUpClass` to delete them when the class ends instead.
	"""
	add_cleanup = test_case.addClassCleanup if isinstance(test_case, type) else test_case.addCleanup
	recorder = recording_audit_records()
	written = recorder.__enter__()
	add_cleanup(_delete_committed_audit_records, written)
	add_cleanup(recorder.__exit__, None, None, None)


def _delete_committed_audit_records(written: dict[str, set[str]]) -> None:
	frappe.db.rollback()
	delete_audit_records(written)
	frappe.db.commit()  # a cleanup removes what the test committed; nosemgrep


def delete_audit_records(written: dict[str, set[str]]) -> None:
	"""Delete the rows `recording_audit_records` recorded."""
	for doctype, names in written.items():
		if names:
			frappe.db.delete(doctype, {"name": ("in", list(names))})
	written.clear()


def delete_deletion_records(doctype: str, *names: str) -> None:
	"""Delete the deletion records and permission logs of these documents, wherever they were written."""
	if not names:
		return
	subjects = [f"{frappe._(doctype)} {name}" for name in names]
	frappe.db.delete(
		"Comment", {"comment_type": "Deleted", "reference_doctype": doctype, "subject": ("in", subjects)}
	)
	frappe.db.delete("Deleted Document", {"deleted_doctype": doctype, "deleted_name": ("in", names)})
	frappe.db.delete("Permission Log", {"for_doctype": doctype, "for_document": ("in", names)})


def wait_for_job(job_id: str, wait_timeout: float = 10):
	"""Wait for an enqueued job to stop running, so a test does not race the worker.

	A worker holds a row lock on everything it touches, and frappe asks for those locks with
	NOWAIT, so a test that writes the same rows fails instead of queueing. Returns quietly after
	`wait_timeout` seconds if the job never runs, e.g. when no worker is up.
	"""
	from frappe.tests.utils.test_capabilities import TestService, is_test_service_available
	from frappe.utils.background_jobs import is_job_enqueued

	if not is_test_service_available(TestService.BACKGROUND_WORKER):
		return

	deadline = time.monotonic() + wait_timeout

	while time.monotonic() < deadline:
		if not is_job_enqueued(job_id):
			return
		time.sleep(0.2)


from frappe.deprecation_dumpster import (
	tests_change_settings as change_settings,
)
from frappe.deprecation_dumpster import (
	tests_debug_on as debug_on,
)
from frappe.deprecation_dumpster import (
	tests_patch_hooks as patch_hooks,
)
from frappe.deprecation_dumpster import (
	tests_timeout as timeout,
)
from frappe.deprecation_dumpster import (
	tests_utils_get_dependencies as get_dependencies,
)
