# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
from unittest.mock import patch

import frappe
from frappe.desk.connections_map import get_connections_map, remove_implied_links, sort_doctypes
from frappe.model.meta import Meta
from frappe.tests import IntegrationTestCase

# To Dos refer to another To Do, and Events to several in a child table.
DASHBOARDS = {
	"ToDo": {
		"continue_map": True,
		"fieldname": "reference_name",
		"non_standard_fieldnames": {"Event": "link_name"},
		"transactions": [{"items": ["ToDo", "Event", "Doctype Of Another App"]}],
	},
	"Event": {"continue_map": False, "transactions": []},
}


def get_dashboard_data(meta):
	return frappe._dict(DASHBOARDS.get(meta.name) or {"transactions": []})


@patch.object(Meta, "get_dashboard_data", get_dashboard_data)
class TestConnectionsMap(IntegrationTestCase):
	def make_todo(self, reference=None, **kwargs):
		return frappe.get_doc(
			doctype="ToDo",
			description="Test Connections Map",
			reference_type=reference and reference.doctype,
			reference_name=reference and reference.name,
			**kwargs,
		).insert()

	def make_event(self, *todos):
		return frappe.get_doc(
			doctype="Event",
			subject="Test Connections Map",
			starts_on="2026-01-01 10:00:00",
			links=[{"link_doctype": todo.doctype, "link_name": todo.name} for todo in todos],
		).insert()

	def get_map(self, doc):
		"""Return the names of the documents on the map, and the links between them."""
		result = get_connections_map(doc.doctype, doc.name)
		names = [row["name"] for row in result["documents"]]
		self.assertEqual(names[result["origin"]], doc.name)
		return set(names), {(names[source], names[target]) for source, target in result["links"]}

	def test_same_map_from_every_document(self):
		first = self.make_todo()
		second = self.make_todo(first)
		third = self.make_todo(second)
		event = self.make_event(third)

		names = {first.name, second.name, third.name, event.name}
		links = {(first.name, second.name), (second.name, third.name), (third.name, event.name)}
		for doc in (first, second, third, event):
			with self.subTest(doc=doc.name):
				self.assertEqual(self.get_map(doc), (names, links))

	def test_stops_at_doctypes_that_are_not_continued(self):
		first, second = self.make_todo(), self.make_todo()
		event = self.make_event(first, second)

		self.assertEqual(self.get_map(first)[0], {first.name, event.name})
		self.assertEqual(self.get_map(event)[0], {first.name, second.name, event.name})

		with patch.dict(DASHBOARDS["Event"], continue_map=True):
			self.assertEqual(self.get_map(first)[0], {first.name, second.name, event.name})

	def test_leaves_out_documents_the_user_cannot_read(self):
		# without roles, only the To Dos allocated to the user can be read
		user = (
			frappe.get_doc(doctype="User", email="connections.map@example.com", first_name="Test")
			.insert(ignore_if_duplicate=True)
			.name
		)
		first = self.make_todo(allocated_to=user)
		second = self.make_todo(first)
		third = self.make_todo(second, allocated_to=user)

		with self.set_user(user):
			self.assertEqual(self.get_map(first)[0], {first.name})
			self.assertEqual(self.get_map(third)[0], {third.name})
			self.assertRaises(frappe.PermissionError, get_connections_map, "ToDo", second.name)

	def test_limits_the_number_of_documents(self):
		first = self.make_todo()
		second = self.make_todo(first)
		self.make_todo(second)

		with patch("frappe.desk.connections_map.MAX_DOCUMENTS", 2):
			result = get_connections_map("ToDo", first.name)
		self.assertTrue(result["truncated"])
		self.assertEqual([row["name"] for row in result["documents"]], [first.name, second.name])
		self.assertEqual(result["links"], [(0, 1)])

	def test_document_details(self):
		todo = self.make_todo(date="2026-01-31")
		document = get_connections_map("ToDo", todo.name)["documents"][0]
		self.assertEqual(document["status"], "Open")
		self.assertEqual(document["docstatus"], 0)
		self.assertIsNone(document["amount"])

	def test_sort_doctypes(self):
		links = {("Order", "Invoice"), ("Order", "Delivery"), ("Delivery", "Invoice"), ("Invoice", "Payment")}
		ordered = ["Order", "Delivery", "Invoice", "Payment"]
		self.assertEqual(sort_doctypes(["Payment", "Invoice", "Delivery", "Order"], links), ordered)
		# returns, and links in both directions, are not endless
		links |= {("Invoice", "Invoice"), ("Invoice", "Delivery")}
		self.assertEqual(sort_doctypes(["Order", "Delivery", "Invoice", "Payment"], links), ordered)

	def test_implied_links(self):
		# 0 > 1 > 2 > 3, with shortcuts
		links = {(0, 1), (1, 2), (2, 3), (0, 2), (0, 3), (1, 3)}
		self.assertEqual(remove_implied_links(links, keep=set()), [(0, 1), (1, 2), (2, 3)])
		self.assertEqual(remove_implied_links(links, keep={3}), [(0, 1), (0, 3), (1, 2), (1, 3), (2, 3)])
		# documents that refer to each other get one line
		self.assertEqual(remove_implied_links({(0, 1), (1, 0)}, keep=set()), [(0, 1)])
