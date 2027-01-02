# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import contextlib
import os
import socket
import threading
import time
from concurrent.futures import Future
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils.pdf_generator.page import Page, read_external_resource


def _make_page(session):
	"""Create a Page instance without triggering __init__ (which requires a live CDP session)."""
	page = object.__new__(Page)
	page.session = session
	page.session_id = "test_session"
	page.target_id = "test_target"
	page.frame_id = "test_frame"
	return page


def _run_in_executor(executor, func, *args):
	future = Future()
	try:
		future.set_result(func(*args))
	except Exception as error:
		future.set_exception(error)
	return future


def _make_session(captured):
	"""Mock CDP session that captures the Fetch.requestPaused callback and records send() calls."""
	session = MagicMock()
	session.loop.run_in_executor.side_effect = _run_in_executor

	def fake_start_listener(event_name, callback, *args):
		if event_name == "Fetch.requestPaused":
			captured[0] = callback

	session.start_listener.side_effect = fake_start_listener
	return session


class TestPdfStreamHandle(UnitTestCase):
	def _page_with_pdf_futures(self, response):
		import asyncio

		loop = asyncio.new_event_loop()
		self.addCleanup(loop.close)
		response_future = loop.create_future()
		if response is not None:
			response_future.set_result(response)
		send_task = loop.create_future()
		send_task.set_result(response_future)
		page = _make_page(MagicMock())
		page.wait_for_pdf = send_task
		return page

	def test_returns_the_stream_once_the_response_arrived(self):
		page = self._page_with_pdf_futures({"result": {"stream": "handle-1"}})
		self.assertEqual(page.get_pdf_stream_id(), "handle-1")
		page.session.wait_for_event.assert_any_call(page.wait_for_pdf.result(), timeout=30)

	def test_raises_instead_of_reading_a_pending_response(self):
		page = self._page_with_pdf_futures(None)
		with self.assertRaises(RuntimeError):
			page.get_pdf_stream_id()


def _fire_request(callback, request_id, url, **params):
	"""Simulate Chrome firing a Fetch.requestPaused CDP event."""
	callback(
		future=MagicMock(),
		response={
			"params": {
				"requestId": request_id,
				"request": {"url": url, "method": "GET"},
				**params,
			}
		},
	)


HOST = "https://example.frappe.test/"


class TestChromePDFLocalResourceInterceptor(UnitTestCase):
	"""Tests for the path-safety logic in Page.intercept_request_for_local_resources."""

	def setUp(self):
		self.captured = [None]
		self.session = _make_session(self.captured)
		self.page = _make_page(self.session)

	def _register(self):
		with patch("frappe.utils.pdf_generator.page.get_host_url", return_value=HOST):
			self.page.intercept_request_for_local_resources()
		return self.captured[0]

	def _sent_methods(self):
		return [c.args[0] for c in self.session.send.call_args_list]

	def test_root_url_sends_continue_not_read(self):
		"""
		Chrome requests the site root URL during page setup (empty path after host strip).
		The interceptor must send continueRequest — not attempt to read the public root
		directory as a file.
		"""
		callback = self._register()

		with (
			patch("frappe.utils.pdf_generator.page.get_host_url", return_value=HOST),
			patch("frappe.read_file") as mock_read,
		):
			_fire_request(callback, "req-1", HOST, resourceType="Document", frameId="test_frame")

		self.session.send.assert_any_call(
			"Fetch.continueRequest", {"requestId": "req-1"}, "test_session", True
		)
		mock_read.assert_not_called()

	def test_path_traversal_sends_fail(self):
		"""
		A path that resolves outside the site public root must be denied with failRequest.
		"""
		callback = self._register()

		with patch("frappe.utils.pdf_generator.page.get_host_url", return_value=HOST):
			_fire_request(callback, "req-2", HOST + "../../etc/passwd")

		sent = self._sent_methods()
		self.assertIn("Fetch.failRequest", sent)
		self.assertNotIn("Fetch.fulfillRequest", sent)

	def test_existing_public_file_sends_fulfill(self):
		"""
		A real file under the site public root must be served with fulfillRequest.

		Note: this test touches real disk via os.walk; it is skipped when
		site_public_root contains no files (e.g. a bare CI environment).
		"""
		site_public_root = os.path.realpath(frappe.utils.get_site_path("public"))
		real_file = None
		for root, _dirs, files in os.walk(site_public_root):
			for fname in files:
				candidate = os.path.join(root, fname)
				if os.path.isfile(candidate):
					real_file = candidate
					break
			if real_file:
				break

		if real_file is None:
			self.skipTest("No files found under site_public_root")

		rel_path = os.path.relpath(real_file, site_public_root)
		callback = self._register()

		with patch("frappe.utils.pdf_generator.page.get_host_url", return_value=HOST):
			_fire_request(callback, "req-3", HOST + rel_path)

		self.assertIn("Fetch.fulfillRequest", self._sent_methods())

	def test_unknown_origin_url_sends_continue(self):
		"""
		With internal URLs allowed in the common site config, requests for URLs outside
		the site host are passed through to the network.
		"""
		callback = self._register()

		with (
			patch("frappe.utils.pdf_generator.page.get_host_url", return_value=HOST),
			patch("frappe.utils.pdf_generator.page.allows_internal_print_urls", return_value=True),
		):
			_fire_request(callback, "req-4", "https://cdn.example.com/some.js")

		sent = self._sent_methods()
		self.assertIn("Fetch.continueRequest", sent)
		self.assertNotIn("Fetch.fulfillRequest", sent)
		self.assertNotIn("Fetch.failRequest", sent)

	def test_external_url_is_fulfilled_from_guarded_read(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		callback = self._register()

		with (
			patch("frappe.utils.pdf_generator.page.get_host_url", return_value=HOST),
			patch(
				"frappe.utils.pdf_generator.page.read_external_resource",
				return_value=(b"image", {"Content-Type": "image/png"}, 200),
			),
		):
			_fire_request(callback, "req-8", "https://cdn.example.com/logo.png")

		sent = self._sent_methods()
		self.assertIn("Fetch.fulfillRequest", sent)
		self.assertNotIn("Fetch.continueRequest", sent)

	def test_request_address_validation_sends_fail(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		log_error = self.enterContext(patch("frappe.log_error"))
		callback = self._register()

		with patch("frappe.utils.pdf_generator.page.get_host_url", return_value=HOST):
			_fire_request(callback, "req-6", "http://127.0.0.1/some.js")

		log_error.assert_not_called()
		sent = self._sent_methods()
		self.assertIn("Fetch.failRequest", sent)
		self.assertNotIn("Fetch.continueRequest", sent)
		self.assertNotIn("Fetch.fulfillRequest", sent)

	def test_host_that_cannot_be_encoded_sends_fail(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		log_error = self.enterContext(patch("frappe.log_error"))
		callback = self._register()

		with patch("frappe.utils.pdf_generator.page.get_host_url", return_value=HOST):
			_fire_request(callback, "req-7", f"http://{'a' * 64}.example.com/logo.png")

		log_error.assert_not_called()
		self.assertIn("Fetch.failRequest", self._sent_methods())

	def test_unexpected_external_read_error_sends_fail(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		callback = self._register()

		with (
			patch("frappe.utils.safe_exec.get_safe_request_session", side_effect=AttributeError),
			patch("frappe.log_error") as log_error,
		):
			_fire_request(callback, "req-9", "https://cdn.example.com/font.css")

		self.assertIn("Fetch.failRequest", self._sent_methods())
		log_error.assert_called_once()

	def _read_external(self, start_of_response, flood=0, has_read1=True):
		"""Return what was read, and how many bytes of the flood the server could send."""
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		server = socket.create_server(("127.0.0.1", 0))
		self.addCleanup(server.close)
		sent = 0

		def respond():
			nonlocal sent
			connection, _address = server.accept()
			with connection, contextlib.suppress(OSError):
				connection.recv(65536)
				connection.sendall(b"HTTP/1.1 200 OK\r\n" + start_of_response)
				while sent < flood:
					sent += connection.send(bytes(65536))

		thread = threading.Thread(target=respond, daemon=True)
		thread.start()
		no_read1 = patch("urllib3.response.HTTPResponse.read1", property(), create=True)
		with (
			patch("frappe.utils.safe_exec.validate_request_url"),
			patch("frappe.utils.safe_exec.validate_request_address"),
			contextlib.nullcontext() if has_read1 else no_read1,
		):
			resource = read_external_resource(f"http://127.0.0.1:{server.getsockname()[1]}/font.css", 1024)
		thread.join(5)
		return resource, sent

	def test_external_read_works_without_read1(self):
		resource, _sent = self._read_external(b"Content-Length: 6\r\n\r\nbody{}", has_read1=False)
		self.assertEqual(resource[0], b"body{}")

		for cut_off in (
			b"Content-Length: 9\r\n\r\nbody{}",
			b"Transfer-Encoding: chunked\r\n\r\n9\r\nbody{}",
		):
			resource, _sent = self._read_external(cut_off, has_read1=False)
			self.assertIsNone(resource)

	def test_negative_chunk_size_cannot_pass_the_size_limit(self):
		flood = 16 * 1024 * 1024
		for chunk_size in (b"-1", b"-ffffffffffffffff"):
			start = b"Transfer-Encoding: chunked\r\n\r\n" + chunk_size + b"\r\n"
			for has_read1 in (True, False):
				with self.subTest(chunk_size=chunk_size, has_read1=has_read1):
					resource, sent = self._read_external(start, flood, has_read1)
					self.assertIsNone(resource)
					self.assertLess(sent, flood)

	def test_external_read_ends_at_its_time_limit(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		server = socket.create_server(("127.0.0.1", 0))
		self.addCleanup(server.close)

		def respond():
			connection, _address = server.accept()
			with connection, contextlib.suppress(OSError):
				connection.recv(65536)
				connection.sendall(b"HTTP/1.1 200 OK\r\nX-Item: ")
				for _byte in range(60):
					connection.sendall(b"a")
					time.sleep(0.05)

		threading.Thread(target=respond, daemon=True).start()
		started = time.monotonic()
		with (
			patch("frappe.utils.safe_exec.validate_request_url"),
			patch("frappe.utils.safe_exec.validate_request_address"),
			patch("frappe.utils.pdf_generator.page.EXTERNAL_FETCH_SECONDS", 0.3),
		):
			resource = read_external_resource(f"http://127.0.0.1:{server.getsockname()[1]}/logo.png", 1024)

		self.assertIsNone(resource)
		self.assertLess(time.monotonic() - started, 2)


class TestChromePDFElementHeight(UnitTestCase):
	def setUp(self):
		self.session = MagicMock()
		self.page = _make_page(self.session)
		self.page.is_print_designer = False

	def test_measures_wrapper_with_ceil(self):
		with patch.object(Page, "evaluate", return_value={"result": {"value": 114}}) as evaluate:
			self.assertEqual(self.page.get_element_height(), 114)

		js = evaluate.call_args.args[0]
		self.assertIn("querySelector('.wrapper')", js)
		self.assertIn("getBoundingClientRect().height", js)
		self.assertIn("Math.ceil", js)
		self.assertNotIn("Math.round", js)

	def test_falls_back_to_box_model(self):
		responses = {
			"DOM.getDocument": ({"root": {"nodeId": 1}}, None),
			"DOM.querySelector": ({"nodeId": 2}, None),
			"DOM.getBoxModel": ({"model": {"height": 113}}, None),
		}
		self.session.send.side_effect = lambda method, *a: responses.get(method, (None, None))

		with patch.object(Page, "evaluate", side_effect=RuntimeError("boom")):
			self.assertEqual(self.page.get_element_height(), 113)

		self.assertIn("DOM.disable", [c.args[0] for c in self.session.send.call_args_list])


class TestChromePDFPrivateFiles(IntegrationTestCase):
	def setUp(self):
		self.captured = [None]
		self.session = _make_session(self.captured)
		self.page = _make_page(self.session)
		self.file = frappe.get_doc(
			doctype="File",
			file_name=f"{frappe.generate_hash(length=8)}.txt",
			content="private",
			is_private=1,
		).insert()
		self.addCleanup(frappe.delete_doc, "File", self.file.name, force=True)
		with patch("frappe.utils.pdf_generator.page.get_host_url", return_value=HOST):
			self.page.intercept_request_for_local_resources()
		self.callback = self.captured[0]

	def _fire(self, request_id, url):
		with patch("frappe.utils.pdf_generator.page.get_host_url", return_value=HOST):
			_fire_request(self.callback, request_id, url)
		return [c.args[0] for c in self.session.send.call_args_list]

	def _url(self, query=""):
		return f"{HOST}{self.file.file_url.lstrip('/')}{query}"

	def test_private_file_with_fid_is_served(self):
		self.assertIn("Fetch.fulfillRequest", self._fire("req-1", self._url(f"?fid={self.file.name}")))

	def test_private_file_is_denied_to_guest(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		sent = self._fire("req-2", self._url(f"?fid={self.file.name}"))
		self.assertIn("Fetch.failRequest", sent)
		self.assertNotIn("Fetch.fulfillRequest", sent)

	def test_private_file_traversal_is_denied(self):
		sent = self._fire("req-3", HOST + "private/files/../../site_config.json")
		self.assertIn("Fetch.failRequest", sent)
		self.assertNotIn("Fetch.fulfillRequest", sent)
