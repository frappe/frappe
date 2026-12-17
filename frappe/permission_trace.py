# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
"""What `frappe.permissions.has_permission(..., debug=True)` checked, as a fixed list of stages."""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.utils import cint, get_fullname

if TYPE_CHECKING:
	from frappe.model.document import Document
	from frappe.model.meta import Meta

# the stages of a check, in the order `has_permission` runs them
STAGES = ("hooks", "roles", "owner", "user_permissions", "sharing")
# checks that run before the stages; they only show up when they decide the result
PRE_CHECKS = ("administrator", "sharing_disabled", "module_disabled", "child_table")


class PermissionTrace:
	"""The stages of one `has_permission` call. Each is `{stage, status, reason, data}`.

	`status` is grant, deny, pass, miss or skip. A stage the call never got to stays skipped,
	with "Not reached" as the reason.
	"""

	def __init__(self, doctype: str, ptype: str, doc: "Document | str | int | None", user: str) -> None:
		self.doctype = doctype
		self.ptype = ptype
		self.docname = doc if isinstance(doc, str | int) else getattr(doc, "name", None)
		self.user = user
		self.allowed = None
		self.pre_check = None
		# select is implied by read, so a select check can end with a read check
		names = (*STAGES, "read") if ptype == "select" else STAGES
		self.stages = {name: _stage(name, "skip", _("Not reached")) for name in names}

	def record(self, stage: str, status: str, reason: str, data: dict | None) -> None:
		entry = _stage(stage, status, reason, data)
		if stage in PRE_CHECKS:
			self.pre_check = entry
		else:
			self.stages[stage] = entry

	def adopt(self, other: "PermissionTrace") -> None:
		"""Show the stages of a check that ran on another record, like a child row's parent."""
		self.pre_check, self.stages = other.pre_check, other.stages

	@property
	def decided(self) -> str | None:
		"""The stage that settled the result."""
		if self.pre_check:
			return self.pre_check["stage"]

		status = {name: stage["status"] for name, stage in self.stages.items()}
		if self.allowed:
			granted = [name for name in ("roles", "owner", "sharing", "read") if status.get(name) == "grant"]
			return granted[-1] if granted else None
		if status["hooks"] == "deny":
			return "hooks"
		if "grant" not in (status["roles"], status["owner"]):
			return "owner" if status["owner"] == "miss" else "roles"
		if status["user_permissions"] == "deny":
			return "user_permissions"
		return "roles"

	def as_dict(self) -> dict:
		decided = self.decided
		titles = stage_titles()
		stages = [self.pre_check] if self.pre_check else []
		stages.extend(self.stages.values())
		return {
			"allowed": self.allowed,
			"stages": [
				{**stage, "title": titles[stage["stage"]], "decided": stage["stage"] == decided}
				for stage in stages
			],
		}

	def as_text(self) -> str:
		"""The call, one line per stage and the result, for logs and bug reports."""
		doc = f", doc={self.docname!r}" if self.docname else ""
		lines = [f"has_permission({self.doctype!r}, {self.ptype!r}{doc}, user={self.user!r})"]
		for stage in self.as_dict()["stages"]:
			decided = "  <- decided" if stage["decided"] else ""
			lines.append(f"{stage['title']}: {stage['reason']}{decided}")
		lines.append(f"-> {self.allowed}")
		return "\n".join(lines)


@contextmanager
def tracing(
	doctype: str, ptype: str, doc: "Document | str | int | None", user: str
) -> Iterator[PermissionTrace]:
	"""Collect the stages of one `has_permission` call.

	Nested calls, from a controller hook or the read check behind select, get their own trace, so
	they can't overwrite this one."""
	trace = PermissionTrace(doctype, ptype, doc, user)
	stack = _stack()
	stack.append(trace)
	try:
		yield trace
	finally:
		stack.pop()
		frappe.local.permission_trace = trace


def current() -> PermissionTrace | None:
	"""The innermost trace being collected, if any."""
	stack = getattr(frappe.local, "permission_traces", None)
	return stack[-1] if stack else None


def pop() -> PermissionTrace | None:
	"""The trace of the last `has_permission(..., debug=True)` call that finished."""
	trace = getattr(frappe.local, "permission_trace", None)
	frappe.local.permission_trace = None
	return trace


def record(stage: str, status: str, reason: str, **data: object) -> None:
	"""Record a stage on the running trace; does nothing when no trace is running."""
	if trace := current():
		trace.record(stage, status, reason, data)


def adopt_last() -> None:
	"""Make the running trace show the stages of the check that just finished inside it."""
	if (trace := current()) and (last := getattr(frappe.local, "permission_trace", None)):
		trace.adopt(last)


def record_hooks(checked: list[dict]) -> None:
	"""`checked` holds `{method, allowed}` for each hook run; evaluation stops at the first False."""
	if not checked:
		record("hooks", "skip", _("None registered"))
	elif not checked[-1]["allowed"]:
		record("hooks", "deny", _("{0} returned False").format(checked[-1]["method"]), hooks=checked)
	else:
		record("hooks", "pass", _("{0} passed").format(len(checked)), hooks=checked)


def record_role_rules(
	meta: "Meta", user: str, ptype: str, *, doc: "Document | None", granted: bool, applies: bool
) -> None:
	"""Record the user's roles that grant `ptype` and, when it matters, the creator rule.

	`granted` is what the role permissions gave; it only decides the stage when there is no record."""
	if not current():
		return

	roles = frappe.get_roles(user)
	rules = [p for p in meta.permissions if p.role in roles and not cint(p.permlevel) and p.get(ptype)]
	# "if owner" doesn't limit create: there's no record to own yet
	granted_by = _unique(p.role for p in rules if ptype == "create" or not p.if_owner)
	creator_only = _unique(p.role for p in rules if p.role not in granted_by)
	data = {"roles": roles, "granted_by": granted_by, "creator_only": creator_only, "applies": applies}

	if not applies:
		record("roles", "miss", _not_applicable(meta, ptype), **data)
		record("owner", "skip", _("Doesn't apply"))
		return

	if granted_by:
		record("roles", "grant", _("Granted by {0}").format(", ".join(granted_by)), **data)
	elif creator_only and granted and not doc:
		reason = _("Granted by {0} for records the user created").format(", ".join(creator_only))
		record("roles", "grant", reason, **data)
	elif creator_only:
		reason = _("{0} grants it only to the creator").format(", ".join(creator_only))
		record("roles", "miss", reason, **data)
	else:
		record("roles", "miss", _("No role grants {0}").format(right_label(ptype)), **data)

	_record_owner(user, doc, granted_by, creator_only)


def _record_owner(user: str, doc: "Document | None", granted_by: list[str], creator_only: list[str]) -> None:
	if granted_by:
		record("owner", "skip", _("Not needed"))
	elif not creator_only:
		record("owner", "skip", _("No such rule"))
	elif not doc:
		record("owner", "skip", _("No document"))
	elif (doc.get("owner") or "").lower() == user.lower():
		record("owner", "grant", _("{0} created it").format(get_fullname(user)))
	else:
		record("owner", "miss", _("Created by {0}").format(get_fullname(doc.get("owner"))))


def record_doc_sharing(doctype: str, docname: str, user: str, right: str, shared: bool) -> None:
	"""Record whether the record is shared with the user for `right`, and if not, what it's shared for."""
	if shared:
		record("sharing", "grant", _("Shared for {0}").format(right_label(right)), right=right)
		return

	shares = frappe.get_all(
		"DocShare",
		filters={"share_doctype": doctype, "share_name": docname},
		or_filters={"user": user, "everyone": 1},
		fields=["read", "write", "submit", "share"],
	)
	shared_for = [r for r in ("read", "write", "submit", "share") if any(s.get(r) for s in shares)]
	if shared_for:
		reason = _("Shared for {0} only").format(", ".join(right_label(r) for r in shared_for))
	else:
		reason = _("Not shared")
	record("sharing", "miss", reason, right=right, shared_for=shared_for)


def stage_titles() -> dict[str, str]:
	return {
		"administrator": _("Administrator"),
		"sharing_disabled": _("System Settings"),
		"module_disabled": _("App"),
		"child_table": _("Child table"),
		"hooks": _("Controller hooks"),
		"roles": _("Role rules"),
		"owner": _("Creator rule"),
		"user_permissions": _("User Permissions"),
		"sharing": _("Sharing"),
		"read": _("Read"),
	}


def right_label(ptype: str) -> str:
	return _(frappe.unscrub(ptype))


def _not_applicable(meta: "Meta", ptype: str) -> str:
	if ptype == "import":
		return _("{0} doesn't allow import").format(_(meta.name))
	return _("{0} isn't submittable").format(_(meta.name))


def _stage(stage: str, status: str, reason: str, data: dict | None = None) -> dict:
	return {"stage": stage, "status": status, "reason": reason, "data": data or {}}


def _stack() -> list[PermissionTrace]:
	if getattr(frappe.local, "permission_traces", None) is None:
		frappe.local.permission_traces = []
	return frappe.local.permission_traces


def _unique(values: Iterable[str]) -> list[str]:
	return list(dict.fromkeys(values))
