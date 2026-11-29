# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import json
import re
import unittest
from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.typst_emitter import (
	BLOCKER_FIELDTYPES,
	TRANSLATABLE_STYLE_PROPS,
	q,
	translate_custom_style,
	typst_blockers,
)


def has_typst():
	try:
		import typst

		return True
	except ImportError:
		return False


def layout_with(*fields, **extra):
	section = {"label": "", "columns": [{"label": "", "fields": list(fields)}]}
	section.update(extra.pop("section", {}))
	return {
		"sections": [section],
		"header": {"columns": [{"label": "", "fields": []}]},
		"footer": {"columns": [{"label": "", "fields": []}]},
		**extra,
	}


class TestTypstGate(IntegrationTestCase):
	"""typst_blockers is the single authority on what may render through Typst."""

	def pf(self, **kwargs):
		defaults = {"custom_format": 0, "print_format_builder_beta": 1, "css": "", "doc_type": "ToDo"}
		return frappe._dict({**defaults, **kwargs})

	def test_structured_layout_qualifies(self):
		layout = layout_with(
			{"fieldtype": "Data", "fieldname": "description", "label": "D"},
			{"fieldtype": "Divider"},
			{"fieldtype": "Spacer", "height": 10},
			{"fieldtype": "Repeater", "source": "items", "repeater_columns": []},
		)
		self.assertEqual(typst_blockers(self.pf(), layout), [])

	def test_each_blocker_is_named(self):
		cases = {
			"HTML block": {"fieldtype": "HTML", "fieldname": "h", "html": "<b>x</b>"},
			"Field Template block": {"fieldtype": "Field Template", "field_template": "T"},
			"Image loaded from a web address": {
				"fieldtype": "Image",
				"custom": 1,
				"image_url": "https://x.test/a.png",
			},
		}
		for reason, field in cases.items():
			with self.subTest(reason=reason):
				self.assertIn(reason, typst_blockers(self.pf(), layout_with(field)))

	def test_barcodes_qualify(self):
		for barcode_format in ("QR", "CODE128", "CODE39"):
			field = {
				"fieldtype": "Barcode",
				"custom": 1,
				"barcode_format": barcode_format,
				"barcode_value": "X",
			}
			self.assertEqual(typst_blockers(self.pf(), layout_with(field)), [])

	def test_format_level_blockers(self):
		self.assertIn("Custom HTML format", typst_blockers(self.pf(custom_format=1), layout_with()))
		self.assertIn(
			"Not made in the Print Format Editor",
			typst_blockers(self.pf(print_format_builder_beta=0), layout_with()),
		)
		self.assertIn(
			"Custom CSS in the Style box", typst_blockers(self.pf(css=".x { color: red }"), layout_with())
		)

	def test_custom_style_blocks_only_untranslatable_properties(self):
		ok = {
			"fieldtype": "Data",
			"fieldname": "x",
			"custom_style": "font-weight: bold; padding-bottom: 10px",
		}
		self.assertEqual(typst_blockers(self.pf(), layout_with(ok)), [])

		bad = {"fieldtype": "Data", "fieldname": "x", "custom_style": "transform: rotate(3deg)"}
		blockers = typst_blockers(self.pf(), layout_with(bad))
		self.assertTrue(any(b == "Custom CSS on fields: x" for b in blockers))

	def test_asset_paths_cannot_escape_their_root(self):
		"""Image srcs are document data; a traversal must read nothing."""
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst Traversal {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout_with()),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "x"}).insert(ignore_permissions=True)
		self.addCleanup(todo.delete, ignore_permissions=True)
		emitter = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name)))
		for hostile in (
			"/assets/../site_config.json",
			"/assets/../../sites/common_site_config.json",
			"/files/../../private/files/secret.txt",
			"/private/files/../../site_config.json",
		):
			with self.subTest(src=hostile):
				self.assertIsNone(emitter._read_site_file(hostile))

	def test_private_files_require_file_permission(self):
		"""A private path that is not a readable File document reads nothing —
		printing doc A must not exfiltrate doc B's attachments."""
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst Priv {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout_with()),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "x"}).insert(ignore_permissions=True)
		self.addCleanup(todo.delete, ignore_permissions=True)
		emitter = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name)))
		# no File document registered for this path -> refused even if it existed on disk
		self.assertIsNone(emitter._read_site_file("/private/files/unregistered.png"))

	def test_private_file_read_matches_the_exact_file_url(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst Case {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout_with()),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "x"}).insert(ignore_permissions=True)
		self.addCleanup(todo.delete, ignore_permissions=True)
		emitter = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name)))
		file = frappe.get_doc(doctype="File", file_name="typst_case.txt", content="x", is_private=1).insert()
		self.addCleanup(file.delete)

		with self.set_user("test@example.com"):
			variant = frappe.new_doc("File")
			variant.update(
				{
					"file_name": "Typst_Case.txt",
					"file_url": file.file_url.replace("typst_case", "Typst_Case"),
					"is_private": 1,
				}
			)
			variant.set_new_name()
			variant.db_insert()
			self.addCleanup(frappe.delete_doc, "File", variant.name, force=True, ignore_permissions=True)
			self.assertIsNone(emitter._read_site_file(file.file_url))

	def test_typst_block_qualifies_and_emits_verbatim(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter, has_typst_blocks

		markup = "#box(width: 100%, stroke: 0.5pt)[Raw markup]"
		layout = layout_with(
			{"fieldtype": "Typst", "fieldname": "typst_block_x", "custom": 1, "typst": markup}
		)
		self.assertEqual(typst_blockers(self.pf(), layout), [])
		self.assertTrue(has_typst_blocks(layout))
		self.assertFalse(has_typst_blocks(layout_with({"fieldtype": "Data", "fieldname": "d"})))

		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst Block {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"pdf_generator": "Typst",
				"format_data": json.dumps(layout),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "typst block"}).insert(
			ignore_permissions=True
		)
		self.addCleanup(todo.delete, ignore_permissions=True)
		source, _assets = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name))).emit()
		self.assertIn(markup, source)

	def test_remote_letterhead_image_blocks(self):
		from frappe.utils.typst_emitter import letterhead_blockers

		lh = {"source": "Image", "image": "https://x.test/logo.png", "content": "<img>"}
		self.assertIn("Letterhead image loaded from a web address", letterhead_blockers(lh))
		self.assertEqual(letterhead_blockers({"source": "Image", "image": "/files/logo.png"}), [])

	def test_empty_typst_block_does_not_pin_renderer(self):
		from frappe.utils.typst_emitter import has_typst_blocks

		layout = layout_with({"fieldtype": "Typst", "fieldname": "t", "custom": 1, "typst": "  "})
		self.assertFalse(has_typst_blocks(layout))

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_malformed_typst_block_refused_at_save(self):
		layout = layout_with({"fieldtype": "Typst", "fieldname": "t", "custom": 1, "typst": "#unclosed["})
		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst BadBlock {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"pdf_generator": "Typst",
				"format_data": json.dumps(layout),
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "does not compile", pf_doc.insert)

	def test_typst_block_renders_jinja_with_escaped_values(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		layout = layout_with(
			{
				"fieldtype": "Typst",
				"fieldname": "t",
				"custom": 1,
				"typst": "Task: {{ doc.description }}\n{{ '#v(9pt)' | typst_raw }}",
			}
		)
		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst Jinja {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"pdf_generator": "Typst",
				"format_data": json.dumps(layout),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "#import *x* [y]"}).insert(
			ignore_permissions=True
		)
		self.addCleanup(todo.delete, ignore_permissions=True)
		source, _assets = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name))).emit()
		# the doc value crosses escaped — never interpretable as Typst code
		self.assertIn(r"Task: \#import \*x\* \[y\]", source)
		# typst_raw is the deliberate escape hatch
		self.assertIn("#v(9pt)", source)

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_typst_block_jinja_error_refused_at_save(self):
		layout = layout_with(
			{"fieldtype": "Typst", "fieldname": "t", "custom": 1, "typst": "{% if %}broken{% endif %}"}
		)
		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst BadJinja {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"pdf_generator": "Typst",
				"format_data": json.dumps(layout),
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "template error", pf_doc.insert)

	def test_typst_block_requires_typst_renderer(self):
		layout = layout_with({"fieldtype": "Typst", "fieldname": "t", "custom": 1, "typst": "#v(1pt)"})
		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst BlockGate {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout),
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "must be Typst", pf_doc.insert)

	def test_non_hex_colors_block_instead_of_dropping(self):
		"""HTML renders any CSS color; Typst emits only rgb("#..."), so a non-hex
		field/format color is gated (falls back to Chromium) rather than dropped."""
		self.assertIn(
			"Colours that are not hex codes: red",
			typst_blockers(
				self.pf(),
				layout_with({"fieldtype": "Data", "fieldname": "x", "label_color": "red"}),
			),
		)
		self.assertEqual(
			typst_blockers(
				self.pf(),
				layout_with({"fieldtype": "Data", "fieldname": "x", "label_color": "#ff0000"}),
			),
			[],
		)
		self.assertTrue(
			any(
				"Colours that are not hex codes: rgb(1,2,3)" in b
				for b in typst_blockers(
					self.pf(value_color="rgb(1,2,3)"),
					layout_with({"fieldtype": "Data", "fieldname": "x"}),
				)
			)
		)

	def test_falsy_field_values_are_hidden_like_html(self):
		"""Data.html gates each field on the raw value ({% if value %}), so 0 / 0.0
		/ False print nothing — Typst must match, not show a formatted zero."""
		from frappe.utils.typst_emitter import TypstEmitter

		em = TypstEmitter(frappe._dict(doc=frappe._dict(), print_format=frappe._dict(), layout={}))

		class Doc:
			def __init__(self, v):
				self.v = v

			def get(self, f, d=None):
				return self.v

			def get_formatted(self, f):
				return str(self.v)

		em.doc = Doc(0)
		self.assertEqual(em._formatted_value({"fieldname": "x", "fieldtype": "Currency"}), "")
		self.assertEqual(em._formatted_value({"fieldname": "c", "fieldtype": "Check"}), "")
		em.doc = Doc(5)
		self.assertEqual(em._formatted_value({"fieldname": "x", "fieldtype": "Currency"}), "5")

	def test_table_header_and_style_mirror_html(self):
		"""table_header is a mode string (none/plain), and lined vs bordered are
		distinct — Typst must not treat the header as a flag or borders as all-or-none."""
		from frappe.utils.typst_emitter import HAIRLINE, TypstEmitter

		em = TypstEmitter(frappe._dict(doc=frappe._dict(), print_format=frappe._dict(), layout={}))

		class Row:
			def get_formatted(self, f):
				return "Widget"

			def get(self, f, d=None):
				return None

		cols = [{"fieldname": "item", "label": "Item"}]

		def tbl(**extra):
			return em._table({"fieldname": "items", "table_columns": cols, "_rows": [Row()], **extra})

		self.assertNotIn("table.header", tbl(table_header="none"))
		plain = tbl(table_header="plain")
		self.assertIn("table.header", plain)
		self.assertNotIn("fill:", plain)
		self.assertIn("fill:", tbl())
		self.assertIn("(_, y) =>", tbl(table_bordered=False, table_style="lined"))
		self.assertIn(f"stroke: {HAIRLINE}", tbl(table_bordered=True))

	def test_page_size_follows_print_settings(self):
		"""Typst must honour pdf_page_size like the Chromium path, or the two
		renderers disagree on page geometry on a non-A4 site."""
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst PageSize {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout_with()),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "page size"}).insert(ignore_permissions=True)
		self.addCleanup(todo.delete, ignore_permissions=True)

		def page_setup(size):
			em = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name)))
			em.generator.print_settings.pdf_page_size = size
			return em.emit()[0]

		self.assertIn("width: 210mm, height: 297mm", page_setup("A4"))
		self.assertIn("width: 216mm, height: 279mm", page_setup("Letter"))
		self.assertIn("width: 216mm, height: 356mm", page_setup("Legal"))
		# Custom's cross-renderer unit contract is ambiguous — fall back to A4
		self.assertIn("width: 210mm, height: 297mm", page_setup("Custom"))

	def test_custom_margin_overrides_structured_section_margin(self):
		"""The html surface puts custom_style after the structured margin in one
		style attribute, so margin-top replaces it — the emitter must not stack."""
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		layout = layout_with(
			{"fieldtype": "Data", "fieldname": "description", "label": "D"},
			section={"margin": {"top": 20}, "custom_style": "margin-top: 10px"},
		)
		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst MarginParity {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "margin parity"}).insert(
			ignore_permissions=True
		)
		self.addCleanup(todo.delete, ignore_permissions=True)
		source, _assets = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name))).emit()
		self.assertIn("#v(7.5pt)", source)
		self.assertNotRegex(source, r"#v\(15\.?0?pt\)")

	def test_section_custom_style_is_emitted(self):
		"""What the gate accepts must reach the output — accepted-but-dropped
		styling is the failure mode this pins."""
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		layout = layout_with(
			{"fieldtype": "Data", "fieldname": "description", "label": "D"},
			section={"custom_style": "border-bottom: 1px solid #e5e7eb; margin-top: 20px"},
		)
		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst SecStyle {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "styled section"}).insert(
			ignore_permissions=True
		)
		self.addCleanup(todo.delete, ignore_permissions=True)
		source, _assets = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name))).emit()
		self.assertIn('stroke: (bottom: 0.75pt + rgb("#e5e7eb"))', source)
		self.assertIn("#v(15.0pt)", source)

	def test_bordered_section_ignores_configured_gap_like_html(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		layout = layout_with(
			section={
				"field_borders": True,
				"custom_style": "gap: 10px",
				"columns": [
					{
						"label": "",
						"fields": [{"fieldtype": "Data", "fieldname": "description", "label": "D"}],
					},
					{"label": "", "fields": [{"fieldtype": "Data", "fieldname": "status", "label": "S"}]},
				],
			}
		)
		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst BorderGap {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "gap", "status": "Open"}).insert(
			ignore_permissions=True
		)
		self.addCleanup(todo.delete, ignore_permissions=True)
		source, _assets = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name))).emit()
		self.assertIn("grid(columns: (1fr, 1fr), inset: 6.0pt", source)
		self.assertIn('stroke: (left: 0.6pt + rgb("#e5e7eb"))', source)

	def test_inline_label_gap_precedence_matches_html(self):
		"""Data.html appends custom_style after the label_gap declaration, so a
		custom gap wins; label_gap applies only when no custom gap is set."""
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst InlineGap {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout_with()),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "gap"}).insert(ignore_permissions=True)
		self.addCleanup(todo.delete, ignore_permissions=True)
		emitter = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name)))

		df = {
			"fieldtype": "Data",
			"fieldname": "description",
			"label": "D",
			"show_label": "inline",
			"label_gap": 20,
			"custom_style": "gap: 10px",
		}
		self.assertIn("column-gutter: 7.5pt", emitter._data_field({}, df))
		df.pop("custom_style")
		self.assertIn("column-gutter: 15.0pt", emitter._data_field({}, df))

	def test_table_image_cells_embed_thumbnails(self):
		"""Image columns render as images like Table.html, never as path text —
		merged cells get the square cover thumb, plain columns the contained one,
		and a missing image falls back to the coloured initials."""
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst TableImg {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout_with()),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		row = frappe.get_doc({"doctype": "ToDo", "description": "Widget"}).insert(ignore_permissions=True)
		self.addCleanup(row.delete, ignore_permissions=True)
		row.item_image = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
		emitter = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", row.name)))

		merged_col = {
			"fieldname": "description",
			"fieldtype": "Data",
			"image_size": 60,
			"merged_fields": [{"fieldname": "item_image", "fieldtype": "Attach Image"}],
		}
		cell = emitter._table_cell(row, merged_col)
		self.assertIn('fit: "cover"', cell)
		self.assertIn("width: 45.0pt, height: 45.0pt", cell)
		self.assertIn("#grid(columns: (auto, 1fr)", cell)
		self.assertNotIn("data:image", cell)
		self.assertTrue(emitter.assets)

		row.item_image = ""
		fallback = emitter._table_cell(row, merged_col)
		self.assertIn("color.hsl(", fallback)
		self.assertIn(q("W"), fallback)

		plain_col = {"fieldname": "item_image", "fieldtype": "Attach Image"}
		row.item_image = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
		self.assertIn('fit: "contain"', emitter._table_cell(row, plain_col))
		row.item_image = "/files/does-not-exist.png"
		self.assertEqual(emitter._table_cell(row, plain_col), "")

	def test_image_letterhead_qualifies_and_is_emitted(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"_typst_lh_{frappe.generate_hash(length=6)}.png",
				# 1x1 transparent png
				"content": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc````\x00\x00\x00\x05\x00\x01\xa5\xf6E@\x00\x00\x00\x00IEND\xaeB`\x82",
			}
		).insert(ignore_permissions=True)
		self.addCleanup(file.delete, ignore_permissions=True)
		lh = frappe.get_doc(
			{
				"doctype": "Letter Head",
				"letter_head_name": f"_Typst ImgLH {frappe.generate_hash(length=6)}",
				"source": "Image",
				"image": file.file_url,
				"image_width": 200,
				"align": "Center",
			}
		).insert(ignore_permissions=True)
		self.addCleanup(lh.delete, ignore_permissions=True)

		layout = layout_with({"fieldtype": "Data", "fieldname": "description", "label": "D"})
		layout["letter_head"] = lh.name
		self.assertEqual(typst_blockers(self.pf(), layout), [])

		pf_doc = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst LHEmit {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout),
			}
		).insert()
		self.addCleanup(pf_doc.delete, ignore_permissions=True)
		todo = frappe.get_doc({"doctype": "ToDo", "description": "x"}).insert(ignore_permissions=True)
		self.addCleanup(todo.delete, ignore_permissions=True)
		emitter = TypstEmitter(PrintFormatGenerator(pf_doc, frappe.get_doc("ToDo", todo.name), lh.name))
		source, assets = emitter.emit()
		self.assertIn("#align(center)[#image(", source)
		self.assertIn("width: 150.0pt", source)
		self.assertTrue(assets)

	def test_letterhead_with_html_blocks(self):
		lh = frappe.get_doc(
			{
				"doctype": "Letter Head",
				"letter_head_name": f"_Typst LH {frappe.generate_hash(length=6)}",
				"content": "<div>hi</div>",
			}
		).insert(ignore_permissions=True)
		self.addCleanup(lh.delete, ignore_permissions=True)
		layout = layout_with(letter_head=lh.name)
		self.assertIn("Letterhead with HTML content", typst_blockers(self.pf(), layout))


class TestTypstTranslation(IntegrationTestCase):
	def test_string_values_cannot_become_markup(self):
		hostile = 'quotes " hash #eval [bracket] $math$ \\ backslash'
		literal = q(hostile)
		self.assertTrue(literal.startswith('"') and literal.endswith('"'))
		self.assertEqual(json.loads(literal), hostile)

	def test_unicode_crosses_as_raw_text(self):
		"""Typst reads \\uXXXX as literal text, so escaped unicode prints as
		gibberish — non-ASCII must cross unescaped."""
		value = "café ₹1,000 日本語"
		literal = q(value)
		self.assertIn("café", literal)
		self.assertNotIn("\\u", literal)
		self.assertEqual(json.loads(literal), value)

	def test_dot_is_escaped_only_where_typst_reads_it_as_markup(self):
		from frappe.utils.typst_emitter import typst_escape

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		self.assertEqual(
			typst_escape("1. Payment is due within 30 days"), "1\\. Payment is due within 30 days"
		)
		self.assertEqual(typst_escape("Call ahead..."), "Call ahead..\\.")
		self.assertEqual(typst_escape("12.5"), "12.5")

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_typst_str_value_is_literal_in_code_and_markup(self):
		from io import BytesIO

		from pypdf import PdfReader

		from frappe.utils.typst_emitter import compile_typst_source, render_typst_template

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		value = 'Smith-Jones "Ltd" #(40+2)'
		for template in ("#text({{ value | typst_str }})", "{{ value | typst_str }}"):
			with self.subTest(template=template):
				source = render_typst_template(template, {"value": value})
				self.assertIn(value, PdfReader(BytesIO(compile_typst_source(source))).pages[0].extract_text())

	def test_hostile_colors_are_dropped(self):
		from frappe.utils.typst_emitter import safe_color

		self.assertEqual(safe_color("#ff0000"), "#ff0000")
		self.assertEqual(safe_color(" #ABC "), "#ABC")
		for hostile in ('") #eval', "red; fill: black", 'x" + sys.inputs', "", None, 12):
			with self.subTest(color=hostile):
				self.assertIsNone(safe_color(hostile))
		self.assertEqual(safe_color("bogus", "#6b7280"), "#6b7280")

	def test_translate_known_properties(self):
		effects, unknown = translate_custom_style(
			"font-weight: bold;\nborder-bottom: 1px solid #e5e7eb;\npadding-bottom: 10px;"
		)
		self.assertEqual(unknown, [])
		self.assertTrue(effects["bold"])
		self.assertIn("#e5e7eb", effects["stroke_bottom"])
		self.assertEqual(effects["inset_bottom"], 7.5)
		effects, unknown = translate_custom_style("border-top: 1px solid red; border-bottom: 2px solid #fff")
		self.assertEqual(unknown, [])
		self.assertEqual(effects["stroke_top"], "0.75pt + red")
		self.assertEqual(effects["stroke_bottom"], '1.5pt + rgb("#fff")')

	def test_translate_reports_untranslatable_values(self):
		"""A recognized property with a value the translator cannot express must
		block, never silently drop."""
		for style, reported in (
			("border-bottom: thin solid red", "border-bottom: thin solid red"),
			("border-bottom: 1px solid crimson", "border-bottom: 1px solid crimson"),
			("border-top: 1px solid rgb(255, 0, 0)", "border-top: 1px solid rgb(255, 0, 0)"),
			("gap: 1rem", "gap: 1rem"),
			("font-weight: 300", "font-weight: 300"),
		):
			with self.subTest(style=style):
				effects, unknown = translate_custom_style(style)
				self.assertEqual(effects, {})
				self.assertIn(reported, unknown)

	def test_style_props_match_the_javascript_mirror(self):
		"""The client hint must grey out exactly what the server refuses."""
		source = (Path(frappe.get_app_path("frappe")) / "public/js/print_format_builder/utils.js").read_text()
		block = re.search(r"const TYPST_STYLE_PROPS = new Set\(\[(.*?)\]\);", source, re.S)
		self.assertIsNotNone(block)
		self.assertEqual(set(re.findall(r'"([^"]+)"', block.group(1))), set(TRANSLATABLE_STYLE_PROPS))


class TestTypstRender(IntegrationTestCase):
	def make(self, layout, **kwargs):
		pf = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Typst Render {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"format_data": json.dumps(layout),
				**kwargs,
			}
		).insert()
		self.addCleanup(pf.delete, ignore_permissions=True)
		return pf

	def make_todo(self, **kwargs):
		doc = frappe.get_doc({"doctype": "ToDo", "description": "typst render test", **kwargs}).insert(
			ignore_permissions=True
		)
		self.addCleanup(doc.delete, ignore_permissions=True)
		return frappe.get_doc("ToDo", doc.name)

	def test_emission_resolves_conditions_and_values(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		layout = layout_with(
			{"fieldtype": "Data", "fieldname": "description", "label": "Description"},
			{"fieldtype": "Data", "fieldname": "priority", "label": "P", "visible_if": "False"},
		)
		pf = self.make(layout)
		todo = self.make_todo(priority="High")
		source, assets = TypstEmitter(PrintFormatGenerator(pf, todo)).emit()
		self.assertIn("typst render test", source)
		self.assertNotIn("High", source, "visible_if=False field must not be emitted")
		self.assertEqual(assets, {})

	def test_zero_page_margin_is_kept(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		pf = self.make(
			layout_with({"fieldtype": "Data", "fieldname": "description", "label": "Description"}),
			margin_top=0,
			margin_bottom=0,
			margin_left=0,
			margin_right=0,
		)
		todo = self.make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		source, _assets = TypstEmitter(PrintFormatGenerator(pf, todo)).emit()
		self.assertIn("margin: (top: 0.0mm, bottom: 0.0mm, left: 0.0mm, right: 0.0mm)", source)

	def test_footer_static_text_counts_pages(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		footer = {"fieldtype": "Static Text", "text": "Page {page} of {page_count}"}
		pf = self.make(layout_with(footer={"columns": [{"label": "", "fields": [footer]}]}))
		todo = self.make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		source, _assets = TypstEmitter(PrintFormatGenerator(pf, todo)).emit()
		self.assertIn(
			'Page #context counter(page).display("1"); of #context counter(page).final().first();', source
		)

	def test_last_page_footer_prints_on_the_last_page_only(self):
		import io

		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator

		footer = {"fieldtype": "Static Text", "text": "Authorised Signatory"}
		pf = self.make(
			layout_with(
				*[{"fieldtype": "Static Text", "text": "Delivery line"}] * 120,
				footer={"columns": [{"label": "", "fields": [footer]}], "show_on": "last_page"},
			),
			pdf_generator="Typst",
		)
		todo = self.make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with self.change_settings("Print Settings", repeat_header_footer=1):
			pdf = PrintFormatGenerator(pf, todo).render_typst_pdf()

		texts = [page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages]
		self.assertGreater(len(texts), 1)
		self.assertNotIn("Authorised Signatory", "".join(texts[:-1]))
		self.assertIn("Authorised Signatory", texts[-1])

	def test_field_alignment_matches_html(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		pf = self.make(layout_with())
		todo = self.make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		emitter = TypstEmitter(PrintFormatGenerator(pf, todo))
		df = {"fieldtype": "Data", "fieldname": "description", "label": "Description"}
		left_right = emitter._data_field({"field_orientation": "left-right"}, {**df, "align": "right"})
		inline = emitter._data_field({}, {**df, "show_label": "inline", "align": "center"})
		self.assertTrue(left_right.startswith("#align(right)[#grid(columns: (auto, auto)"))
		self.assertIn("[#align(center)[#text(", inline)

	def test_bordered_section_padding_pads_edge_columns_like_html(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		layout = layout_with(
			section={
				"field_borders": True,
				"padding": {"top": 24, "right": 20, "bottom": 8, "left": 40},
				"columns": [
					{
						"label": "",
						"fields": [{"fieldtype": "Data", "fieldname": "description", "label": "D"}],
					},
					{"label": "", "fields": [{"fieldtype": "Data", "fieldname": "status", "label": "S"}]},
				],
			}
		)
		pf = self.make(layout)
		todo = self.make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		source, _assets = TypstEmitter(PrintFormatGenerator(pf, todo)).emit()
		self.assertIn("#pad(top: 18.0pt, bottom: 6.0pt)[#pad(left: 30.0pt, right: 0pt)[", source)
		self.assertIn("#pad(top: 18.0pt, bottom: 6.0pt)[#pad(left: 0pt, right: 15.0pt)[", source)

	def test_plain_columns_space_like_html(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		layout = layout_with(
			section={
				"columns": [
					{
						"label": "",
						"fields": [{"fieldtype": "Data", "fieldname": "description", "label": "D"}],
					},
					{"label": "", "fields": [{"fieldtype": "Data", "fieldname": "status", "label": "S"}]},
				],
			}
		)
		pf = self.make(layout)
		todo = self.make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		source, _assets = TypstEmitter(PrintFormatGenerator(pf, todo)).emit()
		self.assertIn("column-gutter: 37.5pt", source)

	def test_left_right_field_label_justify_matches_html(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator
		from frappe.utils.typst_emitter import TypstEmitter

		pf = self.make(layout_with())
		todo = self.make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		emitter = TypstEmitter(PrintFormatGenerator(pf, todo))
		df = {"fieldtype": "Data", "fieldname": "description", "label": "Description"}
		section = {"field_orientation": "left-right"}
		space_between = emitter._data_field(section, {**df, "label_justify": "space-between"})
		space_evenly = emitter._data_field(section, {**df, "label_justify": "space-evenly"})
		self.assertTrue(space_between.startswith("#grid(columns: (auto, 1fr)"))
		self.assertTrue(space_evenly.startswith("#grid(columns: (1fr, auto, 1fr, auto, 1fr)"))
		hidden_label = emitter._data_field(
			section, {**df, "show_label": "hide", "label_justify": "space-evenly"}
		)
		self.assertTrue(hidden_label.startswith("#align(center)["))

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_image_format_comes_from_its_content(self):
		from io import BytesIO

		from PIL import Image
		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator

		jpeg = BytesIO()
		Image.new("RGB", (40, 20), "navy").save(jpeg, "JPEG")
		logo = frappe.get_doc(
			{"doctype": "File", "file_name": "jpeg.png", "content": jpeg.getvalue()}
		).insert()
		self.addCleanup(logo.delete)
		pf = self.make(layout_with({"fieldtype": "Image", "custom": 1, "image_url": logo.file_url}))
		pf.pdf_generator = "Typst"
		todo = self.make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pdf = PrintFormatGenerator(pf, todo).render_pdf()
		self.assertEqual(len(PdfReader(BytesIO(pdf)).pages[0].images), 1)

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_image_in_object_storage_prints(self):
		from io import BytesIO

		from PIL import Image
		from pypdf import PdfReader

		from frappe.storage import fake
		from frappe.storage.tests import storage_v2
		from frappe.utils.print_format_generator import PrintFormatGenerator

		png = BytesIO()
		Image.new("RGB", (40, 20), "navy").save(png, "PNG")
		with storage_v2(), fake():
			logo = frappe.get_doc(
				{"doctype": "File", "file_name": "logo.png", "content": png.getvalue()}
			).insert()
			self.addCleanup(logo.delete)
			pf = self.make(layout_with({"fieldtype": "Image", "custom": 1, "image_url": logo.file_url}))
			pf.pdf_generator = "Typst"
			todo = self.make_todo()
			self.addCleanup(frappe.set_user, "Administrator")
			frappe.set_user("test@example.com")
			pdf = PrintFormatGenerator(pf, todo).render_pdf()
		self.assertEqual(len(PdfReader(BytesIO(pdf)).pages[0].images), 1)

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_animated_png_prints(self):
		from io import BytesIO

		from PIL import Image
		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator

		banner = BytesIO()
		frames = [Image.new("RGB", (40, 20), color) for color in ("navy", "teal")]
		frames[0].save(banner, "PNG", save_all=True, append_images=frames[1:])
		logo = frappe.get_doc(
			{"doctype": "File", "file_name": "animated.png", "content": banner.getvalue()}
		).insert()
		self.addCleanup(logo.delete)
		pf = self.make(layout_with({"fieldtype": "Image", "custom": 1, "image_url": logo.file_url}))
		pf.pdf_generator = "Typst"
		todo = self.make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pdf = PrintFormatGenerator(pf, todo).render_pdf()
		self.assertEqual(len(PdfReader(BytesIO(pdf)).pages[0].images), 1)

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_signature_prints_as_an_image(self):
		import base64
		from io import BytesIO

		from PIL import Image
		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator

		png = BytesIO()
		Image.new("RGB", (120, 40), "white").save(png, "PNG")
		pf = self.make(
			layout_with({"fieldname": "description", "fieldtype": "Signature", "label": "Signature"})
		)
		pf.pdf_generator = "Typst"
		todo = self.make_todo()
		todo.description = "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pdf = PrintFormatGenerator(pf, todo).render_pdf()
		self.assertEqual(len(PdfReader(BytesIO(pdf)).pages[0].images), 1)

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_doc_with_broken_signature_still_prints(self):
		import base64
		from io import BytesIO

		from PIL import Image
		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator

		png = BytesIO()
		Image.new("RGB", (120, 40), "white").save(png, "PNG")
		pf = self.make(
			layout_with({"fieldname": "description", "fieldtype": "Signature", "label": "Signature"})
		)
		pf.pdf_generator = "Typst"
		todo = self.make_todo()
		todo.description = "data:image/png;base64," + base64.b64encode(png.getvalue()[:60]).decode()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pdf = PrintFormatGenerator(pf, todo).render_pdf()
		self.assertEqual(len(PdfReader(BytesIO(pdf)).pages[0].images), 0)

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_language_typst_cannot_name_still_prints(self):
		from io import BytesIO

		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator

		pf = self.make(layout_with({"fieldtype": "Data", "fieldname": "description", "label": "Description"}))
		pf.pdf_generator = "Typst"
		todo = self.make_todo()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		frappe.local.lang = "hinglish"
		pdf = PrintFormatGenerator(pf, todo).render_pdf()
		self.assertIn("typst render test", PdfReader(BytesIO(pdf)).pages[0].extract_text())

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_row_page_break_starts_a_new_page(self):
		from io import BytesIO

		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator

		pf = self.make(
			layout_with(
				{
					"fieldtype": "Table",
					"fieldname": "email_ids",
					"label": "Email Addresses",
					"table_columns": [{"fieldname": "email_id", "label": "Email", "fieldtype": "Data"}],
				}
			),
			doc_type="Contact",
		)
		pf.pdf_generator = "Typst"
		contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "_Test",
				"last_name": "Contact",
				"email_ids": [
					{"email_id": "test1@example.com"},
					{"email_id": "test2@example.com", "page_break": 1},
				],
			}
		)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pages = PdfReader(BytesIO(PrintFormatGenerator(pf, contact).render_pdf())).pages
		self.assertEqual(len(pages), 2)
		self.assertIn("test2@example.com", pages[1].extract_text())

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_keep_together_section_keeps_its_table_whole(self):
		from io import BytesIO

		from pypdf import PdfReader

		from frappe.utils.print_format_generator import PrintFormatGenerator

		pf = self.make(
			layout_with(
				{
					"fieldtype": "Table",
					"fieldname": "email_ids",
					"label": "Email Addresses",
					"table_columns": [{"fieldname": "email_id", "label": "Email ID", "fieldtype": "Data"}],
				},
				section={"keep_together": 1},
			),
			doc_type="Contact",
		)
		pf.pdf_generator = "Typst"
		contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "_Test",
				"last_name": "Contact",
				"email_ids": [
					{"email_id": "test1@example.com"},
					{"email_id": "test2@example.com", "page_break": 1},
				],
			}
		)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pages = PdfReader(BytesIO(PrintFormatGenerator(pf, contact).render_pdf())).pages
		self.assertEqual(len(pages), 1)
		self.assertEqual(pages[0].extract_text().count("Email ID"), 1)

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_render_pdf_produces_a_pdf(self):
		pf = self.make(layout_with({"fieldtype": "Data", "fieldname": "description", "label": "D"}))
		pf.pdf_generator = "Typst"
		todo = self.make_todo()
		from frappe.utils.print_format_generator import PrintFormatGenerator

		pdf = PrintFormatGenerator(pf, todo).render_pdf()
		self.assertEqual(pdf[:4], b"%PDF")

		from io import BytesIO

		from pypdf import PdfReader

		text = PdfReader(BytesIO(pdf)).pages[0].extract_text()
		self.assertIn("typst render test", text)

	@unittest.skipUnless(has_typst(), "typst not installed")
	def test_render_refuses_a_blocked_format(self):
		pf = self.make(layout_with({"fieldtype": "HTML", "fieldname": "h", "html": "<b>x</b>"}))
		pf.pdf_generator = "Typst"
		todo = self.make_todo()
		from frappe.utils.print_format_generator import PrintFormatGenerator

		with self.assertRaises(frappe.ValidationError):
			PrintFormatGenerator(pf, todo).render_pdf()
