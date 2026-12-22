"""Migrate a site while the previous release keeps serving it.

A release goes online in three steps, and the process manager drives them:

1. `plan` reads the new code and the site, and refuses anything old code cannot live with.
2. `expand` adds tables, columns, indexes and field metadata. Old code keeps serving.
3. Traffic moves to the new code, then `finish` runs an ordinary migrate for the rest.

An app opts in. Each pending patch declares `ONLINE = True`: the new code already serves when it runs,
so requests must work before, during and after it. A patch may also define `expand()`, which runs before the
switch while old code serves, so it may only add. With a `contract()` too, the patch runs that after the
switch instead of `execute()`. An app with migrate hooks lists its own expansion
in the `online_expand` hook, which can be empty. A virtual or single DocType that gets a table is safe
when old code does not read its metadata; the app then lists it in the `online_doctypes` hook.
"""

import os
import time
from dataclasses import dataclass, field

import frappe
from frappe.database.schema import VARCHAR_CAST_PATTERN, column_type_changed, get_definition
from frappe.model import no_value_fields, table_fields
from frappe.model.meta import Meta
from frappe.modules.import_file import calculate_hash, import_file_by_path, read_doc_from_file
from frappe.modules.patch_handler import executed, get_patches_from_app
from frappe.utils import cint, cstr

LOCK_BUDGET_SECONDS = 10

# Changing one of these needs a rebuilt table or gives existing rows another meaning.
STRUCTURAL_KEYS = ("autoname", "engine", "is_submittable", "is_tree", "is_virtual", "issingle", "istable")
# An old release reads and writes the same documents whichever value these have.
NEUTRAL_FIELD_KEYS = frozenset(
	"allow_in_quick_entry bold collapsible columns description documentation_url hide_border "
	"in_filter in_global_search in_list_view in_preview in_standard_filter label length oldfieldname "
	"oldfieldtype placeholder print_hide print_width report_hide search_index show_dashboard sort_options "
	"translatable width".split()
)
NEUTRAL_DOCTYPE_KEYS = frozenset(
	"actions allow_rename description document_type documentation editable_grid field_order fields grid_page_length icon image_field "
	"index_web_pages_for_search links modified modified_by naming_rule quick_entry row_format rows "
	"search_fields show_title_field_in_link sort_field sort_order states title_field track_changes "
	"track_seen track_views translated_doctype".split()
)
# What only a database row has, or what says nothing about the schema.
IGNORED_KEYS = frozenset(
	"app creation custom docstatus doctype idx migration_hash modified modified_by module name owner parent "
	"parentfield parenttype restrict_to_domain".split()
)


class RequiresMaintenance(Exception):
	"""The release has a change that old code cannot serve through."""


class SiteBusy(Exception):
	"""A lock was not free within the budget. Safe to run again."""


@dataclass
class DocTypeChange:
	"""How one DocType's file differs from what the site or an older release has."""

	name: str
	refusals: list[str] = field(default_factory=list)
	new_fields: list[dict] = field(default_factory=list)
	widened_options: dict[str, str] = field(default_factory=dict)
	contracts: list[str] = field(default_factory=list)  # left for `finish`


def compare_doctype(old: dict, new: dict) -> DocTypeChange:
	"""Sort the differences into what goes out before the switch, after it, or not online at all."""
	change = DocTypeChange(new["name"])
	old, new = _normalize(old, "DocType"), _normalize(new, "DocType")
	for key in STRUCTURAL_KEYS:
		if old.get(key) != new.get(key):
			change.refusals.append(f"{key} changed")

	old_fields, new_fields = (
		{df["fieldname"]: df for row in document.get("fields", []) if (df := _normalize(row, "DocField"))}
		for document in (old, new)
	)
	for fieldname, df in new_fields.items():
		if fieldname in old_fields:
			_compare_field(change, old_fields[fieldname], df, is_single=bool(new.get("issingle")))
			continue
		change.new_fields.append(df)
		if df.get("unique"):
			change.refusals.append(f"{fieldname} is new and unique")
		if df.get("reqd"):
			change.contracts.append(f"{fieldname} is new and mandatory")

	change.contracts += [f"{fieldname} removed" for fieldname in old_fields if fieldname not in new_fields]
	if _get_permissions(old) != _get_permissions(new):
		change.contracts.append("permissions changed")
	for key in sorted(old.keys() | new.keys()):
		if key == "permissions":
			continue
		if key not in STRUCTURAL_KEYS and key not in NEUTRAL_DOCTYPE_KEYS and old.get(key) != new.get(key):
			change.contracts.append(f"{key} changed")
	return change


def _get_permissions(document: dict) -> set[tuple]:
	return {tuple(sorted(_normalize(row, "DocPerm").items())) for row in document.get("permissions", [])}


def _compare_field(change: DocTypeChange, old: dict, new: dict, is_single: bool) -> None:
	name = new["fieldname"]
	if not is_single:
		if reason := _get_column_refusal(old, new):
			change.refusals.append(f"{name}: {reason}")
		for key in ("unique", "not_nullable"):
			if new.get(key) and not old.get(key):
				change.refusals.append(f"{name}: became {key}")

	for key in sorted(old.keys() | new.keys()):
		before, after = old.get(key), new.get(key)
		if before == after or key in NEUTRAL_FIELD_KEYS:
			continue
		if key == "options" and new["fieldtype"] == old["fieldtype"] == "Select":
			added = [option for option in cstr(after).split("\n") if option not in cstr(before).split("\n")]
			if added:
				change.widened_options[name] = "\n".join([cstr(before), *added])
			if set(cstr(before).split("\n")) <= set(cstr(after).split("\n")):
				continue
		change.contracts.append(f"{name}: {key} changed")


def _get_column_refusal(old: dict, new: dict) -> str | None:
	"""Why a field's column cannot change in place, if it cannot."""
	if new["fieldtype"] in no_value_fields or new["fieldtype"] in table_fields:
		if old["fieldtype"] == new["fieldtype"]:
			return None
		return f"{old['fieldtype']} became {new['fieldtype']}"
	types = [
		get_definition(df["fieldtype"], df.get("precision"), df.get("length"), options=df.get("options"))
		for df in (old, new)
	]
	if types[0] == types[1] or _is_wider_varchar(*types):
		return None
	if all(cstr(kind).startswith("varchar") for kind in types):
		return None  # Frappe keeps the longer column when values would not fit
	return f"column type changes from {types[0]} to {types[1]}"


def _is_wider_varchar(current: str | None, target: str | None) -> bool:
	"""Whether InnoDB can widen the column without a rebuild. Both sizes need two length bytes in utf8mb4."""
	sizes = [VARCHAR_CAST_PATTERN.fullmatch(cstr(kind)) for kind in (current, target)]
	return all(sizes) and 64 <= int(sizes[0][1]) <= int(sizes[1][1])


class OnlineMigration:
	"""One site's side of an online release. Runs from the new code."""

	def __init__(self) -> None:
		self.apps = frappe.get_installed_apps()
		self.pending_patches = [
			patch for app in self.apps for patch in get_patches_from_app(app) if patch and not executed(patch)
		]

	def plan(self) -> list[str]:
		"""Every reason this release needs maintenance on this site. Empty means it can go online."""
		if frappe.db.db_type != "mariadb":
			return ["Online migration supports MariaDB only"]
		reasons = [reason for app in self.apps if (reason := self._get_hook_refusal(app))]
		for patch in self.pending_patches:
			if not is_online_patch(patch):
				reasons.append(f"patch {patch} does not declare ONLINE")
		for _path, old, new in self.changed_doctypes:
			if new["name"] in Meta.special_doctypes:
				reasons.append(f"{new['name']}: core metadata changed")
				continue
			if old:
				reasons += [f"{new['name']}: {refusal}" for refusal in compare_doctype(old, new).refusals]
				reasons += self._get_drift(new)
			elif self._has_table(new["name"]):
				reasons.append(f"{new['name']}: a table without a DocType already exists")
		return reasons

	@staticmethod
	def _get_hook_refusal(app: str) -> str | None:
		if app == "frappe":
			return None
		hooks = frappe.get_hooks(app_name=app)
		if (hooks.get("before_migrate") or hooks.get("after_migrate")) and "online_expand" not in hooks:
			return f"{app} has migrate hooks and does not declare online_expand"
		return None

	def _get_drift(self, new: dict) -> list[str]:
		"""Differences between the site's table and the release, such as a hand-made column."""
		if new.get("issingle") or new.get("is_virtual"):
			return []
		table = self._get_table(new)
		reasons = []
		for column in table.columns.values():
			current = table.current_columns.get(column.fieldname.lower())
			if not current:
				continue
			target = get_definition(column.fieldtype, column.precision, column.length, options=column.options)
			if (
				target
				and column_type_changed(current["type"], target)
				and not _is_wider_varchar(current["type"], target)
			):
				reasons.append(f"{new['name']}: {column.fieldname} is {current['type']}, not {target}")
		return reasons

	@property
	def changed_doctypes(self) -> list[tuple[str, dict | None, dict]]:
		"""(path, the site's DocType, the release's DocType) for each file the site has not imported."""
		changed = []
		declared = frappe.get_hooks("online_doctypes")
		for path in self._get_doctype_files():
			new = read_doc_from_file(path)
			stored = frappe.db.get_value("DocType", new["name"], "migration_hash", as_dict=True)
			if stored and stored.migration_hash == calculate_hash(path):
				continue
			old = frappe.get_doc("DocType", new["name"]).as_dict() if stored else None
			if old and new["name"] in declared and not self._has_table(new["name"]):
				old = None
			changed.append((path, old, new))
		return changed

	def _get_doctype_files(self) -> list[str]:
		from frappe.model.sync import get_doc_files

		files = []
		for app in self.apps:
			for module in frappe.local.app_modules.get(app) or []:
				folder = os.path.dirname(frappe.get_module(f"{app}.{module}").__file__)
				files = get_doc_files(files, folder, doctypes=[("core", "doctype")])
		return files

	def expand(self) -> None:
		"""Add what the new code needs. Only additions, so running it twice changes nothing."""
		if reasons := self.plan():
			raise RequiresMaintenance("\n".join(reasons))
		frappe.db.sql("SET SESSION lock_wait_timeout = 1, SESSION innodb_lock_wait_timeout = 5")
		changes = self.changed_doctypes
		for path, old, _new in changes:
			if not old:
				import_file_by_path(path, ignore_version=True)
				frappe.db.commit()
		# Every column exists before any metadata names it: a worker that reads the new field list
		# would otherwise insert into a column that is not there yet.
		for _path, old, new in changes:
			if old and not (new.get("issingle") or new.get("is_virtual")):
				self._expand_table(new)
		for path, old, new in changes:
			if old:
				self._publish(path, compare_doctype(old, new))
		self._run_expansions()

	def _expand_table(self, new: dict) -> None:
		table = self._get_table(new)
		for column in table.columns.values():
			column.build_for_alter_table(table.current_columns.get(column.fieldname.lower()))
		added = [f"ADD COLUMN `{column.fieldname}` {column.get_definition()}" for column in table.add_column]
		widened = [
			f"MODIFY `{column.fieldname}` {column.get_definition(for_modification=True)}"
			for column in dict.fromkeys([*table.change_type, *table.set_default])
		]
		indexes = [
			f"ADD INDEX `{column.fieldname}_index`(`{column.fieldname}`)"
			for column in table.add_index
			if not frappe.db.get_column_index(table.table_name, column.fieldname, unique=False)
		]
		self._alter(table.table_name, [*added, *widened], "INSTANT")
		self._alter(table.table_name, indexes, "INPLACE")

	@staticmethod
	def _alter(table: str, parts: list[str], algorithm: str) -> None:
		"""Alter without queueing behind a transaction, which would block every later query on the table."""
		if not parts:
			return
		query = f"ALTER TABLE `{table}` NOWAIT {', '.join(parts)}, ALGORITHM={algorithm}, LOCK=NONE"
		deadline = time.monotonic() + LOCK_BUDGET_SECONDS
		while True:
			try:
				print(query)
				frappe.db.sql_ddl(query)
				frappe.client_cache.delete_value(f"table_columns::{table}")
				return
			except frappe.QueryTimeoutError:
				if time.monotonic() > deadline:
					raise SiteBusy(table) from None
				time.sleep(0.1)
			except frappe.db.OperationalError as error:
				if error.args[0] not in (
					1845,
					1846,
				):  # ALTER_OPERATION_NOT_SUPPORTED, with and without a reason
					raise
				raise RequiresMaintenance(f"{table}: {error.args[1]}") from error

	@staticmethod
	def _publish(path: str, change: DocTypeChange) -> None:
		"""Import the whole file when it only adds, else the additions; `finish` imports the rest."""
		if not change.contracts:
			import_file_by_path(path, ignore_version=True)
		else:
			_add_fields(change)
		frappe.db.commit()
		frappe.clear_cache(doctype=change.name)

	def _run_expansions(self) -> None:
		for app in self.apps:
			for method in frappe.get_hooks("online_expand", app_name=app):
				frappe.get_attr(method)()
				frappe.db.commit()
		for patch in self.pending_patches:
			if not patch.startswith("execute:") and hasattr(module := _get_patch_module(patch), "expand"):
				print(f"Expanding {patch}")
				module.expand()
				frappe.db.commit()

	@staticmethod
	def _has_table(doctype: str) -> bool:
		return f"tab{doctype}" in frappe.db.get_tables(cached=False)

	@staticmethod
	def _get_table(new: dict):
		from frappe.database.mariadb.schema import MariaDBTable

		table = MariaDBTable(new["name"], Meta(frappe.get_doc(new)))
		table.setup_table_columns()
		return table


def is_online_patch(patch: str) -> bool:
	"""Whether the patch declares that requests work before, during and after it."""
	return not patch.startswith(("execute:", "finally:")) and bool(
		getattr(_get_patch_module(patch), "ONLINE", False)
	)


def _get_patch_module(patch: str):
	return frappe.get_module(patch.split(maxsplit=1)[0])


def _add_fields(change: DocTypeChange) -> None:
	"""Add field rows after the existing ones, optional until `finish` imports the file."""
	last = frappe.db.count("DocField", {"parent": change.name})
	for position, df in enumerate(change.new_fields, start=last + 1):
		row = {**df, "reqd": 0, "idx": position, "parent": change.name}
		if frappe.db.exists("DocField", {"parent": change.name, "fieldname": df["fieldname"]}):
			continue
		frappe.get_doc(
			{**row, "doctype": "DocField", "parenttype": "DocType", "parentfield": "fields"}
		).db_insert()
	for fieldname, options in change.widened_options.items():
		frappe.db.set_value(
			"DocField",
			{"parent": change.name, "fieldname": fieldname},
			"options",
			options,
			update_modified=False,
		)


def _normalize(document: dict, doctype: str) -> dict:
	"""Drop what a file leaves out: row bookkeeping and values equal to the default."""
	defaults = {df.fieldname: cstr(df.default) for df in frappe.get_meta(doctype).fields}
	defaults.pop("fieldtype", None)  # always present, though Data is the default
	return {
		key: value
		for key, value in document.items()
		if key not in IGNORED_KEYS
		and value not in (None, "", 0, "0", [])
		and cstr(value) != defaults.get(key)
	}
