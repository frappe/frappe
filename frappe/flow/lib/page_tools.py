# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

"""Tools the page around a chat brings with a message. The page that sent them runs them, in the
user's own browser, so they never ask for approval and are never run on the server."""

import re
from typing import Any

import frappe
from frappe import _
from frappe.flow.lib.session import flow_server

PAGE_TOOL_PREFIX = "page_"
PAGE_TOOL_EVENT = "flow:page_tool"
PAGE_TOOL_TIMEOUT = 20  # seconds the user's page has to answer
MAX_PAGE_TOOLS = 5
MAX_SCHEMA_LENGTH = 6000
_NAME = re.compile(r"page_[a-z0-9_]{1,58}")


def is_page_tool(name: str) -> bool:
	return name.startswith(PAGE_TOOL_PREFIX)


def set_page_tools(session: str, tools: list[dict[str, Any]] | str) -> None:
	"""Offer `tools`, each {"name", "description", "parameters"}, in the session from its next run
	on, in place of the ones a page sent before. The session's other tools stay as they are."""
	schemas = [_schema(tool) for tool in _parse(tools)]
	with flow_server() as client:
		config = client.patch_config(session)["config"]
		current = config.get("client_tools") or []
		kept = [tool for tool in current if not is_page_tool(tool["function"]["name"])]
		if len(kept) + len(schemas) == len(current) and all(schema in current for schema in schemas):
			return
		client.patch_config(
			session, client_tools=kept + schemas, confirm_tools=config.get("confirm_tools") or []
		)


def ask_page(session: str, name: str, args: dict, mode: str, result_token: str | None) -> dict:
	"""Send a page tool's call to the session owner's open pages; the one that has it answers."""
	if mode == "confirm":
		return {"requires_confirmation": False}
	if not result_token:
		return {"content": _("A page tool can only answer a call that waits for a result."), "is_error": True}
	frappe.publish_realtime(
		PAGE_TOOL_EVENT,
		{"session": session, "token": result_token, "tool": name, "args": args},
		user=frappe.session.user,
	)
	return {"pending": True, "timeout": PAGE_TOOL_TIMEOUT}


def _parse(tools: list[dict[str, Any]] | str) -> list[dict[str, Any]]:
	tools = frappe.parse_json(tools) if isinstance(tools, str) else tools
	if not isinstance(tools, list) or len(tools) > MAX_PAGE_TOOLS:
		frappe.throw(
			_("A page can bring at most {0} tools.").format(MAX_PAGE_TOOLS), title=_("Invalid Page Tools")
		)
	return tools


def _schema(tool: dict[str, Any]) -> dict[str, Any]:
	if not isinstance(tool, dict):
		frappe.throw(_("A page tool must be an object."), title=_("Invalid Page Tools"))
	name, description, parameters = tool.get("name"), tool.get("description"), tool.get("parameters")
	if not isinstance(name, str) or not _NAME.fullmatch(name):
		frappe.throw(
			_(
				"A page tool's name starts with {0} and has only lowercase letters, digits and underscores."
			).format(PAGE_TOOL_PREFIX),
			title=_("Invalid Page Tools"),
		)
	if not isinstance(description, str) or not description.strip():
		frappe.throw(_("Page tool {0} needs a description.").format(name), title=_("Invalid Page Tools"))
	if not isinstance(parameters, dict) or parameters.get("type") != "object":
		frappe.throw(
			_("Page tool {0} needs its parameters as a JSON Schema object.").format(name),
			title=_("Invalid Page Tools"),
		)
	schema = {
		"type": "function",
		"function": {"name": name, "description": description, "parameters": parameters},
	}
	if len(frappe.as_json(schema)) > MAX_SCHEMA_LENGTH:
		frappe.throw(_("Page tool {0} is too long.").format(name), title=_("Invalid Page Tools"))
	return schema
