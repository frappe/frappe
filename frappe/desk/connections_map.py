# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

"""Collects the documents connected to a document, for the map in the Connections of a form.

Connections are the ones of the dashboard of a doctype (see `Meta.get_dashboard_data`). The map
shows those of the document it is opened from, and continues through the connected documents
whose dashboard sets `continue_map`.
"""

from collections import defaultdict
from dataclasses import dataclass

import frappe
from frappe import _
from frappe.desk.notifications import get_child_doctypes_with_field, get_external_link_fieldnames
from frappe.model import no_value_fields
from frappe.model.meta import get_field_currency
from frappe.utils import cstr

MAX_DOCUMENTS = 100
MAX_LINKS_PER_QUERY = 1000
QUERY_TIMEOUT = 5  # seconds

# Preferred over the fields of the list view
DATE_FIELDS = ("transaction_date", "posting_date")
AMOUNT_FIELDS = ("grand_total", "paid_amount")

DocKey = tuple[str, str]


@dataclass(frozen=True)
class Connection:
	"""`target` stores the name of `source` in `fieldname` of `table`, so it was made later."""

	source: str
	target: str
	table: str  # `target`, or one of its child tables
	fieldname: str
	type_field: str | None = None  # the field with the doctype, if it can link to several


@frappe.whitelist(methods=["GET"])
def get_connections_map(doctype: str, name: str | int, include_cancelled: bool = False) -> dict:
	"""Return the documents connected to the given one, and the links between them.

	Links are pairs of indexes in `documents`, from the earlier to the later document. Documents
	the user cannot read are left out, with everything that is only connected through them.
	"""
	frappe.has_permission(doctype, "read", name, throw=True)

	try:
		with frappe.db.execution_timeout(QUERY_TIMEOUT):
			return ConnectionsMap(doctype, cstr(name), include_cancelled).build()
	except Exception as e:
		if frappe.db.is_statement_timeout(e):
			frappe.throw(_("Finding the connected documents took too long"))
		raise


class ConnectionsMap:
	def __init__(self, doctype: str, name: str, include_cancelled: bool = False):
		self.origin: DocKey = (doctype, name)
		self.include_cancelled = include_cancelled
		self.documents: dict[DocKey, dict] = {}
		self.links: set[tuple[DocKey, DocKey]] = set()
		self.truncated = False
		self.dashboards: dict[str, dict] = {}
		self.connections: dict[str, set[Connection]] = {}

	def build(self) -> dict:
		self.collect()

		links = {link for link in self.links if link[0] in self.documents and link[1] in self.documents}
		doctypes = sort_doctypes(
			list(dict.fromkeys(doctype for doctype, _name in self.documents)),
			{(source[0], target[0]) for source, target in links},
		)
		# a stable sort, which keeps documents of the same doctype in the order they were made
		keys = sorted(self.documents, key=lambda key: doctypes.index(key[0]))
		position = {key: index for index, key in enumerate(keys)}

		return {
			"origin": position[self.origin],
			"doctypes": doctypes,
			"documents": [self.documents[key] for key in keys],
			"links": remove_implied_links(
				{(position[source], position[target]) for source, target in links},
				keep={position[key] for key in keys if not self.is_continued(key[0])},
			),
			"truncated": self.truncated,
		}

	def collect(self):
		"""Walk outwards from the origin, so that the nearest documents win if the limit is hit."""
		frontier = self.add_documents({self.origin})
		if not frontier:
			raise frappe.PermissionError

		while frontier:
			links = self.get_links(frontier)
			self.links |= links
			found = {key for link in links for key in link} - self.documents.keys()
			frontier = {key for key in self.add_documents(found) if self.is_continued(key[0])}

	# --- connections ---

	def get_dashboard(self, doctype: str) -> dict:
		if doctype not in self.dashboards:
			self.dashboards[doctype] = frappe.get_meta(doctype).get_dashboard_data()
		return self.dashboards[doctype]

	def is_continued(self, doctype: str) -> bool:
		return bool(self.get_dashboard(doctype).get("continue_map"))

	def get_connected_doctypes(self, doctype: str) -> set[str]:
		return {
			item
			for group in self.get_dashboard(doctype).transactions
			for item in group["items"]
			# the dashboard can name doctypes of apps that are not installed
			if frappe.db.exists("DocType", item, cache=True)
		}

	def get_connections(self, doctype: str) -> set[Connection]:
		"""The connections in the dashboard of the doctype, and the same ones seen from the other side."""
		if doctype not in self.connections:
			connections = set()
			for other in self.get_connected_doctypes(doctype):
				connections |= self.get_internal_connections(doctype, other)
				connections |= self.get_external_connections(doctype, other)

			for table in get_tables(doctype):
				for df in frappe.get_meta(table).get_link_fields():
					connections |= self.get_reverse_connections(doctype, df.options)
			self.connections[doctype] = connections
		return self.connections[doctype]

	def get_internal_connections(self, doctype: str, other: str) -> set[Connection]:
		"""`doctype` has the field that links to `other`."""
		dashboard = self.get_dashboard(doctype)
		field = dashboard.get("internal_links", {}).get(other) or dashboard.get(
			"internal_and_external_links", {}
		).get(other)
		if not field:
			return set()

		table, fieldname = doctype, field
		if isinstance(field, list):
			table_field, fieldname = field
			table_df = frappe.get_meta(doctype).get_field(table_field)
			if not table_df:
				return set()
			table = table_df.options
		connection = get_connection(other, doctype, table, fieldname)
		return {connection} if connection else set()

	def get_external_connections(self, doctype: str, other: str) -> set[Connection]:
		"""`other` has the field that links to `doctype`."""
		dashboard = self.get_dashboard(doctype)
		connections = set()
		for fieldname in get_external_link_fieldnames(other, dashboard):
			if not fieldname:
				continue
			for table in get_child_doctypes_with_field(other, fieldname) or [other]:
				connection = get_connection(doctype, other, table, fieldname, dashboard)
				if connection:
					connections.add(connection)
		return connections

	def get_reverse_connections(self, doctype: str, other: str) -> set[Connection]:
		"""Invoices are connected to their payments, but the dashboard of payments lacks invoices."""
		if (
			not frappe.db.exists("DocType", other, cache=True)
			or not self.is_continued(other)
			or doctype not in self.get_connected_doctypes(other)
		):
			return set()
		return self.get_external_connections(other, doctype)

	def get_dynamic_connections(self, doctype: str, names: list[str]) -> set[Connection]:
		"""Reverse connections of dynamic links, whose doctypes are only known from the documents."""
		connections = set()
		for table in get_tables(doctype):
			for df in frappe.get_meta(table).get_dynamic_link_fields():
				if not frappe.get_meta(table).has_field(df.options):
					continue
				row = frappe.qb.DocType(table)
				query = frappe.qb.from_(row).select(row[df.options]).distinct()
				if table == doctype:
					query = query.where(row.name.isin(names))
				else:
					query = query.where(row.parent.isin(names) & (row.parenttype == doctype))
				for other in query.run(pluck=True):
					if other:
						connections |= self.get_reverse_connections(doctype, other)
		return connections

	# --- documents ---

	def get_links(self, keys: set[DocKey]) -> set[tuple[DocKey, DocKey]]:
		names_by_doctype = defaultdict(list)
		for doctype, name in keys:
			names_by_doctype[doctype].append(name)

		links = set()
		for doctype, names in names_by_doctype.items():
			connections = self.get_connections(doctype) | self.get_dynamic_connections(doctype, names)
			for connection in connections:
				if connection.source == doctype:
					links |= self.query_links(connection, source_names=names)
				if connection.target == doctype:
					links |= self.query_links(connection, target_names=names)
		return links

	def query_links(
		self,
		connection: Connection,
		source_names: list[str] | None = None,
		target_names: list[str] | None = None,
	) -> set[tuple[DocKey, DocKey]]:
		is_child_table = connection.table != connection.target
		table = frappe.qb.DocType(connection.table)
		source = table[connection.fieldname]
		target = table.parent if is_child_table else table.name

		query = frappe.qb.from_(table).select(source, target).distinct().limit(MAX_LINKS_PER_QUERY)
		if source_names:
			query = query.where(source.isin(source_names))
			if not self.include_cancelled:
				query = query.where(table.docstatus < 2)
		else:
			query = query.where(target.isin(target_names) & source.isnotnull() & (source != ""))
		if is_child_table:
			query = query.where(table.parenttype == connection.target)
		if connection.type_field:
			query = query.where(table[connection.type_field] == connection.source)

		rows = query.run()
		if len(rows) == MAX_LINKS_PER_QUERY:
			self.truncated = True
		return {
			((connection.source, cstr(source)), (connection.target, cstr(target))) for source, target in rows
		}

	def add_documents(self, keys: set[DocKey]) -> set[DocKey]:
		names_by_doctype = defaultdict(list)
		for doctype, name in sorted(keys):
			names_by_doctype[doctype].append(name)

		added = set()
		for doctype, names in names_by_doctype.items():
			for document in self.get_documents(doctype, names):
				if len(self.documents) >= MAX_DOCUMENTS:
					self.truncated = True
					return added

				key = (doctype, cstr(document["name"]))
				self.documents[key] = document
				added.add(key)
		return added

	def get_documents(self, doctype: str, names: list[str]) -> list[dict]:
		meta = frappe.get_meta(doctype)
		if meta.issingle or meta.is_virtual or not frappe.has_permission(doctype, "read"):
			return []

		filters = {"name": ("in", names)}
		# the origin is fetched first, and is shown even if it is cancelled
		if self.documents and not self.include_cancelled:
			filters["docstatus"] = ("<", 2)

		card = Card(meta)
		rows = frappe.get_list(
			doctype, filters=filters, fields=card.fields, order_by="creation asc", limit=MAX_DOCUMENTS + 1
		)
		return [card.get_document(row) for row in rows]


class Card:
	"""What is shown of the documents of a doctype, taken from what their list view shows."""

	def __init__(self, meta):
		self.meta = meta
		self.title = meta.title_field if meta.title_field and meta.has_field(meta.title_field) else None
		self.status = "status" if meta.has_field("status") else None
		self.date = self.get_field(DATE_FIELDS, ("Date", "Datetime"))
		self.amount = self.get_field(AMOUNT_FIELDS, ("Currency",))

	def get_field(self, preferred: tuple[str, ...], fieldtypes: tuple[str, ...]):
		candidates = [self.meta.get_field(fieldname) for fieldname in preferred]
		candidates += [df for df in self.meta.fields if df.in_list_view]
		return next(
			(df for df in candidates if df and df.fieldtype in fieldtypes and not df.is_virtual), None
		)

	@property
	def fields(self) -> list[str]:
		fields = ["name", "docstatus", "creation", self.title, self.status]
		fields += [df.fieldname for df in (self.date, self.amount) if df]
		if self.amount and self.amount.options:
			# either the field with the currency, or like "Company:company:default_currency"
			parts = self.amount.options.split(":")
			currency_field = parts[1] if len(parts) == 3 else parts[0]
			fields.append(currency_field if self.meta.has_field(currency_field) else None)
		return list(dict.fromkeys(field for field in fields if field))

	def get_document(self, row: dict) -> dict:
		# fields hidden from the user by permission level are missing from the row
		row.doctype = self.meta.name
		title = row.get(self.title) if self.title else None
		amount = row.get(self.amount.fieldname) if self.amount else None
		return {
			"doctype": self.meta.name,
			"name": row.name,
			"docstatus": row.docstatus,
			"title": title if title != row.name else None,
			"status": self.get_status(row),
			"date": row.get(self.date.fieldname) if self.date else row.creation,
			"amount": amount,
			"currency": get_field_currency(self.amount, row) if amount is not None else None,
		}

	def get_status(self, row: dict) -> str | None:
		if self.meta.is_submittable and row.docstatus != 1:
			return "Draft" if row.docstatus == 0 else "Cancelled"
		status = row.get(self.status) if self.status else None
		return status or ("Submitted" if self.meta.is_submittable else None)


def get_tables(doctype: str) -> list[str]:
	return [doctype, *(df.options for df in frappe.get_meta(doctype).get_table_fields())]


def get_connection(
	source: str, target: str, table: str, fieldname: str, dashboard: dict | None = None
) -> Connection | None:
	meta = frappe.get_meta(table)
	df = meta.get_field(fieldname)
	if not df or df.is_virtual or df.fieldtype in no_value_fields or meta.is_virtual:
		return None
	# dashboards fall back to a common fieldname, which can link to something else here
	if df.fieldtype == "Link" and df.options != source:
		return None

	type_field = df.options if df.fieldtype == "Dynamic Link" else None
	if not type_field and dashboard:
		type_field = (dashboard.get("dynamic_links", {}).get(fieldname) or [None, None])[1]
	if type_field and not meta.has_field(type_field):
		type_field = None
	return Connection(source, target, table, fieldname, type_field)


def sort_doctypes(doctypes: list[str], links: set[tuple[str, str]]) -> list[str]:
	"""Order doctypes so that links point forward, as far as possible: an invoice can be made from
	a delivery note, but also the other way around. Otherwise the order in which they were found
	is kept.
	"""
	remaining, ordered = list(doctypes), []
	while remaining:
		earlier = {
			doctype: sum(
				1
				for source, target in links
				if target == doctype and source != target and source in remaining
			)
			for doctype in remaining
		}
		first = min(remaining, key=earlier.get)
		remaining.remove(first)
		ordered.append(first)
	return ordered


def remove_implied_links(links: set[tuple[int, int]], keep: set[int]) -> list[tuple[int, int]]:
	"""Drop links that a longer path already shows: an invoice made from a delivery note also
	refers to the sales order. Links to the targets in `keep` are never dropped.
	"""
	targets = defaultdict(set)
	for source, target in links:
		# documents that refer to each other need one line
		if source > target and (target, source) in links:
			continue
		targets[source].add(target)

	# longest first, so that a shortcut is not kept alive by another shortcut
	for source, target in sorted(links, key=lambda link: (-abs(link[1] - link[0]), link)):
		if target in keep or target not in targets[source]:
			continue
		targets[source].discard(target)
		if not is_reachable(targets, source, target):
			targets[source].add(target)

	return sorted((source, target) for source in targets for target in targets[source])


def is_reachable(targets: dict[int, set[int]], source: int, target: int) -> bool:
	visited, pending = {source}, [source]
	while pending:
		for neighbour in targets.get(pending.pop(), ()):
			if neighbour == target:
				return True
			if neighbour not in visited:
				visited.add(neighbour)
				pending.append(neighbour)
	return False
