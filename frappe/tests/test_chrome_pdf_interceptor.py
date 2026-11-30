# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
import contextlib
import os
import socket
import tempfile
import threading
import time
from concurrent.futures import Future
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import UnitTestCase
from frappe.utils.chromium.page import Page, read_external_resource


def _make_page(session):
	"""Create a Page instance without triggering __init__ (which requires a live CDP session)."""
	page = object.__new__(Page)
	page.session = session
	page.session_id = "test_session"
	page.target_id = "test_target"
	page.frame_id = "test_frame"
	page.block_external_requests = False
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
		with patch("frappe.utils.chromium.page.get_host_url", return_value=HOST):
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
			patch("frappe.utils.chromium.page.get_host_url", return_value=HOST),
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

		with patch("frappe.utils.chromium.page.get_host_url", return_value=HOST):
			_fire_request(callback, "req-2", HOST + "../../etc/passwd")

		sent = self._sent_methods()
		self.assertIn("Fetch.failRequest", sent)
		self.assertNotIn("Fetch.fulfillRequest", sent)

	def test_existing_public_file_sends_fulfill(self):
		"""
		A real file under the site public root must be served with fulfillRequest.
		"""
		site_public_root = os.path.realpath(frappe.utils.get_site_path("public"))
		os.makedirs(site_public_root, exist_ok=True)

		fd, real_file = tempfile.mkstemp(dir=site_public_root, suffix=".txt")
		# the interceptor only fulfills when read_file returns a body, so the file can't be empty
		with os.fdopen(fd, "w") as f:
			f.write("test")
		self.addCleanup(os.remove, real_file)

		rel_path = os.path.relpath(real_file, site_public_root)
		callback = self._register()

		with patch("frappe.utils.chromium.page.get_host_url", return_value=HOST):
			_fire_request(callback, "req-3", HOST + rel_path)

		self.assertIn("Fetch.fulfillRequest", self._sent_methods())

	def test_unknown_origin_url_sends_continue(self):
		"""
		With internal URLs allowed in the common site config, requests for URLs outside
		the site host are passed through to the network.
		"""
		callback = self._register()

		with (
			patch("frappe.utils.chromium.page.get_host_url", return_value=HOST),
			patch("frappe.utils.chromium.page.allows_internal_print_urls", return_value=True),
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
			patch("frappe.utils.chromium.page.get_host_url", return_value=HOST),
			patch(
				"frappe.utils.chromium.page.read_external_resource",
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

		with patch("frappe.utils.chromium.page.get_host_url", return_value=HOST):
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

		with patch("frappe.utils.chromium.page.get_host_url", return_value=HOST):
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
			patch("frappe.utils.chromium.page.EXTERNAL_FETCH_SECONDS", 0.3),
		):
			resource = read_external_resource(f"http://127.0.0.1:{server.getsockname()[1]}/logo.png", 1024)

		self.assertIsNone(resource)
		self.assertLess(time.monotonic() - started, 2)

	def test_unknown_origin_url_sends_fail_when_external_requests_are_blocked(self):
		self.page.block_external_requests = True
		callback = self._register()

		with patch("frappe.utils.chromium.page.get_host_url", return_value=HOST):
			_fire_request(callback, "req-5", "http://169.254.169.254/latest/meta-data/")

		sent = self._sent_methods()
		self.assertIn("Fetch.failRequest", sent)
		self.assertNotIn("Fetch.continueRequest", sent)
