# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

"""Periodic SQLite maintenance: WAL checkpointing and query planner optimization."""

import sqlite3
from contextlib import closing
from pathlib import Path

import frappe
from frappe.database.sqlite import DEFAULT_BUSY_TIMEOUT_SECONDS
from frappe.utils.logging import LOG_DB_NAME

_CHECKPOINT_MODES = ("PASSIVE", "TRUNCATE")


def checkpoint_wal(mode: str = "PASSIVE"):
	mode = mode.upper()
	if mode not in _CHECKPOINT_MODES:
		raise ValueError(f"Unsupported checkpoint mode: {mode}")

	db = frappe.db
	if db.db_type == "sqlite" and not db.in_transaction and not db._is_read_only_connection_mode():
		db.sql(f"PRAGMA wal_checkpoint({mode})")

	log_db_path = Path(frappe.get_site_path("private", "files")) / f"{LOG_DB_NAME}.db"
	if not log_db_path.exists():
		return

	with closing(sqlite3.connect(log_db_path, timeout=DEFAULT_BUSY_TIMEOUT_SECONDS)) as conn:
		conn.execute(f"PRAGMA wal_checkpoint({mode})")


def daily_maintenance():
	if frappe.db.db_type != "sqlite":
		return

	checkpoint_wal(mode="TRUNCATE")
	frappe.db.sql("PRAGMA optimize")
