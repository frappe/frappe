# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

"""a general extraction feature using flow agent"""

from __future__ import annotations

import json
import re
from typing import Any

import frappe
from frappe import _
from frappe.core.doctype.attachment_queue.attachment_queue import queued_file
from frappe.flow import Agent, ToolContext, tool
from frappe.flow.api.setup import service_message
from frappe.flow.lib.agent import with_app_prefix
from frappe.flow.lib.session import sync_with_retry
from frappe.model import float_like_fields, table_fields
from frappe.utils import cint, cstr, flt, get_datetime, get_time, get_user_date_format, getdate
from frappe.utils.background_jobs import is_job_enqueued

QUEUE_DOCTYPE = "Attachment Queue"
AGENT_TITLE = "Document Extraction"
# An Agent namespaces itself by the app that defines it, so the row is not named the title.
AGENT_NAME = with_app_prefix("frappe", AGENT_TITLE)
MAX_ITERATIONS = 10
# Flow Run statuses of a run that has not ended yet
READING_RUN_STATUSES = ("Running", "Paused")

AGENT_INSTRUCTIONS = (
	"You read a business document — an invoice, a bill, a receipt, a purchase order — and "
	"report the field values it states, so a person can check them instead of typing them.\n\n"
	"The message names the DocType being filled in and says what to report for it. Report a "
	"value only when the document states it. A value you "
	"are unsure about is left out: a blank field costs the user one entry, a wrong one costs "
	"them a correction they may not notice.\n\n"
	"Never compute a value the document does not state, and never carry a value over from "
	"another field because it looks similar.\n\n"
	"Call propose_extraction exactly once, then stop. Do not reply with the values as text."
)

EXTRACTABLE_FIELDTYPES = frozenset(
	{
		"Data",
		"Select",
		"Link",
		"Small Text",
		"Text",
		"Long Text",
		"Text Editor",
		"Date",
		"Datetime",
		"Time",
		"Currency",
		"Float",
		"Int",
		"Percent",
		"Check",
	}
)

TABLE_FIELDTYPES = frozenset(table_fields)
NUMERIC_FIELDTYPES = frozenset(float_like_fields | {"Int"})
NUMBER = re.compile(r"[-+]?(\d+\.?\d*|\.\d+)")
CHECK_WORDS = {"1": 1, "true": 1, "yes": 1, "y": 1, "0": 0, "false": 0, "no": 0, "n": 0}


def start(entry: str) -> None:
	doc = frappe.get_doc(QUEUE_DOCTYPE, entry)

	# Flow sessions can only be started by the user who queued the file.
	frappe.set_user(doc.owner)  # nosemgrep: frappe-setuser
	try:
		session = ensure_agent().new_session(title=_("Extraction for {0}").format(doc.name))
		run = session.chat(
			build_prompt(doc),
			attachments=[queued_file(doc)],
			reference_doctype=QUEUE_DOCTYPE,
			reference_name=doc.name,
			on_complete="frappe.core.doctype.attachment_queue.extraction.extraction_complete",
		)
	except Exception as exc:
		frappe.log_error(
			title="Attachment Queue extraction failed",
			reference_doctype=QUEUE_DOCTYPE,
			reference_name=doc.name,
		)
		fail(doc, str(exc))
		return

	doc.db_set("extraction_run", run.name, update_modified=False)


def enqueue_extraction(entry: str) -> None:
	"""It queues the uploaded document for extraction using flow agent."""
	frappe.enqueue(
		"frappe.core.doctype.attachment_queue.extraction.start",
		queue="long",
		enqueue_after_commit=True,
		job_id=extraction_job_id(entry),
		deduplicate=True,
		entry=entry,
	)


def extraction_job_id(entry: str) -> str:
	return f"attachment_queue_extraction::{entry}"


def is_being_read(doc) -> bool:
	"""Whether the entry's file is waiting for a worker or Flow is still reading it."""
	if is_job_enqueued(extraction_job_id(doc.name)):
		return True
	session = doc.extraction_run and frappe.db.get_value(
		"Flow Run", {"name": doc.extraction_run, "status": ("in", READING_RUN_STATUSES)}, "session"
	)
	if not session:
		return False
	# a run the flow server dropped stays Running until its session is synced
	sync_with_retry(frappe.get_doc("Flow Session", session))
	return frappe.db.get_value("Flow Run", doc.extraction_run, "status") in READING_RUN_STATUSES


@frappe.whitelist()
def read_now(entry: str) -> str:
	"""can retry the extraction if it failed, or start it if it has not yet been started."""
	doc = frappe.get_doc(QUEUE_DOCTYPE, entry)
	frappe.has_permission(doc.document_type, "create", throw=True)

	if not frappe.get_meta(doc.document_type).get("enable_flow_extraction"):
		return ""
	if doc.extracted_values:
		return "Completed"
	if is_being_read(doc):
		return "Started"
	# Flow finished reading and the file stated nothing, so reading it again costs the same
	if doc.extraction_run and frappe.db.get_value("Flow Run", doc.extraction_run, "status") == "Completed":
		return "Completed"

	# the last read's outcome goes too, so the review never mixes it with this read's
	doc.db_set({"extraction_error": None, "extraction_run": None}, update_modified=False)
	enqueue_extraction(doc.name)
	return "Started"


def extraction_handler(doctype: str) -> dict[str, str]:
	"""Checks whether an extraction configuration is registered for a doctype and returns the configuration if it exists."""
	hook = frappe.get_hooks("flow_extraction", {}).get(doctype) or {}
	return {key: paths[-1] for key, paths in hook.items() if paths}


def build_prompt(doc) -> str:
	"""Builds a generalized prompt for the extraction agent."""
	intro = _("Read the attached file and report the values it states for a new {0}.").format(
		_(doc.document_type)
	)
	skill = extraction_handler(doc.document_type).get("skill")
	if skill:
		instructions = frappe.db.get_value("Flow Skill", {"name": skill, "enabled": 1}, "instructions")
		if not instructions:
			frappe.throw(
				_("Flow Skill {0} is missing or disabled.").format(frappe.bold(skill)),
				title=_("Missing Skill"),
			)
		# inline, so the agent spends no turn loading it
		return "\n\n".join([intro, instructions])

	fields = field_schema(doc.document_type)
	if not fields:
		frappe.throw(
			_("{0} has no fields that can be read out of a file.").format(_(doc.document_type)),
			title=_("Nothing to Extract"),
		)

	return "\n\n".join(
		[
			intro,
			_("Fields you may report:") + "\n" + json.dumps(fields, indent=1, default=str),
			_(
				"Write a date as YYYY-MM-DD, a time as HH:MM:SS, and an amount as a plain number "
				"with no currency symbol or thousands separator. For a Select field use one of its "
				"options exactly as written. For a Link field report the record as the file names it. "
				"For a Table field report a list of rows, one per line the file lists, each keyed "
				"by the fieldnames under its rows. Write every other field as plain text."
			),
		]
	)


def extractable_fields(doctype: str) -> list[Any]:
	"""Returns the field of the doctype that flow is allowed to extract."""
	meta = frappe.get_meta(doctype)
	fieldtypes = EXTRACTABLE_FIELDTYPES if meta.istable else EXTRACTABLE_FIELDTYPES | TABLE_FIELDTYPES
	return [
		df
		for df in meta.fields
		if df.fieldtype in fieldtypes and not (df.read_only or df.hidden or df.is_virtual)
	]


def field_schema(doctype: str) -> list[dict[str, Any]]:
	"""turning Frappe metadata into AI readable information."""
	fields = []
	for df in extractable_fields(doctype):
		entry: dict[str, Any] = {
			"fieldname": df.fieldname,
			"label": _(df.label or df.fieldname),
			"fieldtype": df.fieldtype,
		}
		if df.reqd:
			entry["required"] = True
		if df.description:
			entry["description"] = _(df.description)
		if df.fieldtype == "Select":
			entry["options"] = df.get_select_options()
		elif df.fieldtype == "Link":
			entry["links_to"] = df.options
		elif df.fieldtype in TABLE_FIELDTYPES:
			entry["rows"] = field_schema(df.options)
			if not entry["rows"]:
				continue
		fields.append(entry)
	return fields


@tool
def propose_extraction(values: dict[str, Any], *, ctx: ToolContext) -> dict[str, Any]:
	"""This is a tool which receives the value extracted by flow validates them against the target doctype's
	field and finally saves the valid value extracted by AI.
	"""
	doc = frappe.get_doc(QUEUE_DOCTYPE, entry_of_session(ctx.session_id))
	frappe.has_permission(doc.document_type, "create", throw=True)

	kept = extracted_values(doc.document_type, values)
	doc.db_set("extracted_values", json.dumps(kept, default=str), update_modified=False)
	return {"kept": len(kept)}


def extracted_values(doctype: str, values: dict[str, Any]) -> dict[str, Any]:
	"""Checks whether the doctype has a custom complete or an extraction function if yes then this function uses
	that function to validate the extracted values otherwise it uses the default coerce_values function to
	    validate the extracted values.
	"""
	complete = extraction_handler(doctype).get("complete")
	if complete:
		return frappe.get_attr(complete)(values or {})
	return coerce_values(doctype, values)


def entry_of_session(session: str) -> str:
	"""Finds the Attachment Queue entry associated with the Flow session"""
	entry = frappe.db.get_value(
		"Flow Run",
		{"session": session, "reference_doctype": QUEUE_DOCTYPE},
		"reference_name",
		order_by="creation desc",
	)
	if not entry:
		frappe.throw(_("This session is not reading a queued file."), title=_("No Queue Entry"))
	return entry


def coerce_values(doctype: str, values: dict[str, Any]) -> dict[str, Any]:
	"""It validates the extracted values against the target doctype's field and returns only the valid values.
	Only values belonging to allowed fields and matching their expected field types are saved."""
	extractable = {df.fieldname: df for df in extractable_fields(doctype)}

	kept: dict[str, Any] = {}
	for fieldname, value in (values or {}).items():
		df = extractable.get(fieldname)
		if df is None or value is None or (isinstance(value, str) and not value.strip()):
			continue
		coerced = coerce(df, value)
		if coerced is not None:
			kept[fieldname] = coerced
	return kept


def coerce_rows(df, value: Any) -> list[dict[str, Any]] | None:
	"""It validates each child-table row and keeps only rows containing valid field values."""
	if not isinstance(value, list):
		return None
	rows = [coerce_values(df.options, row) for row in value if isinstance(row, dict)]
	return [row for row in rows if row] or None


def coerce(df, value: Any) -> Any:
	"""It checks each value according to its field type and rejects values that cannot be safely converted."""
	if df.fieldtype in TABLE_FIELDTYPES:
		return coerce_rows(df, value)
	if df.fieldtype in NUMERIC_FIELDTYPES:
		return parse_number(df.fieldtype, value)
	if df.fieldtype == "Check":
		return CHECK_WORDS.get(cstr(value).strip().lower())
	if df.fieldtype == "Select":
		return cstr(value) if cstr(value) in df.get_select_options() else None
	if df.fieldtype == "Link":
		return link_name(df.options, cstr(value))
	if df.fieldtype in MOMENT_PARSERS:
		return parse_moment(df.fieldtype, value)
	return cstr(value)


def link_name(doctype: str, value: str) -> str | None:
	"""Validates the linked document name by checking if it exists in the database.
	If it does, returns the value; otherwise, checks if the value matches the title
	field of the linked doctype and returns the corresponding document name if found."""
	if frappe.db.exists(doctype, value):
		return value

	title_field = frappe.get_meta(doctype).title_field
	if not title_field or title_field == "name":
		return None

	return only_match(doctype, {title_field: value})


def only_match(doctype: str, filters: dict[str, Any]) -> str | None:
	"""The one record matching `filters` that the user can read, or None for none or several."""
	names = frappe.get_list(doctype, filters=filters, pluck="name", limit=2)
	return names[0] if len(names) == 1 else None


def parse_number(fieldtype: str, value: Any) -> float | int | None:
	"""Converts the value into a valid number. Returns None if the value is not a valid number."""
	if isinstance(value, bool):
		return None
	if not isinstance(value, int | float):
		text = cstr(value).strip().replace(",", "")
		if not NUMBER.fullmatch(text):
			return None
		value = text
	return cint(value) if fieldtype == "Int" else flt(value)


def read_date(value: Any):
	"""A date written the way the user writes one: 04-03-2026 is 4 March where days come first."""
	text = cstr(value).strip()
	day_first = get_user_date_format().startswith("dd") and not re.match(r"\d{4}", text)
	return getdate(text, parse_day_first=day_first)


MOMENT_PARSERS = {"Date": read_date, "Datetime": get_datetime, "Time": get_time}


def parse_moment(fieldtype: str, value: Any) -> str | None:
	"""This function parses a date, datetime, or time value based on the specified field type.
	It uses the appropriate parser from the MOMENT_PARSERS dictionary to convert the input
	value into a standardized string representation. If parsing fails, it returns None.
	"""
	try:
		parsed = MOMENT_PARSERS[fieldtype](value)
	except Exception:
		return None
	return cstr(parsed) if parsed is not None else None


def extraction_complete(run) -> None:
	"""This function is called when the extraction process is completed.
	It checks the status of the extraction run and updates the corresponding
	Attachment Queue document accordingly. If there was an error or no values were reported, it records the failure reason."""
	if run.reference_doctype != QUEUE_DOCTYPE or not run.reference_name:
		return

	doc = frappe.get_doc(QUEUE_DOCTYPE, run.reference_name)
	# a run read_now has since replaced
	if doc.extraction_run and doc.extraction_run != run.name:
		return
	if run.status == "Completed" and doc.extracted_values:
		doc.notify_update()
	else:
		fail(doc, run.error or _("Flow did not report any field values for this file."))


def fail(doc, error: str) -> None:
	"""It records why extraction failed and removes any partially extracted values to
	prevent incomplete data from filling the form."""
	doc.db_set(
		{"extraction_error": readable_error(error), "extracted_values": None},
		update_modified=False,
		notify=True,
	)


def readable_error(error: str | None) -> str:
	"""The part of a Flow failure worth showing the person filling in the document."""
	text = (error or "").strip()
	if not text:
		return _("Flow did not say why.")
	return service_message(text)


def ensure_agent() -> Agent:
	"""The extraction agent, written to the site if it is not there yet, or if its model is gone."""
	model = frappe.db.get_value("Flow Agent", AGENT_NAME, "model")
	if model and frappe.db.exists("Flow Model", model):
		return extraction_agent(model)

	agents = flow_agents()
	if not agents:
		frappe.throw(
			_("Add an enabled Flow Model before reading files with Flow."),
			title=_("No Flow Model"),
		)
	agents[0].sync()
	return agents[0]


def flow_agents() -> list[Agent]:
	"""The extraction agent, written to the site if it is not there yet, or if its model is gone."""
	model = frappe.db.get_value("Flow Model", {"enabled": 1, "embedding": 0}, "name")
	return [extraction_agent(model)] if model else []


def extraction_agent(model: str) -> Agent:
	return Agent(
		name=AGENT_TITLE,
		model=model,
		description=_("Reads a queued file and reports the field values it states."),
		instructions=AGENT_INSTRUCTIONS,
		tools=[propose_extraction],
		max_iterations=MAX_ITERATIONS,
		auto_approve=True,
	)
