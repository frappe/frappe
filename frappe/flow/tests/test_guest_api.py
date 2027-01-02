# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import hashlib
from unittest.mock import patch

import frappe
from frappe.flow.api import guest
from frappe.flow.daemon.callback import tool_callback
from frappe.flow.tests.test_ai_api import ApiCase, _ensure_manager, _ensure_user, _portal_user

GUEST_TOOL = "guest_whoami"
OTHER = "guest-api-other@example.com"
CUSTOMER = "guest-api-customer@example.com"
OTHER_CUSTOMER = "guest-api-other-customer@example.com"


class TestGuestApi(ApiCase):
	"""People without a Flow role chat with an agent whose Chat Access lets them in."""

	def setUp(self):
		super().setUp()
		self.enterContext(patch.object(frappe.db, "commit"))  # a tool call commits
		frappe.get_doc(
			{
				"doctype": "Flow Tool",
				"title": GUEST_TOOL,
				"slug": GUEST_TOOL,
				"description": "The user this tool runs as.",
				"type": "Imported",
				"import_path": "frappe.flow.tests.test_daemon_callback.whoami",
			}
		).insert(ignore_permissions=True)
		self.agent.update({"chat_access": "Guests", "tools": [{"tool": GUEST_TOOL}]})
		self.agent.save()
		self.manager, self.other = _ensure_manager(), _ensure_user(OTHER)
		frappe.set_user("Guest")

	def start(self) -> tuple[str, str]:
		chat = guest.start(self.agent.name)
		return chat["session"], chat["token"]

	def test_a_guest_chats_with_a_guest_agent(self):
		session, token = self.start()
		doc = frappe.get_doc("Flow Session", session)
		self.assertEqual((doc.owner, doc.approval_mode), ("Guest", "Auto-approve"))
		self.assertEqual(doc.chat_token, _hash(token))

		guest.send(session, token, "hi")
		self.assertEqual(guest.entries(session, token)["entries"][-1]["type"], "run_ended")
		# a later read starts partway, which the flow server gives only from its "all" view
		guest.entries(session, token, since=2)
		self.assertEqual(self.daemon.calls[-1], ("entries", session, 2, "all"))
		# its tools run as Guest
		self.assertEqual(tool_callback(session, GUEST_TOOL)["content"], "Guest")

		# only while the agent is open to guests
		frappe.db.set_value("Flow Agent", self.agent.name, "chat_access", "Website Users")
		with self.assertRaises(frappe.PermissionError):
			guest.start(self.agent.name)
		with self.assertRaises(frappe.PermissionError):
			guest.send(session, token, "hi")

	def test_a_website_user_chats_as_themselves(self):
		customer, other_customer = _portal_user(CUSTOMER), _portal_user(OTHER_CUSTOMER)
		frappe.db.set_value("Flow Agent", self.agent.name, "chat_access", "Website Users")
		with self.assertRaises(frappe.PermissionError):
			self.start()

		frappe.set_user(customer)
		for method in (guest.start, guest.send, guest.entries, guest.can_stream):
			frappe.is_whitelisted(method)
		session, token = self.start()
		run = guest.send(session, token, "hi")["run"]
		self.assertEqual(guest.entries(session, token)["entries"][-1]["type"], "run_ended")
		self.assertTrue(guest.can_stream(session, _hash(token)))
		self.assertEqual(frappe.db.get_value("Flow Session", session, "owner"), customer)
		self.assertEqual(frappe.db.get_value("Flow Run", run, "owner"), customer)
		self.assertEqual(tool_callback(session, GUEST_TOOL)["content"], customer)

		# the token opens it for no one else
		for user in (other_customer, "Guest"):
			frappe.set_user(user)
			self.assertFalse(guest.can_stream(session, _hash(token)))
			with self.assertRaises(frappe.PermissionError):
				guest.send(session, token, "hi")
			with self.assertRaises(frappe.PermissionError):
				guest.entries(session, token)

		# only while the agent is open to them
		frappe.set_user(customer)
		for chat_access in ("Flow Users", "Guests"):
			frappe.db.set_value("Flow Agent", self.agent.name, "chat_access", chat_access)
			with self.assertRaises(frappe.PermissionError):
				guest.send(session, token, "hi")
		frappe.db.set_value("Flow Agent", self.agent.name, "chat_access", "Flow Users")
		with self.assertRaises(frappe.PermissionError):
			self.start()

	def test_an_agents_roles_apply_to_website_users(self):
		customer = _portal_user(CUSTOMER)
		frappe.set_user("Administrator")
		role = frappe.get_doc(
			{"doctype": "Role", "role_name": "Guest API Customer", "desk_access": 0}
		).insert()
		self.agent.reload()
		self.agent.update({"chat_access": "Website Users", "roles": [{"role": role.name}]})
		self.agent.save()

		frappe.set_user(customer)
		with self.assertRaises(frappe.PermissionError):
			self.start()

		with self.set_user("Administrator"):
			frappe.get_doc("User", customer).add_roles(role.name)
		session, token = self.start()
		guest.send(session, token, "hi")

		# checked on every message
		with self.set_user("Administrator"):
			frappe.get_doc("User", customer).remove_roles(role.name)
		with self.assertRaises(frappe.PermissionError):
			guest.send(session, token, "hi")

	def test_a_guests_message_arrives_as_written(self):
		frappe.local.form_dict = frappe._dict(message="mail <me@example.com>, use List<String>")
		frappe.is_whitelisted(guest.send)
		self.assertEqual(frappe.form_dict.message, "mail <me@example.com>, use List<String>")

	def test_only_its_token_opens_a_guest_chat(self):
		session, token = self.start()
		_, other_token = self.start()
		# the realtime relay asks with the token's hash
		self.assertTrue(guest.can_stream(session, _hash(token)))
		for wrong in (other_token, ""):
			self.assertFalse(guest.can_stream(session, _hash(wrong)))
			with self.assertRaises(frappe.PermissionError):
				guest.send(session, wrong, "hi")
			with self.assertRaises(frappe.PermissionError):
				guest.entries(session, wrong)
		# and the hash is no token
		with self.assertRaises(frappe.PermissionError):
			guest.entries(session, _hash(token))

		# being Guest opens nothing, as they all are; a System Manager reads it, other users don't
		doc = frappe.get_doc("Flow Session", session)
		for user in ("Guest", self.other):
			self.assertFalse(frappe.has_permission("Flow Session", "read", doc, user=user))
		frappe.set_user(self.manager)
		self.assertIn(session, frappe.get_list("Flow Session", pluck="name"))

		# a token on a chat that is not Guest's opens nothing: its owner could have written it
		frappe.db.set_value("Flow Session", session, "owner", self.other)
		self.assertFalse(guest.can_stream(session, _hash(token)))

	def test_a_signed_in_caller_chats_as_guest_and_stays_signed_in(self):
		frappe.set_user(self.other)
		frappe.session.sid = "their-sid"
		frappe.session.data.csrf_token = "their-token"

		session, token = self.start()
		run = guest.send(session, token, "hi")["run"]

		self.assertEqual(frappe.db.get_value("Flow Session", session, "owner"), "Guest")
		self.assertEqual(frappe.db.get_value("Flow Run", run, "owner"), "Guest")
		self.assertEqual(
			(frappe.session.user, frappe.session.sid, frappe.session.data.csrf_token),
			(self.other, "their-sid", "their-token"),
		)

	def test_a_guest_gets_only_the_skills_bound_to_the_agent(self):
		def skills() -> set[str]:
			agent = frappe.get_doc("Flow Agent", self.agent.name)
			return {row["name"] for row in agent.invocable_skills()}

		frappe.set_user("Administrator")
		for title, is_global in (("Guest Guide", 0), ("Staff Handbook", 1)):
			frappe.get_doc(
				{
					"doctype": "Flow Skill",
					"title": title,
					"description": title,
					"instructions": f"Body of {title}.",
					"is_global": is_global,
					"user_invocable": 1,
				}
			).insert()
		self.agent.reload()
		self.agent.append("skills", {"skill": "Guest Guide"})
		self.agent.save()
		self.assertLessEqual({"Guest Guide", "Staff Handbook"}, skills())

		frappe.set_user("Guest")
		self.assertEqual(skills(), {"Guest Guide"})


def _hash(token: str) -> str:
	return hashlib.sha256(token.encode()).hexdigest()
