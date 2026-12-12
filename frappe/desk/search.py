# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import functools
import json
import math
from collections.abc import Callable
from typing import Any, NotRequired, TypedDict

import frappe

# Backward compatbility
from frappe import _, bold, is_whitelisted
from frappe.app_state import get_disabled_modules
from frappe.database.schema import SPECIAL_CHAR_PATTERN
from frappe.handler import is_valid_http_method
from frappe.model import get_permitted_fields
from frappe.model.qb_query import get_order_by
from frappe.permissions import has_permission
from frappe.utils import cint, cstr, escape_html, sbool, unique
from frappe.utils.caching import http_cache
from frappe.utils.data import make_filter_tuple

PAGE_LENGTH_FOR_LINK_VALIDATION = 25_000
SEARCH_MIN_BATCH_SIZE = 100
SEARCH_MAX_BATCH_SIZE = 5000


def sanitize_searchfield(searchfield: str):
	if not searchfield:
		return

	if SPECIAL_CHAR_PATTERN.search(searchfield):
		frappe.throw(_("Invalid Search Field {0}").format(searchfield), frappe.DataError)


def validate_and_sanitize_search_inputs(fn):
	@functools.wraps(fn)
	def wrapper(*args, **kwargs):
		kwargs.update(dict(zip(fn.__code__.co_varnames, args, strict=False)))

		if "searchfield" in kwargs:
			sanitize_searchfield(kwargs["searchfield"])

		if "start" in kwargs:
			kwargs["start"] = cint(kwargs["start"])

		if "page_len" in kwargs:
			kwargs["page_len"] = cint(kwargs["page_len"])

		if "doctype" in kwargs and kwargs["doctype"] and not frappe.db.exists("DocType", kwargs["doctype"]):
			return []

		return fn(**kwargs)

	return wrapper


class LinkSearchResults(TypedDict):
	value: str
	description: str
	label: NotRequired[str]
	image: NotRequired[str]


# this is called by the Link Field
@frappe.whitelist(methods=["GET", "POST"])
@http_cache(max_age=60, stale_while_revalidate=5 * 60)
def search_link(
	doctype: str,
	txt: str,
	query: str | None = None,
	filters: str | dict | list | None = None,
	page_length: int = 10,
	searchfield: str | None = None,
	reference_doctype: str | None = None,
	ignore_user_permissions: bool = False,
	*,
	link_fieldname: str | None = None,
	start: int = 0,
	include_image: bool = False,
	keep_order: bool = False,
) -> list[LinkSearchResults]:
	"""Rows for a Link field's dropdown, one page from `start`."""
	results = search_widget(
		doctype,
		txt.strip(),
		query,
		searchfield=searchfield,
		start=cint(start),
		page_length=page_length,
		filters=filters,
		reference_doctype=reference_doctype,
		ignore_user_permissions=ignore_user_permissions,
		link_fieldname=link_fieldname,
		keep_order=sbool(keep_order),
	)
	rows = build_for_autosuggest(results, doctype=doctype)
	if sbool(include_image):
		add_images(rows, doctype)
	return rows


def get_image_field(doctype: str) -> str | None:
	"""The DocType's image_field, if it is a real column this user may read."""
	# select-only access covers the search fields, not the image
	if frappe.only_has_select_perm(doctype) or not frappe.has_permission(doctype, "read"):
		return None
	meta = frappe.get_meta(doctype)
	if not meta.image_field:
		return None
	df = meta.get_field(meta.image_field)
	if not df or getattr(df, "is_virtual", False):
		return None
	# don't return an image field the user can't read
	if df.permlevel and df.permlevel not in meta.get_permlevel_access("read"):
		return None
	return meta.image_field


def add_images(rows: list[LinkSearchResults], doctype: str) -> None:
	"""Set `image` on each row via a by-name lookup, so custom queries work too."""
	image_field = get_image_field(doctype)
	if not image_field or not rows:
		return
	# a Link field may list records outside the user's permissions; their images stay hidden
	images = dict(
		frappe.get_list(
			doctype,
			filters={"name": ["in", [r["value"] for r in rows]]},
			fields=["name", image_field],
			as_list=True,
		)
	)
	for row in rows:
		image = images.get(row["value"])
		if image:
			row["image"] = image


def make_dict_from_filter_list(filters: list) -> dict:
	"""Reverse of `make_filter_tuple`: convert
	[[doctype, fieldname, operator, value], ..] back to {fieldname: value} for equality
	filters and {fieldname: [operator, value]} otherwise.
	"""
	_filters = {}
	for f in filters:
		fieldname, operator, value = f[1], f[2], f[3]
		_filters[fieldname] = value if operator == "=" else [operator, value]
	return _filters


# this is called by the search box
@frappe.whitelist(methods=["GET", "POST"])
def search_widget(
	doctype: str,
	txt: str,
	query: str | None = None,
	searchfield: str | None = None,
	start: int = 0,
	page_length: int = 10,
	filters: str | None | dict | list = None,
	filter_fields: str | list | None = None,
	as_dict: bool = False,
	reference_doctype: str | None = None,
	ignore_user_permissions: bool = False,
	*,
	link_fieldname: str | None = None,
	for_link_validation: bool = False,
	# this param has been added temporarily for compatibility - may be removed later
	query_filters_as_dict: bool = False,
	# skip the relevance re-sort so paged results keep one order
	keep_order: bool = False,
):
	if ignore_user_permissions:
		if reference_doctype and link_fieldname:
			ignore_user_permissions = validate_ignore_user_permissions(
				reference_doctype, link_fieldname, doctype
			)
		else:
			frappe.logger().error(
				"setting ignore_user_permissions=True requires reference_doctype and link_fieldname to be set. Ignoring flag."
			)
			ignore_user_permissions = False

	if ignore_user_permissions:
		# past user permissions, return only what a link dropdown shows
		searchfield, filter_fields = None, None

	start = cint(start)
	page_length = cint(page_length)

	# get_link_options() sends 0 to mean "no limit", but `LIMIT 0` and values[0:0] below mean nothing
	if page_length <= 0:
		page_length = PAGE_LENGTH_FOR_LINK_VALIDATION

	if isinstance(filters, str):
		filters = json.loads(filters)

	if searchfield:
		sanitize_searchfield(searchfield)

	if not searchfield:
		searchfield = "name"

	standard_queries = frappe.get_hooks().standard_queries or {}

	if not query and doctype in standard_queries:
		query = standard_queries[doctype][-1]

	if filters is None:
		filters = {}

	if query:  # Query = custom search query i.e. python function
		query = frappe.override_whitelisted_method(query)
		meta = frappe.get_meta(doctype)
		# For translated doctypes, pass empty txt, no offset and a large page_length so the custom
		# query returns all records without SQL-level text filtering or paging; Python-level
		# filtering against translated values and paging are applied below.
		query_txt = "" if meta.translated_doctype else txt
		query_start = 0 if meta.translated_doctype else start
		query_page_length = PAGE_LENGTH_FOR_LINK_VALIDATION if meta.translated_doctype else page_length

		if sbool(query_filters_as_dict) and isinstance(filters, list):
			filters = make_dict_from_filter_list(filters)

		if ignore_user_permissions:
			frappe.flags.ignore_user_permissions_for_doctype = doctype

		try:
			query_fn = frappe.get_attr(query)
			is_whitelisted(query_fn)
			is_valid_http_method(query_fn)
			# guarded by is_whitelisted above
			# nosemgrep: frappe-semgrep-rules.rules.security.frappe-codeinjection-eval
			values = frappe.call(
				query,
				doctype,
				query_txt,
				searchfield,
				query_start,
				query_page_length,
				filters,
				as_dict=as_dict,
				reference_doctype=reference_doctype,
				ignore_user_permissions=ignore_user_permissions,
				link_fieldname=link_fieldname,
			)
		except (frappe.PermissionError, frappe.AppNotInstalledError, ImportError):
			if frappe.local.conf.developer_mode:
				raise
			else:
				frappe.respond_as_web_page(
					title="Invalid Method",
					html="Method not found",
					indicator_color="red",
					http_status_code=404,
				)
				return []
		finally:
			frappe.flags.ignore_user_permissions_for_doctype = None

		if meta.translated_doctype and not for_link_validation:
			# like other custom queries, keep the query's order
			values = filter_translated(values, txt, lambda row: [row.name if as_dict else row[0]])
			values = values[start : start + page_length]

		return values

	meta = frappe.get_meta(doctype)

	include_disabled = False
	if isinstance(filters, dict):
		if "include_disabled" in filters:
			if filters["include_disabled"] == 1:
				include_disabled = True
			filters.pop("include_disabled")

		filters = [make_filter_tuple(doctype, key, value) for key, value in filters.items()]

	if for_link_validation:
		filters.append([doctype, "name", "=", txt])

	match_fields = []
	if txt:
		field_types = {
			"Autocomplete",
			"Data",
			"Text",
			"Small Text",
			"Long Text",
			"Link",
			"Select",
			"Read Only",
			"Text Editor",
		}
		search_fields = ["name"]
		if meta.title_field:
			is_virtual_field = getattr(meta.get_field(meta.title_field), "is_virtual", False)
			if not is_virtual_field:
				search_fields.append(meta.title_field)

		if meta.search_fields:
			search_fields.extend(meta.get_search_fields())

		for f in search_fields:
			fmeta = meta.get_field(f.strip())
			if f == "name" or (fmeta and fmeta.fieldtype in field_types):
				match_fields.append(f.strip())

	or_filters = [] if meta.translated_doctype else [[doctype, f, "like", f"%{txt}%"] for f in match_fields]

	if not include_disabled:
		if meta.get("fields", {"fieldname": "enabled", "fieldtype": "Check"}):
			filters.append([doctype, "enabled", "=", 1])
		if meta.get("fields", {"fieldname": "disabled", "fieldtype": "Check"}):
			filters.append([doctype, "disabled", "!=", 1])

	# format a list of fields combining search fields and filter fields
	fields = get_std_fields_list(meta, searchfield or "name")
	if filter_fields:
		fields = list(set(fields + frappe.parse_json(filter_fields)))
	formatted_fields = [f.strip() for f in fields]

	# Insert title field query after name
	if meta.show_title_field_in_link and meta.title_field:
		formatted_fields.insert(1, f"{meta.title_field} as label")

	order_by_based_on_meta = get_order_by(doctype, meta)
	# `idx` is number of times a document is referred, check link_count.py
	# sort by `name` last so pages don't repeat or skip rows
	order_by = f"idx desc, {order_by_based_on_meta}, `tab{doctype}`.`name` asc"

	# With an empty `txt`, LOCATE always returns 1, so `_relevance` is the same constant for
	# every row. The sort key then changes no ordering, but is still evaluated per row and
	# still forces a filesort. Skip it: link fields search with an empty `txt` on every focus.
	add_relevance = bool(txt) and not for_link_validation and not meta.translated_doctype

	if add_relevance:
		_txt = frappe.db.escape((txt or "").replace("%", "").replace("@", ""))
		# locate returns 0 if string is not found, convert 0 to null and then sort null to end in order by
		_relevance_expr = {"DIV": [1, {"NULLIF": [{"LOCATE": [_txt, "name"]}, 0]}]}

		# For MariaDB, wrap in IFNULL for sorting to push nulls to end
		_relevance = {"IFNULL": [_relevance_expr, -9999], "as": "_relevance"}
		formatted_fields.append(_relevance)
		order_by = f"_relevance desc, {order_by}"

	# DocType searches run with ignore_permissions, so exclude disabled apps explicitly
	if doctype == "DocType" and (disabled_modules := get_disabled_modules()):
		if isinstance(filters, dict):
			filters["module"] = ["not in", list(disabled_modules)]
		elif isinstance(filters, list):
			filters.append(["module", "not in", list(disabled_modules)])

	list_args = {
		"doctype": doctype,
		"filters": filters,
		"fields": formatted_fields,
		"or_filters": or_filters,
		"order_by": order_by,
		"ignore_permissions": doctype == "DocType",
		"ignore_user_permissions": ignore_user_permissions,
		"reference_doctype": reference_doctype,
		"as_list": not (as_dict or meta.translated_doctype),
		"strict": False,
	}

	if meta.translated_doctype:
		# translated doctypes are matched and paged in Python below, so the whole set is fetched
		values = frappe.get_list(**list_args)
	else:
		values = get_search_page(list_args, start, page_length)

	if meta.translated_doctype and not for_link_validation:
		values = filter_translated(values, txt, lambda row: [row.get(field) for field in match_fields])
		values = sorted(values, key=lambda row: get_translated_relevance(row.name, txt))
		values = values[start : start + page_length]

	if meta.translated_doctype and not as_dict:
		values = [tuple(row.values()) for row in values]

	if not for_link_validation:
		# Sorting the values array so that relevant results always come first
		# This will first bring elements on top in which query is a prefix of element
		# Then it will bring the rest of the elements and sort them in lexicographical order
		if txt and not keep_order:
			values = sorted(values, key=lambda x: relevance_sorter(x, txt, as_dict))

		# remove _relevance from results
		if add_relevance:
			if as_dict:
				for r in values:
					r.pop("_relevance", None)
			else:
				values = [r[:-1] for r in values]

	return values


def get_search_page(list_args: dict, start: int, page_length: int) -> list:
	"""Return one page of search results.

	Checking child table User Permissions in SQL runs a subquery for every row the search sorts.
	So fetch growing batches without that check and keep the permitted rows. A larger batch costs
	little more, as the sort dominates. Run the full query if batches up to the maximum size do not fill the page.
	"""
	if not checks_child_user_permissions(list_args):
		return frappe.get_list(**list_args, offset=start, limit=page_length)

	wanted = start + page_length
	rows, offset, batch_size = [], 0, max(4 * wanted, SEARCH_MIN_BATCH_SIZE)
	while batch_size <= SEARCH_MAX_BATCH_SIZE:
		batch = frappe.get_list(
			**list_args, offset=offset, limit=batch_size, ignore_child_user_permissions=True
		)
		rows += get_permitted_rows(list_args, batch)
		if len(rows) >= wanted or len(batch) < batch_size:
			return rows[start:wanted]

		offset += batch_size
		batch_size *= 4

	return frappe.get_list(**list_args, offset=start, limit=page_length)


def checks_child_user_permissions(list_args: dict) -> bool:
	return (
		not list_args["ignore_permissions"]
		and not list_args["ignore_user_permissions"]
		and bool(frappe.get_meta(list_args["doctype"]).get_table_fields())
		and bool(frappe.permissions.get_user_permissions(frappe.session.user))
	)


def get_permitted_rows(list_args: dict, rows: list) -> list:
	"""Return the rows the user may see, applying every permission rule in one query."""
	if not rows:
		return []

	name_index = list_args["fields"].index("name")
	names = [row[name_index] if list_args["as_list"] else row.name for row in rows]
	permitted = set(
		frappe.get_list(
			list_args["doctype"],
			filters={"name": ["in", names]},
			pluck="name",
			ignore_user_permissions=list_args["ignore_user_permissions"],
			reference_doctype=list_args["reference_doctype"],
		)
	)
	return [row for row, name in zip(rows, names, strict=True) if name in permitted]


def validate_ignore_user_permissions(form_doctype: str, link_fieldname: str, link_doctype: str) -> bool:
	"""Return whether the search may ignore user permissions; throw if the field does not allow it."""

	def _throw(message):
		frappe.throw(message, title=_('Error validating "Ignore User Permissions"'))

	def can_search(*fields):
		# a read-only or hidden field has no search box, so only a crafted request names it
		return not any(field.read_only or field.hidden for field in fields)

	if not can_fill_form(form_doctype):
		return False

	meta = frappe.get_meta(form_doctype)
	matched_child_field = None
	locked_child_field = False
	for table_field in meta.get_table_fields():
		if not frappe.db.exists("DocType", table_field.options):
			continue

		child_field = frappe.get_meta(table_field.options).get_field(link_fieldname)
		if not child_field or child_field.fieldtype not in ("Link", "Dynamic Link"):
			continue

		if child_field.fieldtype == "Link" and child_field.options != link_doctype:
			continue

		if child_field.ignore_user_permissions:
			if can_search(table_field, child_field):
				return True
			# keep looking, a parent field of the same name may still allow it
			locked_child_field = True
			continue

		matched_child_field = child_field

	link_field = meta.get_field(link_fieldname)
	if link_field and link_field.fieldtype not in ("Link", "Dynamic Link", "Table MultiSelect"):
		link_field = None  # e.g. a Float named "value", which bulk edit's field name collides with
	field_doctype = form_doctype

	if locked_child_field and not (link_field and link_field.ignore_user_permissions):
		return False

	if not link_field and matched_child_field:
		link_field = matched_child_field
		field_doctype = matched_child_field.parent

	if not link_field:
		# bulk edit names its value field "value" instead of the field being set
		if any(
			field.fieldtype == "Link"
			and field.options == link_doctype
			and field.ignore_user_permissions
			and can_search(field)
			for field in meta.fields
		):
			return True

		_throw(
			_("Field <code>{0}</code> not found in {1}").format(
				escape_html(link_fieldname), bold(_(form_doctype))
			)
		)

	if not can_search(link_field):
		return False

	ignore_user_permissions = link_field.ignore_user_permissions
	found_doctype = None

	if link_field.fieldtype == "Table MultiSelect":
		child_meta = frappe.get_meta(link_field.options)
		child_link_field = next((field for field in child_meta.fields if field.fieldtype == "Link"), None)
		if not child_link_field:
			_throw(
				_(
					"Table MultiSelect requires a table with at least one Link field, but none was found in {0}"
				).format(bold(_(link_field.options)))
			)

		found_doctype = child_link_field.options
		if not ignore_user_permissions:
			# ignore user permissions should be set in parent table field
			# or in child table link field
			ignore_user_permissions = child_link_field.ignore_user_permissions

	if not ignore_user_permissions:
		_throw(
			_("The field {0} in {1} does not allow ignoring user permissions").format(
				bold(_(link_field.label or link_fieldname, context=field_doctype)), bold(_(field_doctype))
			)
		)

	if link_field.fieldtype == "Dynamic Link":
		return True  # skip doctype check for Dynamic Link fields

	if link_field.fieldtype == "Link":
		found_doctype = link_field.options

	if found_doctype != link_doctype:
		_throw(
			_("The field {0} in {1} links to {2} and not {3}").format(
				bold(_(link_field.label or link_fieldname, context=field_doctype)),
				bold(_(field_doctype)),
				bold(_(found_doctype)),
				bold(escape_html(link_doctype)),
			)
		)

	return True


def can_fill_form(doctype: str) -> bool:
	"""Whether the user may create or edit `doctype`, or for a child table, a form that holds it."""
	from frappe.desk.form.linked_with import get_parent_doctypes

	forms = get_parent_doctypes([doctype])[doctype] if frappe.is_table(doctype) else [doctype]
	return any(
		has_permission(form, ptype, print_logs=False) for form in forms for ptype in ("create", "write")
	)


def get_std_fields_list(meta, key):
	# get additional search fields
	sflist = ["name"]

	if meta.title_field and meta.title_field not in sflist:
		sflist.append(meta.title_field)

	if key not in sflist:
		sflist.append(key)

	if meta.search_fields:
		for d in meta.search_fields.split(","):
			if d.strip() not in sflist:
				sflist.append(d.strip())

	return sflist


def build_for_autosuggest(res: list[tuple], doctype: str) -> list[LinkSearchResults]:
	def to_string(parts):
		return ", ".join(
			unique(_(cstr(part)) if meta.translated_doctype else cstr(part) for part in parts if part)
		)

	results = []
	meta = frappe.get_meta(doctype)
	# a random ID tells the reader less than the search fields, so it goes last
	random_id = (meta.autoname or "").lower() in ("hash", "uuid")
	if meta.show_title_field_in_link:
		for item in res:
			item = list(item)
			if len(item) == 1:
				title_value = None
				title_field = meta.title_field
				docfield = meta.get_field(title_field)
				if docfield and docfield.is_virtual:
					doc = frappe.get_doc(meta.name, item[0])
					title_value = doc.get_virtual_field_value(docfield)
				item = [item[0], title_value or item[0]]
			label = _(item[1]) if meta.translated_doctype else item[1]
			item[1] = item[0]

			if len(item) >= 3 and item[2] == label:
				# remove redundant title ("label") value
				del item[2]

			description = [*item[2:], item[1]] if random_id else item[1:]
			autosuggest_row = {"value": item[0], "description": to_string(description)}
			if label:
				autosuggest_row["label"] = label

			results.append(autosuggest_row)
	else:
		for item in res:
			label = _(item[0]) if meta.translated_doctype else item[0]
			results.append({"value": item[0], "description": to_string(item[1:]), "label": label})

	return results


def scrub_custom_query(query, key, txt):
	if "%(key)s" in query:
		query = query.replace("%(key)s", key)
	if "%s" in query:
		query = query.replace("%s", ((txt or "") + "%"))
	return query


def relevance_sorter(key, query, as_dict):
	name = cstr(key.name if as_dict else key[0])
	value = _(name)
	return (not any(text.casefold().startswith(query.casefold()) for text in (name, value)), value)


def filter_translated(values: list, txt: str, get_values: Callable[[Any], list]) -> list:
	"""Return rows where a value from `get_values(row)` or its translation contains txt as `LIKE %txt%` would."""
	if not txt:
		return values

	return [
		row
		for row in values
		if any(
			like_contains(text, txt) for value in get_values(row) for text in (cstr(value), _(cstr(value)))
		)
	]


def like_contains(value: str, txt: str) -> bool:
	"""Whether value contains txt as SQL `LIKE '%txt%'` matches it, ignoring case.

	`%` matches any run of characters and `_` any one character. Each part between `%`s is
	matched at its first position, which is enough for this pattern, so there is no backtracking."""
	value, position = value.casefold(), 0
	for part in txt.casefold().split("%"):
		position = find_like_part(value, part, position)
		if position < 0:
			return False
		position += len(part)
	return True


def find_like_part(value: str, part: str, start: int) -> int:
	"""Index of part's first match in value from start, `_` matching any character; -1 if none."""
	if "_" not in part:
		return value.find(part, start)
	for index in range(start, len(value) - len(part) + 1):
		if all(char in ("_", value[index + offset]) for offset, char in enumerate(part)):
			return index
	return -1


def get_translated_relevance(name: str, txt: str) -> float:
	"""Position of txt in the name or its translation, like the SQL `_relevance` (no match ranks last)."""
	txt = txt.replace("%", "").casefold()
	positions = (text.casefold().find(txt) for text in (cstr(name), _(cstr(name))))
	return min((position for position in positions if position >= 0), default=math.inf)


MAX_MENTIONS_PAGE_LENGTH = 20


@frappe.whitelist(methods=["GET", "POST"])
def get_names_for_mentions(search_term: str, page_length: int = 10):
	if not search_term or not search_term.strip():
		return []

	page_length = min(max(cint(page_length), 1), MAX_MENTIONS_PAGE_LENGTH)

	users_for_mentions = frappe.cache.get_value("users_for_mentions", get_users_for_mentions)
	user_groups = frappe.cache.get_value("user_groups", get_user_groups)

	filtered_mentions = []
	for mention_data in users_for_mentions + user_groups:
		if search_term.lower() not in mention_data.value.lower():
			continue

		mention_data["link"] = frappe.utils.get_url_to_form(
			"User Group" if mention_data.get("is_group") else "User", mention_data["id"]
		)

		filtered_mentions.append(mention_data)

	return sorted(filtered_mentions, key=lambda d: d["value"])[:page_length]


def get_users_for_mentions():
	return frappe.get_all(
		"User",
		fields=["name as id", "full_name as value", "email"],
		filters={
			"name": ["not in", ("Administrator", "Guest")],
			"allowed_in_mentions": True,
			"user_type": "System User",
			"enabled": True,
		},
	)


def get_user_groups():
	return frappe.get_all("User Group", fields=["name as id", "name as value"], update={"is_group": True})


@frappe.whitelist(methods=["GET", "POST"])
def awesomebar_search(txt: str) -> list[dict]:
	"""Collect extra Awesome Bar results from the `awesomebar_search` hook.

	Each hooked method receives `txt` and should return a list of dicts with:
	- `label` (or `value`): title shown in the dropdown
	- `description`: optional snippet under the title
	- `route`: desk route list (`["List", "ToDo"]`), in-app path (`/desk/docs/some/page`),
	  or URL string (`http://` / `https://` opens in a new tab)
	- `index`: optional ranking score (higher ranks first; built-in Search is 100)
	- `route_options`: optional dict passed to `frappe.route_options` on select
	"""
	txt = cstr(txt).strip()
	if not txt:
		return []

	results = []
	for method in frappe.get_hooks("awesomebar_search"):
		try:
			items = frappe.get_attr(method)(txt) or []
		except Exception:
			frappe.logger("awesomebar").error(f"awesomebar_search hook failed: {method}", exc_info=True)
			continue
		if not isinstance(items, list | tuple):
			continue
		for item in items[:20]:
			if normalized := _normalize_awesomebar_result(item):
				results.append(normalized)
	return results


def _normalize_awesomebar_result(item) -> dict | None:
	if not isinstance(item, dict):
		return None

	label = cstr(item.get("label") or item.get("value"))
	if not label:
		return None

	route = item.get("route")
	if isinstance(route, str):
		route = [route]
	elif route:
		route = [cstr(part) for part in route]
	else:
		return None

	if not route or route[0].startswith("//"):
		return None
	if ":" in route[0] and not route[0].startswith(("http://", "https://")):
		return None

	result = {
		"label": label,
		"value": cstr(item.get("value") or label),
		"index": cint(item.get("index")),
		"route": route,
	}
	if description := item.get("description"):
		result["description"] = cstr(description)
	if result_type := item.get("type"):
		result["type"] = cstr(result_type)
	if (route_options := item.get("route_options")) and isinstance(route_options, dict):
		result["route_options"] = route_options
	return result


@frappe.whitelist(methods=["GET", "POST"])
def get_link_title(doctype: str, docname: str | int):
	meta = frappe.get_meta(doctype)

	if meta.show_title_field_in_link:
		try:
			doc = frappe.get_lazy_doc(doctype, docname)
			is_title_permitted = meta.title_field in get_permitted_fields(doctype)
			if is_title_permitted and has_permission(doctype, "select", doc, print_logs=False):
				return doc.get(meta.title_field)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()

	return docname
