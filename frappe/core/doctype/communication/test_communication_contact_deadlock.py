# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import unittest
from unittest.mock import call, patch

import frappe
from frappe.core.doctype.communication import communication


class ContactStub:
	def __init__(self, name):
		self.name = name
		self.emails = []
		self.errors = []

	def add_email(self, email_id, is_primary=False):
		self.emails.append(email_id)

	def insert(self, ignore_permissions=False):
		raise NotImplementedError

	def log_error(self, title):
		self.errors.append(title)


def _deadlock():
	return frappe.QueryDeadlockError(1020, "Record has changed since last read in table 'tabContact'")


class TestContactCreationDeadlock(unittest.TestCase):
	"""`get_contacts` must survive a MariaDB snapshot conflict (1020, tabContact)."""

	def setUp(self):
		patch_email = patch.object(
			communication, "get_email_without_link", side_effect=lambda email: email
		)
		patch_email.start()
		self.addCleanup(patch_email.stop)

	def _contact_factory(self, docs, insert_calls, fail=None):
		"""`fail(call_index)` decides whether the insert raises a deadlock."""

		def make_doc(data):
			doc = ContactStub(data["name"])

			def insert(ignore_permissions=False):
				insert_calls.append(doc)
				if fail and fail(len(insert_calls)):
					raise _deadlock()

			doc.insert = insert
			docs.append(doc)
			return doc

		return make_doc

	def test_deadlock_retries_with_a_fresh_doc(self):
		docs, insert_calls = [], []
		make_doc = self._contact_factory(docs, insert_calls, fail=lambda i: i == 1)

		with (
			patch.object(communication, "get_contact_name", return_value=None),
			patch.object(frappe, "get_doc", side_effect=make_doc),
			patch("time.sleep") as sleep,
		):
			contacts = communication.get_contacts(["marouanemaatir@gmail.com"], auto_create_contact=True)

		self.assertEqual(contacts, ["Marouanemaatir"])
		self.assertEqual(len(insert_calls), 2)
		self.assertEqual(len(docs), 2)
		self.assertIsNot(docs[0], docs[1])
		sleep.assert_called_once_with(0.5)
		self.assertEqual([doc.errors for doc in docs], [[], []])

	def test_deadlock_reuses_the_contact_created_concurrently(self):
		docs, insert_calls = [], []
		make_doc = self._contact_factory(docs, insert_calls, fail=lambda i: True)
		names = iter([None, "Marouanemaatir"])

		with (
			patch.object(communication, "get_contact_name", side_effect=lambda email: next(names)),
			patch.object(frappe, "get_doc", side_effect=make_doc),
			patch("time.sleep") as sleep,
		):
			contacts = communication.get_contacts(["marouanemaatir@gmail.com"], auto_create_contact=True)

		self.assertEqual(contacts, ["Marouanemaatir"])
		self.assertEqual(len(insert_calls), 1)
		self.assertEqual(len(docs), 1)
		sleep.assert_not_called()
		self.assertEqual(docs[0].errors, [])

	def test_deadlock_retries_are_bounded_and_log_unable_to_add_contact(self):
		docs, insert_calls = [], []
		make_doc = self._contact_factory(docs, insert_calls, fail=lambda i: True)

		with (
			patch.object(communication, "get_contact_name", return_value=None),
			patch.object(frappe, "get_doc", side_effect=make_doc),
			patch("time.sleep") as sleep,
		):
			contacts = communication.get_contacts(["marouanemaatir@gmail.com"], auto_create_contact=True)

		self.assertEqual(contacts, [])
		self.assertEqual(len(insert_calls), 3)
		self.assertEqual(sleep.call_args_list, [call(0.5), call(1)])
		self.assertEqual(docs[-1].errors, ["Unable to add contact"])

	def test_other_errors_are_not_retried(self):
		docs, insert_calls = [], []

		def make_doc(data):
			doc = ContactStub(data["name"])

			def insert(ignore_permissions=False):
				insert_calls.append(doc)
				raise frappe.ValidationError("boom")

			doc.insert = insert
			docs.append(doc)
			return doc

		with (
			patch.object(communication, "get_contact_name", return_value=None),
			patch.object(frappe, "get_doc", side_effect=make_doc),
			patch("time.sleep") as sleep,
		):
			contacts = communication.get_contacts(["marouanemaatir@gmail.com"], auto_create_contact=True)

		self.assertEqual(contacts, [])
		self.assertEqual(len(insert_calls), 1)
		sleep.assert_not_called()
		self.assertEqual(docs[0].errors, ["Unable to add contact"])

	def test_existing_contact_is_used_without_creating_one(self):
		with (
			patch.object(communication, "get_contact_name", return_value="Existing Contact"),
			patch.object(frappe, "get_doc") as get_doc,
		):
			contacts = communication.get_contacts(["existing@example.com"], auto_create_contact=True)

		self.assertEqual(contacts, ["Existing Contact"])
		get_doc.assert_not_called()

	def test_contact_is_not_created_when_auto_create_is_disabled(self):
		with (
			patch.object(communication, "get_contact_name", return_value=None),
			patch.object(frappe, "get_doc") as get_doc,
		):
			contacts = communication.get_contacts(["marouanemaatir@gmail.com"], auto_create_contact=False)

		self.assertEqual(contacts, [])
		get_doc.assert_not_called()
