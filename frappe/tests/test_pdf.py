# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import io

from pypdf import PdfReader
from pypdf.actions import JavaScript

import frappe
import frappe.utils.pdf as pdfgen
from frappe.core.doctype.file.test_file import make_test_image_file
from frappe.tests import IntegrationTestCase


def blank_pdf() -> bytes:
	from pypdf import PdfWriter

	writer = PdfWriter()
	writer.add_blank_page(width=72, height=72)
	stream = io.BytesIO()
	writer.write(stream)
	return stream.getvalue()


def pdf_with_document_level_js() -> bytes:
	from pypdf import PdfWriter

	writer = PdfWriter()
	writer.add_blank_page(width=72, height=72)
	writer.add_open_action(JavaScript("app.alert('hello from pdf');"))
	stream = io.BytesIO()
	writer.write(stream)
	return stream.getvalue()


def pdf_with_page_level_js() -> bytes:
	from pypdf import PdfWriter
	from pypdf.generic import DictionaryObject, NameObject, TextStringObject

	writer = PdfWriter()
	writer.add_blank_page(width=72, height=72)
	action = DictionaryObject(
		{
			NameObject("/S"): NameObject("/JavaScript"),
			NameObject("/JS"): TextStringObject("app.alert('hello from page');"),
		}
	)
	writer.pages[0][NameObject("/AA")] = DictionaryObject({NameObject("/O"): writer._add_object(action)})
	stream = io.BytesIO()
	writer.write(stream)
	return stream.getvalue()


def encrypted_pdf_with_js() -> bytes:
	from pypdf import PdfWriter

	writer = PdfWriter()
	writer.add_blank_page(width=72, height=72)
	writer.add_open_action(JavaScript("app.alert('hello from encrypted');"))
	writer.encrypt("frappe")
	stream = io.BytesIO()
	writer.write(stream)
	return stream.getvalue()


def js_reachable_without_resolving_indirects(content: bytes) -> bool:
	reader = PdfReader(io.BytesIO(content))

	def walk(obj):
		if isinstance(obj, dict):
			for key, value in obj.items():
				if key == "/Parent":
					continue
				if key in ("/JS", "/JavaScript"):
					return True
				if walk(value):
					return True
		elif isinstance(obj, list):
			for item in obj:
				if walk(item):
					return True
		return False

	if walk(reader.trailer.get("/Root", {})):
		return True
	return any(walk(page) for page in reader.pages)


def record_print(**kwargs):
	pass


class TestPdf(IntegrationTestCase):
	@property
	def html(self):
		return """<style>
			.print-format {
			 margin-top: 0mm;
			 margin-left: 10mm;
			 margin-right: 0mm;
			}
			</style>
			<p>This is a test html snippet</p>
			<div class="more-info">
				<a href="http://test.com">Test link 1</a>
				<a href="/about">Test link 2</a>
				<a href="login">Test link 3</a>
				<img src="/assets/frappe/test.jpg">
			</div>
			<div style="background-image: url('/assets/frappe/bg.jpg')">
				Please mail us at <a href="mailto:test@example.com">email</a>
			</div>"""

	def test_print_format_margins_are_read_from_html(self):
		from bs4 import BeautifulSoup

		def margins(html):
			styles = pdfgen.get_print_format_styles(BeautifulSoup(html, "html5lib"))
			return {style.name: style.value for style in styles}

		options = margins(self.html)
		self.assertEqual(options["margin-top"], "0")
		self.assertEqual(options["margin-left"], "10mm")
		self.assertEqual(options["margin-right"], "0")

		options = margins(
			"""<style>
			.print-format {
				margin-top: 0mm;
				margin-left: 10mm;
			}
			.print-format .more-info {
				margin-right: 15mm;
			}
			.print-format, .more-info {
				margin-bottom: 20mm;
			}
			</style>
			<div class="more-info">Hello</div>"""
		)
		self.assertEqual(options["margin-top"], "0")
		self.assertEqual(options["margin-left"], "10mm")
		self.assertEqual(options["margin-bottom"], "20mm")
		self.assertNotIn("margin-right", options)

	def test_pdf_encryption(self):
		password = "qwe"
		pdf = pdfgen.get_pdf(self.html, options={"password": password})
		reader = PdfReader(io.BytesIO(pdf))
		self.assertTrue(reader.is_encrypted)
		self.assertTrue(reader.decrypt(password))
		self.assertEqual(reader.trailer["/Encrypt"]["/V"], 5)
		self.assertEqual(reader.trailer["/Encrypt"]["/R"], 6)

	def test_password_opens_pdf_raw_or_normalized(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		password = "\u095c\u3000\uff11"
		pdf = pdfgen.encrypt_pdf(blank_pdf(), password)
		self.assertTrue(PdfReader(io.BytesIO(pdf)).decrypt(password.encode()))
		self.assertTrue(PdfReader(io.BytesIO(pdf)).decrypt(password))

	def test_password_of_only_invisible_characters_is_refused(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		with self.assertRaises(frappe.ValidationError):
			pdfgen.encrypt_pdf(blank_pdf(), "\u00ad\u200b")

	def test_event_handlers_render_with_chromium(self):
		from frappe.utils.pdf_generator.pluto import plutoprint_can_render

		self.assertFalse(plutoprint_can_render('<img src="data:," onload="this.after(\'note\')">'))

	def test_password_with_output_writer_appends_pages(self):
		from pypdf import PdfWriter

		output = pdfgen.get_pdf("<p>first</p>", options={"password": "qwe"}, output=PdfWriter())
		self.assertEqual(len(output.pages), 1)

	def test_repeated_header_marked_hidden_pdf_still_prints(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pdf = pdfgen.get_pdf(
			'<div id="header-html" class="hidden-pdf"><b>REPORT HEADER</b></div><p>report body</p>'
		)
		text = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
		self.assertIn("REPORT HEADER", text)
		self.assertIn("report body", text)

	def test_empty_header_and_footer_are_skipped(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pdf = pdfgen.get_pdf(
			'<div id="header-html" class="hidden-pdf"></div><p>body text</p><div id="footer-html"></div>'
		)
		self.assertIn("body text", PdfReader(io.BytesIO(pdf)).pages[0].extract_text())

	def test_print_format_margins_keep_header_and_footer_on_every_page(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		rows = "".join(f"<p>row {i}</p>" for i in range(150))
		pdf = pdfgen.get_pdf(
			"<style>.print-format { margin-top: 30mm; margin-bottom: 20mm; }</style>"
			'<div class="print-format"><div id="header-html"><b>TOP</b></div>'
			f"{rows}"
			'<div id="footer-html">Page <span class="page"></span> of <span class="topage"></span></div></div>'
		)
		pages = PdfReader(io.BytesIO(pdf)).pages
		self.assertGreater(len(pages), 1)
		for number, page in enumerate(pages, start=1):
			text = page.extract_text()
			self.assertIn("TOP", text)
			self.assertIn(f"Page {number} of {len(pages)}", text)

	def test_links_are_clickable_where_they_print_with_header_and_footer(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pdf = pdfgen.get_pdf(
			'<div id="header-html"><a href="https://example.com/brochure">Brochure</a></div>'
			'<a href="https://example.com/manual">Manual</a>'
			'<div id="footer-html"><b>BOTTOM</b></div>'
		)
		page = PdfReader(io.BytesIO(pdf)).pages[0]
		baselines = {}

		def record_baseline(text, cm, tm, *_):
			baselines[text.strip()] = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]

		page.extract_text(visitor_text=record_baseline)
		self.assertEqual(len(page["/Annots"]), 2)
		for annotation in page["/Annots"]:
			annotation = annotation.get_object()
			text = annotation["/A"]["/URI"].rsplit("/", 1)[1].title()
			_, bottom, _, top = annotation["/Rect"]
			self.assertGreaterEqual(baselines[text], bottom, text)
			self.assertLessEqual(baselines[text], top, text)

	def test_internal_link_lands_on_its_target_with_footer(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pdf = pdfgen.get_pdf(
			'<a href="#totals">See totals</a>'
			+ "<p>row</p>" * 80
			+ '<p id="totals">Totals</p><div id="footer-html"><p style="height: 150px">BOTTOM</p></div>'
		)
		reader = PdfReader(io.BytesIO(pdf))
		page, _, _, top, _ = reader.pages[0]["/Annots"][0].get_object()["/Dest"]
		baselines = []

		def record_baseline(text, cm, tm, *_):
			if text.strip() == "Totals":
				baselines.append(tm[4] * cm[1] + tm[5] * cm[3] + cm[5])

		reader.pages[reader.get_page_number(page.get_object())].extract_text(visitor_text=record_baseline)
		self.assertEqual(len(baselines), 1)
		self.assertGreater(top, baselines[0])
		self.assertLess(top, baselines[0] + 72)

	def test_header_and_footer_keep_the_document_title(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pdf = pdfgen.get_pdf(
			"<title>Sales Invoice: SINV-0001</title>"
			'<div id="header-html"><b>TOP</b></div><p>body text</p><div id="footer-html"><b>BOTTOM</b></div>'
		)
		self.assertEqual(PdfReader(io.BytesIO(pdf)).metadata.title, "Sales Invoice: SINV-0001")

	def test_footer_is_measured_at_the_width_it_prints(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		block = '<span style="display: inline-block; width: 380px; height: 40px"></span>'
		footer = (
			f'<div id="footer-html">{block}{block}'
			'<p>Page <span class="page"></span> of <span class="topage"></span></p></div>'
		)
		pages = PdfReader(io.BytesIO(pdfgen.get_pdf("<p>row</p>" * 120 + footer))).pages
		self.assertGreater(len(pages), 1)
		for number, page in enumerate(pages, start=1):
			self.assertIn(f"Page {number} of {len(pages)}", page.extract_text())

	def test_footer_visible_last_page_prints_on_last_page_only(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		html = (
			"<p>row</p>" * 120 + '<div id="footer-html"><p class="visible-last-page">Grand Total</p>'
			'<p>Page <span class="page"></span> of <span class="topage"></span></p></div>'
		)
		for pdf_generator in ("chrome", "PlutoPrint"):
			with self.subTest(pdf_generator=pdf_generator):
				pdf = pdfgen.get_pdf(html, pdf_generator=pdf_generator)
				texts = [page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages]
				self.assertGreater(len(texts), 1)
				self.assertNotIn("Grand Total", "".join(texts[:-1]))
				self.assertIn("Grand Total", texts[-1])

	def test_footer_first_page_classes_pick_their_pages(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		html = (
			"<p>row</p>" * 120 + '<div id="footer-html"><p class="visible-first-page">Cover Note</p>'
			'<p class="hidden-first-page">Continued</p>'
			'<p>Page <span class="page"></span> of <span class="topage"></span></p></div>'
		)
		for pdf_generator in ("chrome", "PlutoPrint"):
			with self.subTest(pdf_generator=pdf_generator):
				pdf = pdfgen.get_pdf(html, pdf_generator=pdf_generator)
				first, *later = [page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages]
				self.assertTrue(later)
				self.assertIn("Cover Note", first)
				self.assertNotIn("Continued", first)
				self.assertNotIn("Cover Note", "".join(later))
				self.assertIn("Continued", later[0])

	def test_container_query_matches_content_wider_than_the_page(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		html = (
			"<style>.wide { display: none } @container (min-width: 250mm) { .wide { display: block } }</style>"
			'<div style="container-type: inline-size"><p class="wide">Wide layout</p>'
			'<div style="width: 300mm">row</div></div>'
		)
		pdf = pdfgen.get_pdf(html, pdf_generator="PlutoPrint")
		self.assertIn("Wide layout", PdfReader(io.BytesIO(pdf)).pages[0].extract_text())

	def test_pdf_renders_while_another_render_has_a_tab_open(self):
		from frappe.utils.chromium import CDPSocketClient, ChromiumManager, Page
		from frappe.utils.pdf import get_host_url

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		generator, token = ChromiumManager.acquire()
		self.addCleanup(generator.release, token)
		if not generator._devtools_url:
			generator._set_devtools_url()
		session = CDPSocketClient(generator._devtools_url)
		session.connect()
		self.addCleanup(session.disconnect)
		context, _error = session.send("Target.createBrowserContext", {"disposeOnDetach": True})
		page = Page(session, context["browserContextId"], "body")
		page.set_tab_url(get_host_url())
		page.wait_for_navigate()

		pdf = pdfgen.get_pdf("<p>body text</p>")
		self.assertIn("body text", PdfReader(io.BytesIO(pdf)).pages[0].extract_text())

	def test_two_pdfs_started_together_both_render(self):
		import threading

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		site, sites_path = frappe.local.site, frappe.local.sites_path
		pdfs = []
		both_ready = threading.Barrier(2)

		def render():
			try:
				frappe.init(site, sites_path=sites_path)
				frappe.connect()
				frappe.set_user("test@example.com")
				both_ready.wait()
				pdfs.append(pdfgen.get_pdf("<p>body text</p>"))
			finally:
				frappe.destroy()

		renders = [threading.Thread(target=render, daemon=True) for _ in range(2)]
		for thread in renders:
			thread.start()
		for thread in renders:
			thread.join(timeout=60)
		self.assertEqual(len(pdfs), 2)

	def test_chromium_left_behind_by_a_dead_worker_is_reaped(self):
		import os
		import signal
		import subprocess
		import time

		import psutil

		from frappe.utils.chromium import ChromiumManager
		from frappe.utils.chromium.download import find_or_download_chromium_executable

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		chromium = os.path.realpath(find_or_download_chromium_executable())
		if not chromium.startswith(
			os.path.join(os.path.realpath(frappe.utils.get_bench_path()), "chromium", "")
		):
			self.skipTest(
				"Only the Chromium downloaded into the bench is reaped when its parent is not pid 1"
			)
		# Not ppid 1: a desktop session reparents orphans to `systemd --user`.
		holder = subprocess.Popen(
			["sh", "-c", '"$0" --headless --no-sandbox --remote-debugging-port=0 & wait', chromium],
			stdout=subprocess.DEVNULL,
			stderr=subprocess.DEVNULL,
			start_new_session=True,
		)
		self.addCleanup(holder.wait)
		self.addCleanup(lambda: holder.poll() is None and os.killpg(holder.pid, signal.SIGKILL))
		deadline = time.monotonic() + 10
		while (
			not (orphans := [p for p in psutil.Process(holder.pid).children() if p.exe() == chromium])
			and time.monotonic() < deadline
		):
			time.sleep(0.05)
		self.assertTrue(orphans)

		generator, token = ChromiumManager.acquire()
		generator.release(token)

		_, alive = psutil.wait_procs(orphans, timeout=5)
		self.assertFalse(alive)

	def test_pages_merged_with_header_and_footer_are_compressed(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		pdf = pdfgen.get_pdf(
			'<div id="header-html"><b>TOP</b></div><p>body text</p><div id="footer-html"><b>BOTTOM</b></div>'
		)
		contents = PdfReader(io.BytesIO(pdf)).pages[0]["/Contents"]
		self.assertEqual(contents.get("/Filter"), "/FlateDecode")

	def test_header_is_measured_after_its_image_loads(self):
		import threading
		import time
		from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
		from unittest.mock import patch

		class SlowImageHandler(BaseHTTPRequestHandler):
			def do_GET(self):
				time.sleep(0.5)
				self.send_response(200)
				self.send_header("Content-Type", "image/svg+xml")
				self.end_headers()
				self.wfile.write(b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="900"/>')

		server = ThreadingHTTPServer(("127.0.0.1", 0), SlowImageHandler)
		threading.Thread(target=server.serve_forever, daemon=True).start()
		self.addCleanup(server.server_close)
		self.addCleanup(server.shutdown)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with patch("frappe.utils.chromium.page.allows_internal_print_urls", return_value=True):
			pdf = pdfgen.get_pdf(
				f'<div id="header-html"><img src="http://127.0.0.1:{server.server_port}"></div>'
				+ "<p>row</p>" * 10
			)
		self.assertGreater(len(PdfReader(io.BytesIO(pdf)).pages), 1)

	def test_pdf_browser_has_no_network_of_its_own(self):
		import socket
		from unittest.mock import patch

		server = socket.create_server(("127.0.0.1", 0))
		server.settimeout(1)
		self.addCleanup(server.close)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with patch("frappe.utils.chromium.page.allows_internal_print_urls", return_value=False):
			pdfgen.get_pdf(
				f'<script>new WebSocket("ws://127.0.0.1:{server.getsockname()[1]}")</script><p>row</p>'
			)
		with self.assertRaises(TimeoutError):
			server.accept()

	def test_bulk_pdf_with_password_keeps_every_document(self):
		import json

		from frappe.utils.print_format import _download_multi_pdf

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		names = [
			frappe.get_doc({"doctype": "ToDo", "description": f"bulk {i}"}).insert().name for i in range(2)
		]

		_download_multi_pdf(
			"ToDo", json.dumps(names), format="Standard", options=json.dumps({"password": "qwe"})
		)

		reader = PdfReader(io.BytesIO(frappe.local.response.filecontent))
		self.assertTrue(reader.is_encrypted)
		self.assertEqual(reader.trailer["/Encrypt"]["/V"], 5)
		self.assertTrue(reader.decrypt("qwe"))
		self.assertGreaterEqual(len(reader.pages), 2)

	def test_bulk_pdf_bookmarks_each_document(self):
		from frappe.utils.print_format import _download_multi_pdf

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		names = [
			frappe.get_doc({"doctype": "ToDo", "description": description}).insert().name
			for description in ("Call Northwind Traders", "Follow up with Litware")
		]

		_download_multi_pdf("ToDo", frappe.as_json(names))

		reader = PdfReader(io.BytesIO(frappe.local.response.filecontent))
		self.assertEqual(
			[(item.title, reader.get_destination_page_number(item)) for item in reader.outline],
			[(names[0], 0), (names[1], 1)],
		)

	def test_bulk_pdf_by_doctype_skips_a_deleted_document(self):
		from frappe.utils.print_format import _download_multi_pdf

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Call Northwind Traders"}).insert()
		deleted = frappe.get_doc({"doctype": "ToDo", "description": "Follow up with Litware"}).insert()
		deleted.delete()
		task_id = frappe.generate_hash()

		_download_multi_pdf({"ToDo": [todo.name, deleted.name]}, "ToDo", task_id=task_id)

		file = frappe.get_doc("File", {"file_name": f"ToDo_{task_id}.pdf"})
		self.assertEqual(len(PdfReader(io.BytesIO(file.get_content())).pages), 1)

	def test_bulk_pdf_lists_the_documents_it_could_not_print(self):
		from unittest.mock import ANY, patch

		from frappe.utils.print_format import _download_multi_pdf

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Call Northwind Traders"}).insert()
		deleted = frappe.get_doc({"doctype": "ToDo", "description": "Follow up with Litware"}).insert()
		deleted.delete()

		with patch.object(frappe, "publish_realtime") as publish_realtime:
			_download_multi_pdf("ToDo", frappe.as_json([todo.name, deleted.name]))

		publish_realtime.assert_called_with(event="msgprint", message=ANY)
		self.assertIn(deleted.name, publish_realtime.call_args.kwargs["message"].message[0])

	def test_large_pdf_is_optimized_before_encryption(self):
		import os

		from PIL import Image

		path = frappe.get_site_path("public", "files", "_test_large_photo.jpg")
		Image.effect_noise((3000, 3000), 80).convert("RGB").save(path, quality=95)
		self.addCleanup(os.remove, path)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		html = '<p>photo</p><img src="/files/_test_large_photo.jpg" style="width: 80px">'
		self.assertLess(len(pdfgen.get_pdf(html)), pdfgen.LARGE_PDF_SIZE)

		reader = PdfReader(io.BytesIO(pdfgen.get_pdf(html, {"password": "qwe"})))
		self.assertTrue(reader.is_encrypted)
		self.assertTrue(reader.decrypt("qwe"))

	def test_large_pdf_without_images_is_not_optimized(self):
		from unittest.mock import patch

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		with (
			patch.object(pdfgen, "LARGE_PDF_SIZE", 0),
			patch.object(pdfgen, "optimize_pdf") as optimize_pdf,
		):
			pdfgen.get_pdf("<p>Renew the example.com domain</p>")

		optimize_pdf.assert_not_called()

	def test_large_pdf_with_translucent_image_is_optimized(self):
		import os

		from PIL import Image

		path = frappe.get_site_path("public", "files", "_test_translucent_photo.jpg")
		Image.effect_noise((3000, 3000), 80).convert("RGB").save(path, quality=95)
		self.addCleanup(os.remove, path)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		html = '<img src="/files/_test_translucent_photo.jpg" style="width: 80px; opacity: 0.5">'
		self.assertLess(len(pdfgen.get_pdf(html)), pdfgen.LARGE_PDF_SIZE)

	def test_pdf_visibility_classes_apply_to_the_body(self):
		pdf = pdfgen.get_pdf(
			"<style>.visible-pdf { display: none; }</style>"
			'<p class="hidden-pdf">screen only</p><p class="visible-pdf">pdf only</p>'
		)
		text = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
		self.assertIn("pdf only", text)
		self.assertNotIn("screen only", text)

	def test_on_print_pdf_hook_runs_for_chrome_prints(self):
		from unittest.mock import patch

		get_hooks = frappe.get_hooks
		calls = []

		def hooks(hook=None, *args, **kwargs):
			if hook == "on_print_pdf":
				return ["frappe.tests.test_pdf.record_print"]
			return get_hooks(hook, *args, **kwargs)

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "print hook"}).insert()

		with (
			patch.object(frappe, "get_hooks", side_effect=hooks),
			patch("frappe.tests.test_pdf.record_print", side_effect=lambda **kw: calls.append(kw)),
			patch("frappe.utils.pdf.get_chrome_pdf", return_value=b"%PDF-"),
		):
			frappe.get_print("ToDo", todo.name, as_pdf=True)

		self.assertEqual(calls, [{"doctype": "ToDo", "name": todo.name, "print_format": None}])

	def test_on_print_pdf_hook_runs_for_emailed_prints(self):
		from unittest.mock import patch

		get_hooks = frappe.get_hooks
		calls = []

		def hooks(hook=None, *args, **kwargs):
			if hook == "on_print_pdf":
				return ["frappe.tests.test_pdf.record_print"]
			return get_hooks(hook, *args, **kwargs)

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "print hook"}).insert()

		with (
			patch.object(frappe, "get_hooks", side_effect=hooks),
			patch("frappe.tests.test_pdf.record_print", side_effect=lambda **kw: calls.append(kw)),
			patch("frappe.utils.pdf.get_chrome_pdf", return_value=b"%PDF-"),
		):
			frappe.attach_print("ToDo", todo.name)

		self.assertEqual(calls, [{"doctype": "ToDo", "name": todo.name, "print_format": None}])

	def test_emailed_print_leaves_cached_doc_unchanged(self):
		from unittest.mock import patch

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "emailed print"}).insert()

		with patch("frappe.utils.pdf.get_chrome_pdf", return_value=b"%PDF-"):
			frappe.attach_print("ToDo", todo.name)

		self.assertFalse(frappe.get_cached_doc("ToDo", todo.name).flags.in_print)

	def test_on_print_pdf_hook_runs_for_bulk_prints(self):
		from unittest.mock import patch

		from frappe.utils.print_format import _download_multi_pdf

		get_hooks = frappe.get_hooks
		calls = []

		def hooks(hook=None, *args, **kwargs):
			if hook == "on_print_pdf":
				return ["frappe.tests.test_pdf.record_print"]
			return get_hooks(hook, *args, **kwargs)

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "print hook"}).insert()

		with (
			patch.object(frappe, "get_hooks", side_effect=hooks),
			patch("frappe.tests.test_pdf.record_print", side_effect=lambda **kw: calls.append(kw)),
		):
			_download_multi_pdf("ToDo", frappe.as_json([todo.name]))

		self.assertEqual(calls, [{"doctype": "ToDo", "name": todo.name, "print_format": None}])

	def test_on_print_pdf_hook_runs_for_builder_downloads(self):
		from unittest.mock import patch

		from frappe.utils.print_format_generator import download_pdf

		get_hooks = frappe.get_hooks
		calls = []

		def hooks(hook=None, *args, **kwargs):
			if hook == "on_print_pdf":
				return ["frappe.tests.test_pdf.record_print"]
			return get_hooks(hook, *args, **kwargs)

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "print hook"}).insert()

		with (
			patch.object(frappe, "get_hooks", side_effect=hooks),
			patch("frappe.tests.test_pdf.record_print", side_effect=lambda **kw: calls.append(kw)),
		):
			download_pdf("ToDo", todo.name, print_format="Standard")

		self.assertEqual(calls, [{"doctype": "ToDo", "name": todo.name, "print_format": "Standard"}])

	def test_report_pdf_fits_wide_tables_and_runs_no_scripts(self):
		from frappe.utils import print_format

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		header = "".join(f"<th>Column{i:02d}</th>" for i in range(1, 31))
		html = (
			"<div id='header-html'><b>Report Header</b>"
			"<script>document.currentScript.parentNode.append('header script ran')</script></div>"
			f"<table><tr>{header}</tr></table><script>document.body.append('script ran')</script>"
		)
		print_format.report_to_pdf(html, orientation="Landscape")

		text = PdfReader(io.BytesIO(frappe.local.response.filecontent)).pages[0].extract_text()
		self.assertIn("Column01", text)
		self.assertIn("Column30", text)
		self.assertIn("Report Header", text)
		self.assertNotIn("script ran", text)

	def test_report_pdf_blocks_external_requests(self):
		from unittest.mock import patch

		from frappe.utils import print_format

		with patch.object(print_format, "get_pdf", return_value=blank_pdf()) as get_report_pdf:
			print_format.report_to_pdf("<table><tr><td>a report</td></tr></table>", orientation="Portrait")

		options = get_report_pdf.call_args.args[1]
		self.assertTrue(options["block-external-requests"])
		self.assertTrue(options["shrink-to-fit"])
		self.assertEqual(options["orientation"], "Portrait")

	def test_network_print_raises_the_pdf_generation_error(self):
		import sys
		from unittest.mock import MagicMock, patch

		from frappe.utils import print_format

		printer = frappe.get_doc(
			doctype="Network Printer Settings",
			name="Office Printer",
			server_ip="localhost",
			port=631,
			printer_name="Office Printer",
		).insert()
		cups = MagicMock(IPPError=type("IPPError", (Exception,), {}))
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		with (
			patch.dict(sys.modules, {"cups": cups}),
			patch.object(frappe, "get_print", side_effect=ConnectionRefusedError),
			self.assertRaises(ConnectionRefusedError),
		):
			print_format.print_by_server("User", "test@example.com", printer.name)

	def test_print_styles_are_read_without_fetching_css_imports(self):
		import threading
		from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

		requested = []

		class StylesheetHandler(BaseHTTPRequestHandler):
			def do_GET(self):
				requested.append(self.path)

		server = ThreadingHTTPServer(("127.0.0.1", 0), StylesheetHandler)
		threading.Thread(target=server.serve_forever, daemon=True).start()
		self.addCleanup(server.server_close)
		self.addCleanup(server.shutdown)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

		pdfgen.get_pdf(
			f'<style>@import url("http://127.0.0.1:{server.server_port}/print.css");</style><p>row</p>',
			{"block-external-requests": True},
		)
		self.assertEqual(requested, [])

	def test_pdf_generation_as_a_user(self):
		frappe.set_user("Administrator")
		pdf = pdfgen.get_pdf(self.html)
		self.assertTrue(pdf)

	def test_private_images_in_pdf(self):
		with make_test_image_file(private=True) as file:
			html = f""" <div>
				<img src="{file.file_url}" class='responsive'>
				<img src="{file.unique_url}" class='responsive'>
			</div>
			"""

			pdf = pdfgen.get_pdf(html)

		# If image was actually retrieved then size will be  in few kbs, else bytes.
		self.assertGreaterEqual(len(pdf), 10_000)

	def test_pdf_contains_js_detects_document_level_js(self):
		content = pdf_with_document_level_js()
		self.assertFalse(js_reachable_without_resolving_indirects(content))
		self.assertTrue(pdfgen.pdf_contains_js(content))

	def test_pdf_contains_js_detects_page_level_js(self):
		content = pdf_with_page_level_js()
		self.assertFalse(js_reachable_without_resolving_indirects(content))
		self.assertTrue(pdfgen.pdf_contains_js(content))

	def test_pdf_contains_js_false_for_clean_pdf(self):
		self.assertFalse(pdfgen.pdf_contains_js(blank_pdf()))

	def test_pdf_contains_js_does_not_raise_on_encrypted_pdf(self):
		self.assertFalse(pdfgen.pdf_contains_js(encrypted_pdf_with_js()))


class TestChromePdfGeometry(IntegrationTestCase):
	"""Unit tests for Browser paper geometry — no chromium process involved."""

	def make_browser(self, options, header_height=None, footer_height=None):
		from types import SimpleNamespace

		from bs4 import BeautifulSoup

		from frappe.utils.pdf_generator.browser import Browser

		browser = Browser.__new__(Browser)
		browser.is_print_designer = False
		browser.print_format = None
		browser.options = options
		browser.soup = BeautifulSoup("<html><head></head><body></body></html>", "html5lib")

		def page(height):
			return SimpleNamespace(
				options={}, set_device_metrics=lambda width: None, get_element_height=lambda: height
			)

		browser.body_page = SimpleNamespace(options={})
		browser.header_page = page(header_height) if header_height is not None else None
		browser.footer_page = page(footer_height) if footer_height is not None else None
		return browser

	def test_custom_page_size_converted_from_mm(self):
		from frappe.tests.classes.context_managers import change_settings

		with change_settings(
			"Print Settings", pdf_page_size="Custom", pdf_page_height=297, pdf_page_width=210
		):
			browser = self.make_browser({})
			browser.prepare_options_for_pdf()

		# 210x297mm must match A4 in inches, not be consumed as px
		self.assertAlmostEqual(browser.body_page.options["paperWidth"], 8.27, delta=0.05)
		self.assertAlmostEqual(browser.body_page.options["paperHeight"], 11.69, delta=0.05)

	def test_every_print_settings_page_size_is_known(self):
		from frappe.utils.pdf_generator.browser import PageSize

		options = frappe.get_meta("Print Settings").get_field("pdf_page_size").options.split("\n")
		for size in options:
			if size != "Custom":
				self.assertTrue(PageSize.get(size), size)

	def test_landscape_orientation_swaps_paper_size(self):
		for orientation in ("Landscape", "landscape"):
			browser = self.make_browser({"page-size": "A4", "orientation": orientation})
			browser.prepare_options_for_pdf()

			self.assertAlmostEqual(browser.body_page.options["paperWidth"], 11.69, delta=0.05)
			self.assertAlmostEqual(browser.body_page.options["paperHeight"], 8.27, delta=0.05)

	def test_b5_page_size_is_portrait(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		browser = self.make_browser({"page-size": "B5"})
		browser.prepare_options_for_pdf()

		self.assertAlmostEqual(browser.body_page.options["paperWidth"], 6.93, delta=0.05)
		self.assertAlmostEqual(browser.body_page.options["paperHeight"], 9.84, delta=0.05)

	def test_print_format_margin_without_a_length_is_ignored(self):
		from bs4 import BeautifulSoup

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		browser = self.make_browser({"page-size": "A4"})
		browser.soup = BeautifulSoup("<style>.print-format { margin-left: auto; }</style>", "html5lib")
		browser.prepare_options_for_pdf()

		self.assertAlmostEqual(browser.body_page.options["marginLeft"], 15 / 25.4, delta=0.01)

	def test_print_format_page_margin_reaches_pdf(self):
		print_format = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": "Test Page Margin",
				"doc_type": "ToDo",
				"custom_format": 1,
				"print_format_type": "Jinja",
				"html": "<p>{{ doc.name }}</p>",
				"css": "@page { margin: 40mm 10mm 20mm 30mm; }",
			}
		).insert(ignore_if_duplicate=True)
		self.addCleanup(print_format.delete)
		browser = self.make_browser({"page-size": "A4"})
		browser.print_format = print_format.name
		browser.prepare_options_for_pdf()

		options = browser.body_page.options
		self.assertAlmostEqual(options["marginTop"], 40 / 25.4, delta=0.01)
		self.assertAlmostEqual(options["marginRight"], 10 / 25.4, delta=0.01)
		self.assertAlmostEqual(options["marginBottom"], 20 / 25.4, delta=0.01)
		self.assertAlmostEqual(options["marginLeft"], 30 / 25.4, delta=0.01)

		from frappe.www.printview import get_page_rule_margins

		self.assertEqual(
			get_page_rule_margins("@page { margin: auto 12pt 5mm 0; }"),
			{"margin-bottom": "5mm", "margin-left": "0"},
		)

	def test_custom_page_size_without_dimensions_raises(self):
		from unittest.mock import patch

		# Print Settings validation forbids zero dimensions, so this state is only
		# reachable when print CSS declares page-size: Custom without dimensions
		browser = self.make_browser({"page-size": "Custom"})
		with patch.object(frappe.db, "get_single_value", return_value=None):
			self.assertRaisesRegex(
				frappe.ValidationError, "Custom page size", browser.prepare_options_for_pdf
			)

	def test_header_spacing_parsed_from_css_string(self):
		from frappe.utils.print_utils import convert_uom

		for spacing in ("5mm", "5"):
			browser = self.make_browser({"page-size": "A4", "header-spacing": spacing}, header_height=100)
			browser.prepare_options_for_pdf()
			expected = convert_uom(
				100 + convert_uom(5, "mm", "px", only_number=True), "px", "in", only_number=True
			)
			self.assertAlmostEqual(browser.header_page.options["paperHeight"], expected, delta=0.01)

	def test_oversized_header_footer_raises(self):
		browser = self.make_browser({"page-size": "A4"}, header_height=1000, footer_height=300)
		self.assertRaisesRegex(frappe.ValidationError, "no room for content", browser.prepare_options_for_pdf)


class TestTaggedPdf(IntegrationTestCase):
	def setUp(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")

	def get_tagged_pdf(self, header="", footer=""):
		return pdfgen.get_pdf(f"{header}<p>body</p>{footer}", {"generate-tagged-pdf": True})

	def get_marked_content(self, pdf):
		from pypdf.generic import ContentStream

		reader = PdfReader(io.BytesIO(pdf))
		operations = ContentStream(reader.pages[0].get_contents(), reader).operations
		return [operands for operands, operator in operations if operator == b"BDC"]

	def get_artifacts(self, pdf):
		return [properties for tag, properties in self.get_marked_content(pdf) if tag == "/Artifact"]

	def test_setting_tags_the_pdf(self):
		with self.change_settings("Print Settings", tagged_pdf=1):
			pdf = pdfgen.get_pdf("<p>body</p>")
		self.assertIn("/MarkInfo", PdfReader(io.BytesIO(pdf)).root_object)

	def test_pdf_is_not_tagged_by_default(self):
		pdf = pdfgen.get_pdf("<p>body</p>")
		self.assertNotIn("/MarkInfo", PdfReader(io.BytesIO(pdf)).root_object)

	def test_option_overrides_the_setting(self):
		with self.change_settings("Print Settings", tagged_pdf=1):
			pdf = pdfgen.get_pdf("<p>body</p>", {"generate-tagged-pdf": False})
		self.assertNotIn("/MarkInfo", PdfReader(io.BytesIO(pdf)).root_object)

	def test_header_is_an_artifact(self):
		pdf = self.get_tagged_pdf(header='<div id="header-html">TOP</div>')
		self.assertEqual([artifact["/Subtype"] for artifact in self.get_artifacts(pdf)], ["/Header"])

	def test_footer_is_an_artifact(self):
		pdf = self.get_tagged_pdf(footer='<div id="footer-html">BOTTOM</div>')
		self.assertEqual([artifact["/Subtype"] for artifact in self.get_artifacts(pdf)], ["/Footer"])

	def test_header_and_footer_do_not_reuse_the_body_tags(self):
		pdf = self.get_tagged_pdf('<div id="header-html">TOP</div>', '<div id="footer-html">BOTTOM</div>')
		tags = [properties for _, properties in self.get_marked_content(pdf) if "/MCID" in properties]
		self.assertEqual([properties["/MCID"] for properties in tags], [0])

	def test_page_background_is_an_artifact(self):
		from frappe.utils.print_format_generator import PrintFormatGenerator

		print_format = frappe.new_doc("Print Format", doc_type="ToDo", format_data="{}")
		todo = frappe.get_doc({"doctype": "ToDo", "description": "Oak"}).insert()
		generator = PrintFormatGenerator(print_format, todo)
		pdf = generator.underlay_background(self.get_tagged_pdf(), {"url": "", "opacity": 100})
		self.assertIn("/Background", [artifact["/Type"] for artifact in self.get_artifacts(pdf)])


class TestChromeCdpReliability(IntegrationTestCase):
	"""Unit tests for CDP failure handling — no chromium process involved."""

	def make_client(self):
		from frappe.utils.chromium.cdp_connection import CDPSocketClient

		client = CDPSocketClient("ws://never-connected")
		self.addCleanup(client.loop.close)
		return client

	def test_fail_pending_messages_resolves_inflight_commands(self):
		client = self.make_client()
		future = client.loop.create_future()
		client.pending_messages = {1: future, ("Page.printToPDF", None, None, None): future}

		client._fail_pending_messages()

		self.assertTrue(future.done())
		self.assertIsInstance(future.exception(), ConnectionError)
		self.assertFalse(client.pending_messages)

	def test_send_times_out_when_chromium_never_responds(self):
		class FakeConnection:
			async def send(self, message):
				pass

		client = self.make_client()
		client.connection = FakeConnection()
		client.COMMAND_TIMEOUT = 0.05

		with self.assertRaisesRegex(TimeoutError, "did not respond"):
			client.loop.run_until_complete(client._send("Page.printToPDF"))
		self.assertFalse(client.pending_messages)

	def test_evaluate_returns_result_when_retry_succeeds(self):
		from unittest.mock import patch

		from frappe.utils.chromium.page import Page

		class FakeSession:
			def __init__(self, script):
				self.script = script

			def send(self, method, params=None, session_id=None, return_future=False):
				if method == "Runtime.evaluate":
					return self.script.pop(0)
				return {}, None

		page = Page.__new__(Page)
		page.session_id = "sid"
		page.session = FakeSession([(None, {"message": "boom"}), ({"result": {"value": 2}}, None)])

		with patch("frappe.utils.chromium.page.time.sleep"):
			result = page.evaluate("1+1")
		self.assertEqual(result["result"]["value"], 2)

		page.session = FakeSession([(None, {"message": "boom"})] * 4)
		with patch("frappe.utils.chromium.page.time.sleep"):
			self.assertRaisesRegex(RuntimeError, "Error evaluating expression", page.evaluate, "1+1")

	def test_set_tab_url_raises_when_navigation_is_never_intercepted(self):
		from functools import partial
		from unittest.mock import patch

		from frappe.utils.chromium.page import Page

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		client = self.make_client()

		class ChromiumThatNeverNavigates:
			async def send(self, message):
				client._handle_message({"id": frappe.json.loads(message)["id"], "result": {}})

		client.connection = ChromiumThatNeverNavigates()
		page = Page.__new__(Page)
		page.session, page.session_id, page.target_id, page.frame_id = client, "sid", "tid", "fid"

		with patch.object(client, "wait_for_event", partial(client.wait_for_event, timeout=0.05)):
			self.assertRaisesRegex(RuntimeError, "Timed out", page.set_tab_url, "http://example.com")


class TestLabelSheet(IntegrationTestCase):
	def make_label_format(self):
		return frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": f"_Test Label {frappe.generate_hash(length=6)}",
				"doc_type": "ToDo",
				"print_format_builder_beta": 1,
				"pdf_generator": "Typst",
				"margin_top": 0,
				"margin_bottom": 0,
				"format_data": frappe.as_json(
					{
						"page": {"size": "Custom", "width": 70, "height": 37},
						"sections": [
							{"columns": [{"fields": [{"fieldtype": "Data", "fieldname": "description"}]}]}
						],
					}
				),
			}
		).insert()

	def print_labels(self, descriptions, **kwargs):
		from frappe.utils.print_format import _download_multi_pdf

		label_format = self.make_label_format()
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		names = [
			frappe.get_doc({"doctype": "ToDo", "description": description}).insert().name
			for description in descriptions
		]
		_download_multi_pdf(
			"ToDo",
			frappe.as_json(names),
			format=label_format.name,
			no_letterhead=True,
			options=frappe.as_json({"page-size": "Letter"}),
			**kwargs,
		)
		return PdfReader(io.BytesIO(frappe.local.response.filecontent))

	def test_labels_fill_sheets_in_order(self):
		reader = self.print_labels(["Oak", "Linen"], label_columns=3, label_rows=1, label_copies=2)

		self.assertEqual(
			[[page.extract_text().count(text) for text in ("Oak", "Linen")] for page in reader.pages],
			[[2, 1], [0, 1]],
		)

	def test_identical_sheets_are_kept(self):
		reader = self.print_labels(["Oak"], label_columns=1, label_rows=1, label_copies=3)

		self.assertEqual(len({page.indirect_reference.idnum for page in reader.pages}), 3)

	def test_sheet_takes_the_page_size_choice(self):
		reader = self.print_labels(["Oak"], label_columns=3, label_rows=1)

		self.assertAlmostEqual(float(reader.pages[0].mediabox.width), 216 * 72 / 25.4, places=1)

	def test_labels_beyond_the_limit_are_refused(self):
		from frappe.utils.print_format import LabelSheetError

		self.addCleanup(
			frappe.db.set_single_value,
			"Print Settings",
			"max_bulk_print_docs",
			frappe.db.get_single_value("Print Settings", "max_bulk_print_docs"),
		)
		frappe.db.set_single_value("Print Settings", "max_bulk_print_docs", 2)

		with self.assertRaises(LabelSheetError):
			self.print_labels(["Oak"], label_columns=3, label_rows=1, label_copies=3)

	def test_label_larger_than_its_cell_is_reported(self):
		from unittest.mock import patch

		from frappe.utils.print_format import LabelSheetError

		with patch("frappe.utils.print_format.publish_failure") as publish_failure:
			with self.assertRaises(LabelSheetError):
				self.print_labels(["Oak"], label_columns=4, label_rows=1, task_id=frappe.generate_hash())
		publish_failure.assert_called_once()
