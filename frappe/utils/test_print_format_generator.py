# Copyright (c) 2024, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import json

import frappe
from frappe.printing.layout import iter_layout_columns
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import drop_new_doctypes_on_cleanup
from frappe.utils import get_user_by_email


class TestPrintFormatGenerator(IntegrationTestCase):
	"""Tests for frappe.utils.print_format_generator — covering the new
	PrintFormatGenerator class and related whitelisted helpers introduced
	by the Print Format Builder UX rewrite."""

	def setUp(self):
		# creating a DocType commits, so the rollback after a test does not remove it
		drop_new_doctypes_on_cleanup(self)

	# ------------------------------------------------------------------ #
	# helpers
	# ------------------------------------------------------------------ #

	def _make_print_format(self, **kwargs):
		"""Create a minimal builder-beta Print Format for ToDo and return it."""
		name = f"_Test PFG {frappe.generate_hash(length=6)}"
		doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": name,
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"custom_format": 0,
				"standard": "No",
				"format_data": json.dumps(
					{
						"sections": [
							{
								"label": "Details",
								"columns": [
									{
										"label": "",
										"fields": [
											{
												"fieldtype": "Data",
												"fieldname": "description",
												"label": "Description",
											}
										],
									}
								],
							}
						],
						"header": {"columns": [{"label": "", "fields": []}]},
						"footer": {"columns": [{"label": "", "fields": []}]},
					}
				),
				**kwargs,
			}
		)
		doc.insert(ignore_permissions=True)
		self.addCleanup(doc.delete, ignore_permissions=True)
		return doc

	def _make_todo(self):
		"""Insert a ToDo and schedule cleanup."""
		doc = frappe.get_doc({"doctype": "ToDo", "description": "Generator test task"})
		doc.insert(ignore_permissions=True)
		self.addCleanup(doc.delete, ignore_permissions=True)
		return doc

	# ------------------------------------------------------------------ #
	# before_save: auto-enable builder beta
	# ------------------------------------------------------------------ #

	def test_new_non_custom_format_sets_builder_beta(self):
		"""before_save should set print_format_builder_beta=1 for new non-custom formats."""
		pf = self._make_print_format()
		self.assertEqual(pf.print_format_builder_beta, 1)
		self.assertEqual(pf.pdf_generator, "PlutoPrint")

	def test_new_custom_format_does_not_set_builder_beta(self):
		"""before_save must NOT enable builder beta for custom HTML formats."""
		# Create the doc directly (without format_data) because _make_print_format
		# always injects format_data, which is in the new dict format and causes
		# extract_images to fail when print_format_builder_beta=0.
		name = f"_Test PFG Custom {frappe.generate_hash(length=6)}"
		pf = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": name,
				"doc_type": "ToDo",
				"print_format_builder_beta": 0,
				"custom_format": 1,
				"standard": "No",
				"html": "<p>custom</p>",
			}
		)
		pf.insert(ignore_permissions=True)
		self.addCleanup(pf.delete, ignore_permissions=True)
		self.assertEqual(pf.print_format_builder_beta, 0)

	def test_report_format_sets_custom_format(self):
		"""before_save should set custom_format=1 when print_format_for=='Report'."""
		report_name = frappe.db.get_value("Report", {"report_type": "Query Report"}, "name")
		if not report_name:
			self.skipTest("No Query Report found in test database")
		pf = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Test PFG Report {frappe.generate_hash(length=6)}",
				"print_format_for": "Report",
				"report": report_name,
				"custom_format": 0,
				"standard": "No",
				"html": "<p>report</p>",
			}
		)
		pf.insert(ignore_permissions=True)
		self.addCleanup(pf.delete, ignore_permissions=True)
		self.assertEqual(pf.custom_format, 1)

	# ------------------------------------------------------------------ #
	# PrintFormatGenerator: HTML preview
	# ------------------------------------------------------------------ #

	def test_get_html_contains_field_value(self):
		"""The rendered HTML must include the document field value."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format()
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)
		self.assertIn(todo.description, html)

	def test_qr_barcode_options(self):
		from frappe.utils.print_format_generator import is_qr_barcode_options

		self.assertTrue(is_qr_barcode_options("qrcode"))
		self.assertTrue(is_qr_barcode_options("QR"))
		self.assertTrue(is_qr_barcode_options('{"format": "qrcode"}'))
		self.assertFalse(is_qr_barcode_options('{"format": "EAN"}'))
		self.assertFalse(is_qr_barcode_options(None))
		self.assertFalse(is_qr_barcode_options("random text"))

	def test_barcode_docfield_with_qr_options_renders_qr(self):
		"""A dragged Barcode docfield whose options ask for a qr code prints one —
		decided by the field, without a barcode_format on the layout element."""
		from unittest.mock import patch

		from frappe.utils.print_format_generator import get_barcode, get_html

		fieldname = f"_test_qr_{frappe.generate_hash(length=6)}"
		qr_field = frappe._dict(fieldname=fieldname, fieldtype="Barcode", options="qrcode", label="QR")

		layout = {
			"sections": [
				{
					"label": "",
					"columns": [
						{
							"label": "",
							"fields": [{"fieldtype": "Barcode", "fieldname": fieldname, "label": "QR"}],
						}
					],
				}
			],
			"header": {"columns": [{"label": "", "fields": []}]},
			"footer": {"columns": [{"label": "", "fields": []}]},
		}
		pf = self._make_print_format(format_data=json.dumps(layout))
		todo = self._make_todo()
		todo.set(fieldname, "HELLO-QR")
		get_field = todo.meta.get_field

		def get_field_with_qr(name):
			return qr_field if name == fieldname else get_field(name)

		with patch.object(todo.meta, "get_field", side_effect=get_field_with_qr):
			html = get_html("ToDo", todo.name, pf.name, doc=todo)
		self.assertIn(get_barcode("HELLO-QR", "QR"), html)
		self.assertNotIn('data-barcode-value="HELLO-QR"', html)

	def test_barcode_value_fills_field_placeholders_with_raw_values(self):
		from frappe.utils.print_format_generator import get_barcode, get_html

		barcode = {
			"fieldtype": "Barcode",
			"fieldname": "_barcode1",
			"custom": 1,
			"barcode_value": "{priority}/{date}",
		}
		print_format = self._make_print_format(
			format_data=json.dumps({"sections": [{"columns": [{"fields": [barcode]}]}]})
		)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc(
			{
				"doctype": "ToDo",
				"description": "Send the Q3 price list to Contoso",
				"priority": "High",
				"date": "2026-02-11",
			}
		).insert()

		self.assertIn(get_barcode("High/2026-02-11"), get_html("ToDo", todo.name, print_format.name))

	def test_screen_preview_is_full_page_width(self):
		"""On screen the preview sheet is the full page width (A4 = 210mm) with the
		margins as padding, so it looks like a page — not the narrow content width."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format()
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)
		self.assertIn("max-width: 210mm !important", html)
		self.assertIn("box-sizing: border-box", html)

	def test_browser_print_keeps_page_margins_on_every_page(self):
		"""Browser print takes its margins from @page, not from body padding: padding
		only applies to the first/last page, so interior pages would lose them."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format(margin_top=20, margin_bottom=20)
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)

		page_rule = html[html.find("@page") : html.find("html, body {", html.find("@page"))]
		self.assertIn("margin-top: 20mm", page_rule)
		self.assertIn("margin-bottom: 20mm", page_rule)
		self.assertNotIn("margin: 0;", page_rule)
		self.assertLess(html.find("@media screen"), html.find("padding: 20mm"))

	def test_top_page_number_sits_above_the_page_margin(self):
		"""A top page number renders flush to the page edge, not below margin_top.
		The header markup absorbs the margin (padding on everything after the page
		number) and flags it so browser.py drops the header page's own marginTop —
		otherwise the margin would be applied twice and the body would shift."""
		from unittest.mock import patch

		from frappe.utils.print_format_generator import PrintFormatGenerator

		todo = self._make_todo()
		letterhead_doc = self._make_letterhead()

		def chrome_options(letterhead=True, **pf_kwargs):
			pf_kwargs.setdefault("margin_top", 12)
			pf_kwargs.setdefault("pdf_generator", "chrome")
			pf = self._make_print_format(**pf_kwargs)
			generator = PrintFormatGenerator(pf, todo, letterhead=letterhead_doc.name if letterhead else None)
			with patch("frappe.utils.pdf.get_chrome_pdf", return_value=b"%PDF-") as chrome_pdf:
				generator.render_pdf()
			return chrome_pdf.call_args.kwargs

		top = chrome_options(page_number="Top Left")
		self.assertTrue(top["options"]["header-includes-top-margin"])
		self.assertIn("padding-top:12.0mm", top["html"])

		# No letterhead and no header template: the page number is still the only
		# thing above the margin, so the margin must still be reserved below it.
		bare = chrome_options(page_number="Top Left", letterhead=False)
		self.assertTrue(bare["options"]["header-includes-top-margin"])
		self.assertIn("padding-top:12.0mm", bare["html"])

		# repeat_header_footer off routes page numbers through the minimal overlay.
		no_repeat = chrome_options(page_number="Top Left", repeat_header_footer=0)
		self.assertTrue(no_repeat["options"]["header-includes-top-margin"])

		for pos in ("Hide", "Bottom Center"):
			opts = chrome_options(page_number=pos)["options"]
			self.assertNotIn("header-includes-top-margin", opts)

		# margin_top 0 has nothing to reserve.
		self.assertNotIn(
			"header-includes-top-margin",
			chrome_options(page_number="Top Left", margin_top=0)["options"],
		)

	def test_render_pdf_prints_one_copy_per_label(self):
		import io

		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator

		print_format = self._make_print_format(
			pdf_generator="PlutoPrint",
			format_data=frappe.as_json(
				{
					"sections": [
						{"columns": [{"fields": [{"fieldtype": "HTML", "html": "Copy: {{ copy_label }}"}]}]}
					]
				}
			),
			copies=[{"label": "Original"}, {"label": "Duplicate"}],
		)
		todo = self._make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		pdf = PrintFormatGenerator(print_format, todo).render_pdf()

		original, duplicate = (page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
		self.assertIn("Copy: Original", original)
		self.assertIn("Copy: Duplicate", duplicate)

	def test_html_block_matches_a_copy_label_with_an_apostrophe(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator

		html = """{% if copy_label == "Customer's Copy" %}Pay within 30 days{% endif %}"""
		print_format = self._make_print_format(
			format_data=frappe.as_json(
				{"sections": [{"columns": [{"fields": [{"fieldtype": "HTML", "html": html}]}]}]}
			),
			copies=[{"label": "Customer's Copy"}],
		)
		todo = self._make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		self.assertIn("Pay within 30 days", PrintFormatGenerator(print_format, todo).get_html_preview())

	def test_copies_are_encrypted_together(self):
		import io

		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator

		print_format = self._make_print_format(
			pdf_generator="PlutoPrint", copies=[{"label": "Original"}, {"label": "Duplicate"}]
		)
		todo = self._make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		pdf = PrintFormatGenerator(print_format, todo).render_pdf(password="s3cret")

		self.assertTrue(PdfReader(io.BytesIO(pdf)).is_encrypted)

	def test_pdf_standard_refuses_several_copies(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		with self.assertRaisesRegex(frappe.ValidationError, "several copies"):
			self._make_print_format(
				pdf_generator="Typst",
				pdf_standard="PDF/A-2b",
				copies=[{"label": "Original"}, {"label": "Duplicate"}],
			)

	def test_render_pdf_encrypts_after_chrome(self):
		"""On the builder path, get_print and attach_print pass a password through to render_pdf.
		Chrome renders without it, and run_after_print encrypts the bytes Chrome returned.
		"""
		import io
		from unittest.mock import patch

		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.test_print_utils import blank_pdf

		pf = self._make_print_format(pdf_generator="chrome")
		todo = self._make_todo()
		generator = PrintFormatGenerator(pf, todo)

		with patch("frappe.utils.pdf.get_chrome_pdf", return_value=blank_pdf()) as chrome_pdf:
			pdf = generator.render_pdf(password="s3cret")

		self.assertNotIn("password", chrome_pdf.call_args.kwargs["options"])
		reader = PdfReader(io.BytesIO(pdf))
		self.assertTrue(reader.is_encrypted)
		self.assertTrue(reader.decrypt("s3cret"))
		self.assertEqual(len(reader.pages), 1)

		with patch("frappe.utils.pdf.get_chrome_pdf", return_value=blank_pdf()) as chrome_pdf:
			pdf = generator.render_pdf()

		self.assertNotIn("password", chrome_pdf.call_args.kwargs["options"])
		self.assertFalse(PdfReader(io.BytesIO(pdf)).is_encrypted)

	def test_bulk_typst_pdf_with_password_is_encrypted(self):
		import io

		from pypdf import PdfReader

		from frappe.utils.print_format import _download_multi_pdf

		print_format = self._make_print_format(pdf_generator="Typst")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc(
			{"doctype": "ToDo", "description": "Send the Q3 price list to Contoso"}
		).insert()

		_download_multi_pdf(
			"ToDo", json.dumps([todo.name]), format=print_format.name, options=json.dumps({"password": "qwe"})
		)

		reader = PdfReader(io.BytesIO(frappe.local.response.filecontent))
		self.assertTrue(reader.decrypt("qwe"))
		self.assertEqual(len(reader.pages), 1)

	def test_bulk_pdf_links_stay_in_their_own_document(self):
		import io

		from pypdf import PdfReader

		from frappe.utils.print_format import _download_multi_pdf

		html = '<a href="#totals">See totals</a>' + "<p>row</p>" * 80 + '<p id="totals">Totals</p>'
		print_format = self._make_print_format(
			pdf_generator="chrome",
			format_data=json.dumps(
				{
					"sections": [
						{
							"columns": [
								{"fields": [{"fieldtype": "HTML", "fieldname": "_html1", "html": html}]}
							]
						}
					]
				}
			),
		)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todos = [
			frappe.get_doc({"doctype": "ToDo", "description": description}).insert().name
			for description in ("Send the Q3 price list to Contoso", "Renew the Fabrikam support contract")
		]

		_download_multi_pdf("ToDo", json.dumps(todos), format=print_format.name, no_letterhead=1)

		reader = PdfReader(io.BytesIO(frappe.local.response.filecontent))
		(first_page, first_target), (second_page, second_target) = (
			(number, reader.get_page_number(annotation.get_object()["/Dest"][0].get_object()))
			for number, page in enumerate(reader.pages)
			for annotation in page.get("/Annots", [])
		)
		self.assertLess(first_page, first_target)
		self.assertLess(first_target, second_page)
		self.assertLess(second_page, second_target)

	def test_typst_pdf_with_password_is_encrypted(self):
		import io

		from pypdf import PdfReader

		print_format = self._make_print_format(pdf_generator="Typst")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc(
			{"doctype": "ToDo", "description": "Send the Q3 price list to Contoso"}
		).insert()

		pdf = frappe.get_print("ToDo", todo.name, print_format=print_format.name, as_pdf=True, password="qwe")

		self.assertTrue(PdfReader(io.BytesIO(pdf)).decrypt("qwe"))

	def test_typst_pdf_standard_writes_pdfa(self):
		import io

		from pypdf import PdfReader

		print_format = self._make_print_format(pdf_generator="Typst", pdf_standard="PDF/A-3b")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc(
			{"doctype": "ToDo", "description": "Send the Q3 price list to Contoso"}
		).insert()

		pdf = frappe.get_print("ToDo", todo.name, print_format=print_format.name, as_pdf=True)

		self.assertIn("/OutputIntents", PdfReader(io.BytesIO(pdf)).trailer["/Root"])

	def test_typst_pdf_standard_refuses_a_password(self):
		print_format = self._make_print_format(pdf_generator="Typst", pdf_standard="PDF/A-3b")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc(
			{"doctype": "ToDo", "description": "Send the Q3 price list to Contoso"}
		).insert()

		with self.assertRaises(frappe.ValidationError):
			frappe.get_print("ToDo", todo.name, print_format=print_format.name, as_pdf=True, password="qwe")

	def test_bulk_print_keeps_a_document_pdfa_cannot_draw(self):
		import io
		from unittest.mock import patch

		import typst
		from pypdf import PdfReader

		from frappe.utils.print_format import _download_multi_pdf

		print_format = self._make_print_format(pdf_generator="Typst", pdf_standard="PDF/A-3b")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "株式会社"}).insert()

		with patch(
			"frappe.utils.typst_emitter.typst_fonts",
			return_value=typst.Fonts(include_system_fonts=False),
		):
			_download_multi_pdf("ToDo", frappe.as_json([todo.name]), format=print_format.name)

		self.assertEqual(len(PdfReader(io.BytesIO(frappe.local.response.filecontent)).pages), 1)

	def test_pdf_standard_throws_for_text_its_font_cannot_draw(self):
		from unittest.mock import patch

		import typst

		print_format = self._make_print_format(pdf_generator="Typst", pdf_standard="PDF/A-3b")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "株式会社"}).insert()

		with (
			patch(
				"frappe.utils.typst_emitter.typst_fonts",
				return_value=typst.Fonts(include_system_fonts=False),
			),
			self.assertRaises(frappe.ValidationError),
		):
			frappe.get_print("ToDo", todo.name, print_format=print_format.name, as_pdf=True)

	def test_permlevel_restricted_fields_are_dropped(self):
		"""A layout may reference permlevel-restricted fields; readers without access
		to that permlevel must not get them in the print output."""
		from unittest.mock import patch

		from frappe.utils.print_format_generator import PrintFormatGenerator

		pf = self._make_print_format()
		todo = self._make_todo()

		layout = json.loads(pf.format_data)
		layout["sections"][0]["columns"][0]["fields"].append(
			{"fieldtype": "Data", "fieldname": "_secret", "label": "Secret"}
		)
		pf.format_data = json.dumps(layout)

		restricted = frappe._dict(fieldname="_secret", fieldtype="Data", permlevel=1, label="Secret")
		get_field = todo.meta.get_field

		def get_field_with_secret(fieldname):
			return restricted if fieldname == "_secret" else get_field(fieldname)

		with patch.object(todo.meta, "get_field", side_effect=get_field_with_secret):
			with patch.object(todo, "has_permlevel_access_to", return_value=False):
				fieldnames = self._layout_fieldnames(PrintFormatGenerator(pf, todo))
			self.assertNotIn("_secret", fieldnames)
			self.assertIn("description", fieldnames)

			with patch.object(todo, "has_permlevel_access_to", return_value=True):
				fieldnames = self._layout_fieldnames(PrintFormatGenerator(pf, todo))
			self.assertIn("_secret", fieldnames)

	def test_permlevel_restricted_block_sources_are_dropped(self):
		"""Repeater and Barcode blocks are dropped when the field they print from is restricted."""
		from unittest.mock import patch

		from frappe.utils.print_format_generator import PrintFormatGenerator

		pf = self._make_print_format()
		todo = self._make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		layout = json.loads(pf.format_data)
		layout["sections"][0]["columns"][0]["fields"] += [
			{"fieldtype": "Repeater", "fieldname": "repeater", "source": "_secret"},
			{"fieldtype": "Barcode", "fieldname": "barcode", "custom": 1, "barcode_field": "_secret"},
		]
		pf.format_data = json.dumps(layout)
		get_field = todo.meta.get_field
		restricted = frappe._dict(permlevel=1)

		with patch.object(
			todo.meta, "get_field", side_effect=lambda f: restricted if f == "_secret" else get_field(f)
		):
			fieldnames = self._layout_fieldnames(PrintFormatGenerator(pf, todo))
		self.assertNotIn("repeater", fieldnames)
		self.assertNotIn("barcode", fieldnames)

	def test_linked_fields_load_the_linked_document_once(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator

		pf = self._make_print_format()
		todo = self._make_todo()
		todo.allocated_to = get_user_by_email("test@example.com")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		generator = PrintFormatGenerator(pf, todo)

		self.assertEqual(generator.resolve_linked_path("allocated_to.email")[0], "test@example.com")
		with self.assertQueryCount(0):
			self.assertEqual(generator.resolve_linked_path("allocated_to.enabled")[0], 1)

	def _layout_fieldnames(self, generator):
		return [
			df.get("fieldname")
			for column in iter_layout_columns(generator.layout)
			for df in column.get("fields", [])
		]

	def test_get_print_degrades_for_deleted_format(self):
		"""A print_format name that no longer exists must not raise DoesNotExistError
		during pdf_generator resolution — it degrades to the Standard render, so
		notifications referencing a removed format still send."""
		from frappe.utils.print_utils import _print_format_doc_or_none

		self.assertIsNone(_print_format_doc_or_none("_No Such Format ZZZ"))
		self.assertIsNone(_print_format_doc_or_none("Standard"))
		self.assertIsNone(_print_format_doc_or_none(None))

	def test_empty_format_name_resolves_to_doctype_default(self):
		"""With no print_format name, printview renders the doctype's default print format,
		so the PDF engine must be picked for that format, not for Standard."""
		from unittest.mock import patch

		from frappe.utils.print_utils import _print_format_doc_or_none, resolve_pdf_generator

		default = self._make_print_format()
		with patch.object(frappe.get_meta("ToDo"), "default_print_format", default.name):
			self.assertEqual(_print_format_doc_or_none(None, "ToDo").name, default.name)
			self.assertEqual(resolve_pdf_generator(_print_format_doc_or_none("", "ToDo")), "PlutoPrint")

	def test_typst_default_format_prints_without_a_format_name(self):
		"""get_print with no format name hands a Typst default format to the Typst hook."""
		from unittest.mock import patch

		from frappe.utils.print_format_generator import PrintFormatGenerator

		default = self._make_print_format(pdf_generator="Typst")
		todo = self._make_todo()
		with (
			patch.object(frappe.get_meta("ToDo"), "default_print_format", default.name),
			patch.object(PrintFormatGenerator, "render_typst_pdf", return_value=b"%PDF-typst"),
		):
			self.assertEqual(frappe.get_print("ToDo", todo.name, as_pdf=True), b"%PDF-typst")

	def test_typst_pdf_skips_the_html_print_view(self):
		from unittest.mock import patch

		from frappe.www import printview

		print_format = self._make_print_format(pdf_generator="Typst")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc(
			{"doctype": "ToDo", "description": "Send the Q3 price list to Contoso"}
		).insert()

		with patch.object(printview, "get_context", wraps=printview.get_context) as get_context:
			frappe.get_print("ToDo", todo.name, print_format.name, as_pdf=True)

		get_context.assert_not_called()

	def test_unknown_pdf_generator_uses_print_settings_default(self):
		from unittest.mock import patch

		from frappe.utils.print_utils import _print_format_doc_or_none, resolve_pdf_generator

		jinja = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Test PFG Jinja {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"custom_format": 1,
				"print_format_type": "Jinja",
				"standard": "No",
				"html": "<p>{{ doc.description }}</p>",
			}
		).insert()
		self.addCleanup(frappe.delete_doc, "Print Format", jinja.name, force=True)
		self.addCleanup(frappe.set_user, "Administrator")

		for value in ("wkhtmltopdf", "no-such-engine"):
			frappe.set_user("Administrator")
			jinja.db_set("pdf_generator", value)
			frappe.clear_document_cache("Print Format", jinja.name)
			frappe.set_user("test@example.com")
			todo = frappe.get_doc({"doctype": "ToDo", "description": "pdf engine fallback"}).insert()
			self.assertEqual(resolve_pdf_generator(_print_format_doc_or_none(jinja.name)), "PlutoPrint")
			self.assertEqual(resolve_pdf_generator(None, value), "PlutoPrint")
			with patch("frappe.utils.pdf.get_plutoprint_pdf", return_value=b"%PDF-") as plutoprint_pdf:
				frappe.get_print("ToDo", todo.name, print_format=jinja.name, as_pdf=True, pdf_generator=value)
			self.assertEqual(plutoprint_pdf.call_args.kwargs["pdf_generator"], "PlutoPrint")

		frappe.set_user("Administrator")
		jinja.reload()
		jinja.save()
		self.assertEqual(jinja.pdf_generator, "chrome")

	def test_jinja_variable_starting_with_on_keeps_plutoprint(self):
		from frappe.utils.print_utils import resolve_pdf_generator

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		jinja = frappe._dict(
			pdf_generator="PlutoPrint",
			html='{%- set ongoing = doc.status == "Open" -%}<p>{{ doc.description }}</p>',
		)
		script = frappe._dict(
			pdf_generator="PlutoPrint", html='<p onclick="print()">{{ doc.description }}</p>'
		)
		self.assertEqual(resolve_pdf_generator(jinja), "PlutoPrint")
		self.assertEqual(resolve_pdf_generator(script), "chrome")

	def test_standard_print_uses_print_settings_default(self):
		from frappe.utils.print_utils import resolve_pdf_generator

		beta = self._make_print_format()
		self.assertEqual(resolve_pdf_generator(None), "PlutoPrint")
		self.assertEqual(resolve_pdf_generator(beta), "PlutoPrint")
		self.assertEqual(resolve_pdf_generator(None, "chrome"), "chrome")

	# ------------------------------------------------------------------ #
	# printpreview: Standard (no format selected) renders the beta default
	# ------------------------------------------------------------------ #

	def test_printpreview_standard_renders_beta_default(self):
		"""With no print_format, /printpreview must render the beta default document
		itself — a full page with a single set of margins — not fall back to the old
		classic wrapper that produced double padding."""
		from frappe.www import printpreview

		todo = self._make_todo()
		frappe.form_dict.doctype = "ToDo"
		frappe.form_dict.name = todo.name
		frappe.form_dict.pop("print_format", None)
		self.addCleanup(lambda: frappe.form_dict.pop("doctype", None))
		self.addCleanup(lambda: frappe.form_dict.pop("name", None))

		context = frappe._dict()
		printpreview.get_context(context)

		self.assertIn("print-format-doc", context.body)
		self.assertNotIn("print-format-preview", context.body)

	# ------------------------------------------------------------------ #
	# render_jinja_template: whitelisted endpoint
	# ------------------------------------------------------------------ #

	def test_render_jinja_template_basic(self):
		"""render_jinja_template should render {{ doc.description }} correctly."""
		from frappe.utils.print_format_generator import render_jinja_template

		todo = self._make_todo()
		result = render_jinja_template("{{ doc.description }}", "ToDo", todo.name)
		self.assertEqual(result, todo.description)

	def test_render_jinja_template_sandbox_blocks_dunder(self):
		"""The Jinja sandbox must reject dunder attribute access (SSTI guard)."""
		from frappe.utils.print_format_generator import render_jinja_template

		todo = self._make_todo()
		with self.assertRaises(Exception):
			# SandboxedEnvironment raises SecurityError on .__class__.__bases__
			render_jinja_template("{{ doc.__class__.__bases__ }}", "ToDo", todo.name)

	def test_check_conditions_evaluates_a_bounded_distinct_batch(self):
		"""The builder asks for every visible_if at once: each distinct expression
		gets a verdict or an error, blanks are skipped, and the batch is capped."""
		from frappe.utils.print_format_generator import MAX_CONDITIONS, check_conditions

		todo = self._make_todo()
		result = check_conditions(
			"ToDo",
			todo.name,
			["doc.status == 'Open'", "doc.status == 'Open'", "doc.nope(", ""],
		)
		self.assertEqual(result["doc.status == 'Open'"], {"visible": True})
		self.assertIn("error", result["doc.nope("])
		self.assertEqual(len(result), 2)

		flood = [f"doc.idx == {i}" for i in range(MAX_CONDITIONS + 50)]
		self.assertEqual(len(check_conditions("ToDo", todo.name, flood)), MAX_CONDITIONS)

	def test_check_conditions_lists_the_rows_that_print(self):
		"""A row condition answers with the rows the print keeps: a broken one keeps every
		row, and anything that is not a table of the document is ignored."""
		from frappe.utils.print_format_generator import check_conditions

		contact = self._make_contact_with_email()
		result = check_conditions(
			"Contact",
			contact.name,
			[],
			[
				["email_ids", "row.email_id == 'pfg@example.com'"],
				["email_ids", "row.email_id == 'other@example.com'"],
				["email_ids", "row.nope("],
				["first_name", "row.idx"],
			],
		)
		printed = {"rows": {"email_ids": [contact.email_ids[0].name]}}
		self.assertEqual(result["row.email_id == 'pfg@example.com'"], printed)
		self.assertEqual(result["row.email_id == 'other@example.com'"], {"rows": {"email_ids": []}})
		self.assertEqual(result["row.nope("], printed)
		self.assertNotIn("row.idx", result)

	# ------------------------------------------------------------------ #
	# PrintFormatGenerator: section / zone rendering
	# ------------------------------------------------------------------ #

	def test_overlay_zone_wrapper_matches_the_html_page(self):
		"""The Chrome overlay must nest a zone exactly like print_format.html: one
		section div carrying the zone class, and a footer labelled as a footer."""
		from frappe.utils.print_format_generator import PrintFormatGenerator

		pf = self._make_print_format()
		todo = self._make_todo()
		section = {"columns": [{"fields": [{"fieldtype": "Data", "fieldname": "description", "label": "D"}]}]}
		generator = PrintFormatGenerator(pf.name, todo)
		html = generator._render_zone_section(section, todo, "document-footer-content")

		self.assertIn('class="section document-footer-content"', html)
		self.assertEqual(html.count("document-footer-content"), 1)
		self.assertNotIn("document-header-content", html)
		self.assertNotIn('class="section "', generator._render_zone_section(section, todo))

	def test_zone_section_renders_field_values(self):
		"""_render_zone_section should produce HTML containing field values from doc."""
		from frappe.utils.print_format_generator import PrintFormatGenerator

		pf = self._make_print_format()
		todo = self._make_todo()
		generator = PrintFormatGenerator(pf.name, todo)

		section = {
			"label": "Test",
			"columns": [
				{
					"fields": [
						{
							"fieldtype": "Data",
							"fieldname": "description",
							"label": "Description",
							"show_label": "show",
						}
					]
				}
			],
		}
		html = generator._render_zone_section(section, todo)
		self.assertIn(todo.description, html)

	def test_zone_static_text_prints_page_numbers(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator

		pf = self._make_print_format()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = self._make_todo()
		section = {
			"columns": [{"fields": [{"fieldtype": "Static Text", "text": "Page {page} of {page_count}"}]}]
		}
		html = PrintFormatGenerator(pf.name, todo)._render_zone_section(section, todo)
		self.assertIn('Page <span class="page"></span> of <span class="topage"></span>', html)

	def test_letterhead_resolution_precedence(self):
		"""Beta renders resolve a letter head like templates do, with the layout's own choice on top."""
		from frappe.utils.print_format_generator import PrintFormatGenerator

		def make_lh(is_default=0):
			lh = frappe.get_doc(
				{
					"doctype": "Letter Head",
					"letter_head_name": f"_Test LH {frappe.generate_hash(length=6)}",
					"source": "HTML",
					"content": "<p>letterhead</p>",
					"is_default": is_default,
				}
			).insert(ignore_permissions=True)
			self.addCleanup(lh.delete, ignore_permissions=True)
			return lh.name

		site_default, from_layout, explicit = make_lh(is_default=1), make_lh(), make_lh()
		pf = self._make_print_format()
		todo = self._make_todo()

		def resolved(**kwargs):
			return (PrintFormatGenerator(pf.name, todo, **kwargs).letterhead or {}).get("name")

		# nothing named anywhere: the site default, as templates do
		self.assertEqual(resolved(no_letterhead=0), site_default)
		self.assertIsNone(resolved(no_letterhead=1))

		# the document's own field outranks the site default
		todo.letter_head = from_layout
		self.assertEqual(resolved(no_letterhead=0), from_layout)
		todo.letter_head = None

		# a layout that names one outranks the document
		layout = json.loads(pf.format_data)
		layout["letter_head"] = from_layout
		pf.db_set("format_data", json.dumps(layout), update_modified=False)
		frappe.clear_cache()
		self.assertEqual(resolved(no_letterhead=0), from_layout)

		# an explicit argument outranks everything, and "no" still wins
		self.assertEqual(resolved(letterhead=explicit, no_letterhead=0), explicit)
		self.assertIsNone(resolved(letterhead=explicit, no_letterhead=1))

		# a deleted letter head degrades instead of raising
		todo.letter_head = "_Test LH Deleted"
		layout.pop("letter_head")
		pf.db_set("format_data", json.dumps(layout), update_modified=False)
		frappe.clear_cache()
		self.assertIsNone(resolved(no_letterhead=0))

	def test_download_pdf_without_format_uses_the_doctype_default(self):
		"""An omitted print_format means the doctype's default, matching
		frappe.utils.print_format.download_pdf; "Standard" means the built-in one."""
		from unittest.mock import patch

		from frappe.custom.doctype.property_setter.property_setter import make_property_setter
		from frappe.utils.print_format_generator import PrintFormatGenerator, download_pdf

		todo = self._make_todo()
		classic = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Test Default Classic {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"custom_format": 1,
				"html": "<div>classic</div>",
			}
		).insert()
		self.addCleanup(frappe.delete_doc, "Print Format", classic.name, force=True)
		ps = make_property_setter(
			"ToDo", None, "default_print_format", classic.name, "Data", for_doctype=True
		)
		self.addCleanup(frappe.delete_doc, "Property Setter", ps.name, force=True)
		self.addCleanup(frappe.clear_cache, doctype="ToDo")
		frappe.clear_cache(doctype="ToDo")

		with patch("frappe.utils.print_format.download_pdf") as jinja:
			download_pdf("ToDo", todo.name)
		self.assertEqual(jinja.call_args.kwargs["format"], classic.name)

		with (
			patch("frappe.utils.print_format.download_pdf") as jinja,
			patch.object(PrintFormatGenerator, "render_pdf", return_value=b""),
		):
			download_pdf("ToDo", todo.name, print_format="Standard")
		jinja.assert_not_called()

	def test_section_justify_only_emits_known_modes(self):
		"""justify names a CSS class, so a layout can't smuggle markup through it."""
		from frappe.utils.print_format_generator import get_html

		layout = {
			"sections": [
				{"justify": 'x" onmouseover="alert(1)', "columns": [{"fields": []}]},
				{
					"justify": "space-between",
					"columns": [{"fields": [{"fieldtype": "Data", "fieldname": "description"}]}],
				},
			],
			"header": {"justify": 'x" onmouseover="alert(1)', "columns": [{"fields": []}]},
			"footer": {"columns": [{"fields": []}]},
		}
		pf = self._make_print_format(format_data=json.dumps(layout))
		html = get_html("ToDo", self._make_todo().name, pf.name)

		self.assertNotIn("onmouseover", html)
		self.assertIn("row-col-space-between", html)

	def test_section_padding_in_html(self):
		"""Padding set on a section should appear as an inline style in the HTML."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format(
			format_data=json.dumps(
				{
					"sections": [
						{
							"label": "Padded",
							"padding": {"top": 16, "right": 8, "bottom": 16, "left": 8},
							"columns": [
								{
									"fields": [
										{
											"fieldtype": "Data",
											"fieldname": "description",
											"label": "Description",
										}
									]
								}
							],
						}
					],
					"header": {"columns": [{"label": "", "fields": []}]},
					"footer": {"columns": [{"label": "", "fields": []}]},
				}
			)
		)
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)
		# Padding values must appear as inline style on the section wrapper
		self.assertIn("16px", html)

	# ------------------------------------------------------------------ #
	# Table layout (field_borders) + font size
	# ------------------------------------------------------------------ #

	def _grid_format_data(self, **section):
		return json.dumps(
			{
				"sections": [
					{
						"label": "Grid",
						"field_borders": True,
						"columns": [
							{
								"fields": [
									{"fieldtype": "Data", "fieldname": "description", "label": "Description"}
								]
							}
						],
						**section,
					}
				],
				"header": {"columns": [{"label": "", "fields": []}]},
				"footer": {"columns": [{"label": "", "fields": []}]},
			}
		)

	def test_field_borders_renders_grid_class(self):
		"""A section with field_borders should render the section--grid class."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format(format_data=self._grid_format_data())
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)
		self.assertIn("section--grid", html)

	def test_field_borders_renders_cell_padding_var(self):
		"""cell_padding on a grid section should render the --pfb-cell-pad CSS variable."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format(format_data=self._grid_format_data(cell_padding=12))
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)
		self.assertIn("--pfb-cell-pad:12px", html)

	def test_font_size_rendered_as_px(self):
		"""font_size should be rendered in px so the print output matches the builder preview."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format(font_size=18)
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)
		self.assertIn("font-size: 18px", html)

	def test_section_style_is_escaped(self):
		"""A crafted section background must be escaped so it cannot break out of the style attribute."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format(
			format_data=self._grid_format_data(field_borders=False, background='red;"><b>PWN</b>')
		)
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)
		self.assertIn("background:red", html)
		self.assertNotIn('"><b>PWN</b>', html)

	# ------------------------------------------------------------------ #
	# Custom style (per-component inline CSS)
	# ------------------------------------------------------------------ #

	def _custom_style_format_data(self, field_style=None, section_style=None):
		section = {
			"label": "Styled",
			"columns": [
				{
					"fields": [
						{
							"fieldtype": "Data",
							"fieldname": "description",
							"label": "Description",
							**({"custom_style": field_style} if field_style else {}),
						}
					]
				}
			],
		}
		if section_style:
			section["custom_style"] = section_style
		return json.dumps(
			{
				"sections": [section],
				"header": {"columns": [{"label": "", "fields": []}]},
				"footer": {"columns": [{"label": "", "fields": []}]},
			}
		)

	def test_custom_style_in_html(self):
		"""custom_style renders as an inline style on every component root."""
		from frappe.utils.print_format_generator import get_html

		todo = self._make_todo()

		with self.subTest("field"):
			pf = self._make_print_format(
				format_data=self._custom_style_format_data(
					field_style="border: 1px solid #123456; padding: 6px"
				)
			)
			html = get_html("ToDo", todo.name, pf.name)
			self.assertIn("border: 1px solid #123456; padding: 6px", html)

		with self.subTest("section"):
			pf = self._make_print_format(
				format_data=self._custom_style_format_data(section_style="border-radius: 9px")
			)
			html = get_html("ToDo", todo.name, pf.name)
			self.assertIn("border-radius: 9px", html)

		with self.subTest("blocks"):
			pf = self._make_print_format(
				format_data=json.dumps(
					{
						"sections": [
							{
								"label": "Blocks",
								"columns": [
									{
										"fields": [
											{
												"fieldtype": "HTML",
												"fieldname": "_html1",
												"html": "<p>hello</p>",
												"custom_style": "margin-top: 11px",
											},
											{
												"fieldtype": "Spacer",
												"fieldname": "_spacer1",
												"custom_style": "height: 33px",
											},
											{
												"fieldtype": "Divider",
												"fieldname": "_divider1",
												"custom_style": "border-bottom-color: #123456",
											},
										]
									}
								],
							}
						],
						"header": {"columns": [{"label": "", "fields": []}]},
						"footer": {"columns": [{"label": "", "fields": []}]},
					}
				)
			)
			html = get_html("ToDo", todo.name, pf.name)
			self.assertIn("margin-top: 11px", html)
			self.assertIn("height: 1em;height: 33px", html)
			self.assertIn("border-bottom-color: #123456", html)

		contact = self._make_contact_with_email()

		with self.subTest("table"):
			pf = frappe.get_doc(
				{
					"doctype": "Print Format",
					"name": f"_Test PFG Contact {frappe.generate_hash(length=6)}",
					"doc_type": "Contact",
					"print_format_builder_beta": 1,
					"custom_format": 0,
					"standard": "No",
					"format_data": json.dumps(
						{
							"sections": [
								{
									"label": "Emails",
									"columns": [
										{
											"fields": [
												{
													"fieldtype": "Table",
													"fieldname": "email_ids",
													"label": "Emails",
													"custom_style": "margin-top: 27px",
													"table_columns": [
														{
															"fieldname": "email_id",
															"label": "Email",
															"width": 100,
														}
													],
												}
											]
										}
									],
								}
							],
							"header": {"columns": [{"label": "", "fields": []}]},
							"footer": {"columns": [{"label": "", "fields": []}]},
						}
					),
				}
			)
			pf.insert(ignore_permissions=True)
			self.addCleanup(pf.delete, ignore_permissions=True)
			html = get_html("Contact", contact.name, pf.name)
			self.assertIn('style="margin-top: 27px"', html)

		with self.subTest("repeater"):
			pf = self._make_repeater_format(
				columns=[{"template": [{"t": "f", "v": "email_id"}], "align": "left"}],
				custom_style="padding: 13px",
			)
			html = get_html("Contact", contact.name, pf.name)
			self.assertIn('style="padding: 13px"', html)

	def test_custom_style_is_escaped(self):
		"""A crafted custom_style must not break out of the style attribute."""
		from frappe.utils.print_format_generator import get_html

		todo = self._make_todo()

		with self.subTest("field"):
			pf = self._make_print_format(
				format_data=self._custom_style_format_data(field_style='color:red;"><b>PWN</b>')
			)
			html = get_html("ToDo", todo.name, pf.name)
			self.assertIn("color:red", html)
			self.assertNotIn('"><b>PWN</b>', html)

		with self.subTest("section"):
			pf = self._make_print_format(
				format_data=self._custom_style_format_data(section_style='border:1px;"><b>PWN</b>')
			)
			html = get_html("ToDo", todo.name, pf.name)
			self.assertIn("border:1px", html)
			self.assertNotIn('"><b>PWN</b>', html)

	# ------------------------------------------------------------------ #
	# Label / value colors (Format settings)
	# ------------------------------------------------------------------ #

	def test_label_color_rendered_in_css(self):
		"""A label_color set on the print format emits a label color override rule."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format(label_color="#c0392b")
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)
		self.assertIn(
			".print-format-doc .field .label,\n.print-format-doc .field.left-right .label,\n.print-format-doc .field.field-inline .label {\n\tcolor: #c0392b;\n}",
			html,
		)

	def test_value_color_rendered_in_css(self):
		"""A value_color set on the print format emits a value color override rule."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format(value_color="#1a5fb4")
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)
		self.assertIn(
			".print-format-doc .field .value,\n.print-format-doc .field.left-right .value,\n.print-format-doc .field.field-inline .value {\n\tcolor: #1a5fb4;\n}",
			html,
		)

	def test_non_hex_color_rejected(self):
		"""Colors that are not #RRGGBB hex codes are rejected on save."""
		with self.assertRaises(frappe.ValidationError):
			self._make_print_format(label_color="red; } * { display: none")

	def test_repeater_column_invalid_color_and_align_ignored(self):
		"""Repeater column color/align values outside the whitelist render nothing."""
		from frappe.utils.print_format_generator import get_html

		contact = self._make_contact_with_email()
		pf = self._make_repeater_format(
			columns=[
				{
					"template": [{"t": "f", "v": "email_id"}],
					"align": "up; position:fixed",
					"color": "red; } * { display: none",
				}
			]
		)
		html = get_html("Contact", contact.name, pf.name)
		self.assertNotIn("position:fixed", html)
		self.assertNotIn("* { display: none", html)
		self.assertIn('class="pfb-repeater-cell" style="text-align: left"', html)

	def test_table_column_header_falls_back_to_fieldname_only_without_a_label(self):
		"""A child-table column with no label prints its fieldname, a cleared label prints empty."""
		import re

		from frappe.utils.print_format_generator import get_html

		contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": f"_Test PFG {frappe.generate_hash(length=6)}",
				"email_ids": [{"email_id": "pfg@example.com", "is_primary": 1}],
			}
		)
		contact.insert(ignore_permissions=True)
		self.addCleanup(contact.delete, ignore_permissions=True)

		pf = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Test PFG Contact {frappe.generate_hash(length=6)}",
				"doc_type": "Contact",
				"print_format_builder_beta": 1,
				"custom_format": 0,
				"standard": "No",
				"format_data": json.dumps(
					{
						"sections": [
							{
								"label": "Emails",
								"columns": [
									{
										"fields": [
											{
												"fieldtype": "Table",
												"fieldname": "email_ids",
												"label": "Emails",
												"table_columns": [
													{"fieldname": "email_id", "width": 70},
													{"fieldname": "is_primary", "label": "", "width": 30},
												],
											}
										]
									}
								],
							}
						],
						"header": {"columns": [{"label": "", "fields": []}]},
						"footer": {"columns": [{"label": "", "fields": []}]},
					}
				),
			}
		)
		pf.insert(ignore_permissions=True)
		self.addCleanup(pf.delete, ignore_permissions=True)

		html = get_html("Contact", contact.name, pf.name)
		headings = [h.strip() for h in re.findall(r"<th class=\"column-header[^>]*>(.*?)</th>", html, re.S)]
		self.assertEqual(headings, ["email_id", ""])

	# ------------------------------------------------------------------ #
	# Repeater block
	# ------------------------------------------------------------------ #

	def _make_contact_with_email(self):
		contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": f"_Test PFG {frappe.generate_hash(length=6)}",
				"email_ids": [{"email_id": "pfg@example.com", "is_primary": 1}],
			}
		)
		contact.insert(ignore_permissions=True)
		self.addCleanup(contact.delete, ignore_permissions=True)
		return contact

	def _make_repeater_format(
		self, label="", columns=None, omit_repeater_columns=False, section_label="", **field_extra
	):
		name = f"_Test PFG Rep {frappe.generate_hash(length=6)}"
		repeater_field = {
			"fieldtype": "Repeater",
			"fieldname": "rep1",
			"label": label,
			"source": "email_ids",
			**field_extra,
		}
		if not omit_repeater_columns:
			repeater_field["repeater_columns"] = columns or []
		pf = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": name,
				"doc_type": "Contact",
				"print_format_builder_beta": 1,
				"custom_format": 0,
				"standard": "No",
				"format_data": json.dumps(
					{
						"sections": [
							{
								"label": section_label,
								"columns": [{"fields": [repeater_field]}],
							}
						],
						"header": {"columns": [{"label": "", "fields": []}]},
						"footer": {"columns": [{"label": "", "fields": []}]},
					}
				),
			}
		)
		pf.insert(ignore_permissions=True)
		self.addCleanup(pf.delete, ignore_permissions=True)
		return pf

	def test_labeled_section_with_only_repeater(self):
		"""A labeled section whose only field is a repeater renders when the source
		has rows and stays hidden when it does not."""
		from frappe.utils.print_format_generator import get_html

		contact = self._make_contact_with_email()

		with self.subTest("renders when source has rows"):
			pf = self._make_repeater_format(
				columns=[{"template": [{"t": "f", "v": "email_id"}], "align": "left"}],
				section_label="Emails Section",
			)
			html = get_html("Contact", contact.name, pf.name)
			self.assertIn("Emails Section", html)
			self.assertIn('<div class="pfb-repeater"', html)

		with self.subTest("hidden when source is empty"):
			pf = self._make_repeater_format(
				columns=[{"template": [{"t": "f", "v": "number"}], "align": "left"}],
				section_label="Phones Section",
				source="phone_nos",
			)
			html = get_html("Contact", contact.name, pf.name)
			self.assertNotIn("Phones Section", html)

	def test_repeater_renders_templated_rows(self):
		"""A repeater renders each child row via its column token templates."""
		from frappe.utils.print_format_generator import get_html

		contact = self._make_contact_with_email()
		pf = self._make_repeater_format(
			columns=[
				{
					"template": [{"t": "s", "v": "Email: "}, {"t": "f", "v": "email_id"}],
					"align": "left",
				}
			]
		)
		html = get_html("Contact", contact.name, pf.name)
		self.assertIn("pfb-repeater", html)
		self.assertIn('Email: <span dir="ltr">pfg@example.com</span>', html)

	def test_left_to_right_values_keep_their_order_in_a_right_to_left_print(self):
		from frappe.utils.jinja_globals import isolate_direction

		html = "<div><p>14-inch <b>laptop</b>.</p><p>فاتورة 14</p></div>"
		self.assertEqual(isolate_direction(html), html)
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		frappe.local.lang = "ar"
		self.assertEqual(
			isolate_direction(html),
			'<div><p><span dir="ltr">14-inch <b>laptop</b>.</span></p><p>فاتورة 14</p></div>',
		)
		self.assertEqual(
			isolate_direction("Deliver <b>now.<br>(هام) الدفع.</b><br>-14.00"),
			'<span dir="ltr">Deliver <b>now.</b></span><br/><b>(هام) الدفع.</b><br/><span dir="ltr">-14.00</span>',
		)
		self.assertEqual(isolate_direction("-14.00"), '<span dir="ltr">-14.00</span>')
		self.assertEqual(isolate_direction("a &lt;b&gt;"), '<span dir="ltr">a &lt;b&gt;</span>')

	def test_repeater_with_missing_columns_key_does_not_crash(self):
		"""A repeater whose source is set but with no repeater_columns key must not raise."""
		from frappe.utils.print_format_generator import get_html

		contact = self._make_contact_with_email()
		pf = self._make_repeater_format(omit_repeater_columns=True)
		html = get_html("Contact", contact.name, pf.name)
		self.assertIn("pfb-repeater", html)

	def test_repeater_column_values_are_escaped(self):
		"""A crafted column align/text token must be escaped so it cannot inject markup."""
		from frappe.utils.print_format_generator import get_html

		contact = self._make_contact_with_email()
		pf = self._make_repeater_format(
			columns=[
				{
					"template": [{"t": "s", "v": '"><b>PWN</b>'}],
					"align": '"><b>PWN</b>',
				}
			]
		)
		html = get_html("Contact", contact.name, pf.name)
		self.assertNotIn('"><b>PWN</b>', html)

	def test_repeater_column_width_rendered(self):
		"""A repeater column width emits a colgroup <col> with a width percentage."""
		from frappe.utils.print_format_generator import get_html

		contact = self._make_contact_with_email()
		pf = self._make_repeater_format(
			columns=[
				{"template": [{"t": "f", "v": "email_id"}], "align": "left", "width": 40},
				{"template": [{"t": "f", "v": "email_id"}], "align": "left"},
			]
		)
		html = get_html("Contact", contact.name, pf.name)
		self.assertIn("<colgroup>", html)
		self.assertIn("width: 40%", html)

	def test_repeater_column_color_rendered(self):
		"""A repeater column color is rendered as an inline color on the cell."""
		from frappe.utils.print_format_generator import get_html

		contact = self._make_contact_with_email()
		pf = self._make_repeater_format(
			columns=[{"template": [{"t": "f", "v": "email_id"}], "align": "left", "color": "#C0392B"}]
		)
		html = get_html("Contact", contact.name, pf.name)
		self.assertIn('style="text-align: left; color: #C0392B"', html)

	def test_left_right_field_gets_justify_class(self):
		"""A left-right field with label_justify emits the field-justify-* class."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format(
			format_data=json.dumps(
				{
					"sections": [
						{
							"label": "",
							"field_orientation": "left-right",
							"columns": [
								{
									"fields": [
										{
											"fieldtype": "Data",
											"fieldname": "description",
											"label": "Desc",
											"label_justify": "space-between",
										}
									]
								}
							],
						}
					],
					"header": {"columns": [{"label": "", "fields": []}]},
					"footer": {"columns": [{"label": "", "fields": []}]},
				}
			)
		)
		todo = self._make_todo()
		html = get_html("ToDo", todo.name, pf.name)
		self.assertIn("field-justify-space-between", html)

	def _make_submittable_doc(self, target_docstatus=0):
		"""Create a submittable doctype + one document at the requested docstatus."""
		from frappe.core.doctype.doctype.test_doctype import new_doctype

		dt = new_doctype(
			is_submittable=1,
			fields=[{"label": "Title", "fieldname": "title", "fieldtype": "Data"}],
		).insert(ignore_permissions=True)

		doc = frappe.new_doc(dt.name)
		doc.title = "Doc Title"
		doc.insert(ignore_permissions=True)
		if target_docstatus >= 1:
			doc.submit()
		if target_docstatus == 2:
			doc.cancel()
		return doc

	def _render_standard(self, doc):
		from frappe.www.printview import get_html_and_style

		return get_html_and_style(doc=doc.as_json(), print_format="Standard", no_letterhead=1)["html"] or ""

	def test_draft_heading_rendered(self):
		"""A draft submittable document prints the DRAFT heading."""
		doc = self._make_submittable_doc(0)
		with self.change_settings("Print Settings", allow_print_for_draft=1, add_draft_heading=1):
			html = self._render_standard(doc)
		self.assertIn('document-status="draft"', html)

	def test_draft_heading_suppressed_by_print_setting(self):
		"""add_draft_heading=0 hides the DRAFT heading even for a draft document."""
		doc = self._make_submittable_doc(0)
		with self.change_settings("Print Settings", allow_print_for_draft=1, add_draft_heading=0):
			html = self._render_standard(doc)
		# bare "document-status" also matches the CSS selector, so assert on the banner markup
		self.assertNotIn('document-status="draft"', html)

	def test_cancelled_heading_rendered(self):
		"""A cancelled document prints the CANCELLED heading (not gated by a setting)."""
		doc = self._make_submittable_doc(2)
		with self.change_settings("Print Settings", allow_print_for_cancelled=1):
			html = self._render_standard(doc)
		self.assertIn('document-status="cancelled"', html)

	def test_submitted_doc_has_no_status_heading(self):
		"""A submitted document has neither DRAFT nor CANCELLED heading."""
		html = self._render_standard(self._make_submittable_doc(1))
		self.assertNotIn('document-status="draft"', html)
		self.assertNotIn('document-status="cancelled"', html)

	def test_typst_draft_heading_rendered(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		doc = self._make_submittable_doc(0)
		print_format = self._make_print_format(doc_type=doc.doctype, pdf_generator="Typst")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		with self.change_settings("Print Settings", add_draft_heading=1):
			source, _assets = TypstEmitter(PrintFormatGenerator(print_format, doc)).emit()
		self.assertIn('"DRAFT"', source)

	def test_typst_cancelled_heading_rendered(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		doc = self._make_submittable_doc(2)
		print_format = self._make_print_format(doc_type=doc.doctype, pdf_generator="Typst")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		source, _assets = TypstEmitter(PrintFormatGenerator(print_format, doc)).emit()
		self.assertIn('"CANCELLED"', source)

	def test_draft_print_blocked_when_not_allowed(self):
		"""The new renderer enforces the draft-print guard on the beta path."""
		doc = self._make_submittable_doc(0)
		with self.change_settings("Print Settings", allow_print_for_draft=0):
			self.assertRaises(frappe.PermissionError, self._render_standard, doc)

	def test_download_pdf_blocked_for_draft(self):
		"""download_pdf refuses to render a draft when printing drafts is disallowed."""
		from frappe.utils.print_format_generator import download_pdf

		doc = self._make_submittable_doc(0)
		with self.change_settings("Print Settings", allow_print_for_draft=0):
			self.assertRaises(frappe.PermissionError, download_pdf, doc.doctype, doc.name, "Standard")

	def test_attach_print_beta_blocks_draft(self):
		"""attach_print's beta branch enforces the draft guard before rendering."""
		doc = self._make_submittable_doc(0)
		pf = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Test PFG Sub {frappe.generate_hash(length=6)}",
				"doc_type": doc.doctype,
				"print_format_builder_beta": 1,
				"custom_format": 0,
				"standard": "No",
				"format_data": json.dumps(
					{
						"sections": [
							{
								"label": "",
								"columns": [
									{"label": "", "fields": [{"fieldtype": "Data", "fieldname": "title"}]}
								],
							}
						],
						"header": {"columns": [{"label": "", "fields": []}]},
						"footer": {"columns": [{"label": "", "fields": []}]},
					}
				),
			}
		).insert(ignore_permissions=True)
		self.addCleanup(pf.delete, ignore_permissions=True)
		with self.change_settings("Print Settings", allow_print_for_draft=0, send_print_as_pdf=1):
			self.assertRaises(
				frappe.PermissionError, frappe.attach_print, doc.doctype, doc.name, print_format=pf.name
			)

	# ------------------------------------------------------------------ #
	# empty child-table column pruning (new renderer)
	# ------------------------------------------------------------------ #

	def test_empty_child_table_columns_pruned(self):
		"""Columns blank in every row are dropped; populated columns are kept."""
		from frappe.core.doctype.doctype.test_doctype import new_doctype

		child = new_doctype(
			istable=1,
			fields=[
				{"label": "Col A", "fieldname": "col_a", "fieldtype": "Data"},
				{"label": "Col B", "fieldname": "col_b", "fieldtype": "Data"},
			],
		).insert(ignore_permissions=True)

		parent = new_doctype(
			fields=[{"label": "Items", "fieldname": "items", "fieldtype": "Table", "options": child.name}],
		).insert(ignore_permissions=True)

		doc = frappe.new_doc(parent.name)
		doc.append("items", {"col_a": "filled", "col_b": ""})
		doc.append("items", {"col_a": "more", "col_b": ""})
		doc.insert(ignore_permissions=True)

		html = self._render_standard(doc)
		self.assertIn("Col A", html)
		self.assertNotIn("Col B", html)

	def test_show_label_colon_setting(self):
		"""Print Format ▸ show_label_colon toggles the classic colon body class."""
		from frappe.utils.print_format_generator import get_html

		pf = self._make_print_format()
		todo = self._make_todo()

		body = get_html("ToDo", todo.name, pf.name).split("<body", 1)[1][:200]
		self.assertNotIn("show-label-colon", body)

		pf.db_set("show_label_colon", 1)
		body = get_html("ToDo", todo.name, pf.name).split("<body", 1)[1][:200]
		self.assertIn("show-label-colon", body)

	def test_show_label_colon_is_per_format(self):
		"""One format opting in must not put colons on another."""
		from frappe.utils.print_format_generator import get_html

		plain = self._make_print_format()
		with_colon = self._make_print_format(show_label_colon=1)
		todo = self._make_todo()

		self.assertIn(
			"show-label-colon", get_html("ToDo", todo.name, with_colon.name).split("<body", 1)[1][:200]
		)
		self.assertNotIn(
			"show-label-colon", get_html("ToDo", todo.name, plain.name).split("<body", 1)[1][:200]
		)

	# ------------------------------------------------------------------ #
	# repeating letterhead header / footer (repeat_header_footer setting)
	# ------------------------------------------------------------------ #

	def _make_letterhead(self):
		"""Create a Letter Head with distinct header + footer markers."""
		lh = frappe.get_doc(
			{
				"doctype": "Letter Head",
				"letter_head_name": f"_Test PFG LH {frappe.generate_hash(length=6)}",
				"source": "HTML",
				"content": '<div class="pfg-lh">LETTERHEAD_TOP</div>',
				"footer": '<div class="pfg-lf">LETTERHEAD_BOTTOM</div>',
			}
		)
		lh.insert(ignore_permissions=True)
		self.addCleanup(lh.delete, ignore_permissions=True)
		return lh

	def test_repeat_header_footer_on_repeats_letterhead_every_page(self):
		"""With repeat_header_footer enabled, the letterhead header and footer are placed
		in the #header-html / #footer-html overlay divs that Chrome stamps on every page,
		and are NOT also rendered inline in the body (which would appear once only)."""
		from frappe.utils.print_format_generator import PrintFormatGenerator

		lh = self._make_letterhead()
		pf = self._make_print_format()
		todo = self._make_todo()

		with self.change_settings("Print Settings", repeat_header_footer=1):
			gen = PrintFormatGenerator(pf.name, todo, lh.name)
			gen._build_html_for_chrome()

		self.assertIn('id="header-html"', gen.context.header)
		self.assertIn("LETTERHEAD_TOP", gen.context.header)
		self.assertIn('id="footer-html"', gen.context.footer)
		self.assertIn("LETTERHEAD_BOTTOM", gen.context.footer)
		self.assertEqual(gen.context.chrome_layout_header, "")
		self.assertEqual(gen.context.chrome_layout_footer, "")

	def test_first_page_header_prints_once_in_the_body(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator

		lh = self._make_letterhead()
		pf = self._make_print_format(
			format_data=json.dumps({"header": {"columns": [], "show_on": "first_page"}, "sections": []})
		)
		todo = self._make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with self.change_settings("Print Settings", repeat_header_footer=1):
			gen = PrintFormatGenerator(pf.name, todo, lh.name)
			gen._build_html_for_chrome()

		self.assertIn("LETTERHEAD_TOP", gen.context.chrome_layout_header)
		self.assertNotIn("LETTERHEAD_TOP", gen.context.header)

	def test_first_page_header_keeps_its_page_number(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator

		page_no = {"fieldtype": "Static Text", "text": "Page {page}"}
		header = {"columns": [{"label": "", "fields": [page_no]}], "show_on": "first_page"}
		pf = self._make_print_format(format_data=json.dumps({"header": header, "sections": []}))
		todo = self._make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		gen = PrintFormatGenerator(pf.name, todo)
		gen._build_html_for_chrome()

		self.assertIn('<span class="page">', gen.context.header)
		self.assertEqual(gen.context.chrome_layout_header, "")

	def test_header_printed_once_keeps_its_page_number(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator

		page_no = {"fieldtype": "Static Text", "text": "Page {page}"}
		header = {"columns": [{"label": "", "fields": [page_no]}]}
		pf = self._make_print_format(format_data=json.dumps({"header": header, "sections": []}))
		todo = self._make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with self.change_settings("Print Settings", repeat_header_footer=0):
			gen = PrintFormatGenerator(pf.name, todo)
			gen._build_html_for_chrome()

		self.assertIn('<div class="visible-first-page">', gen.context.header)
		self.assertEqual(gen.context.chrome_layout_header, "")

	def test_full_page_print_opens_the_pdf_for_a_last_page_footer(self):
		from unittest.mock import patch

		from frappe.www.printview import get_context

		footer = {"columns": [], "show_on": "last_page"}
		pf = self._make_print_format(format_data=json.dumps({"footer": footer, "sections": []}))
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Send the Q3 price list"}).insert()

		params = frappe._dict(doctype="ToDo", name=todo.name, format=pf.name, trigger_print=1)
		with patch.object(frappe.local, "form_dict", params):
			body = get_context({})["body"]

		self.assertNotIn("window.print()", body)
		self.assertIn("location.replace", body)

	def test_every_page_footer_repeats_with_the_setting_off(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator

		lh = self._make_letterhead()
		pf = self._make_print_format(
			format_data=json.dumps({"footer": {"columns": [], "show_on": "every_page"}, "sections": []})
		)
		todo = self._make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with self.change_settings("Print Settings", repeat_header_footer=0):
			gen = PrintFormatGenerator(pf.name, todo, lh.name)
			gen._build_html_for_chrome()

		self.assertIn("LETTERHEAD_BOTTOM", gen.context.footer)
		self.assertEqual(gen.context.chrome_layout_footer, "")

	def test_last_page_footer_stays_out_of_the_preview_frame(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator

		lh = self._make_letterhead()
		pf = self._make_print_format(
			format_data=json.dumps({"footer": {"columns": [], "show_on": "last_page"}, "sections": []})
		)
		todo = self._make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with self.change_settings("Print Settings", repeat_header_footer=1):
			gen = PrintFormatGenerator(pf.name, todo, lh.name)
			gen.get_html_preview()

		self.assertEqual(gen.context.frame_footer, "")
		self.assertIn("LETTERHEAD_BOTTOM", gen.context.once_footer)

	def test_unclosed_letterhead_tag_keeps_the_page_number_on_every_page(self):
		from bs4 import BeautifulSoup

		from frappe.utils.print_format_generator import PrintFormatGenerator

		lh = self._make_letterhead()
		lh.footer = '<div class="pfg-lf">LETTERHEAD_BOTTOM'
		lh.save(ignore_permissions=True)
		pf = self._make_print_format(
			page_number="Bottom Center",
			format_data=json.dumps({"footer": {"columns": [], "show_on": "last_page"}, "sections": []}),
		)
		todo = self._make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with self.change_settings("Print Settings", repeat_header_footer=1):
			gen = PrintFormatGenerator(pf.name, todo, lh.name)
			gen._build_html_for_chrome()

		footer = BeautifulSoup(gen.context.footer, "html.parser")
		self.assertTrue(footer.select(".page"))
		self.assertFalse(footer.select(".visible-last-page .page"))

	def test_letterhead_left_open_by_jinja_keeps_the_body(self):
		from bs4 import BeautifulSoup

		from frappe.utils.print_format_generator import PrintFormatGenerator

		lh = self._make_letterhead()
		lh.content = (
			'<div class="pfg-lh">{% if doc.priority == "High" %}<img src="/files/logo.png"></div>{% endif %}'
		)
		lh.save(ignore_permissions=True)
		pf = self._make_print_format()
		todo = self._make_todo()

		with self.change_settings("Print Settings", repeat_header_footer=1):
			html = PrintFormatGenerator(pf.name, todo, lh.name)._build_html_for_chrome()

		soup = BeautifulSoup(html, "html5lib")
		soup.find(id="header-html").extract()
		self.assertIn("Generator test task", str(soup))

	def test_repeat_header_footer_off_renders_letterhead_once(self):
		"""With repeat_header_footer disabled, the letterhead header renders inline once
		(top of body → first page) and the footer inline once (end of body → last page);
		neither goes into the repeating #header-html / #footer-html overlay."""
		from frappe.utils.print_format_generator import PrintFormatGenerator

		lh = self._make_letterhead()
		pf = self._make_print_format()
		todo = self._make_todo()

		with self.change_settings("Print Settings", repeat_header_footer=0):
			gen = PrintFormatGenerator(pf.name, todo, lh.name)
			gen._build_html_for_chrome()

		self.assertIn("LETTERHEAD_TOP", gen.context.chrome_layout_header)
		self.assertIn("LETTERHEAD_BOTTOM", gen.context.chrome_layout_footer)
		self.assertTrue(gen.context.chrome_layout_footer.startswith('<div class="print-footer-once">'))
		self.assertNotIn("LETTERHEAD_TOP", gen.context.header or "")
		self.assertNotIn("LETTERHEAD_BOTTOM", gen.context.footer or "")

	def test_browser_print_wraps_letterhead_in_repeating_frame(self):
		"""With repeat_header_footer on, the browser-print HTML wraps the body in a
		thead/tfoot table (display: table-header-group) so the browser reprints the
		letterhead header in the thead and footer in the tfoot on every page."""
		from frappe.utils.print_format_generator import get_html

		lh = self._make_letterhead()
		pf = self._make_print_format()
		todo = self._make_todo()
		with self.change_settings("Print Settings", repeat_header_footer=1):
			html = get_html("ToDo", todo.name, pf.name, lh.name)

		self.assertIn("print-repeating-frame", html)
		self.assertIn("table-header-group", html)
		# header must sit inside <thead>, footer inside <tfoot> (so the browser repeats them)
		thead = html.split("<thead>", 1)[1].split("</thead>", 1)[0]
		tfoot = html.split("<tfoot>", 1)[1].split("</tfoot>", 1)[0]
		self.assertIn("LETTERHEAD_TOP", thead)
		self.assertNotIn("LETTERHEAD_BOTTOM", thead)
		self.assertIn("LETTERHEAD_BOTTOM", tfoot)

	def test_empty_beta_format_renders_via_beta_renderer(self):
		"""A beta format with empty format_data must route to the beta renderer, not
		fall through to the removed classic standard.html and raise
		TemplateNotFoundError."""
		from frappe.printing.doctype.print_format.classic_converter import uses_beta_renderer
		from frappe.utils.print_format_generator import get_html

		todo = self._make_todo()
		pf = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Test PFG Empty {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": "",
			}
		).insert()
		self.addCleanup(pf.delete, ignore_permissions=True)

		self.assertTrue(pf.print_format_builder_beta)
		self.assertFalse(pf.format_data)
		self.assertTrue(uses_beta_renderer(pf))
		html = get_html("ToDo", todo.name, pf.name)
		self.assertIn("print-format-doc", html)

	def test_new_format_is_seeded_with_the_default_layout(self):
		"""Nothing should print blank before its first Save & Apply."""
		from frappe.printing.doctype.print_format.print_format import create_custom_format

		pf = create_custom_format("ToDo", f"_Test PFG Seeded {frappe.generate_hash(length=6)}")
		self.addCleanup(pf.delete, ignore_permissions=True)
		self.assertTrue(frappe.parse_json(pf.format_data).get("sections"))

	def _user_beta_format(self, layout, skip_validation=False):
		import json

		pf = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Test PFG {frappe.generate_hash(length=6)}",
				"doc_type": "User",
				"print_format_builder_beta": 1,
				"custom_format": 0,
				"standard": "No",
				"format_data": json.dumps(layout),
			}
		)
		if skip_validation:
			pf.flags.ignore_validate = True
		pf.insert(ignore_permissions=True)
		self.addCleanup(pf.delete, ignore_permissions=True)
		return pf

	def test_repeater_row_condition_filters_rows(self):
		"""A repeater row_condition drops rows where it is falsy; a bad expression
		fails open so a typo never blanks the table."""
		import re

		from frappe.utils.print_format_generator import PrintFormatGenerator

		user = frappe.get_doc("User", "Administrator")
		n = len(user.roles)
		self.assertGreaterEqual(n, 2)

		def rows_for(condition, skip_validation=False):
			df = {
				"fieldtype": "Repeater",
				"fieldname": "_rep",
				"label": "Roles",
				"custom": 1,
				"source": "roles",
				"repeater_columns": [{"template": [{"t": "f", "v": "role"}], "align": "left"}],
			}
			if condition is not None:
				df["row_condition"] = condition
			layout = {
				"sections": [{"label": "", "columns": [{"label": "", "fields": [df]}]}],
				"header": {"columns": [{"label": "", "fields": []}]},
				"footer": {"columns": [{"label": "", "fields": []}]},
			}
			pf = self._user_beta_format(layout, skip_validation=skip_validation)
			html = PrintFormatGenerator(pf, user).get_html_preview()
			block = re.search(r"pfb-repeater-table.*?</table>", html, re.S)
			return len(re.findall(r"<tr>", block.group(0))) if block else 0

		self.assertEqual(rows_for(None), n)
		self.assertEqual(rows_for("row.idx == 1"), 1)
		self.assertEqual(rows_for("False"), 0)
		self.assertEqual(rows_for("this is (( invalid", skip_validation=True), n)
		# print_settings is in scope alongside doc/row
		with self.change_settings("Print Settings", pdf_page_size="A4"):
			self.assertEqual(rows_for("print_settings.pdf_page_size == 'A4'"), n)
			self.assertEqual(rows_for("print_settings.pdf_page_size == 'Letter'"), 0)

	def test_merged_column_direction_emits_class(self):
		"""A merged table column renders .cell-lines--horizontal only when
		merge_direction is 'horizontal'."""
		import re

		from frappe.utils.print_format_generator import PrintFormatGenerator

		user = frappe.get_doc("User", "Administrator")

		def html_for(direction):
			column = {
				"fieldname": "role",
				"fieldtype": "Data",
				"label": "Role",
				"width": 100,
				"merged_fields": [{"fieldname": "role", "fieldtype": "Data", "style": "secondary"}],
			}
			if direction:
				column["merge_direction"] = direction
			layout = {
				"sections": [
					{
						"label": "",
						"columns": [
							{
								"label": "",
								"fields": [
									{
										"fieldtype": "Table",
										"fieldname": "roles",
										"label": "Roles",
										"custom": 1,
										"table_columns": [column],
									}
								],
							}
						],
					}
				],
				"header": {"columns": [{"label": "", "fields": []}]},
				"footer": {"columns": [{"label": "", "fields": []}]},
			}
			return PrintFormatGenerator(self._user_beta_format(layout), user).get_html_preview()

		def cell_lines_class(html):
			# Match the markup, not the .cell-lines--horizontal rule in the embedded stylesheet.
			match = re.search(r'<div class="(cell-lines[^"]*)"', html)
			return match.group(1) if match else ""

		self.assertEqual(cell_lines_class(html_for("horizontal")), "cell-lines cell-lines--horizontal")
		self.assertEqual(cell_lines_class(html_for("vertical")), "cell-lines")
		self.assertEqual(cell_lines_class(html_for(None)), "cell-lines")

	def test_settings_override_does_not_persist(self):
		"""A print-preview settings override (limited to the doctype's own print toggles)
		changes the print_settings the generator renders with, but never writes back to
		the saved single; keys outside the allowlist are ignored."""
		from frappe.utils.print_format_generator import PrintFormatGenerator

		pf = self._make_print_format()
		todo = self._make_todo()
		todo.get_print_settings = lambda: ["repeat_header_footer"]
		saved = frappe.db.get_single_value("Print Settings", "repeat_header_footer")
		saved_draft = frappe.db.get_single_value("Print Settings", "allow_print_for_draft")
		flipped = 0 if saved else 1

		generator = PrintFormatGenerator(
			pf, todo, settings={"repeat_header_footer": flipped, "allow_print_for_draft": 1}
		)
		self.assertEqual(generator.print_settings.repeat_header_footer, flipped)
		self.assertEqual(generator.print_settings.allow_print_for_draft, saved_draft)
		self.assertEqual(frappe.db.get_single_value("Print Settings", "repeat_header_footer"), saved)

	def test_print_settings_override_allowlist(self):
		"""get_allowed_print_settings_override keeps only fields the doctype exposes."""
		from frappe.www.printview import get_allowed_print_settings_override

		todo = self._make_todo()
		self.assertEqual(get_allowed_print_settings_override(todo, None), {})
		self.assertEqual(get_allowed_print_settings_override(todo, {"repeat_header_footer": 1}), {})

		todo.get_print_settings = lambda: ["repeat_header_footer"]
		self.assertEqual(
			get_allowed_print_settings_override(
				todo, {"repeat_header_footer": 1, "allow_print_for_draft": 1}
			),
			{"repeat_header_footer": 1},
		)

	def test_standard_pdf_keeps_request_settings_and_password(self):
		import io

		from pypdf import PdfReader

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "settings handoff"}).insert()

		self.addCleanup(lambda: frappe.form_dict.pop("settings", None))
		frappe.form_dict.settings = json.dumps({"page_orientation": "Landscape"})
		page = PdfReader(io.BytesIO(frappe.get_print("ToDo", todo.name, as_pdf=True))).pages[0]
		self.assertGreater(float(page.mediabox.width), float(page.mediabox.height))

		pdf = frappe.get_print("ToDo", todo.name, as_pdf=True, pdf_options={"password": "secret"})
		self.assertTrue(PdfReader(io.BytesIO(pdf)).is_encrypted)

	def test_standard_attachment_matches_the_pdf_button(self):
		from unittest.mock import patch

		from frappe.utils.print_utils import attach_print

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "attachment"}).insert()

		with patch("frappe.utils.print_utils._render_builder_pdf", return_value=b"%PDF-") as render:
			attach_print("ToDo", todo.name, style="Modern", settings={"pdf_page_size": "A5"})

		self.assertEqual(render.call_args.kwargs["style"], "Modern")
		self.assertEqual(render.call_args.kwargs["settings"], {"pdf_page_size": "A5"})

	def test_print_settings_override_rejects_invalid_values(self):
		from frappe.www.printview import get_allowed_print_settings_override

		todo = self._make_todo()
		self.assertEqual(
			get_allowed_print_settings_override(
				todo,
				{
					"pdf_page_size": "A5",
					"page_orientation": "Landscape",
					"print_font": "Open Sans",
					"pdf_page_width": "210",
				},
			),
			{
				"pdf_page_size": "A5",
				"page_orientation": "Landscape",
				"print_font": "Open Sans",
				"pdf_page_width": 210.0,
			},
		)
		self.assertEqual(
			get_allowed_print_settings_override(
				todo,
				{"pdf_page_size": "A5; x", "page_orientation": "Sideways", "print_font": "Inter;}"},
			),
			{},
		)
