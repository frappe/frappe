# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import json
from contextlib import contextmanager

import frappe
from frappe.core.doctype.user.user import generate_keys
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import make_request
from frappe.tests.utils import delete_committed_docs
from frappe.utils import get_test_client


class McpTestCase(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.user, self.authorization = self.create_user("MCP Transport")
		self.site = frappe.local.site

	def create_user(self, first_name, *, desk_access=True):
		role = "MCP Desk Tester" if desk_access else "MCP Website Tester"
		if not frappe.db.exists("Role", role):
			frappe.get_doc(doctype="Role", role_name=role, desk_access=int(desk_access)).insert()
			# requests commit it; registered before the user's cleanup, so it runs after it
			self.addCleanup(delete_committed_docs, "Role", role)
		user = frappe.get_doc(
			doctype="User",
			email=f"mcp.{frappe.generate_hash(length=10)}@example.com",
			first_name=first_name,
			send_welcome_email=0,
			roles=[{"role": role}],
		).insert()
		self.addCleanup(self.delete_user, user.name)
		keys = generate_keys(user.name)
		return user.name, f"token {keys['api_key']}:{keys['api_secret']}"

	def delete_user(self, user):
		frappe.set_user("Administrator")
		delete_committed_docs("User", user)

	def request(self, payload=None, *, method="POST", headers=None, body=None, path="/api/v2/mcp", auth=True):
		request_headers = {"Content-Type": "application/json", "Accept": "application/json"}
		if auth:
			request_headers["Authorization"] = self.authorization
		request_headers.update(headers or {})
		# The request uses another connection, which needs committed credentials and fixtures.
		frappe.db.commit()  # nosemgrep
		try:
			return make_request(
				get_test_client(use_cookies=False).open,
				args=(),
				kwargs={
					"path": path,
					"method": method,
					"headers": request_headers,
					"data": body if body is not None else json.dumps(payload),
				},
				site=self.site,
			)
		finally:
			# Discard the parent connection's snapshot before inspecting request writes.
			frappe.db.rollback()

	def ping(self, **kwargs):
		return self.request({"jsonrpc": "2.0", "id": 1, "method": "ping"}, **kwargs)

	@contextmanager
	def settings(self, **values):
		doc = frappe.get_doc("System Settings")
		original = {field: doc.get(field) for field in values}
		if "additional_mcp_roles" in original:
			original["additional_mcp_roles"] = [{"role": row.role} for row in doc.additional_mcp_roles]
		try:
			doc.update(values)
			doc.save()
			frappe.db.commit()  # nosemgrep
			yield
		finally:
			frappe.set_user("Administrator")
			doc = frappe.get_doc("System Settings")
			doc.update(original)
			doc.save()
			frappe.db.commit()  # nosemgrep
