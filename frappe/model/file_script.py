# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE
"""Keep a doctype's Python code field in `sites/<site>/scripts/<folder>/<name>.py`.

A doctype sets `file_script_field` and `file_script_outputs` and calls these functions from its hooks.
They stay off the document because sandboxed code can call or replace anything on a document.
Sandboxed code can also queue calls or run commit callbacks early, so once it has run in a request,
script files are not written, and files are removed only after the transaction ends."""

import builtins
import os
import weakref
from functools import partial
from pathlib import Path

import frappe
from frappe import _
from frappe.integrations.frappe_providers.pilot_editor import get_pilot_editor_url, is_pilot_editor_embeddable
from frappe.utils.safe_exec import (
	ServerScriptNotEnabled,
	UnavailableEnv,
	is_safe_exec_enabled,
	safe_exec,
)

SCRIPTS_FOLDER = "scripts"

_compiled_file_cache: dict[str, tuple[int, object]] = {}
_approved_content: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


@frappe.whitelist(methods=["GET"])
def is_file_script_allowed() -> bool:
	"""File needs server scripts enabled on the bench and a System Manager to move code out of Desk."""
	return is_safe_exec_enabled() and "System Manager" in frappe.get_roles()


def is_file_script(doc) -> bool:
	return doc.get("script_source") == "File"


def get_doctype(doc) -> str:
	return type(doc)._DOCTYPE_NAME


def get_folder(doc) -> str:
	return frappe.scrub(get_doctype(doc))


def validate_file_name(doc):
	"""The name becomes the file name, so it cannot hold a path."""
	if not doc.name or Path(doc.name).name != doc.name or doc.name in (".", ".."):
		frappe.throw(
			_("{0} name {1} cannot be used as a file name").format(_(get_doctype(doc)), doc.name),
			frappe.ValidationError,
		)


def get_path(doc) -> str:
	"""Flat by `name`, so changing what triggers the script never moves its file."""
	validate_file_name(doc)
	return frappe.get_site_path(SCRIPTS_FOLDER, get_folder(doc), f"{doc.name}.py")


def validate(doc):
	"""Call from `validate`: File is one-way, and only where the code is written changes."""
	_approved_content.pop(doc, None)
	validate_source_change(doc)
	if is_file_script(doc):
		validate_file_name(doc)
		doc.set(type(doc).file_script_field, "")


def validate_source_change(doc):
	before = doc.get_doc_before_save()
	was_file = bool(before) and before.script_source == "File"
	if was_file and not is_file_script(doc):
		frappe.throw(_("A File script cannot be switched back to Database"))
	if was_file or not is_file_script(doc):
		return
	if not is_safe_exec_enabled():
		frappe.throw(
			_("Server Scripts are disabled on this site, so a script cannot be moved to File"),
			ServerScriptNotEnabled,
		)
	if not is_file_script_allowed():
		frappe.throw(_("Only a System Manager can move a script to File"), frappe.PermissionError)
	check_can_move_to_file()
	field = type(doc).file_script_field
	code = doc.get(field) or (before and before.get(field))
	path = get_path(doc)
	if (before or code) and os.path.exists(path):
		frappe.throw(_("{0} already exists. Remove it before switching to File").format(path))
	_approved_content[doc] = code or get_stub_content(doc)


def check_can_move_to_file():
	"""Code moves to File only from a request, so a queued job cannot write it."""
	check_not_sandboxed()
	if frappe.job:
		frappe.throw(
			_("Code can only be moved to File from Desk, not in a background job"), frappe.PermissionError
		)


def check_not_sandboxed():
	"""Script files run as plain Python. Sandboxed code can queue calls that run later in the request,
	so no script file changes once it has run."""
	if getattr(frappe.local, "has_run_sandboxed_code", False):
		frappe.throw(
			_("Script files cannot be changed in a request where Database scripts ran"),
			frappe.PermissionError,
		)


def on_load(doc):
	"""Call from `onload`: form flags, the file path and editor URL, and the code read-only for editors."""
	doc.set_onload("is_file_script_allowed", is_file_script_allowed())
	doc.set_onload("is_saved_as_file", is_file_script(doc))
	if not is_file_script(doc):
		return
	path = get_path(doc)
	doc.set_onload("file_path", path)
	doc.set_onload("editor_url", get_pilot_editor_url(SCRIPTS_FOLDER, f"{get_folder(doc)}/{doc.name}.py"))
	doc.set_onload("is_editor_embeddable", is_pilot_editor_embeddable())
	if frappe.has_permission(get_doctype(doc), "write", doc) and os.path.exists(path):
		doc.set(type(doc).file_script_field, Path(path).read_text())


def get_stub_content(doc) -> str:
	if stub := getattr(type(doc), "get_file_stub_content", None):
		return stub(doc)
	doctype = get_doctype(doc)
	return (
		f"# {doctype}: {doc.name}\n# Settings live on the {doctype} record; this file is the code only.\n\n"
	)


def write_stub(doc):
	"""Call from `on_update`: write what `validate` approved, on the first save as File. Never
	overwrites an existing file; a rollback removes it. Imports skip `validate`, so they write nothing."""
	content = _approved_content.pop(doc, None)
	if not is_file_script(doc):
		return
	path = get_path(doc)
	before = doc.get_doc_before_save()
	was_file = bool(before) and before.script_source == "File"
	if os.path.exists(path) or (content is None and (was_file or doc.flags.ignore_validate)):
		return
	check_can_move_to_file()
	if content is None:
		frappe.throw(_("{0} {1} was moved to File after validation").format(_(get_doctype(doc)), doc.name))
	os.makedirs(os.path.dirname(path), exist_ok=True)
	# the path comes from get_path, which validates the name
	with open(path, "w") as f:  # nosemgrep
		f.write(content)
	frappe.db.after_rollback.add(partial(remove_file_unless_reused, get_doctype(doc), doc.name, path))


def remove(doc):
	"""Call from `after_delete`: copy the code into the record for Deleted Document, then remove the
	file once the transaction commits, so a rollback keeps it."""
	if not is_file_script(doc):
		return
	check_not_sandboxed()
	path = get_path(doc)
	if os.path.exists(path):
		doc.set(type(doc).file_script_field, Path(path).read_text())
	frappe.db.after_commit.add(partial(remove_deleted_file, get_doctype(doc), doc.name, path))


def remove_deleted_file(doctype: str, name: str, path: str):
	"""Sandboxed code can run commit callbacks before the delete commits. Commit resets
	`transaction_writes`, so a run with pending writes is early: keep the file and wait for the commit."""
	if frappe.db.transaction_writes:
		callback = partial(remove_deleted_file, doctype, name, path)
		frappe.db.before_commit.add(partial(frappe.db.after_commit.add, callback))
		return
	remove_file_unless_reused(doctype, name, path)


def remove_file_unless_reused(doctype: str, name: str, path: str):
	"""Keep the file while a File record still uses it: one an import reinserted, or one whose
	transaction has not ended because sandboxed code ran this callback early."""
	if not frappe.db.exists(doctype, {"name": name, "script_source": "File"}):
		remove_file(path)


def remove_file(path: str):
	_compiled_file_cache.pop(path, None)
	Path(path).unlink(missing_ok=True)


def get_compiled_code(doc):
	"""Compile the file, recompiling only when its mtime changes."""
	path = get_path(doc)
	try:
		mtime = os.stat(path).st_mtime_ns
	except FileNotFoundError:
		frappe.throw(
			_("{0} {1} is File-sourced but {2} does not exist").format(_(get_doctype(doc)), doc.name, path),
			frappe.DoesNotExistError,
		)
	cached = _compiled_file_cache.get(path)
	if cached and cached[0] == mtime:
		return cached[1]
	try:
		code = compile(Path(path).read_text(), f"<{get_folder(doc)}_file: {frappe.scrub(doc.name)}>", "exec")
	except SyntaxError as e:
		frappe.throw(
			_("{0} {1} has a syntax error in {2}: {3}").format(_(get_doctype(doc)), doc.name, path, str(e)),
			frappe.ValidationError,
		)
	_compiled_file_cache[path] = (mtime, code)
	return code


def run(
	doc,
	_locals: dict | None = None,
	script_filename: str | None = None,
	restrict_commit_rollback: bool = False,
	env=None,
):
	"""Run the code from its file as plain Python, or from the DB in the sandbox."""
	if is_file_script(doc):
		return run_file(doc, _locals, restrict_commit_rollback, env)
	# nosemgrep: frappe-codeinjection-eval
	return safe_exec(
		doc.get(type(doc).file_script_field),
		_locals=_locals,
		restrict_commit_rollback=restrict_commit_rollback,
		script_filename=script_filename or doc.name,
		env=env,
	)


def run_file(doc, _locals: dict | None = None, restrict_commit_rollback: bool = False, env=None):
	"""Run the file as plain Python with the real `frappe`, then copy the doctype's
	`file_script_outputs` back into `_locals`. Nothing else leaves the file's namespace.

	The script shares one namespace, so imports and helper functions work. `frappe.env` is `env`
	while it runs. Replacing `frappe.flags` is undone, logged and raised."""
	if not is_safe_exec_enabled():
		frappe.throw(_("Server Scripts are disabled."), ServerScriptNotEnabled)
	namespace = {**(_locals or {}), "__builtins__": builtins, "frappe": frappe, "_": _}
	previous_env = getattr(frappe.local, "server_script_env", UnavailableEnv())
	request_flags = vars(frappe)["flags"]
	frappe.local.server_script_env = env or UnavailableEnv()
	frappe.db._disable_transaction_control += int(restrict_commit_rollback)
	try:
		exec(get_compiled_code(doc), namespace)  # nosemgrep: frappe-codeinjection-eval
	finally:
		frappe.db._disable_transaction_control -= int(restrict_commit_rollback)
		frappe.local.server_script_env = previous_env
		replaced_flags = vars(frappe)["flags"] is not request_flags
		# put back the request's proxy if the script replaced it
		frappe.flags = request_flags  # nosemgrep
	if replaced_flags:
		raise_replaced_flags(doc)
	if _locals is not None:
		outputs = type(doc).file_script_outputs
		_locals.update({key: namespace[key] for key in outputs if key in _locals})
	return {}, _locals


def raise_replaced_flags(doc):
	hint_getter = getattr(type(doc), "get_replaced_flags_hint", None)
	hint = hint_getter(doc) if hint_getter else ""
	doctype = get_doctype(doc)
	frappe.log_error(
		title=_("{0} {1} replaced frappe.flags").format(_(doctype), doc.name),
		message=f"{_('File scripts must not replace frappe.flags.')} {hint}".strip(),
		reference_doctype=doctype,
		reference_name=doc.name,
		defer_insert=True,
	)
	frappe.throw(f"{_('File scripts cannot replace frappe.flags.')} {hint}".strip())
