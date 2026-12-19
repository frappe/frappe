# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
"""Shared validation and execution for the built-in tools."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError
from pydantic.json_schema import GenerateJsonSchema

import frappe
from frappe.mcp.protocol import INTERNAL_ERROR, INVALID_PARAMS, METHOD_NOT_FOUND, McpError
from frappe.monitor import add_data_to_monitor
from frappe.permissions import SYSTEM_USER_ROLE
from frappe.utils import strip_html
from frappe.utils.response import json_handler


class CompactJsonSchema(GenerateJsonSchema):
	"""Leave out schema keywords that cost model context without adding meaning."""

	def generate(self, schema, mode="validation"):
		json_schema = super().generate(schema, mode)
		json_schema.pop("title", None)
		return json_schema

	def field_title_should_be_set(self, schema) -> bool:
		return False

	def nullable_schema(self, schema):
		return self.generate_inner(schema["schema"])

	def default_schema(self, schema):
		json_schema = super().default_schema(schema)
		if json_schema.get("default", ...) is None:
			del json_schema["default"]
		return json_schema

	def list_schema(self, schema):
		json_schema = super().list_schema(schema)
		if json_schema.get("items") == {}:
			del json_schema["items"]
		return json_schema

	def dict_schema(self, schema):
		json_schema = super().dict_schema(schema)
		if json_schema.get("additionalProperties") is True:
			del json_schema["additionalProperties"]
		return json_schema


class ToolArguments(BaseModel):
	"""Reject coercion and unknown arguments at the tool boundary."""

	model_config = ConfigDict(strict=True, extra="forbid")


# Autoincrement names are listed as integers. Handlers get strings, as REST URLs give them.
DocumentName = Annotated[Annotated[str, Field(min_length=1)] | int, AfterValidator(str)]


@dataclass(frozen=True)
class Tool:
	name: str
	arguments: type[ToolArguments]
	handler: Callable[..., Any]
	description: str | None = None
	annotations: dict[str, Any] = field(default_factory=dict)

	@cached_property
	def input_schema(self) -> dict:
		return self.arguments.model_json_schema(schema_generator=CompactJsonSchema)

	def definition(self) -> dict:
		definition = {"name": self.name, "inputSchema": self.input_schema, "annotations": self.annotations}
		if self.description:
			definition["description"] = self.description
		return definition


@dataclass(frozen=True)
class ToolResult:
	"""A tool's JSON value, with content blocks such as images that follow its text."""

	value: dict
	content: tuple[dict, ...] = ()


def registry() -> tuple[Tool, ...]:
	from frappe.mcp.tools.discover import (
		GET_DOCTYPE_SCHEMA,
		GET_METHOD_SCHEMA,
		LIST_DOCUMENT_METHODS,
		SEARCH_DOCTYPES,
		SEARCH_METHODS,
	)
	from frappe.mcp.tools.documents import (
		COUNT_DOCUMENTS,
		CREATE_DOCUMENT,
		DELETE_DOCUMENT,
		GET_DOCUMENT,
		LIST_DOCUMENTS,
		UPDATE_DOCUMENT,
	)
	from frappe.mcp.tools.methods import CALL_DOCUMENT_METHOD, CALL_METHOD

	registered_tools = (
		SEARCH_DOCTYPES,
		GET_DOCTYPE_SCHEMA,
		SEARCH_METHODS,
		GET_METHOD_SCHEMA,
		LIST_DOCUMENT_METHODS,
		LIST_DOCUMENTS,
		GET_DOCUMENT,
		COUNT_DOCUMENTS,
		CREATE_DOCUMENT,
		UPDATE_DOCUMENT,
		DELETE_DOCUMENT,
		CALL_METHOD,
		CALL_DOCUMENT_METHOD,
	)
	if SYSTEM_USER_ROLE in frappe.get_roles():
		return registered_tools

	method_tools = (
		SEARCH_METHODS,
		GET_METHOD_SCHEMA,
		LIST_DOCUMENT_METHODS,
		CALL_METHOD,
		CALL_DOCUMENT_METHOD,
	)
	return tuple(tool for tool in registered_tools if tool not in method_tools)


def definitions() -> list[dict]:
	return [tool.definition() for tool in registry()]


def call(params: dict) -> dict:
	name = params.get("name")
	if not isinstance(name, str):
		raise McpError(INVALID_PARAMS, "Tool name must be a string")
	tool = next((tool for tool in registry() if tool.name == name), None)
	if tool is None:
		raise McpError(METHOD_NOT_FOUND, "Unknown MCP tool: {0}".format(name), status=404)

	add_data_to_monitor(mcp_tool=name)
	try:
		arguments = tool.arguments.model_validate(params.get("arguments", {}))
	except ValidationError as error:
		return error_result(validation_message(error))

	handler = resolve_handler(tool)
	with form_dict(arguments.model_dump()):
		result = handler(**frappe.form_dict)
		if isinstance(result, ToolResult):
			return success_result(result.value, result.content)
		return success_result(result)


def resolve_handler(tool: Tool) -> Callable[..., Any]:
	overrides = frappe.get_hooks("override_mcp_tools", {}).get(tool.name)
	if not overrides:
		return tool.handler

	target = overrides[-1]
	if not isinstance(target, str) or not target.strip():
		frappe.logger("mcp").error(
			"Invalid override_mcp_tools target for %s: expected dotted path string, got %r",
			tool.name,
			target,
		)
		raise McpError(INTERNAL_ERROR, "Internal error", status=500)

	try:
		handler = frappe.get_attr(target)
	except (AttributeError, ImportError, ValueError, frappe.AppNotInstalledError):
		frappe.logger("mcp").exception(
			"Failed to resolve override_mcp_tools target %r for %s", target, tool.name
		)
		raise McpError(INTERNAL_ERROR, "Internal error", status=500) from None

	if not callable(handler):
		frappe.logger("mcp").error(
			"Invalid override_mcp_tools target %r for %s: resolved object is not callable",
			target,
			tool.name,
		)
		raise McpError(INTERNAL_ERROR, "Internal error", status=500)

	return handler


@contextmanager
def form_dict(arguments: dict) -> Iterator[dict]:
	"""Keep REST handlers' argument and response state inside the tool call."""
	original_arguments = frappe.local.form_dict
	original_response = frappe.local.response
	frappe.local.form_dict = frappe._dict(arguments)
	frappe.local.response = frappe._dict({"docs": []})
	try:
		yield frappe.local.form_dict
	finally:
		frappe.local.form_dict = original_arguments
		frappe.local.response = original_response


def success_result(value: Any, content: tuple[dict, ...] = ()) -> dict:
	structured = value if isinstance(value, dict) else {"result": value}
	# Normalize dates and other Frappe values before the request commits.
	text = json.dumps(structured, default=json_handler, allow_nan=False)
	return {
		"content": [{"type": "text", "text": text}, *content],
		"structuredContent": json.loads(text),
		"isError": False,
	}


def validation_message(error: ValidationError) -> str:
	issues = []
	for issue in error.errors(include_input=False, include_url=False, include_context=False):
		location = ".".join(str(part) for part in issue["loc"]) or "arguments"
		issues.append(f"{location}: {issue['msg']}")
	return "Invalid tool arguments: {0}".format("; ".join(issues))


def error_result(message: str) -> dict:
	frappe.clear_messages()
	return {"content": [{"type": "text", "text": strip_html(message).strip()}], "isError": True}
