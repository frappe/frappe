# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE
"""Daily garbage collection of unreferenced blobs and stale upload sessions. See "Lifecycle" in SPEC.md."""

import json
from collections.abc import Collection

from pypika.queries import QueryBuilder, Table
from pypika.terms import Criterion, ExistsCriterion

import frappe
import frappe.storage
from frappe.model.rename_doc import get_link_fields
from frappe.storage.blob import other_site_key_criterion
from frappe.storage.cache import delete_cached
from frappe.storage.upload import expire_stale_upload_sessions
from frappe.utils import add_to_date, get_datetime, now_datetime

BATCH_SIZE = 500
MIN_AGE_HOURS = 24
BACKUP_INDEX_SUFFIX = "-files-index.json"


def collect_garbage(batch_size: int = BATCH_SIZE) -> dict:
	"""Delete unreferenced File Blob rows older than 24h, and their bytes. Return counts.

	Runs with the ``storage_v2`` flag off too: blobs created while it was on still need collecting."""
	stats = {"blobs_deleted": 0, "bytes_delete_errors": 0, "upload_sessions_expired": 0}
	if not frappe.db.table_exists("File Blob"):
		return stats

	logger = frappe.logger("storage")
	cutoff = add_to_date(now_datetime(), hours=-MIN_AGE_HOURS)

	frappe.db.savepoint("storage_gc_references")
	try:
		columns = blob_reference_columns()
		_warn_unindexed_reference_columns(columns, logger)
		kept_blobs = get_backup_index_blobs()
		orphans = get_orphan_blobs(cutoff, batch_size, columns, kept_blobs)
	except Exception:
		# An incomplete set of references must fail closed. Upload expiry is
		# independent and remains useful even when blob collection cannot run.
		frappe.db.rollback(save_point="storage_gc_references")
		logger.error("storage gc: could not inspect all blob references; deleting no blobs", exc_info=True)
		stats["upload_sessions_expired"] = expire_upload_sessions(logger)
		return stats

	while True:
		deleted = 0
		for blob in orphans:
			if delete_blob(blob, cutoff, logger, stats, columns=columns):
				deleted += 1
		stats["blobs_deleted"] += deleted
		if not frappe.flags.in_test:
			# release the row locks taken by delete_blob's re-check
			frappe.db.commit()  # nosemgrep
		if deleted == 0 or len(orphans) < batch_size:
			break
		orphans = get_orphan_blobs(cutoff, batch_size, columns, kept_blobs)

	stats["upload_sessions_expired"] = expire_upload_sessions(logger)

	if stats["blobs_deleted"] or stats["upload_sessions_expired"]:
		logger.info(
			"storage gc: deleted {0} blobs, expired {1} upload sessions".format(
				stats["blobs_deleted"], stats["upload_sessions_expired"]
			)
		)
	return stats


def blob_reference_columns() -> list[dict]:
	"""Return every persisted Link column pointing to File Blob."""
	columns = {
		(field["parent"], field["fieldname"]): int(field.get("issingle") or 0)
		for field in get_link_fields("File Blob")
	}
	return [
		{"doctype": doctype, "fieldname": fieldname, "issingle": issingle}
		for (doctype, fieldname), issingle in columns.items()
	]


def orphan_criterion(blob: Table, columns: list[dict]) -> Criterion:
	"""Return one NOT EXISTS probe on ``blob`` per File Blob Link column."""
	return Criterion.all(ExistsCriterion(reference_query(blob, column)).negate() for column in columns)


def reference_query(blob: Table, column: dict) -> QueryBuilder:
	"""Select the rows of one Link column that reference ``blob``."""
	if column["issingle"]:
		ref = frappe.qb.DocType("Singles").as_("ref")
		return (
			frappe.qb.from_(ref)
			.select(1)
			.where(ref.doctype == column["doctype"])
			.where(ref["field"] == column["fieldname"])
			.where(ref.value == blob.name)
		)
	ref = frappe.qb.DocType(column["doctype"]).as_("ref")
	return frappe.qb.from_(ref).select(1).where(ref[column["fieldname"]] == blob.name)


def _warn_unindexed_reference_columns(columns: list[dict], logger) -> None:
	for column in columns:
		if column["issingle"]:
			continue
		table = f"tab{column['doctype']}"
		indexed = frappe.db.get_column_index(table, column["fieldname"], unique=False)
		if not indexed:
			indexed = frappe.db.get_column_index(table, column["fieldname"], unique=True)
		if not indexed:
			logger.warning(
				"storage gc: unindexed File Blob reference {0}.{1}".format(
					column["doctype"], column["fieldname"]
				)
			)


def get_orphan_blobs(
	cutoff, limit: int, columns: list[dict], kept_blobs: Collection[str] = frozenset()
) -> list[dict]:
	"""Blobs no discovered Link column references, untouched since ``cutoff``, except ``kept_blobs``.

	Skips keys under another site's prefix: the driver refuses to delete those bytes."""
	blob = frappe.qb.DocType("File Blob").as_("blob")
	query = (
		frappe.qb.from_(blob)
		.select(blob.name, blob.key, blob.driver, blob.is_private)
		.where(blob.modified < cutoff)
		.where(orphan_criterion(blob, columns))
		.where(other_site_key_criterion(blob).negate())
		.limit(limit)
	)
	if kept_blobs:
		query = query.where(blob.name.notin(list(kept_blobs)))
	return query.run(as_dict=True)


def get_backup_index_blobs() -> set[str]:
	"""Blobs listed by the site's backup File indexes, so those backups stay restorable.

	Reads ``sites/<site>/backups_metadata/*-files-index.json`` in the S3 storage bucket.
	Backups kept in another bucket are not seen, and do not keep any blob."""
	if not (frappe.conf.storage_driver_config or {}).get("bucket"):
		return set()
	driver = frappe.storage.get_driver("s3")
	pages = driver.client.get_paginator("list_objects_v2").paginate(
		Bucket=driver.bucket, Prefix=f"sites/{frappe.local.site}/backups_metadata/"
	)
	blobs = set()
	for page in pages:
		for entry in page.get("Contents", []):
			if entry["Key"].endswith(BACKUP_INDEX_SUFFIX):
				blobs.update(get_indexed_blobs(driver, entry["Key"]))
	return blobs


def get_indexed_blobs(driver, key: str) -> set[str]:
	"""The ``file_blob`` values of one backup File index."""
	index = json.load(driver.client.get_object(Bucket=driver.bucket, Key=key)["Body"])
	items = index["files_index"] + index["private_files_index"]
	return {item["file_blob"] for item in items if item.get("file_blob")}


def delete_blob(blob, cutoff, logger, stats: dict, *, columns: list[dict] | None = None) -> bool:
	"""Delete one blob's bytes, then its row. Return True when the row is gone.

	Re-checks the blob under a row lock and deletes at its locked location: since
	the scan, a reference may have appeared or relocation may have moved it.
	On a driver error the row is kept, so the next run retries."""
	current = is_still_orphan(blob.name, cutoff, columns=columns)
	if not current:
		return False

	try:
		driver = frappe.storage.get_driver(current.driver)
		driver.delete(current.key, is_private=bool(current.is_private))
		delete_cached(blob)
	except Exception:
		stats["bytes_delete_errors"] += 1
		logger.warning(
			f"storage gc: could not delete bytes of blob {blob.name} (key {current.key})", exc_info=True
		)
		return False

	try:
		frappe.delete_doc("File Blob", blob.name, force=1, ignore_permissions=True, ignore_missing=True)
		logger.info(f"storage gc: deleted blob {blob.name} (key {current.key}, driver {current.driver})")
		return True
	except Exception:
		logger.warning(f"storage gc: could not delete File Blob row {blob.name}", exc_info=True)
		return False


def is_still_orphan(blob_name: str, cutoff, *, columns: list[dict] | None = None):
	"""Lock the blob row; return its current location if still unreferenced and stale, else None."""
	if frappe.db.db_type == "sqlite":
		frappe.db.sql("UPDATE `tabFile Blob` SET `modified` = `modified` WHERE `name` = %s", blob_name)

	row = frappe.db.get_value(
		"File Blob", blob_name, ["modified", "key", "driver", "is_private"], for_update=True, as_dict=True
	)
	if not row or get_datetime(row.modified) >= get_datetime(cutoff):
		return None
	columns = blob_reference_columns() if columns is None else columns
	blob = frappe.qb.DocType("File Blob").as_("blob")
	still_orphan = (
		frappe.qb.from_(blob)
		.select(blob.name)
		.where(blob.name == blob_name)
		.where(orphan_criterion(blob, columns))
		.run()
	)
	return row if still_orphan else None


def expire_upload_sessions(logger) -> int:
	"""Sweep stale upload sessions. A failed sweep is logged, not raised."""
	try:
		return expire_stale_upload_sessions() or 0
	except Exception:
		logger.warning("storage gc: expire_stale_upload_sessions failed", exc_info=True)
		return 0
