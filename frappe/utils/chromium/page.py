import base64
import contextlib
import http.client
import json
import re
import socket
import time
import urllib

import frappe
from frappe.core.doctype.file.utils import find_file_by_url
from frappe.sessions import HOST_COOKIE_PREFIX, get_session_cookie_name
from frappe.storage.blob import served_type
from frappe.storage.driver import get_driver
from frappe.storage.serve import find_readable_blob
from frappe.utils.pdf import get_host_url

"""
CDP commands documentation can be found here.
https://chromedevtools.github.io/devtools-protocol/
"""

EXTERNAL_FETCH_SECONDS = 30
EXTERNAL_STALL_SECONDS = 10
EXTERNAL_REQUEST_HEADERS_SKIPPED = ("accept-encoding", "connection", "content-length", "cookie", "host")
EXTERNAL_RESPONSE_HEADERS_SKIPPED = (
	"connection",
	"content-encoding",
	"content-length",
	"keep-alive",
	"set-cookie",
	"transfer-encoding",
)


def read_blob_for_url(clean_path: str, fid: str | None = None) -> tuple[str, str] | None:
	"""Return the base64 body and Content-Type of a ``files/`` or
	``private/files/`` path whose bytes live in a blob the session user can
	read, else None."""
	if not clean_path.startswith(("files/", "private/files/")):
		return None
	if not (found := find_readable_blob("/" + clean_path, fid)):
		return None
	blob, filename = found
	try:
		with get_driver(blob.driver).read(blob.key, is_private=bool(blob.is_private)) as stream:
			content = base64.b64encode(stream.read()).decode()
	except FileNotFoundError:
		return None
	except Exception:
		# any driver error (an S3 timeout) must fail only this request: raising
		# here would stop the CDP message reader and with it the whole PDF
		frappe.log_error(title="PDF Generator could not read a stored file")
		return None
	return content, served_type(filename, blob.mime_type)[0]


def read_file_for_url(clean_path: str, fid: str | None = None) -> tuple[str, str] | None:
	"""Return the base64 body and Content-Type of a File the session user can
	read whose ``file_url`` is this path, else None."""
	if not clean_path or not (file := find_file_by_url("/" + clean_path, name=fid)):
		return None
	try:
		content = file.get_content()
	except FileNotFoundError:
		return None
	except Exception:
		frappe.log_error(title="PDF Generator could not read a stored file")
		return None
	return base64.b64encode(frappe.safe_encode(content)).decode(), served_type(
		file.file_name or clean_path, None
	)[0]


def read_local_resource(url: str) -> tuple[str, str | None] | None:
	"""Return the base64 body and Content-Type of a site URL the session user may
	read from disk or blob storage, else None."""
	import os

	if "\0" in urllib.parse.unquote(url):
		return None

	parsed = urllib.parse.urlparse(url)
	clean_path = urllib.parse.unquote(parsed.path).lstrip("/")
	query_params = urllib.parse.parse_qs(parsed.query)

	bench_sites = os.path.abspath(os.path.join(frappe.utils.get_bench_path(), "sites"))
	asset_path = os.path.abspath(os.path.join(bench_sites, "assets"))
	site_public_root = os.path.realpath(frappe.utils.get_site_path("public"))
	site_private_files_root = os.path.realpath(frappe.utils.get_site_path("private/files"))

	if clean_path.startswith("assets/"):
		final_system_path = os.path.abspath(os.path.join(bench_sites, clean_path))
		is_safe = os.path.commonpath([final_system_path, asset_path]) == asset_path
	elif clean_path.startswith("private/files/"):
		# Covers private files, but we need to check if the user has permission to read the file.
		# Based on frappe.utils.response.download_private_file

		can_read = False
		if frappe.session.user == "Administrator":
			can_read = True
		elif frappe.session.user != "Guest":
			# Determine whether the user has permission to read the file based on the fid in the query parameters.
			# If missing, then all "File" documents with the same path will be checked for a match, which is less efficient.
			# Normalize file_url to start with a leading slash for comparison.
			fid: str | None = query_params.get("fid", [None])[0]
			if find_file_by_url("/" + clean_path, name=fid):
				can_read = True

		# Resolve the final system path and check if it's within the site_private_files_root.
		file_path = clean_path.removeprefix("private/files/")
		final_system_path = os.path.realpath(os.path.join(site_private_files_root, file_path))
		is_safe = can_read and (
			os.path.commonpath([final_system_path, site_private_files_root]) == site_private_files_root
		)
	else:
		# Covers files/, builder_assets/, etc... under public root.
		final_system_path = os.path.realpath(os.path.join(site_public_root, clean_path))
		is_safe = os.path.commonpath([final_system_path, site_public_root]) == site_public_root

	if is_safe and os.path.isfile(final_system_path):
		if content := frappe.read_file(final_system_path, as_base64=True):
			# write logic to handle all file types as required
			return content, "image/svg+xml" if clean_path.endswith(".svg") else None
	elif stored := read_blob_for_url(clean_path, query_params.get("fid", [None])[0]):
		# not on disk: a blob on another driver, or a v1 file relocated into a blob
		return stored
	elif stored := read_file_for_url(clean_path, query_params.get("fid", [None])[0]):
		return stored
	elif clean_path:
		frappe.log_error(
			title="Attempted Unauthorized File Access in PDF Generator",
			message=f"Blocked access to: {clean_path} \nResolved Path to: {final_system_path}",
		)
	return None


HEADER_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")


def get_origin(url: str) -> str:
	"""Origin of a network request URL as Chromium reports it, which is already canonical (punycode, no default port)."""
	parts = urllib.parse.urlsplit(url)
	return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}"


def allows_internal_print_urls() -> bool:
	return bool(frappe.get_common_site_config(cached=True).get("allow_internal_print_urls"))


def get_browser_context_params() -> dict:
	params = {"disposeOnDetach": True}
	if not allows_internal_print_urls():
		# Fetch interception answers every request the page needs, so the browser gets no network of its own.
		params.update(proxyServer="http://127.0.0.1:1", proxyBypassList="<-loopback>")
	return params


def read_external_resource(
	url: str,
	max_size: int,
	headers: dict | None = None,
	return_redirects: bool = False,
	method: str = "GET",
	data: bytes | None = None,
) -> tuple[bytes, dict, int] | None:
	"""Read a URL through the guarded session, which checks every redirect and the connected
	address, within one time and size budget. Return its body, headers and status, else None.
	With `return_redirects`, a redirect comes back unfollowed for the caller to request."""
	from concurrent.futures import ThreadPoolExecutor

	deadline = time.monotonic() + EXTERNAL_FETCH_SECONDS
	connections = []
	executor = ThreadPoolExecutor(max_workers=1)
	reading = executor.submit(
		_fetch_external_resource,
		url,
		max_size,
		headers,
		return_redirects,
		method,
		data,
		deadline,
		connections,
	)
	executor.shutdown(wait=False)
	try:
		return reading.result(timeout=EXTERNAL_FETCH_SECONDS)
	except TimeoutError:
		for connection in connections:
			with contextlib.suppress(OSError):
				connection.shutdown(socket.SHUT_RDWR)
		return None


def _track_connections(adapter, connections: list, deadline: float) -> None:
	"""Keep a copy of each socket so the deadline can end a blocked read. A copy, because
	TLS takes over the original socket object."""

	def tracked(pool_class):
		class TrackedConnection(pool_class.ConnectionCls):
			def _new_conn(self):
				sock = super()._new_conn()
				connections.append(sock.dup())
				if time.monotonic() > deadline:
					sock.close()
					raise TimeoutError
				return sock

		return type(pool_class.__name__, (pool_class,), {"ConnectionCls": TrackedConnection})

	pool_classes = adapter.poolmanager.pool_classes_by_scheme
	adapter.poolmanager.pool_classes_by_scheme = {
		scheme: tracked(pool_class) for scheme, pool_class in pool_classes.items()
	}


def _fetch_external_resource(
	url: str,
	max_size: int,
	headers: dict | None,
	return_redirects: bool,
	method: str,
	data: bytes | None,
	deadline: float,
	connections: list,
) -> tuple[bytes, dict, int] | None:
	import zlib

	import requests
	import urllib3
	from requests.adapters import Retry

	from frappe.utils.safe_exec import BlockedRequest, get_safe_request_session

	content = bytearray()
	try:
		with get_safe_request_session() as session:
			for adapter in set(session.adapters.values()):
				adapter.max_retries = Retry(total=0, read=False)
				_track_connections(adapter, connections, deadline)
			for _hop in range(session.max_redirects + 1):
				with session.request(
					method,
					url,
					data=data,
					headers={**(headers or {}), "Accept-Encoding": "identity"},
					timeout=min(deadline - time.monotonic(), EXTERNAL_STALL_SECONDS),
					stream=True,
					allow_redirects=False,
				) as response:
					if redirect_url := session.get_redirect_target(response):
						if return_redirects:
							return b"", response.headers, response.status_code
						url = urllib.parse.urljoin(url, redirect_url)
						continue
					response.raise_for_status()
					# urllib3 has no read1 before 2.2, and read() can go past the size limit
					has_read1 = hasattr(response.raw, "read1")
					read1 = response.raw.read1 if has_read1 else response.raw._fp.read1
					while chunk := read1(65536):
						content += chunk
						if len(content) > max_size or time.monotonic() > deadline:
							return None
					# without its read1, urllib3 doesn't notice a cut-off file
					if not has_read1 and response.raw.length_remaining not in (None, len(content)):
						return None
					encoding = response.headers.get("Content-Encoding", "identity").lower()
					if encoding == "gzip":
						decoder = zlib.decompressobj(zlib.MAX_WBITS | 16)
						content = decoder.decompress(bytes(content), max_size + 1)
						if not decoder.eof or decoder.unused_data:
							return None
					elif encoding != "identity":
						return None
					if len(content) > max_size:
						return None
					return bytes(content), response.headers, response.status_code
	except (
		requests.RequestException,
		urllib3.exceptions.HTTPError,
		http.client.HTTPException,
		BlockedRequest,
		OSError,
		OverflowError,
		ValueError,
		zlib.error,
	):
		return None
	finally:
		for connection in connections:
			connection.close()


class Page:
	def __init__(self, session, browser_context_id, page_type):
		self.session = session
		result, error = self.session.send(
			"Target.createTarget", {"url": "", "browserContextId": browser_context_id}
		)
		if error:
			raise RuntimeError(f"Error creating new page: {error}")

		self.target_id = result["targetId"]
		self.type = page_type
		result, error = self.session.send(
			"Target.attachToTarget", {"targetId": self.target_id, "flatten": True}
		)
		if error:
			raise RuntimeError(f"Error attaching to target: {error}")
		self.session_id = result["sessionId"]
		self.send("Page.enable")
		self.frame_id = None
		self.get_frame_id_on_demand()
		self.set_media_emulation("print")
		self.set_cookies()
		self.block_external_requests = False

	# TODO: make send to return future and don't wait for it by default.
	def send(self, method, params=None, return_future=False, timeout=None):
		if params is None:
			params = {}
		if timeout:
			return self.session.send(method, params, self.session_id, return_future, timeout=timeout)
		return self.session.send(method, params, self.session_id, return_future)

	def fulfill_external_request(self, request_id: str, request: dict) -> None:
		from frappe.core.api.file import get_max_file_size

		def fail_request():
			self.send(
				"Fetch.failRequest",
				{"requestId": request_id, "errorReason": "AccessDenied"},
				return_future=True,
			)

		def send_resource(read):
			if read.cancelled():
				return
			try:
				resource = read.result()
			except Exception:
				# an unanswered request holds the page until its load timeout
				fail_request()
				frappe.log_error(title="PDF Generator could not load an external file")
				return
			if not resource:
				fail_request()
				return
			content, headers, status_code = resource
			self.send(
				"Fetch.fulfillRequest",
				{
					"requestId": request_id,
					"responseCode": status_code,
					"responseHeaders": [
						{"name": name, "value": value}
						for name, value in headers.items()
						if name.lower() not in EXTERNAL_RESPONSE_HEADERS_SKIPPED
					],
					"body": base64.b64encode(content).decode(),
				},
				return_future=True,
			)

		post_data = request.get("postData")
		if request.get("hasPostData") and post_data is None:
			fail_request()
			return

		headers = {
			name: value
			for name, value in request.get("headers", {}).items()
			if name.lower() not in EXTERNAL_REQUEST_HEADERS_SKIPPED
		}
		# reading on the CDP reader would stall every page event behind one slow host
		self.session.loop.run_in_executor(
			None,
			read_external_resource,
			request["url"],
			get_max_file_size(),
			headers,
			True,
			request["method"],
			post_data.encode() if post_data is not None else None,
		).add_done_callback(send_resource)

	def get_frame_id_on_demand(self):
		if self.frame_id:
			return self.frame_id
		try:
			result, error = self.send("Page.getFrameTree")
			if error:
				raise RuntimeError(f"Error fetching frameId: {error}")
			frame_tree = result["frameTree"]
			frame = frame_tree["frame"]
			self.frame_id = frame["id"]
			return self.frame_id
		except Exception:
			frappe.log_error(title="Error fetching frameId:", message=f"{frappe.get_traceback()}")
			raise

	def _ensure_frame_id(self):
		if not self.frame_id:
			self.get_frame_id_on_demand()
		return self.frame_id

	def set_media_emulation(self, media_type: str = "print"):
		"""Set media emulation for the page."""
		return self.send("Emulation.setEmulatedMedia", {"media": media_type})

	def set_cookies(self):
		if frappe.session and frappe.session.sid and hasattr(frappe.local, "request"):
			domain = frappe.utils.get_host_name().split(":", 1)[0]
			name = get_session_cookie_name()
			cookie = {
				"name": name,
				"value": frappe.session.sid,
				"sameSite": "Strict",
				"httpOnly": True,
			}
			if name.startswith(HOST_COOKIE_PREFIX):
				# such a cookie must be secure and cannot name a domain
				cookie |= {"url": f"https://{domain}/", "path": "/", "secure": True}
			else:
				cookie["domain"] = domain
			_result, error = self.send("Network.enable")
			if error:
				raise RuntimeError(f"Error enabling network: {error}")
			_result, error = self.send("Network.setCookie", cookie)
			if error:
				raise RuntimeError(f"Error setting cookie: {error}")
			_result, error = self.send("Network.disable")
			if error:
				raise RuntimeError(f"Error disabling network: {error}")

	def intercept_request_and_fulfill(self, url_pattern):
		"""Starts intercepting network requests for the given target_id and URL pattern."""
		data = {}

		def on_request_paused_event(future, response):
			"""Callback for when a request is paused (intercepted)."""
			params = response.get("params")
			if params and params.get("requestId"):
				data["request_id"] = params["requestId"]
				if not future.done():
					future.set_result(data["request_id"])

		# Start listening for requestPaused event
		event = self.session.start_listener(
			"Fetch.requestPaused", on_request_paused_event, self.session_id, self.target_id, self.frame_id
		)

		# Enable request interception for the specified URL pattern
		self.send("Fetch.enable", {"patterns": [{"urlPattern": url_pattern}]})

		def intercept_and_fulfill():
			self.session.wait_for_event(event)
			if not event[1].done() or event[1].cancelled():
				raise RuntimeError("Timed out waiting for the page navigation request")
			self.send(
				"Fetch.fulfillRequest",
				{"requestId": event[1].result(), "responseCode": 200},
				return_future=True,
			)
			self.session.remove_listener("Fetch.requestPaused", event)

		return intercept_and_fulfill

	def intercept_request_for_local_resources(self, url_pattern="*"):
		"""Starts intercepting network requests for the given target_id and URL pattern."""
		data = {}

		def on_request_paused_event(future, response):
			"""Callback for when a request is paused (intercepted)."""
			params = response.get("params")
			if params and params.get("requestId"):
				data["request_id"] = params["requestId"]
				url = params["request"]["url"]

				if isinstance(url, str) and url.startswith(get_host_url()):
					if resource := read_local_resource(url):
						content, content_type = resource
						self.send(
							"Fetch.fulfillRequest",
							{
								"requestId": data["request_id"],
								"responseCode": 200,
								"responseHeaders": [{"name": "Content-Type", "value": content_type}]
								if content_type
								else [],
								"body": content,
							},
							return_future=True,
						)
						return
					elif (
						urllib.parse.urlparse(url).path.lstrip("/")
						or params.get("resourceType") != "Document"
						or params.get("frameId") != self.frame_id
					):
						self.send(
							"Fetch.failRequest",
							{"requestId": data["request_id"], "errorReason": "AccessDenied"},
							return_future=True,
						)
						return
				elif self.block_external_requests:
					self.send(
						"Fetch.failRequest",
						{"requestId": data["request_id"], "errorReason": "BlockedByClient"},
						return_future=True,
					)
					return
				elif url.startswith(("http://", "https://")) and not allows_internal_print_urls():
					self.fulfill_external_request(data["request_id"], params["request"])
					return
				self.send(
					"Fetch.continueRequest",
					{"requestId": data["request_id"]},
					return_future=True,
				)

		# Start listening for requestPaused event
		self.session.start_listener(
			"Fetch.requestPaused", on_request_paused_event, self.session_id, self.target_id
		)

		# Enable request interception for the specified URL pattern
		self.send("Fetch.enable", {"patterns": [{"urlPattern": url_pattern}]})

	def set_extra_headers_for_origin(self, url, headers):
		"""Add `headers` to requests for `url`'s origin, as Chromium parses it; requests to other
		origins continue without them. A URL without an origin, such as `data:`, gets none."""
		for name, value in headers.items():
			if not HEADER_NAME.fullmatch(name) or any(c in str(value) for c in "\r\n\0"):
				raise ValueError(f"Invalid HTTP header: {name}")
		result, error = self.send("Runtime.evaluate", {"expression": f"new URL({json.dumps(url)}).origin"})
		if error or "exceptionDetails" in result:
			raise ValueError(f"Invalid URL: {url}")
		page_origin = result["result"]["value"]
		header_names = {name.lower() for name in headers}

		def on_request_paused_event(future, response):
			params = response.get("params") or {}
			request = params.get("request") or {}
			continue_params = {"requestId": params["requestId"]}
			if get_origin(request.get("url", "")) == page_origin:
				request_headers = [
					{"name": name, "value": value}
					for name, value in (request.get("headers") or {}).items()
					if name.lower() not in header_names
				]
				continue_params["headers"] = request_headers + [
					{"name": name, "value": str(value)} for name, value in headers.items()
				]
			self.send("Fetch.continueRequest", continue_params, return_future=True)

		self.session.start_listener("Fetch.requestPaused", on_request_paused_event, self.session_id)
		self.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})

	def set_tab_url(self, url):
		"""Navigate to a URL and fulfill the request with status code 200."""

		# Intercept and fulfill request with 200 status code
		wait_and_fulfill = self.intercept_request_and_fulfill(url)
		# Now, navigate after intercepting the request
		wait_start = self.wait_for_load(wait_for="load")
		page_navigate = self.send("Page.navigate", {"url": url}, return_future=True)
		wait_and_fulfill()

		def wait_for_navigate():
			self.session.wait_for_event(page_navigate, 3)
			wait_start()

		self.wait_for_navigate = wait_for_navigate

	def navigate(self, url, wait_for=None, timeout=None):
		"""Really load a URL and wait for render (vs set_tab_url's empty-body stub).
		With `timeout`, loading and rendering share that many seconds."""
		deadline = time.monotonic() + (timeout or 0)
		wait_start = self.wait_for_load(wait_for=wait_for or ["load", "DOMContentLoaded", "networkIdle"])
		_result, error = self.send("Page.navigate", {"url": url}, timeout=timeout)
		if error:
			raise RuntimeError(f"Error navigating to URL: {error}")
		if timeout:
			wait_start(max(deadline - time.monotonic(), 0))
		else:
			wait_start()

	def evaluate(self, expression, await_promise=False):
		self.send("Runtime.enable")
		result, error = self.send(
			"Runtime.evaluate", {"expression": expression, "awaitPromise": await_promise}
		)
		if error:
			# retry if error in 500ms for 3 times (just safe guard as i had few edge cases where it failed).
			# waiting for network is still slower than this.
			for _i in range(3):
				time.sleep(0.5)
				result, error = self.send(
					"Runtime.evaluate", {"expression": expression, "awaitPromise": await_promise}
				)
				if not error:
					break
			if error:
				self.send("Runtime.disable")
				raise RuntimeError(f"Error evaluating expression: {error}")

		self.send("Runtime.disable")
		return result

	# set wait_for to networkIdle if pdf is not rendering correctly.
	# if you face header Height to be incorrect as some external script is changing elements.
	# networkIdle is most stable option but make it a lot slower so avoiding for now. enable if not stable
	def set_content(self, html, wait_for=None):
		if not wait_for:
			wait_for = ["load", "DOMContentLoaded"]
		self.intercept_request_for_local_resources()
		wait_start = self.wait_for_load(wait_for=wait_for)
		self.send("Page.setDocumentContent", {"frameId": self._ensure_frame_id(), "html": html})
		self.wait_for_set_content = wait_start

	def wait_for_load(self, wait_for, timeout=60):
		self.send("Page.setLifecycleEventsEnabled", {"enabled": True})
		status = {}
		if isinstance(wait_for, str):
			status[wait_for] = False
		if isinstance(wait_for, list):
			for event in wait_for:
				status[event] = False

		def on_lifecycle_event(future, response):
			params = response.get("params", {})
			if params.get("name") in status.keys():
				status[params.get("name")] = True
				if all(status.values()):
					if not future.done():
						future.set_result(response)

		event = self.session.start_listener(
			"Page.lifecycleEvent", on_lifecycle_event, self.session_id, self.target_id, self.frame_id
		)

		def start_wait(wait_timeout=timeout):
			self.session.wait_for_event(event, wait_timeout)
			self.session.remove_listener("Page.lifecycleEvent", event)

		return start_wait

	def get_element_height(self, selector="body"):
		if not self.is_print_designer:
			selector = ".wrapper"

		# Primary: use the wrapper's own getBoundingClientRect().height.
		# With display:flow-root on .wrapper (chrome_pdf_header_footer.html) the BFC
		# guarantees floated children are included in the layout height, so this is
		# the correct rendered height.
		#
		# Fallback (height==0, e.g. unusual letterhead that defeats display:flow-root):
		# walk in-flow descendants and return the farthest bottom edge.
		# Absolutely/fixed-positioned descendants are skipped so they can't
		# inflate the measurement beyond the actual visual content.
		js = f"""(function() {{
			var wrapper = document.querySelector('{selector}');
			if (!wrapper) return 0;
			var h = wrapper.getBoundingClientRect().height;
			if (h > 0) return Math.ceil(h);
			var top = wrapper.getBoundingClientRect().top;
			var maxBottom = top;
			var nodes = wrapper.querySelectorAll('*');
			for (var i = 0; i < nodes.length; i++) {{
				var pos = window.getComputedStyle(nodes[i]).position;
				if (pos === 'absolute' || pos === 'fixed') continue;
				var b = nodes[i].getBoundingClientRect().bottom;
				if (b > maxBottom) maxBottom = b;
			}}
			return Math.ceil(maxBottom - top);
		}})()"""
		try:
			result = self.evaluate(js)
			height = result.get("result", {}).get("value", 0) or 0
		except Exception:
			# Fallback to DOM.getBoxModel if JS evaluation fails entirely
			try:
				self.send("DOM.enable")
				doc_result, _err = self.send("DOM.getDocument")
				doc_node_id = doc_result["root"]["nodeId"]
				result, _err = self.send("DOM.querySelector", {"nodeId": doc_node_id, "selector": selector})
				node_id = result["nodeId"]
				result, _err = self.send("DOM.getBoxModel", {"nodeId": node_id})
				height = result["model"]["height"]
			finally:
				self.send("DOM.disable")
		return height

	def add_page_size_css(self):
		width = str(self.options["paperWidth"]) + "in"
		height = str(self.options["paperHeight"]) + "in"
		marginLeft = str(self.options["marginLeft"]) + "in"
		marginRight = str(self.options["marginRight"]) + "in"
		marginTop = str(self.options["marginTop"]) + "in"
		marginBottom = str(self.options["marginBottom"]) + "in"

		# Enable DOM and CSS agents
		result, error = self.send("DOM.enable")
		if error:
			raise RuntimeError(f"Error enabling DOM: {error}")

		result, error = self.send("CSS.enable")
		if error:
			raise RuntimeError(f"Error enabling CSS: {error}")

		# Create a new stylesheet
		result, error = self.send("CSS.createStyleSheet", {"frameId": self._ensure_frame_id()})
		if error:
			raise RuntimeError(f"Error creating stylesheet: {error}")

		style_sheet_id = result["styleSheetId"]

		# Define the CSS rule for the page size
		css_rule = f"""
			@page {{
				size: {width} {height};
				margin: {marginTop} {marginRight} {marginBottom} {marginLeft};
			}}
		"""

		# Apply the CSS rule to the created stylesheet
		result, error = self.send("CSS.setStyleSheetText", {"styleSheetId": style_sheet_id, "text": css_rule})

		if error:
			raise RuntimeError(f"Error setting stylesheet text: {error}")

		self.send("CSS.disable")
		self.send("DOM.disable")

	def set_device_metrics(self, width=1280, height=720, scale_factor=1):
		"""Override viewport size for deterministic screenshot dimensions (default 1280x720)."""
		_result, error = self.send(
			"Emulation.setDeviceMetricsOverride",
			{"width": width, "height": height, "deviceScaleFactor": scale_factor, "mobile": False},
		)
		if error:
			raise RuntimeError(f"Error setting device metrics: {error}")

	def get_content_width(self):
		result = self.evaluate("document.documentElement.scrollWidth")
		return (result or {}).get("result", {}).get("value") or 0

	def get_content_height(self):
		result = self.evaluate(
			"""(() => {
				const style = document.createElement("style");
				style.textContent = "html, body, .print-format { height: auto !important; min-height: 0 !important; }";
				document.head.appendChild(style);
				return document.documentElement.scrollHeight;
			})()"""
		)
		return (result or {}).get("result", {}).get("value") or 0

	def capture_screenshot(self, image_format="jpeg", quality=30, clip=None):
		"""Screenshot the current viewport, or the `clip` rectangle beyond it; returns raw image bytes."""
		params = {"format": image_format, "captureBeyondViewport": bool(clip)}
		if clip:
			params["clip"] = clip
		if image_format in ("jpeg", "webp"):  # quality is only valid for lossy formats
			params["quality"] = quality
		result, error = self.send("Page.captureScreenshot", params)
		if error or not result.get("data"):
			raise RuntimeError(f"Error capturing screenshot: {error or 'no image data'}")
		return base64.b64decode(result["data"])

	def generate_pdf(self, wait_for_pdf=True, raw=False):
		self.add_page_size_css()
		if not wait_for_pdf:
			self.wait_for_pdf = self.send("Page.printToPDF", self.options, return_future=True)
			return

		result, error = self.send("Page.printToPDF", self.options)
		if error:
			raise RuntimeError(f"Error generating PDF: {error}")
		if "stream" not in result:
			raise ValueError("Stream handle not returned from Page.printToPDF")
		return self.get_pdf_from_stream(result["stream"], raw)

	def get_pdf_stream_id(self):
		# wait for the send task to complete; its result is the response future
		self.session.wait_for_event(self.wait_for_pdf)
		if not self.wait_for_pdf.done() or self.wait_for_pdf.cancelled():
			raise RuntimeError("Timed out sending Page.printToPDF")
		response_future = self.wait_for_pdf.result()
		# the task resolves when the command is *sent*, so also wait for the
		# Page.printToPDF response before reading the stream handle
		self.session.wait_for_event(response_future, timeout=30)
		if not response_future.done() or response_future.cancelled():
			raise RuntimeError("Timed out waiting for the Page.printToPDF response")
		response = response_future.result()
		stream_id = response["result"]["stream"]
		return stream_id

	def get_pdf_from_stream(self, stream_id, raw=False):
		from io import BytesIO

		from pypdf import PdfReader

		chunks = []
		offset = 0
		while True:
			chunk_result, error = self.send(
				"IO.read", {"handle": stream_id, "offset": offset, "size": 1024 * 1024}
			)
			if error:
				raise RuntimeError(f"Error reading PDF chunk: {error}")
			chunk_data = chunk_result["data"]
			# we don't use base64Encode option but added check anyway as it is one of the valid options.
			if chunk_result.get("base64Encoded", False):
				chunk_data = base64.b64decode(chunk_data)
			chunks.append(chunk_data)
			offset += len(chunk_data)
			if chunk_result.get("eof", False):
				break

		pdf_data = b"".join(chunks)
		chunks.clear()
		_result, error = self.send("IO.close", {"handle": stream_id})
		if error:
			raise RuntimeError(f"Error closing PDF stream: {error}")

		if raw:
			return pdf_data

		return PdfReader(BytesIO(pdf_data))

	def close(self):
		self.send("Fetch.disable")
		_result, error = self.send("Target.closeTarget", {"targetId": self.target_id})
		if error:
			raise RuntimeError(f"Error closing target: {error}")
