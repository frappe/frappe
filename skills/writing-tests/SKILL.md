---
name: writing-tests
description: Write or fix Python tests in a Frappe app so tests leave nothing behind and pass in any order. Use when a test commits, creates a DocType or Custom Field, changes settings, or is flaky.
---

# Writing tests

Import the base classes from `frappe.tests`. `FrappeTestCase` no longer exists.

- `UnitTestCase`: the code needs no database.
- `IntegrationTestCase`: the test reads or writes the database.

## What `IntegrationTestCase` undoes

Before each test it sets a savepoint. After `tearDown` and the test's cleanups, it rolls back to the savepoint: the test's uncommitted writes, the caches they changed, and files saved through `File` documents are undone. When the class ends, it rolls back what `setUpClass` left uncommitted. Uncommitted writes need no cleanup.

Test records, from `test_records.json` or `test_records.toml` and for the DocTypes in `EXTRA_TEST_RECORD_DEPENDENCIES`, are committed by the first class that needs them and stay on the site for later tests and runs. Do not change them; create your own record instead, or restore what you change.

## What it cannot undo

A commit releases the savepoint and makes everything written so far permanent, including what `setUpClass` left uncommitted. A test commits when:

- it runs DDL on MariaDB, such as creating a DocType or a Custom Field;
- a background worker, the web server or the CLI must see its data;
- the code under test calls `frappe.db.commit()`.

Register a cleanup from `frappe.tests.utils` **before** the commit, so it runs even if the test fails. Cleanups run in reverse order of registration, before the rollback.

- `self.addCleanup(delete_committed_docs, "User", name)`: documents the test commits. A missing document is skipped.
- `self.addCleanup(delete_docs_if_committed, "ToDo", name)`: documents only some runs commit.
- `self.addCleanup(drop_test_doctypes, "My DocType")`: DocTypes the test creates.
- `self.addCleanup(drop_columns, "ToDo", "my_field")`: columns of Custom Fields the test adds; deleting the Custom Field keeps its column.
- `drop_new_doctypes_on_cleanup(self)`: DocTypes created by code whose names you do not know.
- `with recording_inserts("ToDo") as written:`: records the names of documents the code under test inserts, to delete afterwards.

The helpers passed to `addCleanup` commit, so register them as cleanups, never call them mid-test. The `delete_` helpers and `drop_test_doctypes` roll back the open transaction first and also delete the audit rows their deletions write. Use `cls.addClassCleanup`, or pass `cls` to `drop_new_doctypes_on_cleanup`, for what `setUpClass` commits.

```python
import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import delete_committed_docs


class TestLogin(IntegrationTestCase):
	def test_new_user_can_log_in(self):
		user = frappe.get_doc(
			{"doctype": "User", "email": "new@example.com", "first_name": "New", "send_welcome_email": 0}
		).insert()
		self.addCleanup(delete_committed_docs, "User", user.name)
		frappe.db.commit()  # the web server only sees committed data
		...  # log in over HTTP as the new user
```

## Other state

Restore it with the context managers on the test case:

- `self.change_settings("System Settings", key=value)`: pass `commit=True` if the test commits inside the block, or the restore is rolled back with the rest.
- `self.set_user("test@example.com")`, `self.freeze_time("2026-01-01")`, `self.patch_hooks({...})`.

Delete files you write with `open()` yourself, with `self.addCleanup(os.remove, path)`.

## Rules

- Commit only when the test needs it, never to make a flaky test pass.
- Create the data a test needs in `setUp` or `setUpClass`. Never rely on another test's data or on test order.
- Call the code under test as a normal user (`self.set_user`), not Administrator, with `example.com` data. Frappe's CI sites enforce a password policy, so a password you set must be strong.
- The test must pass on all three databases: text equality ignores case only on MariaDB, and rows have no order without `order_by`.

## Check for leaks

Run the module twice on the same site:

```bash
bench --site <site> run-tests --app <app> --module <module>
```

The second run must pass. After the first run and after the second, compare `frappe.db.count(doctype)` for each DocType the tests write, including `Version`, `Comment` and `Deleted Document`: the counts must match. A test that fails only after another test has a leak: find what was left behind and add the missing cleanup.
