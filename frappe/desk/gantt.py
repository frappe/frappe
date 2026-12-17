# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import json
import re
from contextlib import contextmanager

from dateutil import parser

import frappe
from frappe import _
from frappe.client import set_document_value
from frappe.core.doctype.version.version import get_diff
from frappe.locale import get_date_format
from frappe.model import default_fields, table_fields
from frappe.model.document import Document
from frappe.model.meta import Meta
from frappe.model.naming import is_autoincremented
from frappe.permissions import get_role_permissions, requires_owner_constraint
from frappe.translate import get_user_lang
from frappe.utils import (
	add_user_info,
	cast,
	cint,
	create_batch,
	date_diff,
	escape_html,
	get_fullname,
	getdate,
	strip_html,
)
from frappe.utils.html_utils import unescape_html

# before `validate` and `on_update`, where code mostly saves other documents
SAVE_EVENTS = ("before_validate", "after_insert", "before_cancel", "before_update_after_submit")
# with `ignore_validate`, a submitted document runs only these: too late to know what it was before
LATE_SAVE_EVENTS = ("on_cancel", "on_update_after_submit")
RECORD_SAVE = "frappe.desk.gantt.record_save"


@frappe.whitelist(methods=["POST"])
def update_task(args: str | dict, field_map: str | dict):
	"""Updates Doc (called via gantt) based on passed `field_map`"""
	args = frappe._dict(frappe.parse_json(args))
	field_map = frappe._dict(frappe.parse_json(field_map))
	d = frappe.get_doc(args.doctype, args.name)
	d.set(field_map.start, args.start)
	d.set(field_map.end, args.end)
	d.save()


@frappe.whitelist(methods=["POST"])
def save_dates(doctype: str, name: str | int, values: str | dict, date_fields: str | list) -> dict:
	"""Saves `values` and returns `{"doc", "moves": [{name, title, old, new}], "hidden": count the
	user can't read, "others": whether documents that can't be put back changed too}`."""
	frappe.has_permission(doctype, "write", name, throw=True)
	before = frappe.get_doc(doctype, name)
	with record_saves() as saves:
		doc = set_document_value(doctype, name, values)
	fields = [f for f in frappe.parse_json(values) if is_value_field(doctype, f)]
	fields += get_date_fields(doctype, date_fields)
	# a virtual document is saved by its own code
	saves = saves or [(doctype, before.name, before, False)]
	return {"doc": doc, **get_moves(doctype, saves, date_fields, {doc.get("name"): fields})}


@frappe.whitelist(methods=["POST"])
def undo_moves(doctype: str, moves: str | list, date_fields: str | list) -> dict:
	"""Puts back the `moves` of a `save_dates`; throws, putting back nothing, when that is not safe."""
	moves = frappe.parse_json(moves)
	validate_moves(doctype, moves)

	# always in the same order, so that two of these don't wait for each other
	docs = {}
	for move in sorted(moves, key=lambda move: str(move["name"])):
		docs[move["name"]] = get_doc_to_undo(doctype, move["name"])
	changed = [docs[move["name"]] for move in moves if not has_values(docs[move["name"]], move["new"])]
	if changed:
		throw_not_undone(
			_("These were changed after the move:"),
			[_("{0}, by {1}").format(get_doc_label(doc), get_fullname(doc.modified_by)) for doc in changed],
		)

	with record_saves() as saves:
		left = put_back(doctype, moves)
	if left:
		throw_not_undone(_("These can't get their old dates back:"), [get_doc_label(doc) for doc in left])

	fields = {move["name"]: list(move["old"]) for move in moves}
	result = get_moves(doctype, saves, date_fields, fields)
	others = [get_label(**move) for move in result["moves"] if move["name"] not in fields]
	if others:
		throw_not_undone(_("This would also move:"), others)
	if result["hidden"] or result["others"]:
		throw_not_undone(_("This would also change other documents."), [])
	# a date that had not moved, and did now
	for move in moves:
		now = frappe.get_doc(doctype, move["name"])
		kept = {
			f: docs[move["name"]].get(f)
			for f in get_date_fields(doctype, date_fields)
			if f not in move["old"]
		}
		if not has_values(now, kept):
			throw_not_undone(_("These can't get their old dates back:"), [get_doc_label(now)])
		move["now"] = {fieldname: now.get(fieldname) for fieldname in move["old"]}
	return {move["name"]: move["now"] for move in moves}


def validate_moves(doctype: str, moves: list) -> None:
	meta = frappe.get_meta(doctype)
	# comparing a value tells it, so only those that the user can read
	fields = get_readable_fields(meta)
	# the database takes text as a number for a number, so one would find others
	name_types = str | int if meta.is_virtual or is_autoincremented(doctype, meta) else str

	def is_valid(move):
		return (
			isinstance(move, dict)
			and isinstance(move.get("name"), name_types)
			and all(
				isinstance(move.get(key), dict) and fields.issuperset(move[key]) for key in ("old", "new")
			)
			and all(is_value_field(doctype, fieldname) for fieldname in {*move["old"], *move["new"]})
		)

	if meta.istable or not isinstance(moves, list) or not all(is_valid(move) for move in moves):
		throw_not_undone(_("These changes are not valid."), [])
	if len(moves) > MAX_NAMES:
		throw_not_undone(_("At most {0} documents at once").format(MAX_NAMES), [])


@contextmanager
def record_saves():
	"""Yields the saves, in order, as (doctype, name, doc before, recorded too late to trust)."""
	hooks = frappe.get_doc_hooks()
	every = hooks.get("*", {})
	with_record = {event: [*every.get(event, []), RECORD_SAVE] for event in SAVE_EVENTS + LATE_SAVE_EVENTS}
	outer = frappe.flags.gantt_saves
	saves = []
	frappe.flags.gantt_saves = (saves, set())
	# only for this request: these hooks are in frappe.local
	frappe.local.doc_events_hooks = {**hooks, "*": {**every, **with_record}}
	try:
		yield saves
	finally:
		frappe.local.doc_events_hooks = hooks
		frappe.flags.gantt_saves = outer


def record_save(doc: Document, method: str | None = None) -> None:
	is_inserted = method == "after_insert"
	if doc.is_new() and not is_inserted:
		return
	before = None if is_inserted else doc.get_doc_before_save()
	saves, seen = frappe.flags.gantt_saves
	# one save can run more than one of the events; each save loads its own document before it
	key = (doc.doctype, doc.name, id(before))
	if key not in seen:
		seen.add(key)
		saves.append((doc.doctype, doc.name, before, method in LATE_SAVE_EVENTS))


def get_moves(doctype: str, saves: list, date_fields: str | list, fields: dict) -> dict:
	"""What changed in the saved documents; `fields` has those to look at by name, else the dates."""
	result = {"moves": [], "hidden": 0, "others": False}
	before = {}
	for saved_doctype, name, doc, is_late in saves:
		result["others"] |= is_late
		# a document is saved before those it moves: one saved again goes after what moved it
		key = (saved_doctype, name)
		before[key] = before.pop(key) if key in before else doc

	sources = {str(name): doc for (saved_doctype, name), doc in before.items() if saved_doctype == doctype}
	date_fields = get_date_fields(doctype, date_fields)
	readable_fields = get_readable_fields(frappe.get_meta(doctype))
	for (saved_doctype, name), old in before.items():
		if saved_doctype != doctype:
			# such as a comment or a notification when it is new
			if old and not result["others"] and is_changed(old):
				result["others"] = not is_date_copy(old, doctype, sources, date_fields)
			continue
		doc = old and get_doc_if_exists(doctype, name)
		if not doc:
			result["others"] = True
			continue
		changed = [f for f in fields.get(name, date_fields) if not has_values(doc, {f: old.get(f)})]
		if not changed:
			continue
		if any(fieldname in date_fields for fieldname in changed):
			changed += date_fields
		changed = list(dict.fromkeys(changed))
		if not frappe.has_permission(doctype, "read", doc) or not readable_fields.issuperset(changed):
			result["hidden"] += 1
			continue
		result["moves"].append(
			{
				"name": name,
				"title": get_title(doc),
				"old": {fieldname: old.get(fieldname) for fieldname in changed},
				"new": {fieldname: doc.get(fieldname) for fieldname in changed},
			}
		)
	return result


def is_date_copy(old: Document, doctype: str, sources: dict, date_fields: list[str]) -> bool:
	"""Whether an Assignment Rule only gave this assignment the new date of its document.

	It does the same when Undo puts that date back, if the rule and the assignment are as before.
	"""
	if old.doctype != "ToDo" or old.reference_type != doctype or not old.assignment_rule:
		return False
	source = sources.get(str(old.reference_name))
	fieldname = frappe.db.get_value("Assignment Rule", old.assignment_rule, "due_date_based_on")
	todo = get_doc_if_exists(old.doctype, old.name)
	doc = source and get_doc_if_exists(doctype, source.name)
	if not todo or not doc or fieldname not in date_fields:
		return False

	# a rule can leave the date as it is when its document has none
	dates = [old.date, todo.date, source.get(fieldname), doc.get(fieldname)]
	if not all(dates):
		return False
	old_date, new_date, old_source_date, new_source_date = [getdate(date) for date in dates]
	diff = get_diff(old, todo)
	return (
		[change[0] for change in diff.changed] == ["date"]
		and not (diff.added or diff.removed or diff.row_changed)
		and (old_date, new_date) == (old_source_date, new_source_date)
	)


def is_changed(old: Document) -> bool:
	doc = get_doc_if_exists(old.doctype, old.name)
	return not doc or bool(get_diff(old, doc))


def get_doc_if_exists(doctype: str, name: str | int, for_update: bool = False) -> Document | None:
	try:
		return frappe.get_doc(doctype, name, for_update=for_update)
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		return None


def get_doc_to_undo(doctype: str, name: str | int) -> Document:
	doc = get_doc_if_exists(doctype, name, for_update=True)
	# the same reason, so that it doesn't tell whether one exists
	if not doc or not all(frappe.has_permission(doctype, ptype, doc) for ptype in ("read", "write")):
		throw_not_undone(_("These were deleted, or you can't change them:"), [str(name)])
	return doc


def put_back(doctype: str, moves: list) -> list[Document]:
	"""Saves the old values, and returns the documents that did not get them."""
	left = moves
	for _round in moves:
		names = [move["name"] for move in left]
		for move in left:
			doc = frappe.get_doc(doctype, move["name"], for_update=True)
			doc.update(move["old"])
			doc.save()
		# saving one can move one that was put back before it
		left = [move for move in moves if not has_values(get_latest(doctype, move), move["old"])]
		if not left or [move["name"] for move in left] == names:
			break
	return [get_latest(doctype, move) for move in left]


def get_latest(doctype: str, move: dict) -> Document:
	return frappe.get_doc(doctype, move["name"], for_update=True)


def has_values(doc: Document, values: dict) -> bool:
	def as_stored(fieldname, value):
		fieldtype = doc.meta.get_field(fieldname).fieldtype
		if not value and fieldtype in ("Date", "Datetime", "Time"):
			return None
		return cast(fieldtype, value)

	return all(
		as_stored(fieldname, doc.get(fieldname)) == as_stored(fieldname, value)
		for fieldname, value in values.items()
	)


def throw_not_undone(reason: str, labels: list[str]) -> None:
	rows = "".join(f"<li>{escape_html(label)}</li>" for label in labels)
	message = f"{reason}<ul>{rows}</ul>" if rows else reason
	frappe.throw(message, title=_("Nothing was undone"))


@frappe.whitelist()
def get_titles(doctype: str, names: str | list) -> dict[str, str]:
	"""The titles of the documents among `names` that the user may read, by name."""
	names = parse_list(names, of=str)[:MAX_NAMES]
	if not frappe.db.exists("DocType", doctype) or not frappe.has_permission(doctype, "read"):
		return {}
	fieldname = frappe.get_meta(doctype).get_title_field()
	if fieldname == "name" or fieldname not in get_readable_fields(frappe.get_meta(doctype)):
		return {}
	rows = get_readable_rows(doctype, names, ["name", fieldname])
	return {str(row.name): get_title(frappe.get_doc({"doctype": doctype, **row})) for row in rows}


def get_title(doc: Document) -> str:
	fieldname = doc.meta.get_title_field()
	title = doc.get(fieldname) if fieldname in get_readable_fields(doc.meta) else None
	if title and doc.meta.get_field(fieldname).fieldtype in ("Text Editor", "HTML Editor"):
		# a space where a paragraph or a line ends
		title = re.sub(r"</(?:p|div|li|h\d)>|<br[^>]*>", r" \g<0>", title, flags=re.IGNORECASE)
		title = " ".join(unescape_html(strip_html(title)).split())
	return str(title or doc.name)


def get_doc_label(doc: Document) -> str:
	return get_label(doc.name, get_title(doc))


def get_label(name: str | int, title: str, **_kwargs) -> str:
	return title if title == str(name) else f"{title} ({name})"


def is_value_field(doctype: str, fieldname: str) -> bool:
	df = frappe.get_meta(doctype).get_field(fieldname)
	return bool(df) and fieldname not in default_fields and df.fieldtype not in table_fields


def get_date_fields(doctype: str, fields: str | list) -> list[str]:
	meta = frappe.get_meta(doctype)
	return [
		fieldname
		for fieldname in frappe.parse_json(fields)
		if (df := meta.get_field(fieldname)) and df.fieldtype in ("Date", "Datetime")
	]


def get_readable_fields(meta: Meta) -> set[str]:
	masked_fields = {df.fieldname for df in meta.get_masked_fields()}
	return set(meta.get_permitted_fieldnames()) - masked_fields


def get_readable_rows(doctype: str, names: list, fields: list[str]) -> list[dict]:
	rows = frappe.get_list(doctype, filters={"name": ["in", names]}, fields=fields, limit_page_length=0)
	# the list also has documents this user may select but not read
	permissions = get_role_permissions(frappe.get_meta(doctype))
	reads_own = "read" in (permissions.get("if_owner") or {})
	if not permissions.get("read") or (reads_own and not requires_owner_constraint(permissions)):
		rows = [row for row in rows if frappe.has_permission(doctype, "read", row.name)]
	return rows


# for one request; the Gantt sends as many as it needs
MAX_NAMES = 2500
MAX_CALENDAR_DAYS = 800


@frappe.whitelist()
def get_date_changes(doctype: str, names: str | list, fields: str | list, since: str, limit: int = 0) -> dict:
	"""Date changes of the readable `names` since `since`, from the Version log, oldest first.
	`limit` keeps only that many of the latest saves, so use it with one document."""
	frappe.has_permission(doctype, "read", throw=True)
	result = {"changes": {}, "added": [], "user_info": {}}
	meta = frappe.get_meta(doctype)
	if not meta.track_changes:
		return result

	since = get_valid_datetime(since)
	readable_fields = get_readable_fields(meta)
	fieldtypes = {
		fieldname: df.fieldtype
		for fieldname in parse_list(fields, of=str)
		if fieldname in readable_fields
		and (df := meta.get_field(fieldname))
		and df.fieldtype in ("Date", "Datetime")
	}
	names = parse_list(names, of=str | int)
	if len(names) > MAX_NAMES:
		frappe.throw(_("At most {0} documents at once").format(MAX_NAMES), title=_("Too many documents"))
	if not fieldtypes or not names:
		return result

	rows = get_readable_rows(doctype, names, ["name", "creation"])
	result["added"] = [row.name for row in rows if row.creation >= since]

	# Version keeps the names of numbered documents as text
	for docnames in create_batch([str(row.name) for row in rows], 500):
		filters = {"ref_doctype": doctype, "docname": ["in", docnames], "creation": [">=", since]}
		saves = get_latest_saves(filters, fieldtypes, cint(limit))
		for docname, changes in reversed(saves):
			result["changes"].setdefault(docname, []).extend(changes)

	users = {change["by"] for changes in result["changes"].values() for change in changes}
	add_user_info(users, result["user_info"])
	return result


def get_valid_datetime(value):
	try:
		value = frappe.utils.get_datetime(value)
	except (ValueError, OverflowError):
		value = None
	if not value:
		frappe.throw(_("This is not a valid date."), title=_("Not valid"))
	return value


def parse_list(
	value: str | list | dict | None, of: type | None = None, allow_dict: bool = False
) -> list | dict:
	"""A list sent as JSON, of `of` when given; anything else is refused with a clear message."""
	try:
		value = frappe.parse_json(value) if value else []
	except ValueError:
		value = None
	is_list = isinstance(value, list) and (not of or all(isinstance(item, of) for item in value))
	if not is_list and not (allow_dict and isinstance(value, dict)):
		frappe.throw(_("The request is not valid."), title=_("Not valid"))
	return value


def get_latest_saves(filters, fieldtypes, limit):
	"""The name and date changes of each save with any, latest first."""
	saves = []
	start = 0
	while True:
		versions = frappe.get_all(
			"Version",
			filters=filters,
			# child table rows can have the same fieldnames, so some of these have no date changes
			or_filters=[["data", "like", f'%"{fieldname}"%'] for fieldname in fieldtypes],
			fields=["docname", "owner", "creation", "data"],
			order_by="creation desc, name desc",
			limit_start=start,
			limit_page_length=limit,
		)
		for version in versions:
			if changes := get_logged_dates(version, fieldtypes):
				saves.append((version.docname, changes))
		if not limit:
			return saves
		if len(saves) >= limit or len(versions) < limit:
			return saves[:limit]
		start += limit


def get_logged_dates(version, fieldtypes):
	"""The changes to `fieldtypes` (a map of fieldname to fieldtype) that can be read."""
	try:
		data = json.loads(version.data or "{}")
	except ValueError:
		return []

	logged = data.get("changed") if isinstance(data, dict) else None
	day_first = get_date_format(get_user_lang(version.owner)).lower().startswith("dd")
	changes = []
	for change in logged if isinstance(logged, list) else []:
		if not isinstance(change, list) or len(change) != 3 or not isinstance(change[0], str):
			continue
		if change[0] not in fieldtypes:
			continue
		fieldname, old, new = change
		try:
			old, new = (parse_logged_date(value, fieldtypes[fieldname], day_first) for value in (old, new))
		except (ValueError, OverflowError):
			continue
		changes.append(
			{"on": version.creation, "by": version.owner, "field": fieldname, "old": old, "new": new}
		)
	return changes


def parse_logged_date(value, fieldtype, day_first):
	"""The log keeps a date as it was formatted for whoever saved it: `day_first` is from their format."""
	if not value:
		return None
	value = str(value)
	year_first = re.match(r"\d{4}\D", value)
	parsed = parser.parse(value, dayfirst=day_first and not year_first)
	return str(parsed if fieldtype == "Datetime" else parsed.date())


@frappe.whitelist()
def get_calendar(
	doctype: str,
	from_date: str,
	to_date: str,
	users: str | list | None = None,
	filters: str | list | None = None,
	names: str | list | None = None,
) -> dict | None:
	"""Holidays and busy days for the Gantt view, from the apps that know them; None when none does.

	Each method in the `gantt_calendar` hook gets `doctype`, `from_date`, `to_date`, `users` and the
	list's `filters` (to tell, say, which company's holidays apply), and returns
	`{"holidays": {date: {"label", "weekly_off"}}, "covered": [{from, to}], "busy": {user: [{from, to, label}]}}`,
	and may add `"off": {name: [{from, to, label}]}`: the days off of the rows in `names`, when they
	differ from row to row (each employee's own holiday list); `label` is for leave. `off` is left out (or None) only when
	the rows of this DocType never have days off of their own: the Gantt then stops sending `names`.
	`covered` are the dates `holidays` is complete for; left out, all dates asked for if there are any.
	On other dates the Gantt takes Saturday and Sunday as off. Dates are `YYYY-MM-DD`, and ranges
	include both ends. Each method checks itself what the user may see, and takes `**kwargs`: more
	arguments can come later. `filters` can be in any format a list's filters take.
	"""
	frappe.has_permission(doctype, "read", throw=True)
	methods = frappe.get_hooks("gantt_calendar")
	if not methods:
		return None

	from_date, to_date = getdate(from_date), getdate(to_date)
	if date_diff(to_date, from_date) > MAX_CALENDAR_DAYS:
		frappe.throw(_("At most {0} days at once").format(MAX_CALENDAR_DAYS), title=_("Too many days"))
	users = parse_list(users, of=str)
	filters = parse_list(filters, allow_dict=True)
	names = parse_list(names, of=str)[:MAX_NAMES]
	calendar = {"holidays": {}, "covered": [], "busy": {}, "user_info": {}}
	for method in methods:
		part = frappe.get_attr(method)(
			doctype=doctype,
			from_date=from_date,
			to_date=to_date,
			users=users,
			filters=filters,
			names=names,
		)
		if not part:
			continue
		holidays = part.get("holidays") or {}
		calendar["holidays"].update(holidays)
		asked = [{"from": str(from_date), "to": str(to_date)}]
		calendar["covered"].extend(part.get("covered", asked if holidays else []))
		for user, ranges in (part.get("busy") or {}).items():
			calendar["busy"].setdefault(user, []).extend(ranges)
		if part.get("off") is not None:
			off = calendar.setdefault("off", {})
			for name, ranges in part["off"].items():
				off.setdefault(name, []).extend(ranges)
	add_user_info(set(calendar["busy"]), calendar["user_info"])
	return calendar
