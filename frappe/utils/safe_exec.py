import ast
import copy
import inspect
import io
import json
import mimetypes
import types
from contextlib import contextmanager
from copy import deepcopy
from functools import cache, lru_cache, partial
from itertools import chain
from types import FunctionType, MethodType, ModuleType
from typing import TYPE_CHECKING, Any

import orjson
import RestrictedPython.Guards
from RestrictedPython import PrintCollector, compile_restricted, safe_globals
from RestrictedPython.transformer import RestrictingNodeTransformer
from rq.job import Job

import frappe
import frappe.exceptions
import frappe.integrations.utils
import frappe.utils
import frappe.utils.data
from frappe import _
from frappe.core.utils import html2text
from frappe.frappeclient import FrappeClient
from frappe.handler import execute_cmd
from frappe.locale import get_date_format, get_number_format, get_time_format
from frappe.model import OPTIONAL_FIELDS
from frappe.model.base_document import BaseDocument
from frappe.model.delete_doc import delete_doc
from frappe.model.mapper import get_mapped_doc
from frappe.model.rename_doc import rename_doc
from frappe.modules import scrub
from frappe.utils.background_jobs import enqueue, get_jobs
from frappe.utils.caching import site_cache
from frappe.utils.inplacevar import protected_inplacevar
from frappe.utils.number_format import NumberFormat
from frappe.utils.response import json_handler
from frappe.website.utils import get_next_link, get_toc
from frappe.www.printview import get_visible_columns


class ServerScriptNotEnabled(frappe.PermissionError):
	pass


ARGUMENT_NOT_SET = object()

SAFE_EXEC_CONFIG_KEY = "server_script_enabled"
SERVER_SCRIPT_FILE_PREFIX = "<serverscript>"


class NamespaceDict(frappe._dict):
	"""Raise AttributeError if function not found in namespace"""

	def __getattr__(self, key):
		ret = self.get(key)
		if (not ret and key.startswith("__")) or (key not in self):

			def default_function(*args, **kwargs):
				raise AttributeError(f"module has no attribute '{key}'")

			return default_function
		return ret


class UnavailableEnv:
	"""`frappe.env` outside a Server Script. Raises on attribute access."""

	def __getattr__(self, key: str):
		if key.startswith("_"):
			raise AttributeError(key)

		frappe.throw(
			_("Environment variables are only available in Server Scripts"),
			title=_("Environment Variables Unavailable"),
		)


class FrappeTransformer(RestrictingNodeTransformer):
	def check_name(self, node, name, *args, **kwargs):
		if name == "_dict":
			return

		return super().check_name(node, name, *args, **kwargs)


class FrappePrintCollector(PrintCollector):
	"""Collect written text, and return it when called."""

	def _call_print(self, *objects, **kwargs):
		output = io.StringIO()
		print(*objects, file=output, **kwargs)
		frappe.log(output.getvalue().strip())
		output.close()


def is_safe_exec_enabled() -> bool:
	# server scripts can only be enabled via common_site_config.json
	return bool(frappe.get_common_site_config(cached=True).get(SAFE_EXEC_CONFIG_KEY))


def safe_exec(
	script: str,
	_globals: dict | None = None,
	_locals: dict | None = None,
	*,
	restrict_commit_rollback: bool = False,
	script_filename: str | None = None,
	env: object | None = None,
):
	if not is_safe_exec_enabled():
		msg = _("Server Scripts are disabled. Please enable server scripts from bench configuration.")
		docs_cta = _("Read the documentation to know more")
		msg += f"<br><a href='https://frappeframework.com/docs/user/en/desk/scripting/server-script' target='_blank' rel='noopener noreferrer'>{docs_cta}</a>"
		frappe.throw(msg, ServerScriptNotEnabled, title="Server Scripts Disabled")

	# build globals
	exec_globals = get_safe_globals()
	if _globals:
		exec_globals.update(_globals)

	if restrict_commit_rollback:
		# prevent user from using these in docevents
		exec_globals.frappe.db.pop("commit", None)
		exec_globals.frappe.db.pop("rollback", None)
		exec_globals.frappe.db.pop("add_index", None)

	exec_globals.frappe.env = UnavailableEnv() if env is None else env

	filename = SERVER_SCRIPT_FILE_PREFIX
	if script_filename:
		filename += f": {frappe.scrub(script_filename)}"

	with safe_exec_flags():
		# execute script compiled by RestrictedPython
		exec(_compile_code(script, filename=filename), exec_globals, _locals)

	return exec_globals, _locals


@site_cache(maxsize=32)
def _compile_code(script: str, filename: str, mode: str = "exec"):
	return compile_restricted(script, filename=filename, policy=FrappeTransformer, mode=mode)


def safe_eval(code, eval_globals=None, eval_locals=None):
	import unicodedata

	code = unicodedata.normalize("NFKC", code)

	_validate_safe_eval_syntax(code)

	eval_globals = _remove_excluded_utils(eval_globals or {})
	eval_locals = _remove_excluded_utils(eval_locals)

	eval_globals["__builtins__"] = {}
	eval_globals.update(WHITELISTED_SAFE_EVAL_GLOBALS)

	assert eval_globals["__builtins__"] == {}, "safe_eval must run with empty __builtins__"

	return eval(_compile_code(code, filename="<safe_eval>", mode="eval"), eval_globals, eval_locals)


def expression_safe_globals():
	utils = NamespaceDict(SAFE_DATA_UTILS)
	utils.pop("map_trackers")
	utils.pop("parse_and_map_trackers_from_url")
	utils.pop("get_image_thumbnail_uri")
	return NamespaceDict(frappe=NamespaceDict(utils=utils))


def _remove_excluded_utils(namespace, depth=0):
	if not issubclass(type(namespace), dict) or depth > 3:
		return namespace

	removed_keys, filtered_values = [], {}
	for key, value in dict.items(namespace):
		if id(value) in _EXCLUDED_EXPRESSION_UTIL_IDS:
			removed_keys.append(key)
		elif issubclass(type(value), dict):
			filtered = _remove_excluded_utils(value, depth + 1)
			if filtered is not value:
				filtered_values[key] = filtered

	if not removed_keys and not filtered_values:
		return namespace

	filtered_namespace = copy.copy(namespace)
	for key in removed_keys:
		dict.__delitem__(filtered_namespace, key)
	dict.update(filtered_namespace, filtered_values)
	return filtered_namespace


def _validate_safe_eval_syntax(code):
	BLOCKED_NODES = (ast.NamedExpr, ast.Lambda)

	tree = ast.parse(code, mode="eval")
	for node in ast.walk(tree):
		if isinstance(node, BLOCKED_NODES):
			raise SyntaxError(f"Operation not allowed: line {node.lineno} column {node.col_offset}")


@contextmanager
def safe_exec_flags():
	if frappe.flags.in_safe_exec is None:
		frappe.flags.in_safe_exec = 0

	frappe.flags.in_safe_exec += 1

	try:
		yield
	finally:
		# Always ensure that the flag is decremented
		frappe.flags.in_safe_exec -= 1
		assert frappe.flags.in_safe_exec >= 0, "in_safe_exec flag must never go negative"


class SafeDoc(frappe._dict):
	"""An extension of frappe._dict that exposes safer subset of methods."""

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		for key, val in self.items():
			if isinstance(val, list):
				children = []
				for v in val:
					if isinstance(v, dict):
						child = SafeDoc(v)
						object.__setattr__(child, "parent_doc", self)
						children.append(child)
					else:
						children.append(v)
				self[key] = children

	@property
	def meta(self):
		doctype = self.get("doctype")
		if not isinstance(doctype, str):
			return None
		meta = frappe.get_meta(doctype)
		return meta.as_dict() if meta else None

	def get_formatted(
		self,
		fieldname,
		doc=None,
		currency=None,
		absolute_value=False,
		translated=False,
		format=None,
	):
		from frappe.utils.formatters import format_value

		meta = frappe.get_meta(self.get("doctype")) if self.get("doctype") else None
		df = meta.get_field(fieldname) if meta else None

		if not df:
			from frappe.model.meta import get_default_df

			df = get_default_df(fieldname)

		if (
			df
			and df.fieldtype == "Currency"
			and not currency
			and (currency_field := df.get("options"))
			and (currency_value := self.get(currency_field))
		):
			currency = frappe.db.get_value("Currency", currency_value, cache=True)

		val = self.get(fieldname)

		if translated:
			val = _(val)

		if not doc:
			doc = getattr(self, "parent_doc", None) or self

		if (absolute_value or doc.get("absolute_value")) and isinstance(val, int | float):
			val = abs(val)

		return format_value(val, df=df, doc=doc, currency=currency, format=format)

	def get_label_from_fieldname(self, fieldname):
		meta = frappe.get_meta(self.get("doctype")) if self.get("doctype") else None
		df = meta.get_field(fieldname) if meta else None
		return _(df.label) if df and df.label else None

	def in_format_data(self, fieldname):
		doc = getattr(self, "parent_doc", None) or self
		format_data_map = doc.get("format_data_map")
		if format_data_map:
			return fieldname in format_data_map
		return True

	def is_print_hide(self, fieldname, df=None, for_print=True):
		meta = frappe.get_meta(self.get("doctype")) if self.get("doctype") else None
		meta_df = meta.get_field(fieldname) if meta else None

		if meta_df and meta_df.get("__print_hide"):
			return True

		print_hide = 0

		if self.get(fieldname) == 0 and not (meta and meta.istable):
			print_hide = (df and df.print_hide_if_no_value) or (meta_df and meta_df.print_hide_if_no_value)

		if not print_hide:
			if df and df.print_hide is not None:
				print_hide = df.print_hide
			elif meta_df:
				print_hide = meta_df.print_hide

		return print_hide


def get_doc_as_dict(*args, **kwargs):
	return SafeDoc(frappe.get_doc(*args, **kwargs).as_dict())


def safer_get_last_doc(*args, **kwargs):
	return SafeDoc(frappe.get_last_doc(*args, **kwargs).as_dict())


def safer_get_cached_doc(*args, **kwargs):
	return SafeDoc(frappe.get_cached_doc(*args, **kwargs).as_dict())


def remove_unsafe_fields(fields):
	return [f for f in fields if "(" not in f]


def safe_get_list(*args, **kwargs):
	if args and len(args) > 1 and isinstance(args[1], list):
		args = list(args)
		args[1] = remove_unsafe_fields(args[1])

	kwargs["run"] = True
	fields = kwargs.get("fields", [])
	if fields:
		kwargs["fields"] = remove_unsafe_fields(fields)

	return frappe.db.get_list(
		*args,
		**kwargs,
	)


def safe_get_all(*args, **kwargs):
	kwargs["ignore_permissions"] = True
	if "limit_page_length" not in kwargs:
		kwargs["limit_page_length"] = 0

	return safe_get_list(*args, **kwargs)


def safer_get_meta(doctype, cached=True):
	assert isinstance(doctype, str)
	assert isinstance(cached, bool)

	doc = frappe.get_meta(doctype, cached=cached)
	return doc.as_dict() if doc else None


def safer_log_error(
	title=None, message=None, reference_doctype=None, reference_name=None, *, defer_insert=False
):
	assert isinstance(title, (str, type(None)))
	assert isinstance(message, (str, type(None)))
	assert isinstance(reference_doctype, (str, type(None)))
	assert isinstance(reference_name, (str, int, type(None)))
	assert isinstance(defer_insert, bool)

	frappe.log_error(
		title=title,
		message=message,
		reference_doctype=reference_doctype,
		reference_name=reference_name,
		defer_insert=defer_insert,
	)
	return {}


def safer_get_visible_columns(data, _table_meta, df):
	if not df.get("options"):
		return []
	real_meta = frappe.get_meta(df.get("options"))
	cols = get_visible_columns(data, real_meta, df)
	if cols is None:
		return None
	return [c if isinstance(c, dict) else c.as_dict() for c in cols]


def safe_get_value(*args, **kwargs):
	kwargs["run"] = True
	return frappe.db.get_value(*args, **kwargs)


def safe_get_single_value(*args, **kwargs):
	kwargs["run"] = True
	return frappe.db.get_single_value(*args, **kwargs)


def safe_render_template(*args, **kwargs):
	kwargs.pop("restrict_globals", None)
	return frappe.render_template(*args, restrict_globals=True, **kwargs)


ALLOWED_SCHEMES = frozenset({"http", "https"})
# (connect, read) — read is the gap between bytes, not the total duration, so a slow
# but steady download is not cut off.
SAFE_REQUEST_TIMEOUT = (10, 300)


class BlockedRequest(frappe.ValidationError):
	pass


def validate_request_address(ip: str):
	import ipaddress

	try:
		addr = ipaddress.ip_address(ip)
	except ValueError:
		raise BlockedRequest(f"Could not parse address: {ip}")

	if addr.version == 6:
		if addr.is_site_local:
			raise BlockedRequest("Requests to internal network addresses are not permitted")

		# Python reports NAT64 and IPv4-compatible addresses as global; check the embedded IPv4
		if addr in ipaddress.ip_network("64:ff9b::/96") or addr in ipaddress.ip_network("::/96"):
			addr = ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)

	if not addr.is_global:
		raise BlockedRequest("Requests to internal network addresses are not permitted")


def validate_request_url(url: str):
	"""Reject anything that isn't a plain http(s) request to a globally routable host."""
	import socket
	from urllib.parse import urlparse

	parsed = urlparse(url)

	if parsed.scheme not in ALLOWED_SCHEMES:
		raise BlockedRequest(f"URL scheme '{parsed.scheme}' is not permitted")

	hostname = parsed.hostname
	if not hostname:
		raise BlockedRequest("Invalid URL: no hostname")

	try:
		port = parsed.port or (443 if parsed.scheme == "https" else 80)
	except ValueError:
		raise BlockedRequest("Invalid URL: bad port")

	try:
		addr_info = socket.getaddrinfo(hostname, port, proto=socket.IPPROTO_TCP)
	except socket.gaierror:
		raise BlockedRequest(f"Could not resolve host: {hostname}")

	if not addr_info:
		raise BlockedRequest(f"Could not resolve host: {hostname}")

	for record in addr_info:
		validate_request_address(record[4][0])


@cache
def _get_ssrf_guarded_adapter_class():
	"""Validate at two layers, because checking the URL string once covers neither
	redirects (the guard never sees hop 1..n) nor DNS rebinding (the name is resolved
	again, independently, when the socket is opened)."""
	from requests.adapters import HTTPAdapter
	from urllib3.connection import HTTPConnection, HTTPSConnection
	from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

	def guarded_connection(base):
		class GuardedConnection(base):
			# TODO: pin the already-resolved IP here, keeping server_hostname for TLS.
			def _new_conn(self):
				sock = super()._new_conn()
				try:
					validate_request_address(sock.getpeername()[0])
				except Exception:
					sock.close()
					raise
				return sock

		return GuardedConnection

	class GuardedHTTPConnectionPool(HTTPConnectionPool):
		ConnectionCls = guarded_connection(HTTPConnection)

	class GuardedHTTPSConnectionPool(HTTPSConnectionPool):
		ConnectionCls = guarded_connection(HTTPSConnection)

	class SSRFGuardedAdapter(HTTPAdapter):
		def init_poolmanager(self, *args, **kwargs):
			super().init_poolmanager(*args, **kwargs)
			self.poolmanager.pool_classes_by_scheme = {
				"http": GuardedHTTPConnectionPool,
				"https": GuardedHTTPSConnectionPool,
			}

		def send(self, request, **kwargs):
			# Called once per hop, so redirect targets are validated too.
			if kwargs.get("proxies"):
				raise BlockedRequest("Proxied requests are not permitted")
			validate_request_url(request.url)
			return super().send(request, **kwargs)

	return SSRFGuardedAdapter


def get_safe_request_session():
	from requests.adapters import Retry

	adapter = _get_ssrf_guarded_adapter_class()(max_retries=Retry(total=5, status_forcelist=[500]))
	session = frappe.utils.get_request_session(adapter=adapter)
	# Env-configured proxies would send the request somewhere the guard can't see.
	session.trust_env = False
	return session


def make_safe_request(method: str, url: str, **kwargs):
	validate_request_url(url)
	if kwargs.get("timeout") is None:
		kwargs["timeout"] = SAFE_REQUEST_TIMEOUT
	return frappe.integrations.utils.make_request(method, url, session=get_safe_request_session(), **kwargs)


class SafeFrappeClient:
	"""FrappeClient for scripts: requests use the guarded session, which is not reachable from the script."""

	_allowed_methods = frozenset(
		{
			"get_list",
			"get_doc",
			"get_value",
			"insert",
			"insert_many",
			"update",
			"bulk_update",
			"delete",
			"submit",
			"cancel",
			"set_value",
			"rename_doc",
			"get_api",
			"post_api",
			"get_request",
			"post_request",
			"logout",
		}
	)

	def __init__(
		self,
		url,
		username=None,
		password=None,
		verify=True,
		api_key=None,
		api_secret=None,
		frappe_authorization_source=None,
	):
		self._client = FrappeClient(
			url,
			verify=verify,
			api_key=api_key,
			api_secret=api_secret,
			frappe_authorization_source=frappe_authorization_source,
		)
		self._client.session = get_safe_request_session()
		if username and password:
			self._client._login(username, password)

	def __getattr__(self, name):
		if name not in SafeFrappeClient._allowed_methods:
			raise AttributeError(name)
		return getattr(self._client, name)


def make_safe_get_request(url: str, **kwargs):
	return make_safe_request("GET", url, **kwargs)


def make_safe_post_request(url: str, **kwargs):
	return make_safe_request("POST", url, **kwargs)


def make_safe_put_request(url: str, **kwargs):
	return make_safe_request("PUT", url, **kwargs)


def make_safe_patch_request(url: str, **kwargs):
	return make_safe_request("PATCH", url, **kwargs)


def make_safe_delete_request(url: str, **kwargs):
	return make_safe_request("DELETE", url, **kwargs)


def render_safe_globals():
	"""Safer subset of globals for rendering ops."""
	datautils = frappe._dict()

	if frappe.db:
		date_format = get_date_format()
		time_format = get_time_format()
		number_format = get_number_format()
	else:
		date_format = "yyyy-mm-dd"
		time_format = "HH:mm:ss"
		number_format = NumberFormat.from_string("#,###.##")

	datautils.update(SAFE_DATA_UTILS)
	datautils.update(SAFE_USER_UTILS)

	form_dict = getattr(frappe.local, "form_dict", frappe._dict())

	if "_" in form_dict:
		del frappe.local.form_dict["_"]

	user = (getattr(frappe.local, "session", None) and frappe.local.session.user) or "Guest"

	out = NamespaceDict(
		# make available limited methods of frappe
		json=NamespaceDict(loads=json.loads, dumps=json.dumps),
		orjson=SAFE_ORJSON,
		as_json=frappe.as_json,
		dict=dict,
		log=frappe.log,
		_dict=frappe._dict,
		args=form_dict,
		frappe=NamespaceDict(
			flags=frappe._dict(),
			format=frappe.format_value,
			format_value=frappe.format_value,
			date_format=date_format,
			time_format=time_format,
			number_format=number_format,
			format_date=frappe.utils.data.global_date_format,
			form_dict=form_dict,
			bold=frappe.bold,
			errprint=frappe.errprint,
			qb=frappe.qb,
			get_meta=safer_get_meta,
			get_doc=get_doc_as_dict,
			get_last_doc=safer_get_last_doc,
			get_cached_doc=safer_get_cached_doc,
			get_list=safe_get_list,
			get_all=safe_get_all,
			get_hooks=get_hooks,
			get_system_settings=frappe.get_system_settings,
			utils=datautils,
			get_url=frappe.utils.get_url,
			render_template=safe_render_template,
			msgprint=frappe.msgprint,
			throw=frappe.throw,
			user=user,
			get_fullname=frappe.utils.get_fullname,
			get_gravatar=frappe.utils.get_gravatar_url,
			get_identicon=frappe.utils.get_identicon,
			full_name=frappe.local.session.data.full_name
			if getattr(frappe.local, "session", None) and getattr(frappe.local.session, "data", None)
			else "Guest",
			session=frappe._dict(
				user=user,
				csrf_token=frappe.local.session.data.csrf_token
				if getattr(frappe.local, "session", None) and getattr(frappe.local.session, "data", None)
				else "",
			),
			request=frappe._dict(
				path=frappe.local.request.path if getattr(frappe.local, "request", None) else "",
			),
			make_get_request=make_safe_get_request,
			socketio_port=frappe.conf.socketio_port,
			sanitize_html=frappe.utils.sanitize_html,
			log_error=safer_log_error,
			log=frappe.log,
			db=NamespaceDict(
				get_list=safe_get_list,
				get_all=safe_get_all,
				get_value=safe_get_value,
				get_single_value=safe_get_single_value,
				get_default=frappe.db.get_default,
				exists=frappe.db.exists,
				count=frappe.db.count,
				escape=frappe.db.escape,
				sql=read_sql,
			),
			website=NamespaceDict(
				abs_url=frappe.website.utils.abs_url,
				extract_title=frappe.website.utils.extract_title,
				get_boot_data=frappe.website.utils.get_boot_data,
				get_home_page=frappe.website.utils.get_home_page,
				get_html_content_based_on_type=frappe.website.utils.get_html_content_based_on_type,
			),
			lang=getattr(frappe.local, "lang", "en"),
			json_handler=json_handler,
		),
		style=frappe._dict(border_color="#d1d8dd"),
		get_toc=get_toc,
		get_next_link=get_next_link,
		_=frappe._,
		scrub=scrub,
		guess_mimetype=mimetypes.guess_type,
		html2text=html2text,
		dev_server=frappe._dev_server,
		get_visible_columns=safer_get_visible_columns,
	)

	out.frappe.update(SAFE_EXCEPTIONS)

	if frappe.response:
		out.frappe.response = frappe.response

	out.update(safe_globals)

	# default writer allows write access
	out._write_ = _write
	out._getitem_ = _getitem
	out._getattr_ = _getattr_for_safe_exec

	# Allow using `print()` calls with `safe_exec()`
	out._print_ = FrappePrintCollector

	# allow iterators and list comprehension
	out._getiter_ = iter
	out._iter_unpack_sequence_ = RestrictedPython.Guards.guarded_iter_unpack_sequence
	out._inplacevar_ = protected_inplacevar

	# add common python builtins, also remove standard builtins
	out.update(get_python_builtins())

	return out


def _update_namespace(namespace: NamespaceDict, updates: NamespaceDict):
	assert isinstance(namespace, NamespaceDict) and isinstance(updates, NamespaceDict), (
		"Both values should be namespaces"
	)
	for key, value in updates.items():
		if isinstance(value, NamespaceDict):
			if key not in namespace:
				namespace[key] = NamespaceDict()
			_update_namespace(namespace[key], value)
			continue

		assert not isinstance(value, dict), f"{key=} Only NamespaceDict should be used everywhere"

		original_value = namespace.get(key)
		assert original_value is not value, f"Update contains same value for {key=}"
		namespace[key] = value
	return namespace


def exec_safe_globals():
	"""Safer subset of globals for exec. ops."""

	render_safe = render_safe_globals()
	exec_safe = NamespaceDict(
		run_script=run_script,
		FrappeClient=SafeFrappeClient,
		get_visible_columns=get_visible_columns,
		frappe=NamespaceDict(
			call=call_whitelisted_function,
			get_meta=frappe.get_meta,
			copy_doc=frappe.copy_doc,
			new_doc=frappe.new_doc,
			get_doc=frappe.get_doc,
			get_mapped_doc=get_mapped_doc,
			rename_doc=rename_doc,
			delete_doc=delete_doc,
			sendmail=frappe.sendmail,
			get_print=frappe.get_print,
			attach_print=frappe.attach_print,
			# make_get_request is inherited from render_safe_globals; re-listing the same
			# object here would trip _update_namespace's identity assert.
			make_post_request=make_safe_post_request,
			make_put_request=make_safe_put_request,
			make_patch_request=make_safe_patch_request,
			make_delete_request=make_safe_delete_request,
			log_error=frappe.log_error,
			get_list=frappe.get_list,
			get_all=frappe.get_all,
			get_cached_doc=frappe.get_cached_doc,
			get_last_doc=frappe.get_last_doc,
			render_template=frappe.render_template,
			enqueue=safe_enqueue,
			is_job_queued=is_job_queued,
			db=NamespaceDict(
				get_list=frappe.get_list,
				get_all=frappe.get_all,
				get_value=frappe.db.get_value,
				set_value=frappe.db.set_value,
				get_single_value=frappe.db.get_single_value,
				add_index=frappe.db.add_index,
				commit=frappe.db.commit,
				rollback=frappe.db.rollback,
				after_commit=frappe.db.after_commit,
				before_commit=frappe.db.before_commit,
				after_rollback=frappe.db.after_rollback,
				before_rollback=frappe.db.before_rollback,
			),
		),
	)
	return _update_namespace(render_safe, exec_safe)


def get_keys_for_autocomplete(
	key: str,
	value: Any,
	prefix: str = "",
	offset: int = 0,
	meta: str = "ctx",
	depth: int = 0,
	max_depth: int | None = None,
):
	if max_depth and depth > max_depth:
		return
	full_key = f"{prefix}.{key}" if prefix else key
	if key.startswith("_"):
		return
	if isinstance(value, NamespaceDict | dict) and value:
		if key == "form_dict":
			yield {"value": full_key, "score": offset + 7, "meta": meta}
		else:
			yield from chain.from_iterable(
				get_keys_for_autocomplete(
					key,
					value,
					full_key,
					offset,
					meta,
					depth + 1,
					max_depth=max_depth,
				)
				for key, value in value.items()
			)
	else:
		if isinstance(value, type) and issubclass(value, Exception):
			score = offset + 0
		elif isinstance(value, ModuleType):
			score = offset + 10
		elif isinstance(value, FunctionType | MethodType):
			score = offset + 9
		elif isinstance(value, type):
			score = offset + 8
		elif isinstance(value, dict):
			score = offset + 7
		else:
			score = offset + 6
		yield {"value": full_key, "score": score, "meta": meta}


def is_job_queued(job_name, queue="default"):
	"""
	:param job_name: used to identify a queued job, usually dotted path to function
	:param queue: should be either long, default or short
	"""

	site = frappe.local.site
	queued_jobs = get_jobs(site=site, queue=queue, key="job_name").get(site)
	return queued_jobs and job_name in queued_jobs


def safe_enqueue(function, **kwargs):
	"""
	Enqueue function to be executed using a background worker
	Accepts frappe.enqueue params like job_name, queue, timeout, etc.
	in addition to params to be passed to function

	:param function: whitelisted function or API Method set in Server Script
	"""

	ret = enqueue("frappe.utils.safe_exec.call_whitelisted_function", function=function, **kwargs)
	if not isinstance(ret, Job):
		return ret
	# Dont hand out the live Job
	return frappe._dict(id=ret.id, get_status=ret.get_status)


def call_whitelisted_function(function, **kwargs):
	"""Executes a whitelisted function or Server Script of type API"""

	return call_with_form_dict(lambda: execute_cmd(function), kwargs)


def run_script(script, **kwargs):
	"""run another server script"""

	return call_with_form_dict(lambda: frappe.get_doc("Server Script", script).execute_method(), kwargs)


def call_with_form_dict(function, kwargs):
	# temporarily update form_dict, to use inside below call
	form_dict = getattr(frappe.local, "form_dict", frappe._dict())
	if kwargs:
		frappe.local.form_dict = form_dict.copy().update(kwargs)

	try:
		return function()
	finally:
		frappe.local.form_dict = form_dict


@lru_cache
def _flatten(module):
	new_mod = NamespaceDict()
	for name, obj in inspect.getmembers(module, lambda x: not inspect.ismodule(x)):
		if not name.startswith("_"):
			new_mod[name] = obj
	return new_mod


def get_python_builtins():
	return {
		"abs": abs,
		"all": all,
		"any": any,
		"bool": bool,
		"dict": dict,
		"enumerate": enumerate,
		"isinstance": isinstance,
		"issubclass": issubclass,
		"list": list,
		"max": max,
		"min": min,
		"range": range,
		"set": set,
		"sorted": sorted,
		"sum": sum,
		"tuple": tuple,
	}


def get_hooks(hook: str | None = None, default=None, app_name: str | None = None) -> frappe._dict:
	"""Get hooks via `app/hooks.py`

	:param hook: Name of the hook. Will gather all hooks for this name and return as a list.
	:param default: Default if no hook found.
	:param app_name: Filter by app."""

	hooks = frappe.get_hooks(hook=hook, default=default, app_name=app_name)
	return copy.deepcopy(hooks)


def read_sql(query, *args, **kwargs):
	"""a wrapper for frappe.db.sql to allow reads"""
	query = str(query)
	check_safe_sql_query(query)
	return frappe.db.sql(query, *args, **kwargs)


def check_safe_sql_query(query: str, throw: bool = True) -> bool:
	import re

	"""Check if SQL query is safe for running in restricted context.

	Safe queries:
	        1. Read only 'select' or 'explain' (without analyze) queries
	        2. That do not read __Auth (password hashes and encrypted secrets)
	"""

	query = query.strip().lower()
	whitelisted_statements = ("select", "explain")

	# match the keyword alone: comments and executable comments can separate it from INTO
	if re.search(r"outfile|dumpfile", query) or not query.startswith(whitelisted_statements):
		return _reject_sql_query(_("Read-Only queries are allowed"), throw)

	# postgres runs the statement that EXPLAIN ANALYZE explains
	if query.startswith("explain") and re.search(r"analy[sz]e", query):
		return _reject_sql_query(_("Read-Only queries are allowed"), throw)

	if "__auth" in query:
		return _reject_sql_query(_("Reading passwords is not allowed"), throw)

	return True


def _reject_sql_query(message: str, throw: bool) -> bool:
	if throw:
		frappe.throw(message, title=_("Unsafe SQL query"), exc=frappe.PermissionError)
	return False


def _getitem(obj, key):
	# guard function for RestrictedPython
	# allow any key to be accessed as long as it does not start with underscore
	if isinstance(key, str) and key.startswith("_"):
		raise SyntaxError("Key starts with _")
	return obj[key]


EXCLUDED_EXPRESSION_UTILS = (
	frappe.utils.data.map_trackers,
	frappe.utils.data.parse_and_map_trackers_from_url,
	frappe.utils.data.get_image_thumbnail_uri,
)
_EXCLUDED_EXPRESSION_UTIL_IDS = frozenset(id(function) for function in EXCLUDED_EXPRESSION_UTILS)

EXPRESSION_DOCUMENT_METHODS = frozenset(
	{"get", "get_doc_before_save", "get_formatted", "has_value_changed", "is_new"}
)

UNSAFE_ATTRIBUTES = {
	# Generator Attributes
	"gi_frame",
	"gi_code",
	"gi_yieldfrom",
	# Coroutine Attributes
	"cr_frame",
	"cr_code",
	"cr_origin",
	"cr_await",
	# Async Generator Attributes
	"ag_code",
	"ag_frame",
	# Traceback Attributes
	"tb_frame",
	"tb_next",
	# Format Attributes
	"format",
	"format_map",
	# Frame attributes
	"f_back",
	"f_builtins",
	"f_code",
	"f_globals",
	"f_locals",
	"f_trace",
}

SAFE_JOB_ATTRIBUTES = frozenset({"id", "get_status"})


def _getattr_for_safe_exec(object, name, default=None):
	# guard function for RestrictedPython
	# allow any key to be accessed as long as
	# 1. it does not start with an underscore (safer_getattr)
	# 2. it is not an UNSAFE_ATTRIBUTES
	_validate_attribute_read(object, name)

	ret = RestrictedPython.Guards.safer_getattr(object, name, default=default)
	if isinstance(ret, types.ModuleType | types.CodeType | types.TracebackType | types.FrameType):
		raise SyntaxError(f"Reading {type(ret)} is not allowed")

	return ret


def _get_attr_for_eval(object, name, default=ARGUMENT_NOT_SET):
	_validate_attribute_read(object, name)

	# Use vanilla getattr to raise correct attribute error. Safe exec has been supressing attribute
	# error which is bad for DX/UX in general.
	value = getattr(object, name) if default is ARGUMENT_NOT_SET else getattr(object, name, default)
	if isinstance(object, BaseDocument):
		_validate_document_attribute(name, value)
		if name == "get":
			return partial(_get_document_field, object)
		return _copy_if_container(value)
	return value


def _get_document_field(doc, fieldname, *args, **kwargs):
	value = doc.get(fieldname, *args, **kwargs)
	if isinstance(fieldname, str) and fieldname not in OPTIONAL_FIELDS:
		_validate_attribute_read(doc, fieldname)
		_validate_document_attribute(fieldname, value)
	return _copy_if_container(value)


def _copy_if_container(value):
	if isinstance(value, list):
		return [item if isinstance(item, BaseDocument) else deepcopy(item) for item in value]
	if isinstance(value, dict):
		return deepcopy(value)
	return value


def _validate_document_attribute(name, value):
	if name == "flags" or (callable(value) and name not in EXPRESSION_DOCUMENT_METHODS):
		raise frappe.DocumentAccessNotAllowedError(
			_("Expressions cannot use {0} of a document").format(frappe.bold(name))
		)


def _validate_attribute_read(object, name):
	if isinstance(name, str) and (name in UNSAFE_ATTRIBUTES):
		raise SyntaxError(f"{name} is an unsafe attribute")

	if isinstance(object, types.ModuleType | types.CodeType | types.TracebackType | types.FrameType):
		raise SyntaxError(f"Reading {object} attributes is not allowed")

	if isinstance(object, Job) and name not in SAFE_JOB_ATTRIBUTES:
		raise SyntaxError(f"Reading '{name}' of a background job is not allowed")

	if name.startswith("_"):
		raise AttributeError(f'"{name}" is an invalid attribute name because it starts with "_"')


def _write(obj):
	# guard function for RestrictedPython
	if isinstance(
		obj,
		types.ModuleType
		| types.CodeType
		| types.TracebackType
		| types.FrameType
		| type
		| types.FunctionType
		| types.MethodType
		| types.BuiltinFunctionType,
	):
		raise SyntaxError(f"Not allowed to write to object {obj} of type {type(obj)}")
	return obj


def get_module_properties(module, filter_method):
	data = {}
	for key, obj in module.__dict__.items():
		if key.startswith("_"):
			# ignore
			continue

		if filter_method(obj):
			# only allow functions
			data[key] = obj
	return data


VALID_UTILS = (
	"DATE_FORMAT",
	"TIME_FORMAT",
	"DATETIME_FORMAT",
	"is_invalid_date_string",
	"getdate",
	"get_datetime",
	"to_timedelta",
	"get_timedelta",
	"add_to_date",
	"add_days",
	"add_months",
	"add_years",
	"date_diff",
	"month_diff",
	"time_diff",
	"time_diff_in_seconds",
	"time_diff_in_hours",
	"now_datetime",
	"get_timestamp",
	"get_eta",
	"get_system_timezone",
	"convert_utc_to_system_timezone",
	"now",
	"nowdate",
	"today",
	"nowtime",
	"get_first_day",
	"get_quarter_start",
	"get_quarter_ending",
	"get_first_day_of_week",
	"get_year_start",
	"get_year_ending",
	"get_last_day_of_week",
	"get_last_day",
	"get_time",
	"get_datetime_in_timezone",
	"get_datetime_str",
	"get_date_str",
	"get_time_str",
	"get_user_date_format",
	"get_user_time_format",
	"format_date",
	"format_time",
	"format_datetime",
	"format_duration",
	"get_weekdays",
	"get_weekday",
	"get_timespan_date_range",
	"global_date_format",
	"has_common",
	"flt",
	"cint",
	"floor",
	"ceil",
	"cstr",
	"rounded",
	"remainder",
	"safe_div",
	"round_based_on_smallest_currency_fraction",
	"encode",
	"parse_val",
	"fmt_money",
	"get_number_format_info",
	"money_in_words",
	"in_words",
	"is_html",
	"is_image",
	"get_thumbnail_base64_for_image",
	"get_image_thumbnail_uri",
	"image_to_base64",
	"pdf_to_base64",
	"strip_html",
	"escape_html",
	"pretty_date",
	"comma_or",
	"comma_and",
	"comma_sep",
	"new_line_sep",
	"filter_strip_join",
	"add_trackers_to_url",
	"parse_and_map_trackers_from_url",
	"map_trackers",
	"get_url",
	"get_host_name_from_request",
	"url_contains_port",
	"get_host_name",
	"get_link_to_form",
	"get_link_to_report",
	"get_absolute_url",
	"get_url_to_form",
	"get_url_to_list",
	"get_url_to_report",
	"get_url_to_report_with_filters",
	"evaluate_filters",
	"compare",
	"get_filter",
	"make_filter_tuple",
	"make_filter_dict",
	"sanitize_column",
	"scrub_urls",
	"expand_relative_urls",
	"quoted",
	"quote_urls",
	"unique",
	"strip",
	"to_markdown",
	"md_to_html",
	"markdown",
	"is_subset",
	"generate_hash",
	"formatdate",
	"get_user_info_for_avatar",
	"get_abbr",
	"get_month",
	"sha256_hash",
	"parse_json",
	"orjson_dumps",
)


SAFE_DATA_UTILS = {key: frappe.utils.data.__dict__[key] for key in VALID_UTILS}
assert SAFE_DATA_UTILS.keys() == set(VALID_UTILS), (
	"every whitelisted util name must resolve to a frappe.utils.data attribute"
)

SAFE_USER_UTILS = {
	key: getattr(frappe.utils, key)
	for key in (
		"get_fullname",
		"get_email_address",
		"get_email_addresses",
		"get_formatted_email",
		"get_user_display_id",
		"get_user_by_email",
		"get_mail_sender",
	)
}


WHITELISTED_SAFE_EVAL_GLOBALS = {
	"int": int,
	"float": float,
	"long": int,
	"round": round,
	# RestrictedPython specific overrides
	"_getattr_": _get_attr_for_eval,
	"_getitem_": _getitem,
	"_getiter_": iter,
	"_iter_unpack_sequence_": RestrictedPython.Guards.guarded_iter_unpack_sequence,
	"_inplacevar_": protected_inplacevar,
}

SAFE_ORJSON = NamespaceDict(loads=orjson.loads, dumps=orjson.dumps)
for key, val in vars(orjson).items():
	if key.startswith("OPT_"):
		SAFE_ORJSON[key] = val

SAFE_EXCEPTIONS = get_module_properties(
	frappe.exceptions, lambda obj: inspect.isclass(obj) and issubclass(obj, Exception)
)


get_safe_globals = exec_safe_globals
