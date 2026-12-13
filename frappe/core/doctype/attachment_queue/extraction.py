# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

"""Read a queued file with Flow, so the document written from it starts filled in.

Flow's harness has no structured output, so the values come back through the
`propose_extraction` tool rather than as a parsed reply. The tool is the contract
boundary: the model names fields and values, and this module decides which of them
the target DocType can actually hold.
"""

from __future__ import annotations

import json
import re
from typing import Any

import frappe
from frappe import _
from frappe.core.doctype.attachment_queue.attachment_queue import queued_file
from frappe.flow import Agent, ToolContext, tool
from frappe.flow.lib.agent import with_app_prefix
from frappe.model import table_fields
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
	"The message names the DocType being filled in and lists every field you may report, with "
	"its fieldtype and options. Report a field only when the document states it. A field you "
	"are unsure about is left out: a blank field costs the user one entry, a wrong one costs "
	"them a correction they may not notice.\n\n"
	"Never compute a value the document does not state, and never carry a value over from "
	"another field because it looks similar.\n\n"
	"Call propose_extraction exactly once, then stop. Do not reply with the values as text."
)

# Fieldtypes a document can state a value for. Layout fields and child tables hold no
# scalar value; attachments, dynamic links and colors are not something a page states.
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
# The innermost "message" of a provider's own error payload, wrapped in whatever the
# layers above it added. Matched as a JSON string so escapes survive.
SERVICE_MESSAGE = re.compile(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)"')
MAX_ERROR = 500

TABLE_FIELDTYPES = frozenset(table_fields)
NUMERIC_FIELDTYPES = frozenset({"Currency", "Float", "Percent", "Int"})
NUMBER = re.compile(r"[-+]?(\d+\.?\d*|\.\d+)")
CHECK_WORDS = {"1": 1, "true": 1, "yes": 1, "y": 1, "0": 0, "false": 0, "no": 0, "n": 0}


def start(entry: str) -> None:
	"""Start reading the entry's file with Flow, and record the run so the on_complete callback can find it."""
	doc = frappe.get_doc(QUEUE_DOCTYPE, entry)

	# Flow only sends files the session owner uploaded, and a coworker may have queued this read.
	frappe.set_user(doc.owner)  # nosemgrep: frappe-setuser
	try:
		# the agent carries its own approval mode, so the session takes it from there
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
	"""Read the entry's file in the background, once the request that queued it has committed.
	A read already queued or running for the entry is not queued again."""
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
	"""Whether the entry's file is waiting for a worker, or Flow is still reading it."""
	if is_job_enqueued(extraction_job_id(doc.name)):
		return True
	return bool(doc.extraction_run) and (
		frappe.db.get_value("Flow Run", doc.extraction_run, "status") in READING_RUN_STATUSES
	)


@frappe.whitelist()
def read_now(entry: str) -> str:
	"""Read the entry's file now, and return the status to wait on: "Started" or "Completed".

	Two entries arrive here. One was never offered to Flow, because it was uploaded before
	its DocType asked for extraction. The other was read and failed, usually for a reason
	outside the file: no credit on the provider, an unreachable flow server, a model that
	has since been corrected. An entry already read, or being read, is left alone.

	Returns an empty string when the DocType does not ask for extraction, so the review
	knows there is nothing to wait for.
	"""
	doc = frappe.get_doc(QUEUE_DOCTYPE, entry)
	frappe.has_permission(doc.document_type, "create", throw=True)

	if not frappe.get_meta(doc.document_type).get("enable_flow_extraction"):
		return ""
	if doc.extracted_values:
		return "Completed"
	if is_being_read(doc):
		return "Started"

	# the last read's outcome goes too, so the review never mixes it with this read's
	doc.db_set({"extraction_error": None, "extraction_run": None}, update_modified=False)
	enqueue_extraction(doc.name)
	return "Started"


def build_prompt(doc) -> str:
	"""The one message the agent gets: what is being filled in, and the fields it may fill."""
	fields = field_schema(doc.document_type)
	if not fields:
		frappe.throw(
			_("{0} has no fields that can be read out of a file.").format(_(doc.document_type)),
			title=_("Nothing to Extract"),
		)

	return "\n\n".join(
		[
			_("Read the attached file and report the values it states for a new {0}.").format(
				_(doc.document_type)
			),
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
	"""The DocFields of `doctype` a file can state a value for. Child tables are read one level
	deep, since a form edits the rows of a table but not tables inside them."""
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
	"""Report the field values the attached file states, keyed by fieldname. A Table field
	takes a list of rows, each keyed by the fieldnames of its rows.

	Values the target DocType cannot hold — an unknown fieldname, a Select option that does
	not exist, a Link to a missing record, an unparseable date — are left out. Returns the
	fieldnames that were kept.
	"""
	doc = frappe.get_doc(QUEUE_DOCTYPE, entry_of_session(ctx.session_id))
	frappe.has_permission(doc.document_type, "create", throw=True)

	kept = coerce_values(doc.document_type, values)
	doc.db_set("extracted_values", json.dumps(kept, default=str), update_modified=False)
	return {"kept": sorted(kept)}


def entry_of_session(session: str) -> str:
	"""The entry the session was started for. Read from the run rather than from an argument,
	so the model cannot report values against another entry."""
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
	"""The `values` `doctype` can hold, coerced to its field types. A blank value, or one the
	field cannot hold, is left out."""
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
	"""The rows of table `df`, each with the values its child DocType can hold. A row holding
	none of them is left out, and so is a table with no rows left."""
	if not isinstance(value, list):
		return None
	rows = [coerce_values(df.options, row) for row in value if isinstance(row, dict)]
	return [row for row in rows if row] or None


def coerce(df, value: Any) -> Any:
	"""`value` as `df` can hold it, or None when it cannot hold it at all.

	The model is an untrusted client here: anything it sends that the field would reject is
	turned away, so the form is never filled with a value that blocks saving it.
	"""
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
	"""The record `value` names, by its name or else by its title. A file states what a record
	is called rather than its ID, so a title held by exactly one record is matched to it."""
	if frappe.db.exists(doctype, value):
		return value

	title_field = frappe.get_meta(doctype).title_field
	if not title_field or title_field == "name":
		return None

	# get_list instaed of get_all because get_list performs permission check whereas get_all does not
	names = frappe.get_list(doctype, filters={title_field: value}, pluck="name", limit=2)
	return names[0] if len(names) == 1 else None


def parse_number(fieldtype: str, value: Any) -> float | int | None:
	"""`value` as a number the field can hold, or None when it is not one.

	A non-numeric string is turned away rather than read as zero: a zero the file never
	stated reads as a real amount on the form.
	"""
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
	return getdate(value, parse_day_first=get_user_date_format().startswith("dd"))


MOMENT_PARSERS = {"Date": read_date, "Datetime": get_datetime, "Time": get_time}


def parse_moment(fieldtype: str, value: Any) -> str | None:
	"""A date, datetime or time the field can hold, or None when the value is not one.

	The parsers throw on an unparseable string, and the string came from the model.
	"""
	try:
		parsed = MOMENT_PARSERS[fieldtype](value)
	except Exception:
		return None
	return cstr(parsed) if parsed is not None else None


def extraction_complete(run) -> None:
	"""Flow Run on_complete: the entry is done being read, one way or the other."""
	if run.reference_doctype != QUEUE_DOCTYPE or not run.reference_name:
		return

	doc = frappe.get_doc(QUEUE_DOCTYPE, run.reference_name)
	if run.status == "Completed" and doc.extracted_values:
		doc.notify_update()
	else:
		fail(doc, run.error or _("Flow did not report any field values for this file."))


def fail(doc, error: str) -> None:
	"""Record why the file could not be read. Values a failed run reported before failing are
	dropped, so the form is never filled from a read that did not finish."""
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

	match = SERVICE_MESSAGE.search(text)
	if match:
		try:
			return json.loads(f'"{match.group(1)}"')[:MAX_ERROR]
		except ValueError:
			pass
	return text.split("\n", 1)[0][:MAX_ERROR]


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
	"""flow_agents hook: the extraction agent, once the site has a model to run it on. Its model
	is set once; switching it afterwards is the site's choice, the same as for the Assistant."""
	model = frappe.db.get_value("Flow Model", {"enabled": 1}, "name")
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
