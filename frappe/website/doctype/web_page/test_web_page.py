import os
from pathlib import Path

import frappe
from frappe.model import file_script
from frappe.tests import IntegrationTestCase
from frappe.website.path_resolver import PathResolver
from frappe.website.serve import get_response_content


class TestWebPage(IntegrationTestCase):
	def setUp(self):
		frappe.local.has_run_sandboxed_code = False
		frappe.db.delete("Web Page")
		for t in self.globalTestRecords["Web Page"]:
			frappe.get_doc(t).insert()

	def test_path_resolver(self):
		self.assertTrue(PathResolver("test-web-page-1").is_valid_path())
		self.assertTrue(PathResolver("test-web-page-1/test-web-page-2").is_valid_path())
		self.assertTrue(PathResolver("test-web-page-1/test-web-page-3").is_valid_path())
		self.assertFalse(PathResolver("test-web-page-1/test-web-page-Random").is_valid_path())

	def test_content_type(self):
		web_page = frappe.get_doc(
			doctype="Web Page",
			title="Test Content Type",
			published=1,
			content_type="Rich Text",
			main_section="rich text",
			main_section_md="# h1\nmarkdown content",
			main_section_html="<div>html content</div>",
		).insert()

		self.assertIn("rich text", get_response_content("/test-content-type"))

		web_page.content_type = "Markdown"
		web_page.save()
		self.assertIn("markdown content", get_response_content("/test-content-type"))

		web_page.content_type = "HTML"
		web_page.save()
		self.assertIn("html content", get_response_content("/test-content-type"))

		web_page.delete()

	def test_dynamic_route(self):
		web_page = frappe.get_doc(
			doctype="Web Page",
			title="Test Dynamic Route",
			published=1,
			dynamic_route=1,
			route="/doctype-view/<doctype>",
			content_type="HTML",
			dynamic_template=1,
			main_section_html="<div>{{ frappe.form_dict.doctype }}</div>",
		).insert()
		try:
			from frappe.utils import get_html_for_route

			content = get_html_for_route("/doctype-view/DocField")
			self.assertIn("<div>DocField</div>", content)
		finally:
			web_page.delete()

	def test_file_context_script_runs_plain_python(self):
		web_page = frappe.get_doc(
			doctype="Web Page",
			title="Test File Context",
			published=1,
			content_type="HTML",
			dynamic_template=1,
			main_section_html="<div>{{ greeting }}</div>",
			script_source="File",
		).insert()
		path = file_script.get_path(web_page)
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		self.assertTrue(path.endswith("scripts/web_page/test-file-context.py"))

		Path(path).write_text("import json\ncontext.greeting = 'file:' + json.dumps([1])\n")
		with self.enable_safe_exec():
			self.assertIn("<div>file:[1]</div>", get_response_content("/test-file-context"))

		web_page.delete()
		frappe.db.before_commit.run()
		frappe.db.transaction_writes = 0
		frappe.db.after_commit.run()
		self.assertFalse(os.path.exists(path))

	def test_switching_to_file_moves_context_script(self):
		web_page = frappe.get_doc(
			doctype="Web Page",
			title="Test Moved Context",
			context_script="context.greeting = 'moved'",
		).insert()
		self.addCleanup(web_page.delete)
		path = file_script.get_path(web_page)
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))

		web_page.script_source = "File"
		web_page.save()

		self.assertEqual(Path(path).read_text(), "context.greeting = 'moved'")
		self.assertFalse(frappe.db.get_value("Web Page", web_page.name, "context_script"))
