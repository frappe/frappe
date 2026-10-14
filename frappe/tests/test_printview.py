import frappe
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.tests.utils import FrappeTestCase
from frappe.utils.weasyprint import get_html
from frappe.www.printview import get_html_and_style


class PrintViewTest(FrappeTestCase):
	def test_print_view_without_errors(self):
		user = frappe.get_last_doc("User")

		messages_before = frappe.get_message_log()
		ret = get_html_and_style(doc=user.as_json(), print_format="Standard", no_letterhead=1)
		messages_after = frappe.get_message_log()

		if len(messages_after) > len(messages_before):
			new_messages = messages_after[len(messages_before) :]
			self.fail("Print view showing error/warnings: \n" + "\n".join(str(msg) for msg in new_messages))

		# html should exist
		self.assertTrue(bool(ret["html"]))

	def test_markdown_editor_values_are_sanitized(self):
		doctype = new_doctype(
			fields=[{"label": "Notes", "fieldname": "notes", "fieldtype": "Markdown Editor"}]
		).insert()
		doc = frappe.get_doc(
			doctype=doctype.name, notes="[Docs](https://example.com) [Run](javascript:alert(1))"
		).insert()
		notes_field = {"fieldtype": "Markdown Editor", "fieldname": "notes"}
		print_format = frappe.get_doc(
			doctype="Print Format",
			name=frappe.generate_hash(length=10),
			doc_type=doctype.name,
			print_format_builder_beta=1,
			format_data=frappe.as_json({"sections": [{"columns": [{"fields": [notes_field]}]}]}),
		).insert()

		with self.set_user("test@example.com"):
			html = get_html(doctype.name, doc.name, print_format.name)

		self.assertIn('href="https://example.com"', html)
		self.assertNotIn("javascript:", html)

	def test_classic_print_format_sanitizes_markdown(self):
		print_format = frappe.get_doc(
			doctype="Print Format",
			name=frappe.generate_hash(length=10),
			doc_type="ToDo",
			custom_format=1,
			html="{{ doc.description }}",
		).insert()
		todo = frappe.get_doc(
			doctype="ToDo",
			description="<!-- markdown -->[Docs](https://example.com) [Run](javascript:alert(1))",
		).insert()

		with self.set_user("test@example.com"):
			html = get_html_and_style(doc=todo.as_json(), print_format=print_format.name, no_letterhead=1)[
				"html"
			]

		self.assertIn('href="https://example.com"', html)
		self.assertNotIn("javascript:", html)

	def test_print_error(self):
		"""Print failures shouldn't generate PDF with failure message but instead escalate the error"""
		doctype = new_doctype(is_submittable=1).insert()

		doc = frappe.new_doc(doctype.name)
		doc.insert()
		doc.submit()
		doc.cancel()

		# cancelled doc can't be printed by default
		self.assertRaises(frappe.PermissionError, frappe.attach_print, doc.doctype, doc.name)

<<<<<<< HEAD
	def test_print_format_template_cannot_run_write_queries(self):
		title = frappe.generate_hash()
		note = frappe.get_doc(doctype="Note", title=title).insert()
		print_format = frappe.get_doc(
=======
	def test_report_pdf_allows_domains_added_with_ssl_certificate(self):
		from frappe.utils.print_format import report_to_pdf

		domains = [
			"plain.example.com",
			{
				"domain": "secure.example.com",
				"ssl_certificate": "/etc/ssl/secure.crt",
				"ssl_certificate_key": "/etc/ssl/secure.key",
			},
		]
		with (
			patch.dict(frappe.conf, {"domains": domains}),
			patch("frappe.utils.print_format.get_pdf", return_value=b"pdf") as get_pdf,
			patch.object(frappe.local, "response", frappe._dict()),
		):
			report_to_pdf("<p>Report</p>")

		bypass_hosts = get_pdf.call_args.args[1]["bypass-proxy-for"]
		self.assertIn("plain.example.com", bypass_hosts)
		self.assertIn("secure.example.com", bypass_hosts)

	def test_preview_from_form_values_sees_native_types(self):
		doctype = new_doctype(
			fields=[
				{"fieldname": "some_date", "fieldtype": "Date", "label": "Some Date"},
				{"fieldname": "some_time", "fieldtype": "Time", "label": "Some Time"},
			]
		).insert()
		doc = frappe.get_doc(doctype=doctype.name, some_date="2026-01-31", some_time="10:30:00").insert()
		pf = frappe.get_doc(
			doctype="Print Format",
			name=frappe.generate_hash(length=10),
			doc_type=doctype.name,
			custom_format=1,
			print_format_type="Jinja",
			html="date:{{ doc.some_date is string }} time:{{ doc.some_time is string }}",
		).insert()
		self.addCleanup(frappe.delete_doc, "Print Format", pf.name, force=True)

		html = get_html_and_style(doc=doc.as_json(), print_format=pf.name, no_letterhead=1)["html"]
		self.assertIn("date:False", html)
		self.assertIn("time:False", html)

	def test_preview_with_an_uncastable_value_leaves_no_message_behind(self):
		doctype = new_doctype(
			fields=[{"fieldname": "some_date", "fieldtype": "Date", "label": "Some Date"}]
		).insert()
		doc = frappe.get_doc(doctype=doctype.name, some_date="2026-01-31").insert()
		pf = frappe.get_doc(
			doctype="Print Format",
			name=frappe.generate_hash(length=10),
			doc_type=doctype.name,
			custom_format=1,
			print_format_type="Jinja",
			html="{{ doc.name }}",
		).insert()
		self.addCleanup(frappe.delete_doc, "Print Format", pf.name, force=True)
		posted = doc.as_dict()
		posted["some_date"] = "not-a-date"

		messages_before = len(frappe.get_message_log())
		html = get_html_and_style(doc=frappe.as_json(posted), print_format=pf.name, no_letterhead=1)["html"]

		self.assertIn(doc.name, html)
		self.assertEqual(len(frappe.get_message_log()), messages_before)

	def test_get_print_leaves_form_dict_as_it_found_it(self):
		note = frappe.get_doc(doctype="Note", title=frappe.generate_hash()).insert()
		print_format = self._beta_format("Note", pdf_generator="chrome", format_data="{}")
		seen = []

		def fake_chrome_pdf(print_format, html, options, output, pdf_generator=None):
			seen.append((frappe.form_dict.doctype, frappe.form_dict.name, pdf_generator))
			return b"pdf"

		with patch.object(frappe.local, "form_dict", frappe._dict(cmd="x")):
			with patch("frappe.utils.pdf.get_chrome_pdf", side_effect=fake_chrome_pdf):
				pdf = frappe.get_print("Note", note.name, print_format.name, as_pdf=True)
			self.assertEqual(pdf, b"pdf")
			self.assertEqual(seen, [("Note", note.name, "chrome")])
			self.assertEqual(frappe.local.form_dict, {"cmd": "x"})

			frappe.get_print("Note", note.name, "Standard")
			self.assertEqual(frappe.local.form_dict, {"cmd": "x"})

	def test_print_settings_font_size_wins_over_print_style(self):
		from frappe.www.printview import get_print_style

		original = frappe.db.get_single_value("Print Settings", "font_size")
		self.addCleanup(frappe.db.set_single_value, "Print Settings", "font_size", original)
		frappe.db.set_single_value("Print Settings", "font_size", 80)

		css = get_print_style(style="Redesign")
		style_css = frappe.db.get_value("Print Style", "Redesign", "css").strip()
		self.assertIn(style_css, css)
		self.assertGreater(css.rfind("font-size: 80.0pt"), css.find(style_css))

	def _beta_format(self, doctype, **kwargs):
		pf = frappe.get_doc(
			doctype="Print Format",
			name=frappe.generate_hash(length=10),
			doc_type=doctype,
			print_format_builder_beta=1,
			**kwargs,
		).insert()
		self.addCleanup(frappe.delete_doc, "Print Format", pf.name, force=True)
		return pf

	def test_print_preview_displays_link_titles(self):
		from frappe.www.printpreview import get_context

		doc, links = self._make_linked_print_doc()
		custom_format = frappe.get_doc(
>>>>>>> 48d0f5b (test(print): cover report PDF with SSL certificate domains)
			doctype="Print Format",
			name=frappe.generate_hash(),
			doc_type="Note",
			custom_format=1,
			print_format_type="Jinja",
			html=(
				'{% set note = frappe.qb.DocType("Note") %}'
				'{{ frappe.qb.update(note).set(note.title, "changed").where(note.name == doc.name).run() }}'
			),
		).insert()

		with self.assertRaises(frappe.PrintFormatError):
			get_html_and_style(doc="Note", name=note.name, print_format=print_format.name, no_letterhead=1)

		self.assertEqual(frappe.db.get_value("Note", note.name, "title"), title)
