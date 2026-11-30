# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

"""`flow-eval check`: play each case's PATH through Flow's tool callback as its user, with no model."""

from typing import Any

import frappe
from frappe.flow.evals.case import Case, as_user, last_line, run_setup


def play(case: Case) -> dict[str, Any]:
	"""The steps of one case's PATH, each {n, tool, target, word, bytes, expected, got}; a failed
	step ends it."""
	from frappe.flow.daemon.callback import tool_callback

	result = {"case": case.name, "status": "pass", "steps": [], "total": 0, "detail": None}
	if case.path is None:
		return {**result, "status": "no PATH"}
	try:
		value = run_setup(case)
		steps = case.path(value) if callable(case.path) else case.path
		session = _session(case)
	except Exception as exc:
		return {**result, "status": "error", "detail": last_line(exc)}
	result["total"] = len(steps)
	for n, step in enumerate(steps, 1):
		tool, args, expect = str(step), {}, ()
		try:
			tool, args, *expect = step
			if len(expect) > 1 or not isinstance(args, dict):
				raise ValueError(f"step {n} is not (tool, args) or (tool, args, expect)")
			out = tool_callback(session, tool, args)
			frappe.db.commit()  # as the web request that runs a model's tool call does; nosemgrep: frappe-manual-commit
			content = out.get("content") or ""
			ok, expected = _judge(expect[0] if expect else None, content, out.get("is_error"))
			got = content
		except Exception as exc:
			frappe.db.rollback()
			out, content, ok, expected, got = {}, "", None, None, last_line(exc)
		word = "error" if ok is None else "fail" if not ok else "ok"
		if ok and out.get("is_error"):
			word = "ok (refused, as expected)"
		if ok and _over_cap(content):
			word = "ok, over the cap"
		step = {"n": n, "tool": tool, "target": _target(args), "word": word, "bytes": len(content.encode())}
		result["steps"].append({**step, "expected": expected, "got": got[:1000]})
		if not ok:
			result["status"] = "error" if ok is None else "fail"
			break
	return result


def _session(case: Case) -> str:
	"""A chat row owned by the case's user, for the tool callback to act as; no flow server is contacted."""
	from frappe.flow.assistant import ASSISTANT_AGENT_NAME

	with as_user(case.user):
		title = f"flow-eval check {case.name}"
		doc = frappe.get_doc(
			doctype="Flow Session", agent=ASSISTANT_AGENT_NAME, title=title, approval_mode="Auto-approve"
		).insert()
	frappe.db.commit()  # nosemgrep: frappe-manual-commit
	return doc.name


def _judge(expect: Any, content: str, is_error: bool) -> tuple[bool, str]:
	"""Whether the result is what the step expects, and what it expects, in words."""
	if expect is None:
		return not is_error, "no error"
	if callable(expect):
		return bool(expect(content)), "the step's expect function to return true"
	return expect in content, f'"{expect}" in the result'


def _over_cap(content: str) -> bool:
	from flow_harness.tools.builtins.common import DEFAULT_MAX_BYTES, DEFAULT_MAX_LINES

	return len(content.encode()) > DEFAULT_MAX_BYTES or content.count("\n") >= DEFAULT_MAX_LINES


def _target(call_args: dict) -> str:
	if not isinstance(call_args, dict):
		return ""
	return str(call_args.get("method") or call_args.get("doctype") or "")
