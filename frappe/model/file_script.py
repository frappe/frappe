# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import builtins
import os
from pathlib import Path
from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.utils.safe_exec import ServerScriptNotEnabled, UnavailableEnv, is_safe_exec_enabled

SCRIPTS_FOLDER = "scripts"
PILOT_MOUNT = "/_pilot"

_compiled_file_cache: dict[str, tuple[int, object]] = {}


@frappe.whitelist(methods=["GET"])
def is_file_script_allowed() -> bool:
	"""File needs server scripts enabled on the bench and a System Manager to move code out of Desk."""
	return is_safe_exec_enabled() and "System Manager" in frappe.get_roles()


class FileScriptMixin:
	"""Keeps a Python code field in `sites/<site>/scripts/<doctype>/<name>.py` when `script_source` is File.

	Set `file_script_field` to the code field and `file_script_trigger_fields` to the fields only
	a System Manager may change on a File script. The doctype calls the hooks below from its own events."""

	file_script_field: str
	file_script_trigger_fields: tuple[str, ...] = ()

	@property
	def is_file_script(self) -> bool:
		return self.get("script_source") == "File"

	def validate_file_script(self):
		self.validate_script_source_change()
		self.validate_file_script_triggers()
		if self.is_file_script:
			self.get_file_path()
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
		self.flags.code_to_migrate = self.get(self.file_script_field)
		if not before:
			return
		path = self.get_file_path()
		if os.path.exists(path):
			frappe.throw(_("{0} already exists. Remove it before switching to File").format(path))
		self.flags.code_to_migrate = self.flags.code_to_migrate or before.get(self.file_script_field)

	def validate_file_script_triggers(self):
		"""File code runs unrestricted, so only a System Manager changes what runs it and who can."""
		if not self.is_file_script or self.is_new() or "System Manager" in frappe.get_roles():
			return
		if changed := [field for field in self.file_script_trigger_fields if self.has_value_changed(field)]:
			frappe.throw(
				_("Only a System Manager can change {0} of a File script").format(
					", ".join(_(self.meta.get_label(field)) for field in changed)
				),
				frappe.PermissionError,
			)

	def load_file_script(self):
		"""Show a File script's code read-only; `validate_file_script` blanks it again on save."""
		self.set_onload("is_file_script_allowed", is_file_script_allowed())
		if not self.is_file_script:
			return
		path = self.get_file_path()
		self.set_onload("file_path", path)
		self.set_onload("editor_url", self.get_editor_url())
		self.set_onload("is_editor_embeddable", self.is_editor_embeddable)
		if frappe.has_permission(self.doctype, "write", self) and os.path.exists(path):
			self.set(self.file_script_field, Path(path).read_text())

	@property
	def file_script_folder(self) -> str:
		return frappe.scrub(self.doctype)

	def get_file_path(self) -> str:
		"""Flat by `name`, so changing what triggers the script never moves its file."""
		if not self.name or Path(self.name).name != self.name or self.name in (".", ".."):
			frappe.throw(
				_("{0} name {1} cannot be used as a file name").format(_(self.doctype), self.name),
				frappe.ValidationError,
			)
		return frappe.get_site_path(SCRIPTS_FOLDER, self.file_script_folder, f"{self.name}.py")

	@property
	def is_editor_embeddable(self) -> bool:
		"""Pilot serves its editor on this site's own origin under `/_pilot`, so Desk can frame it."""
		return frappe.conf.get("cloud_settings_embed_url") == PILOT_MOUNT

	def get_editor_url(self) -> str | None:
		"""Pilot's code editor rooted at this site's scripts folder, opened at this script's file."""
		pilot_url = (
			PILOT_MOUNT
			if self.is_editor_embeddable
			else frappe.conf.get("cloud_server_url") or frappe.conf.get("pilot_endpoint")
		)
		if not pilot_url:
			return None
		site = quote(frappe.local.site, safe="")
		query = urlencode(
			{"base": SCRIPTS_FOLDER, "open": f"{self.file_script_folder}/{self.name}.py"}, quote_via=quote
		)
		return f"{pilot_url.rstrip('/')}/editor/site/{site}?{query}"

	def get_file_stub_content(self) -> str:
		return f"# {self.doctype}: {self.name}\n# Settings live on the {self.doctype} record; this file is the code only.\n\n"

	def ensure_file_stub(self):
		"""Scaffold the file on first save. Never overwrites an existing file."""
		if not self.is_file_script:
			return
		path = self.get_file_path()
		if os.path.exists(path):
			return
		os.makedirs(os.path.dirname(path), exist_ok=True)
		with open(path, "w") as f:
			f.write(self.flags.code_to_migrate or self.get_file_stub_content())

	def remove_file_script(self):
		if not self.is_file_script:
			return
		path = self.get_file_path()
		if os.path.exists(path):
			os.remove(path)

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
				_("{0} {1} has a syntax error in {2}: {3}").format(_(self.doctype), self.name, path, e),
				frappe.ValidationError,
			)
		_compiled_file_cache[path] = (mtime, code)
		return code

	def run_file_script(self, _locals: dict | None = None, restrict_commit_rollback: bool = False, env=None):
		"""Run the file as plain Python with the real `frappe`, then copy results back into `_locals`.

		The script shares one namespace, so imports and helper functions work. `frappe.env` is `env`
		while it runs. Replacing `frappe.flags` is undone, logged and raised."""
		if not is_safe_exec_enabled():
			frappe.throw(_("Server Scripts are disabled."), ServerScriptNotEnabled)
		namespace = {"__builtins__": builtins, "frappe": frappe, "_": _, **(_locals or {})}
		previous_env = getattr(frappe.local, "server_script_env", UnavailableEnv())
		request_flags = vars(frappe)["flags"]
		frappe.local.server_script_env = env or UnavailableEnv()
		frappe.db._disable_transaction_control += int(restrict_commit_rollback)
		try:
			exec(self.get_compiled_file_code(), namespace)
		finally:
			frappe.db._disable_transaction_control -= int(restrict_commit_rollback)
			frappe.local.server_script_env = previous_env
			replaced_flags = vars(frappe)["flags"] is not request_flags
			frappe.flags = request_flags
		if replaced_flags:
			self.raise_replaced_flags()
		if _locals is not None:
			_locals.update({key: namespace[key] for key in _locals})
		return namespace, _locals

	def get_replaced_flags_hint(self) -> str:
		return ""

	def raise_replaced_flags(self):
		hint = self.get_replaced_flags_hint()
		frappe.log_error(
			title=_("{0} {1} replaced frappe.flags").format(_(self.doctype), self.name),
			message=" ".join(filter(None, [_("File scripts must not replace frappe.flags."), hint])),
			reference_doctype=self.doctype,
			reference_name=self.name,
			defer_insert=True,
		)
		frappe.throw(" ".join(filter(None, [_("File scripts cannot replace frappe.flags."), hint])))
