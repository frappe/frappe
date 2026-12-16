# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import builtins
import os
import sys
from functools import partial
from pathlib import Path

import frappe
from frappe import _
from frappe.integrations.frappe_providers.pilot_editor import get_pilot_editor_url, is_pilot_editor_embeddable
from frappe.utils.safe_exec import (
	SERVER_SCRIPT_FILE_PREFIX,
	ServerScriptNotEnabled,
	UnavailableEnv,
	is_safe_exec_enabled,
	safe_exec,
)

SCRIPTS_FOLDER = "scripts"

_compiled_file_cache: dict[str, tuple[int, object]] = {}


def remove_file(path: str):
	_compiled_file_cache.pop(path, None)
	Path(path).unlink(missing_ok=True)


@frappe.whitelist(methods=["GET"])
def is_file_script_allowed() -> bool:
	"""File needs server scripts enabled on the bench and a System Manager to move code out of Desk."""
	return is_safe_exec_enabled() and "System Manager" in frappe.get_roles()


class FileScriptMixin:
	"""Keeps a Python code field in `sites/<site>/scripts/<doctype>/<name>.py` when `script_source` is File.

	Set `file_script_field` to the code field. Only where the code is written changes; the record's
	other fields keep their permissions. The doctype calls the hooks below from its own events."""

	file_script_field: str
	file_script_outputs: tuple[str, ...] = ()

	def __setattr__(self, name, value):
		check_file_script_attribute(name)
		super().__setattr__(name, value)

	def set(self, key, value, as_value=False):
		check_file_script_attribute(key)
		return super().set(key, value, as_value)

	def update(self, d):
		for key in d:
			check_file_script_attribute(key)
		return super().update(d)

	@property
	def is_file_script(self) -> bool:
		return self.get("script_source") == "File"

	def validate_file_script(self):
		self.validate_script_source_change()
		if self.is_file_script:
			self.validate_file_name()
			self.set(self.file_script_field, "")

	def validate_script_source_change(self):
		"""File is one-way: Database -> File moves the code to disk, never back."""
		before = self.get_doc_before_save()
		was_file = bool(before) and before.script_source == "File"
		if was_file and not self.is_file_script:
			frappe.throw(_("A File script cannot be switched back to Database"))
		if was_file or not self.is_file_script:
			return
		if not is_safe_exec_enabled():
			frappe.throw(
				_("Server Scripts are disabled on this site, so a script cannot be moved to File"),
				ServerScriptNotEnabled,
			)
		if not is_file_script_allowed():
			frappe.throw(_("Only a System Manager can move a script to File"), frappe.PermissionError)
		self.validate_outside_sandbox()
		code = self.get(self.file_script_field) or (before and before.get(self.file_script_field))
		path = self.get_file_path()
		if (before or code) and os.path.exists(path):
			frappe.throw(_("{0} already exists. Remove it before switching to File").format(path))
		self.flags.code_to_migrate = code

	def load_file_script(self):
		"""Show a File script's code read-only; `validate_file_script` blanks it again on save."""
		self.set_onload("is_file_script_allowed", is_file_script_allowed())
		self.set_onload("is_saved_as_file", self.is_file_script)
		if not self.is_file_script:
			return
		path = self.get_file_path()
		self.set_onload("file_path", path)
		self.set_onload(
			"editor_url", get_pilot_editor_url(SCRIPTS_FOLDER, f"{self.file_script_folder}/{self.name}.py")
		)
		self.set_onload("is_editor_embeddable", is_pilot_editor_embeddable())
		if frappe.has_permission(self.doctype, "write", self) and os.path.exists(path):
			self.set(self.file_script_field, Path(path).read_text())

	@property
	def file_script_folder(self) -> str:
		return frappe.scrub(type(self)._DOCTYPE_NAME)

	def validate_file_name(self):
		"""The name becomes the file name, so it cannot hold a path."""
		if not self.name or Path(self.name).name != self.name or self.name in (".", ".."):
			frappe.throw(
				_("{0} name {1} cannot be used as a file name").format(_(self.doctype), self.name),
				frappe.ValidationError,
			)

	def get_file_path(self) -> str:
		"""Flat by `name`, so changing what triggers the script never moves its file."""
		self.validate_file_name()
		return frappe.get_site_path(SCRIPTS_FOLDER, self.file_script_folder, f"{self.name}.py")

	def validate_outside_sandbox(self):
		"""Script files run as plain Python, so code running in the sandbox may not write or remove them."""
		if frappe.flags.in_safe_exec or is_sandboxed_code_on_stack():
			frappe.throw(_("Code running in the sandbox cannot change script files"), frappe.PermissionError)

	def get_file_stub_content(self) -> str:
		return f"# {self.doctype}: {self.name}\n# Settings live on the {self.doctype} record; this file is the code only.\n\n"

	def ensure_file_stub(self):
		"""Scaffold the file on first save. Never overwrites an existing file; a rollback removes it."""
		if not self.is_file_script:
			return
		path = self.get_file_path()
		if os.path.exists(path):
			return
		self.validate_outside_sandbox()
		os.makedirs(os.path.dirname(path), exist_ok=True)
		# the path comes from get_file_path, which validates the name
		with open(path, "w") as f:  # nosemgrep
			f.write(self.flags.code_to_migrate or self.get_file_stub_content())
		frappe.db.after_rollback.add(partial(remove_file, path))

	def remove_file_script(self):
		"""Copies the code into the record for Deleted Document, then removes the file once the
		transaction commits, so a rollback keeps it."""
		if not self.is_file_script:
			return
		self.validate_outside_sandbox()
		path = self.get_file_path()
		if os.path.exists(path):
			self.set(self.file_script_field, Path(path).read_text())
		frappe.db.after_commit.add(self._remove_file_unless_reused)

	def _remove_file_unless_reused(self):
		"""Imports delete and reinsert a record in one transaction; the new record keeps the file."""
		if not frappe.db.exists(self.doctype, {"name": self.name, "script_source": "File"}):
			remove_file(self.get_file_path())

	def get_compiled_file_code(self):
		"""Compile the file, recompiling only when its mtime changes."""
		path = self.get_file_path()
		try:
			mtime = os.stat(path).st_mtime_ns
		except FileNotFoundError:
			frappe.throw(
				_("{0} {1} is File-sourced but {2} does not exist").format(_(self.doctype), self.name, path),
				frappe.DoesNotExistError,
			)
		cached = _compiled_file_cache.get(path)
		if cached and cached[0] == mtime:
			return cached[1]
		source = Path(path).read_text()
		try:
			code = compile(source, f"<{self.file_script_folder}_file: {frappe.scrub(self.name)}>", "exec")
		except SyntaxError as e:
			frappe.throw(
				_("{0} {1} has a syntax error in {2}: {3}").format(_(self.doctype), self.name, path, str(e)),
				frappe.ValidationError,
			)
		_compiled_file_cache[path] = (mtime, code)
		return code

	def run_code(
		self,
		_locals: dict | None = None,
		script_filename: str | None = None,
		restrict_commit_rollback: bool = False,
		env=None,
	):
		"""Run the code from its file as plain Python, or from the DB in the sandbox."""
		if self.is_file_script:
			return self.run_file_script(_locals, restrict_commit_rollback, env)
		# nosemgrep: frappe-codeinjection-eval
		return safe_exec(
			self.get(self.file_script_field),
			_locals=_locals,
			restrict_commit_rollback=restrict_commit_rollback,
			script_filename=script_filename or self.name,
			env=env,
		)

	def run_file_script(self, _locals: dict | None = None, restrict_commit_rollback: bool = False, env=None):
		"""Run the file as plain Python with the real `frappe`, then copy `file_script_outputs` back
		into `_locals`. Nothing else leaves the file's namespace, since callers may be sandboxed code.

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
			exec(self.get_compiled_file_code(), namespace)  # nosemgrep: frappe-codeinjection-eval
		finally:
			frappe.db._disable_transaction_control -= int(restrict_commit_rollback)
			frappe.local.server_script_env = previous_env
			replaced_flags = vars(frappe)["flags"] is not request_flags
			# put back the request's proxy if the script replaced it
			frappe.flags = request_flags  # nosemgrep
		if replaced_flags:
			self.raise_replaced_flags()
		if _locals is not None:
			_locals.update({key: namespace[key] for key in self.file_script_outputs if key in _locals})
		return {}, _locals

	def get_replaced_flags_hint(self) -> str:
		return ""

	def raise_replaced_flags(self):
		hint = self.get_replaced_flags_hint()
		frappe.log_error(
			title=_("{0} {1} replaced frappe.flags").format(_(self.doctype), self.name),
			message=f"{_('File scripts must not replace frappe.flags.')} {hint}".strip(),
			reference_doctype=self.doctype,
			reference_name=self.name,
			defer_insert=True,
		)
		frappe.throw(f"{_('File scripts cannot replace frappe.flags.')} {hint}".strip())


FILE_SCRIPT_ATTRIBUTES = frozenset(
	{name for name in vars(FileScriptMixin) if not name.startswith("__")} | {"file_script_field"}
)


def check_file_script_attribute(name):
	"""The mixin's methods decide which file is read, written and run, so no document may replace them."""
	if name in FILE_SCRIPT_ATTRIBUTES:
		frappe.throw(_("{0} cannot be changed on a document").format(name), frappe.PermissionError)


def is_sandboxed_code_on_stack() -> bool:
	"""Sandboxed code can queue functions, such as commit callbacks, that run after `in_safe_exec` is reset."""
	frame = sys._getframe(1)
	while frame:
		if frame.f_code.co_filename.startswith((SERVER_SCRIPT_FILE_PREFIX, "<safe_eval>")):
			return True
		frame = frame.f_back
	return False
