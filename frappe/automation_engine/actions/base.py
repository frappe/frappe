# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE


from typing import ClassVar

import frappe
from frappe import _

# `control` names the editor a param needs when its fieldtype does not imply one.
# The builder picks a control from `fieldtype`; a param whose value is not what its
# fieldtype suggests (a JSON list of users, say) declares `"control": "users"` so the
# editor never has to infer one from `options_source`, which names a data source.
USER_CONTROL = "users"

# Three more hints an editor reads off a param, all optional:
# `link_filters` narrows what a Link param may point at, and `exclusive_with` names the param
# this one stands in for, declared on both, so an editor showing either knows to clear the
# other and to show whichever of the pair is in use.
# `templatable` marks a param whose value may be a Jinja template rather than a literal, so an
# editor offers field tokens for it; a Link param needs the hint because its picker only
# offers names that already exist.


def render_value(value, doc, context=None):
	"""Render a Jinja-templated string against the document; pass through non-templates."""
	if isinstance(value, str) and "{{" in value:
		return render_flow_template(value, render_context(doc, context), (context or {}).get("rule"))
	return value


def render_flow_template(template, values, rule):
	"""Render a flow's template, with only plain data unless the flow is trusted."""
	from jinja2 import TemplateError

	from frappe.utils.jinja import _get_jenv

	if is_trusted_flow(rule):
		return frappe.render_template(template, values)  # nosemgrep
	try:
		values = {"frappe": {"utils": plain_utils()}, **plain_values(values, rule)}
		return _get_jenv().overlay(loader=None).from_string(template).render(values)
	except (TemplateError, TypeError) as e:
		frappe.throw(str(e), title=_("Template Error"))


# these read or create records and files, which an untrusted flow's author may not be allowed to
UNSAFE_PLAIN_UTILS = (
	"get_user_info_for_avatar",
	"image_to_base64",
	"pdf_to_base64",
	"get_thumbnail_base64_for_image",
	"get_image_thumbnail_uri",
	"evaluate_filters",
	"map_trackers",
	"parse_and_map_trackers_from_url",
	"add_trackers_to_url",
)


def plain_utils() -> dict:
	from frappe.utils.safe_exec import SAFE_DATA_UTILS

	return frappe._dict({k: v for k, v in SAFE_DATA_UTILS.items() if k not in UNSAFE_PLAIN_UTILS})


def evaluate_condition(rule, condition: str, values: dict) -> bool:
	"""Evaluate a flow or step condition, with only plain data unless the flow is trusted."""
	if not is_trusted_flow(rule):
		values = plain_values(values, rule)
	return bool(frappe.safe_eval(condition, None, values))


def is_trusted_flow(rule) -> bool:
	"""The `frappe` helpers and document methods skip permission checks, so templates and
	conditions get them only in a flow a System Manager both created and last saved."""
	return bool(rule and rule.get("owner") and rule.get("modified_by")) and (
		is_trusted_author(rule.owner) and is_trusted_author(rule.modified_by)
	)


def author_can_read(rule, doc) -> bool:
	"""A trusted flow acts on any record. An untrusted one runs as its author, so a record the
	author cannot read would only ever fail."""
	return is_trusted_flow(rule) or frappe.has_permission(
		doc.doctype, "read", doc=doc, user=untrusted_author(rule)
	)


def untrusted_author(rule) -> str:
	"""The user an untrusted flow acts as: whichever of its editors is not a System Manager."""
	for user in (rule.get("modified_by"), rule.get("owner")) if rule else ():
		if user and not is_trusted_author(user):
			return user
	return "Guest"


def is_trusted_author(user: str | None = None) -> bool:
	return "System Manager" in frappe.get_roles(user)


def has_role_permission(doctype: str, ptype: str, user: str | None = None) -> bool:
	"""Role permission only: a document shared with the user must not count for the doctype."""
	from frappe.permissions import get_role_permissions

	# as the owner, so a permission granted only "if owner" counts
	perms = get_role_permissions(frappe.get_meta(doctype), user=user, is_owner=True)
	return bool(perms.get(ptype) or perms.get("if_owner", {}).get(ptype))


def field_readable(doctype: str, fieldname: str, user: str) -> bool:
	"""Whether `user` may read `fieldname` unmasked. A standard column has no permlevel."""
	df = frappe.get_meta(doctype).get_field(fieldname)
	if not df:
		return True
	read, unmasked = readable_permlevels(doctype, user)
	return (not df.permlevel or df.permlevel in read) and (not df.get("mask") or df.permlevel in unmasked)


def field_writable(doctype: str, fieldname: str, user: str | None = None) -> bool:
	meta = frappe.get_meta(doctype)
	df = meta.get_field(fieldname)
	return not (df and df.permlevel) or df.permlevel in meta.get_permlevel_access("write", user=user)


def readable_permlevels(doctype: str, user: str) -> tuple[set[int], set[int]]:
	"""Permlevels `user`'s roles may read on `doctype`, and those they may see unmasked."""
	meta = frappe.get_meta(doctype)
	return set(meta.get_permlevel_access("read", user=user)), set(
		meta.get_permlevel_access("mask", user=user)
	)


def plain_values(values: dict, rule) -> dict:
	"""Documents become the fields the flow's author may read, with no methods to call."""
	author = untrusted_author(rule)
	return {
		key: _plain_context(value, author) if key == "context" else _plain_doc(value, author)
		for key, value in values.items()
	}


def _plain_context(context, author):
	keys = ("payload", "event", "steps", "records", "branches", "run")
	return frappe._dict({key: _plain_doc((context or {}).get(key), author) for key in keys})


def _plain_doc(value, author):
	from frappe.model import optional_fields
	from frappe.model.document import Document

	if not isinstance(value, Document):
		return value
	read, unmasked = readable_permlevels(value.doctype, author)
	data = value.as_dict()
	# as_dict leaves these columns out, and a flow may filter on them
	data.update({column: value.get(column) for column in optional_fields if column not in data})
	_keep_readable(data, value.meta, read, unmasked)
	for table in value.meta.get_table_fields():
		for row in data.get(table.fieldname) or []:
			_keep_readable(row, frappe.get_meta(table.options), read, unmasked)
	return PlainDoc(data)


class PlainDoc:
	"""A document's readable fields, with nothing to call but what a SafeDoc offers. Not a
	dict, so a field named like a dict method reads as the field: `doc.items` is the table."""

	def __init__(self, data: dict, parent_doc=None):
		self.parent_doc = parent_doc
		self._data = {key: self._rows(value) for key, value in data.items()}

	def _rows(self, value):
		if not isinstance(value, list):
			return value
		return [PlainDoc(row, self) if isinstance(row, dict) else row for row in value]

	def __getattr__(self, name):
		if name.startswith("_"):
			raise AttributeError(name)
		return self._data.get(name)

	def __getitem__(self, key):
		return self._data[key]

	def __contains__(self, key):
		return key in self._data

	def __iter__(self):
		return iter(self._data)

	def __repr__(self):
		return repr(self.as_dict())

	def get(self, key, default=None):
		return self._data.get(key, default)

	def as_dict(self) -> dict:
		return {
			key: [row.as_dict() if isinstance(row, PlainDoc) else row for row in value]
			if isinstance(value, list)
			else value
			for key, value in self._data.items()
		}

	__json__ = as_dict

	@property
	def meta(self):
		from frappe.utils.safe_exec import SafeDoc

		return SafeDoc.meta.fget(self)

	def get_formatted(self, fieldname, doc=None, *args, **kwargs):
		from frappe.utils.safe_exec import SafeDoc

		doc = doc or self.parent_doc
		if isinstance(doc, PlainDoc):
			doc = SafeDoc(doc.as_dict())
		# the formatter changes rows in place, which needs dicts
		return SafeDoc(self.as_dict()).get_formatted(fieldname, doc, *args, **kwargs)


def _keep_readable(data, meta, read, unmasked):
	from frappe.model.utils.mask import mask_field_value

	for df in meta.fields:
		if df.permlevel and df.permlevel not in read:
			data.pop(df.fieldname, None)
		elif df.get("mask") and df.permlevel not in unmasked:
			data[df.fieldname] = mask_field_value(df, data.get(df.fieldname))


def render_context(doc, context=None):
	context = context or {}
	return {
		# `doc` is the step's target; `trigger` is what started the run, which is the same
		# document unless the step aims at a relationship alias or an earlier step's output.
		"doc": doc,
		"target": doc,
		"trigger": context.get("trigger_doc") or doc,
		"payload": context.get("payload") or {},
		"context": context,
	}


class AutomationParamError(frappe.ValidationError):
	"""Raised when an action's params are invalid; carries the offending fieldname."""

	def __init__(self, message, fieldname=None):
		self.fieldname = fieldname
		super().__init__(message)


class StopAutomation(Exception):
	"""Raised by an action to park the run; it resumes from the next step after
	`resume_after` seconds, exactly like a Wait step."""

	def __init__(self, message="", resume_after: int = 60):
		self.resume_after = resume_after
		super().__init__(message)


class AutomationAction:
	action_type: str = ""
	label: str = ""
	description: str = ""
	applicable_doctypes: list | None = None  # None = all doctypes
	requires_document: bool = True
	# False when executing reaches past the database, so a rollback cannot undo what the step did
	# and the run must never be replayed from the top. See queue.mark_effects_delivered.
	transactional: bool = True
	supported_trigger_types: list | None = None
	params_schema: ClassVar[list] = []
	output_schema: ClassVar[dict | None] = None
	# role permission a non-System Manager author needs on the document the step is given;
	# a step that only reads it declares "read", one that never touches it None.
	# A step that needs no document also overrides `permitted` to say who may add it.
	required_permission: ClassVar[str | None] = "write"

	def validate(self, params: dict, doctype: str):
		"""Override to validate params against `doctype`; raise AutomationParamError."""

	def permitted(self, doctype: str | None, user: str | None = None) -> bool:
		"""Whether a non-System Manager `user` may use this step on `doctype`."""
		if not self.requires_document:
			return False
		needed = self.required_permission
		return not (needed and doctype) or has_role_permission(doctype, needed, user)

	def check_permission(self, params: dict, doctype: str | None, user: str | None = None):
		"""Raise AutomationParamError when a non-System Manager author may not save this step."""
		if not self.requires_document:
			raise AutomationParamError(_("Only a System Manager can add this step"))
		needed = self.required_permission
		if needed and needed != "read" and not doctype:
			raise AutomationParamError(_("Pick a target whose Document Type is known"))
		if not self.permitted(doctype, user):
			raise AutomationParamError(
				_("You do not have {0} permission on {1}").format(_(needed), _(doctype))
			)

	def output_doctype(self, params: dict) -> str | None:
		"""DocType of the reference this action returns, when it is known at save time.

		Returning it lets a later step targeting this action's `output_alias` validate its
		params against real metadata instead of skipping validation.
		"""
		return None

	def output_targets(self, params: dict, output_alias: str | None) -> dict:
		return {output_alias: self.output_doctype(params)} if output_alias else {}

	def execute(self, doc, params: dict, context: dict):
		"""Run the action against `doc`. Return a short detail string for the run log."""
		raise NotImplementedError

	@property
	def app(self) -> str:
		"""The app that registered this action, taken from the module it is defined in."""
		return type(self).__module__.split(".")[0]

	def as_dict(self) -> dict:
		return {
			"action_type": self.action_type,
			"label": self.label,
			"app": self.app,
			"app_title": _app_title(self.app),
			"description": self.description,
			"applicable_doctypes": self.applicable_doctypes,
			"requires_document": self.requires_document,
			"transactional": self.transactional,
			"supported_trigger_types": self.supported_trigger_types,
			"params_schema": self.params_schema,
			"output_schema": self.output_schema,
		}


def _app_title(app: str) -> str:
	return (frappe.get_hooks("app_title", app_name=app) or [app])[0]


def get_action_registry() -> dict:
	"""Return {action_type: AutomationAction instance}, memoized on frappe.local."""
	if getattr(frappe.local, "automation_actions", None) is not None:
		return frappe.local.automation_actions

	registry: dict = {}
	for cls in _iter_action_classes():
		action = cls()
		if action.action_type in registry:
			frappe.throw(_("Duplicate automation action_type: {0}").format(action.action_type))
		registry[action.action_type] = action

	frappe.local.automation_actions = registry
	return registry


def get_action(action_type: str) -> AutomationAction:
	action = get_action_registry().get(action_type)
	if not action:
		frappe.throw(_("Unknown automation action: {0}").format(action_type))
	return action


def _iter_action_classes():
	from frappe.automation_engine.actions.core import CORE_ACTIONS

	yield from CORE_ACTIONS
	for path in frappe.get_hooks("automation_actions"):
		yield frappe.get_attr(path)
