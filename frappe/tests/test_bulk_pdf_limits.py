# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.print_format import (
	download_multi_pdf,
	download_multi_pdf_async,
	get_label_sheet,
	get_max_bulk_print_docs,
	get_max_concurrent_bulk_exports,
)


class TestBulkPdfLimits(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(lambda: frappe.db.set_single_value("Print Settings", "max_bulk_print_docs", 0))
		self.addCleanup(
			lambda: frappe.db.set_single_value("Print Settings", "max_concurrent_bulk_exports", 0)
		)

	def _pacing_key(self):
		return frappe.cache.make_key(f"rl:multi_pdf_async:{frappe.session.user}")

	def test_document_count_setting_is_honoured(self):
		frappe.db.set_single_value("Print Settings", "max_bulk_print_docs", 3)
		self.assertEqual(get_max_bulk_print_docs(), 3)

	def test_document_count_falls_back_when_unset(self):
		frappe.db.set_single_value("Print Settings", "max_bulk_print_docs", 0)
		self.assertEqual(get_max_bulk_print_docs(), 100)

	def test_request_rejected_past_document_count(self):
		frappe.db.set_single_value("Print Settings", "max_bulk_print_docs", 2)
		with patch("frappe.utils.print_format._download_multi_pdf") as inner:
			with self.assertRaises(frappe.ValidationError):
				download_multi_pdf(doctype="User", name=["a", "b", "c"])
			inner.assert_not_called()

	def test_request_allowed_within_document_count(self):
		frappe.db.set_single_value("Print Settings", "max_bulk_print_docs", 5)
		with patch("frappe.utils.print_format._download_multi_pdf", return_value="ok") as inner:
			result = download_multi_pdf(doctype="User", name=["a", "b"])
			self.assertEqual(result, "ok")
			inner.assert_called_once()

	def test_concurrent_setting_is_honoured(self):
		frappe.db.set_single_value("Print Settings", "max_concurrent_bulk_exports", 4)
		self.assertEqual(get_max_concurrent_bulk_exports(), 4)

	def test_pending_requests_are_paced(self):
		cache_key = self._pacing_key()
		frappe.cache.delete(cache_key)
		self.addCleanup(lambda: frappe.cache.delete(cache_key))

		with patch("frappe.utils.print_format.frappe.enqueue", return_value=MagicMock()):
			for _ in range(10):
				download_multi_pdf_async(doctype="User", name=["a"])

			with self.assertRaises(frappe.RateLimitExceededError):
				download_multi_pdf_async(doctype="User", name=["a"])

	def test_pending_slots_are_bounded(self):
		frappe.db.set_single_value("Print Settings", "max_concurrent_bulk_exports", 2)
		cache_key = self._pacing_key()
		frappe.cache.delete(cache_key)
		self.addCleanup(lambda: frappe.cache.delete(cache_key))

		with patch("frappe.utils.print_format.frappe.enqueue", return_value=None) as inner:
			with self.assertRaises(frappe.RateLimitExceededError):
				download_multi_pdf_async(doctype="User", name=["a"])
			self.assertEqual(inner.call_count, 2)

	def test_label_copies_count_towards_document_limit(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		frappe.db.set_single_value("Print Settings", "max_bulk_print_docs", 5)
		cache_key = self._pacing_key()
		frappe.cache.delete(cache_key)
		self.addCleanup(frappe.cache.delete, cache_key)

		with self.assertRaisesRegex(frappe.ValidationError, "more than 5 labels"):
			download_multi_pdf_async(
				doctype="User", name=["a", "b"], label_columns=3, label_rows=8, label_copies=3
			)

	def test_label_copies_must_be_positive(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		cache_key = self._pacing_key()
		frappe.cache.delete(cache_key)
		self.addCleanup(frappe.cache.delete, cache_key)

		with self.assertRaisesRegex(frappe.ValidationError, "Copies must be"):
			download_multi_pdf_async(
				doctype="User", name=["a", "b"], label_columns=3, label_rows=8, label_copies=0
			)

	def test_label_sheet_rejects_impossible_layouts(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		for layout in (
			{"columns": 3, "rows": 0},
			{"columns": -1, "rows": 8},
			{"columns": 10**400, "rows": 1, "gap_x": 0.0},
			{"columns": 3, "rows": 100},
			{"columns": 3, "rows": 8, "margin_x": -1},
			{"columns": 3, "rows": 8, "gap_y": float("nan")},
			{"columns": 3, "rows": 8, "margin_y": float("inf")},
		):
			with self.assertRaises(frappe.ValidationError, msg=layout):
				get_label_sheet({"page-size": "A4"}, **layout)

	def test_label_sheet_rejects_dimensions_with_a_unit(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with self.assertRaisesRegex(frappe.ValidationError, "numbers in mm"):
			get_label_sheet({"page-width": "330mm", "page-height": "480mm"}, columns=4, rows=12)
