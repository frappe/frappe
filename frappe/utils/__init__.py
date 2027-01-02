# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import functools
import importlib
import io
import json
import os
import shutil
import sys
import traceback
from collections import deque
from collections.abc import (
	Callable,
	Container,
	Generator,
	Iterable,
	Mapping,
	MutableMapping,
	MutableSequence,
	Sequence,
)
from email.header import decode_header, make_header
from email.utils import formataddr, getaddresses, parseaddr
from typing import TYPE_CHECKING, Any, Generic, TypeAlias, TypedDict

import orjson

from frappe.deprecation_dumpster import (
	get_gravatar,
	get_gravatar_url,
	gzip_compress,
	gzip_decompress,
	has_gravatar,
	make_esc,
)

# utility functions like cint, int, flt, etc.
from frappe.utils.data import *
from frappe.utils.html_utils import has_html_tags, sanitize_html, sanitize_html_payload

if TYPE_CHECKING:
	from werkzeug.test import Client

EMAIL_NAME_PATTERN = re.compile(r"[^A-Za-z0-9\u00C0-\u024F\/\_\' ]+")
EMAIL_STRING_PATTERN = re.compile(r"([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)")
NON_MD_HTML_PATTERN = re.compile(r"<p[\s]*>|<br[\s]*>")
HTML_TAGS_PATTERN = re.compile(r"\<[^>]*\>")
INCLUDE_DIRECTIVE_PATTERN = re.compile("""({% include ['"]([^'"]*)['"] %})""")
PHONE_NUMBER_PATTERN = re.compile(r"([0-9\ \+\_\-\,\.\*\#\(\)]){1,20}$")
PERSON_NAME_PATTERN = re.compile(r"^[\w][\w\'\-]*( \w[\w\'\-]*)*$")
WHITESPACE_PATTERN = re.compile(r"[\t\n\r]")
MULTI_EMAIL_STRING_PATTERN = re.compile(r'[,\n](?=(?:[^"]|"[^"]*")*$)')
EMAIL_MATCH_PATTERN = re.compile(
	r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*@(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]*[a-z0-9])?",
	re.IGNORECASE,
)

UNSET = object()

PropertyType: TypeAlias = property | functools.cached_property


def get_fullname(user=None):
	"""get the full name (first name + last name) of the user from User"""
	if not user:
		user = frappe.session.user

	if not hasattr(frappe.local, "fullnames"):
		frappe.local.fullnames = {}

	if not frappe.local.fullnames.get(user):
		p = frappe.db.get_value("User", user, ["first_name", "last_name"], as_dict=True)
		if p:
			frappe.local.fullnames[user] = (
				" ".join(filter(None, [p.get("first_name"), p.get("last_name")])) or user
			)
		else:
			frappe.local.fullnames[user] = user

	return frappe.local.fullnames.get(user)


def get_email_address(user=None):
	"""Return the user's email, or None if the user doesn't exist.

	An empty `user` means the session user, so pass an optional field as `user and get_email_address(user)`.
	"""
	if not user:
		user = frappe.session.user

	return frappe.get_cached_value("User", user, "email")


def get_user_display_id(user: str | None = None) -> str:
	"""Return how to refer to a user, in text or in a record that names them (such as a comment's
	author): their email, or the ID for Administrator, Guest and users that no longer exist.

	An empty `user` means the session user, so pass an optional field as `user and get_user_display_id(user)`.
	Not an address: use `get_mail_sender` for a sender, `get_email_addresses` for recipients and
	`get_email_address` for an address to store.
	"""
	user = user or frappe.session.user
	if user in frappe.STANDARD_USERS:
		return user

	return get_email_address(user) or user


def get_email_addresses(users: Iterable[str | None], *, enabled: bool | None = True) -> set[str]:
	"""Return the emails of the given users.

	Not aligned with `users`: Guest, users that don't exist and users without an email are left out.
	`enabled` limits them to enabled (True, the default) or disabled (False) users; None includes either.
	"""
	users = {user for user in users if user}
	if not users:
		return set()

	filters = [["name", "in", users], ["name", "!=", "Guest"], ["email", "is", "set"]]
	if enabled is not None:
		filters.append(["enabled", "=", int(enabled)])

	return set(frappe.get_all("User", filters=filters, pluck="email"))


def get_user_by_email(
	email: str | None, *, include_standard_users: bool = False, enabled: bool | None = None
) -> str | None:
	"""Return the ID of the user with this email, or None.

	Administrator and Guest are left out unless `include_standard_users` is True.
	`enabled` limits the match to enabled (True) or disabled (False) users; None matches either.
	"""
	if not email:
		return None

	filters = {"email": email.strip().lower()}
	if not include_standard_users:
		filters["name"] = ("not in", frappe.STANDARD_USERS)

	if enabled is not None:
		filters["enabled"] = int(enabled)

	return frappe.db.get_value("User", filters)


def get_formatted_email(user, mail=None):
	"""get Email Address of user formatted as: `John Doe <johndoe@example.com>`"""
	fullname = get_fullname(user)
	method = get_hook_method("get_sender_details")

	if method:
		sender_name, mail = method()
		# if method exists but sender_name is ""
		fullname = sender_name or fullname

	if not mail:
		mail = get_email_address(user) or validate_email_address(user)

	if not mail:
		return ""
	else:
		return cstr(make_header(decode_header(formataddr((fullname, mail)))))


def get_mail_sender(user: str | None = None) -> str | None:
	"""Return the sender to pass to `frappe.sendmail` or `frappe.core.doctype.communication.email.make`
	for mail a user (by default, the session user) sends: `John Doe <johndoe@example.com>`, or the ID for
	Administrator and Guest, which both resolve themselves.

	Not an address to store: use `get_email_address` for that.
	"""
	user = user or frappe.session.user
	if user in frappe.STANDARD_USERS:
		return user

	return get_formatted_email(user) or None


def extract_email_id(email: str) -> str:
	"""fetch only the email part of the Email Address"""
	if not email:
		return ""
	return cstr(parse_addr(email)[1])


def validate_phone_number_with_country_code(
	phone_number: str, fieldname: str | None = None, label: str | None = None
) -> None:
	from phonenumbers import NumberParseException, is_valid_number, parse

	from frappe import _

	if not (fieldname or label):
		raise TypeError("validate_phone_number_with_country_code() requires a fieldname or label")

	if not phone_number:
		return

	valid_number = False
	error_message = _("Phone Number {0} set in field {1} is not valid.")
	error_title = _("Invalid Phone Number")
	try:
		if valid_number := is_valid_number(parse(phone_number)):
			return True
	except NumberParseException as e:
		if e.error_type == NumberParseException.INVALID_COUNTRY_CODE:
			error_message = _("Please select a country code for field {1}.")
			error_title = _("Country Code Required")
	finally:
		if not valid_number:
			frappe.throw(
				error_message.format(frappe.bold(phone_number), frappe.bold(label or fieldname)),
				title=error_title,
				exc=frappe.InvalidPhoneNumberError,
			)


def validate_phone_number(phone_number, throw=False):
	"""Return True if valid phone number."""
	if not phone_number:
		return False

	if not isinstance(phone_number, str):
		phone_number = str(phone_number)

	phone_number = phone_number.strip()
	match = PHONE_NUMBER_PATTERN.match(phone_number)

	if not match and throw:
		frappe.throw(
			frappe._("{0} is not a valid Phone Number").format(phone_number), frappe.InvalidPhoneNumberError
		)

	return bool(match)


def validate_name(name, throw=False):
	"""Return True if the name is valid

	* valid names may have unicode and ascii characters, dash, quotes, numbers
	* anything else is considered invalid

	Note: "Name" here is name of a person, not the primary key in Frappe doctypes.
	"""
	if not name:
		return False

	name = name.strip()
	match = PERSON_NAME_PATTERN.match(name)

	if not match and throw:
		frappe.throw(frappe._("{0} is not a valid Name").format(name), frappe.InvalidNameError)

	return bool(match)


def validate_email_address(email_str, throw=False):
	"""Validates the email string"""

	email_str = (email_str or "").strip()
	out = []

	# split_emails collapses \n/\r to spaces *before* splitting, so newlines
	# would no longer act as separators. Convert them to commas up front.
	email_str = email_str.replace("\n", ",").replace("\r", ",")

	# Fast path: parse the whole string in one shot. Strict mode either gives
	# us all entries cleanly or bails to [('', '')] on malformed input.
	addresses = getaddresses([email_str])

	# Slow path: if nothing usable came back, re-parse each piece in isolation
	# so one malformed entry can't reject its valid neighbours. split_emails
	# is quote-aware, so `"Last, First" <addr>` survives the split intact.
	if not any(addr for _, addr in addresses):
		addresses = []
		for piece in split_emails(email_str):
			addresses.extend(getaddresses([piece]))

	for name, addr in addresses:
		if not addr:
			if throw:
				frappe.throw(
					frappe._("{0} is not a valid Email Address").format(
						frappe.utils.escape_html(name or email_str)
					),
					frappe.InvalidEmailAddressError,
				)
			continue

		# Skip undisclosed recipients
		if "undisclosed-recipient" in addr:
			continue

		if not EMAIL_MATCH_PATTERN.fullmatch(addr):
			if throw:
				frappe.throw(
					frappe._("{0} is not a valid Email Address").format(frappe.utils.escape_html(addr)),
					frappe.InvalidEmailAddressError,
				)
			continue

		out.append(addr)

	return ", ".join(out)


def split_emails(txt):
	email_list = []

	# emails can be separated by comma or newline
	s = WHITESPACE_PATTERN.sub(" ", cstr(txt))
	for email in MULTI_EMAIL_STRING_PATTERN.split(s):
		email = strip(cstr(email))
		if email:
			email_list.append(email)

	return email_list


def validate_url(
	txt: str,
	throw: bool = False,
	valid_schemes: str | Container[str] | None = None,
) -> bool:
	"""
	Return True if `txt` represents a valid URL.

	Args:
	        throw: throws a validationError if URL is not valid
	        valid_schemes: if provided checks the given URL's scheme against this
	"""
	url = urlparse(txt)
	is_valid = bool(url.scheme and (url.netloc or url.path)) or bool(txt and txt.startswith("/"))

	# Handle scheme validation
	if isinstance(valid_schemes, str):
		is_valid = is_valid and (url.scheme == valid_schemes)
	elif isinstance(valid_schemes, list | tuple | set):
		is_valid = is_valid and (url.scheme in valid_schemes)

	if not is_valid and throw:
		frappe.throw(frappe._("'{0}' is not a valid URL").format(frappe.bold(txt)))

	return is_valid


def has_unsafe_url_scheme(txt: str) -> bool:
	"""Return True if `txt` has a scheme that runs code when the URL is opened."""
	return urlparse(txt).scheme in ("javascript", "vbscript", "data")


def validate_iban(iban: str, throw: bool = False) -> bool:
	from frappe import _

	valid = is_valid_iban(iban)
	if not valid and throw:
		frappe.throw(frappe._("'{0}' is not a valid IBAN").format(frappe.bold(iban)))

	return valid


def is_valid_iban(iban: str) -> bool:
	"""
	Algorithm: https://en.wikipedia.org/wiki/International_Bank_Account_Number#Validating_the_IBAN
	"""
	if not iban:
		return False

	def encode_char(c):
		# Position in the alphabet (A=1, B=2, ...) plus nine
		return str(9 + ord(c) - 64)

	# remove whitespaces, upper case to get the right number from ord()
	iban = iban.replace(" ", "").upper()

	# Move country code and checksum from the start to the end
	flipped = iban[4:] + iban[:4]

	# Encode characters as numbers
	encoded = [encode_char(c) if ord(c) >= 65 and ord(c) <= 90 else c for c in flipped]

	try:
		to_check = int("".join(encoded))
	except ValueError:
		return False

	return to_check % 97 == 1


def random_string(length: int) -> str:
	"""generate a random string"""
	import secrets
	import string

	alphabet = string.ascii_letters + string.digits
	return "".join(secrets.choice(alphabet) for i in range(length))


def get_identicon(email: str) -> str:
	"""Return an identicon image (base64) for the given email."""
	from frappe.utils.identicon import Identicon

	return Identicon(email).base64()


def get_traceback(with_context: bool = False) -> str:
	"""Return the traceback of the Exception."""
	from traceback_with_variables import iter_exc_lines

	exc_type, exc_value, exc_tb = sys.exc_info()

	if not any([exc_type, exc_value, exc_tb]):
		return ""

	if with_context and not frappe.conf.developer_mode:
		with_context = False

	if with_context:
		trace_list = iter_exc_lines(fmt=_get_traceback_sanitizer())
		tb = "\n".join(trace_list)
	else:
		trace_list = traceback.format_exception(exc_type, exc_value, exc_tb)
		tb = "".join(cstr(t) for t in trace_list)

	bench_path = get_bench_path() + "/"
	return tb.replace(bench_path, "")


@functools.lru_cache(maxsize=1)
def _get_traceback_sanitizer():
	import re
	from urllib.parse import unquote_plus

	from traceback_with_variables import Format

	blocklist = [
		"password",
		"passwd",
		"pwd",
		"secret",
		"token",
		"key",
		"authorization",
		"cookie",
	]

	exact_blocklist = ["sid"]

	placeholder = "********"

	name_pattern = re.compile("|".join(f"(?i:{re.escape(word)})" for word in blocklist))
	exact_pattern = re.compile("|".join(f"(?i:^{re.escape(word)}$)" for word in exact_blocklist))
	param_pattern = re.compile(r"(^|[?&#])([^=&?\s#]+)=([^&#\s]+)")

	def is_sensitive_name(name) -> bool:
		return isinstance(name, str) and bool(name_pattern.search(name) or exact_pattern.search(name))

	def redact_param(match: re.Match[str]) -> str:
		prefix, key, val = match.groups()
		if is_sensitive_name(unquote_plus(key)):
			return f"{prefix}{key}={placeholder}"
		if "?" not in val:
			return match.group(0)

		parts = [f"{prefix}{key}="]
		rest = val
		while "?" in rest:
			base, rest = rest.split("?", 1)
			parts.append(f"{base}?")
			if "=" not in rest:
				break
			nested_key, nested_val = rest.split("=", 1)
			if "?" in nested_key:
				continue
			if nested_val and is_sensitive_name(unquote_plus(nested_key)):
				parts.append(f"{nested_key}={placeholder}")
				return "".join(parts)
			parts.append(f"{nested_key}=")
			rest = nested_val
		parts.append(rest)
		return "".join(parts)

	def redact_string(value: str) -> str:
		return param_pattern.sub(redact_param, value)

	def redact_mapping(mapping: Mapping, parents: frozenset[int] = frozenset()) -> dict:
		parents = parents | {id(mapping)}
		redacted = {}
		for key, value in mapping.items():
			if is_sensitive_name(key) or id(value) in parents:
				redacted[key] = placeholder
			elif isinstance(value, Mapping):
				redacted[key] = redact_mapping(value, parents)
			elif isinstance(value, str):
				redacted[key] = redact_string(value)
			else:
				redacted[key] = value

		return redacted

	# Adapted from https://github.com/andy-landy/traceback_with_variables/blob/master/examples/format_customized.py
	# Reused under MIT license: https://github.com/andy-landy/traceback_with_variables/blob/master/LICENSE

	return Format(
		objects_details=0,
		custom_var_printers=[
			(lambda name, *a, **kw: is_sensitive_name(name), lambda *a, **kw: placeholder),
			(
				lambda _name, type_, *a, **kw: issubclass(type_, Mapping),
				lambda value: str(redact_mapping(value)),
			),
			(
				lambda _name, type_, *a, **kw: issubclass(type_, str),
				lambda value: repr(redact_string(value)),
			),
		],
	)


def log(event, details):
	frappe.logger(event).info(details)


def dict_to_str(args: dict[str, Any], sep: str = "&") -> str:
	"""Convert a dictionary to URL."""
	return sep.join(f"{k!s}=" + quote(str(args[k] or "")) for k in list(args))


def list_to_str(seq, sep=", "):
	"""Convert a sequence into a string using seperator.

	Same as str.join, but does type conversion and strip extra spaces.
	"""
	return sep.join(map(str.strip, map(str, seq)))


# Get Defaults
# ==============================================================================


def get_defaults(key=None):
	"""
	Get dictionary of default values from the defaults, or a value if key is passed
	"""
	return frappe.db.get_defaults(key)


def set_default(key, val):
	"""
	Set / add a default value to defaults`
	"""
	return frappe.db.set_default(key, val)


def remove_blanks(d: dict) -> dict:
	"""Return d with empty ('' or None) values stripped. Mutates inplace."""
	for k, v in tuple(d.items()):
		if not v:
			del d[k]
	return d


def strip_html_tags(text: str) -> str:
	"""Remove html tags from the given `text`."""
	return HTML_TAGS_PATTERN.sub("", text)


def get_file_timestamp(fn):
	"""Return timestamp of the given file."""
	from frappe.utils import cint

	try:
		return str(cint(os.stat(fn).st_mtime))
	except OSError as e:
		if e.args[0] != 2:
			raise
		else:
			return None


# esc / unescape characters -- used for command line
def esc(s, esc_chars):
	"""
	Escape special characters
	"""
	if not s:
		return ""
	for c in esc_chars:
		esc_str = "\\" + c
		s = s.replace(c, esc_str)
	return s


def unesc(s, esc_chars):
	"""
	UnEscape special characters
	"""
	for c in esc_chars:
		esc_str = "\\" + c
		s = s.replace(esc_str, c)
	return s


def execute_in_shell(cmd, verbose=False, low_priority=False, check_exit_code=False):
	# using Popen instead of os.system - as recommended by python docs
	import shlex
	import tempfile
	from subprocess import Popen

	if isinstance(cmd, list):
		# ensure it's properly escaped; only a single string argument executes via shell
		cmd = shlex.join(cmd)

	with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
		kwargs = {
			"shell": True,
			"stdout": stdout,
			"stderr": stderr,
			"executable": shutil.which("bash") or "/bin/bash",
		}

		if low_priority:
			kwargs["preexec_fn"] = lambda: os.nice(10)

		p = Popen(cmd, **kwargs)
		exit_code = p.wait()

		stdout.seek(0)
		out = stdout.read()

		stderr.seek(0)
		err = stderr.read()

	failed = check_exit_code and exit_code

	if verbose or failed:
		if err:
			print(err)
		if out:
			print(out)

	if failed:
		raise frappe.CommandFailedError(
			"Command failed", out.decode(errors="replace"), err.decode(errors="replace")
		)

	return err, out


def get_path(*path, **kwargs):
	base = kwargs.get("base")
	if not base:
		base = frappe.local.site_path
	return os.path.join(base, *path)


def get_site_base_path():
	return frappe.local.site_path


def get_site_path(*path):
	return get_path(*path, base=get_site_base_path())


def get_files_path(*path, **kwargs):
	return get_site_path("private" if kwargs.get("is_private") else "public", "files", *path)


def get_bench_path():
	return os.environ.get("FRAPPE_BENCH_ROOT") or os.path.realpath(
		os.path.join(os.path.dirname(frappe.__file__), "..", "..", "..")
	)


def get_bench_id():
	return frappe.get_conf().get("bench_id", get_bench_path().strip("/").replace("/", "-"))


def get_site_id(site=None):
	return f"{site or frappe.local.site}@{get_bench_id()}"


def get_backups_path():
	return get_site_path("private", "backups")


def get_request_site_address(full_address=False):
	return get_url(full_address=full_address)


def is_endpoint_call(method: str) -> bool:
	"""True when `method` is the API endpoint being served, not a Python call from other code."""
	request = getattr(frappe.local, "request", None)
	return bool(request) and method in {
		request.path.removesuffix("/").rpartition("/")[2],
		frappe.form_dict.cmd,
	}


def is_doc_method_endpoint(method: str) -> bool:
	"""True when document method `method` is called through the API (directly, via run_doc_method or run_method)."""
	if is_endpoint_call(method):
		return True
	if is_endpoint_call("run_doc_method") or is_endpoint_call("frappe.handler.run_doc_method"):
		return frappe.form_dict.get("method") == method
	return _get_resource_run_method() == method


def _get_resource_run_method() -> str | None:
	"""`run_method` of a `/api/resource/<doctype>/<name>` request (the router pops it from form_dict)."""
	request = getattr(frappe.local, "request", None)
	if not request or not request.path.startswith(("/api/resource/", "/api/v1/resource/")):
		return None
	has_json_body = request.is_json and request.get_data()
	params = request.get_json(silent=True) if has_json_body else {**request.args, **request.form}
	return params.get("run_method") if isinstance(params, dict) else None


def get_site_url(site):
	conf = frappe.get_conf(site)
	if conf.host_name:
		return conf.host_name
	return f"http://{site}:{conf.webserver_port}"


def encode_dict(d, encoding="utf-8"):
	for key in d:
		if isinstance(d[key], str):
			d[key] = d[key].encode(encoding)

	return d


def decode_dict(d, encoding="utf-8"):
	for key in d:
		if isinstance(d[key], str) and not isinstance(d[key], str):
			d[key] = d[key].decode(encoding, "ignore")
	return d


@functools.lru_cache
def get_site_name(hostname):
	return hostname.split(":", 1)[0]


def touch_file(path):
	with open(path, "a"):
		os.utime(path, None)
	return path


def get_test_client(use_cookies=True) -> "Client":
	"""Return an test instance of the Frappe WSGI."""
	from werkzeug.test import Client

	from frappe.app import application

	return Client(application, use_cookies=use_cookies)


def get_hook_method(hook_name, fallback=None):
	method = frappe.get_hooks().get(hook_name)
	if method:
		method = frappe.get_attr(method[0])
		return method
	if fallback:
		return fallback


def call_hook_method(hook, *args, **kwargs):
	out = None
	for method_name in frappe.get_hooks(hook):
		out = out or frappe.get_attr(method_name)(*args, **kwargs)

	return out


def is_cli() -> bool:
	"""Return True if current instance is being run via a terminal."""
	invoked_from_terminal = False
	try:
		invoked_from_terminal = bool(os.get_terminal_size())
	except Exception:
		invoked_from_terminal = sys.stdin and sys.stdin.isatty()
	return invoked_from_terminal


def update_progress_bar(txt, i, l, absolute=False):
	if os.environ.get("CI"):
		if i == 0:
			sys.stdout.write(txt)

		sys.stdout.write(".")
		sys.stdout.flush()
		return

	if not getattr(frappe.local, "request", None) or is_cli():  # pragma: no cover
		lt = len(txt)
		try:
			col = 40 if os.get_terminal_size().columns > 80 else 20
		except OSError:
			# in case function isn't being called from a terminal
			col = 40

		if lt < 36:
			txt = txt + " " * (36 - lt)

		complete = int(float(i + 1) / l * col)
		completion_bar = ("=" * complete).ljust(col, " ")
		percent_complete = f"{int(float(i + 1) / l * 100)!s}%"
		status = f"{i} of {l}" if absolute else percent_complete
		sys.stdout.write(f"\r{txt}: [{completion_bar}] {status}")
		sys.stdout.flush()


def get_html_format(print_path):
	html_format = None
	if os.path.exists(print_path):
		with open(print_path) as f:
			html_format = f.read()

		for include_directive, path in INCLUDE_DIRECTIVE_PATTERN.findall(html_format):
			for app_name in frappe.get_installed_apps():
				include_path = frappe.get_app_path(app_name, *path.split(os.path.sep))
				if os.path.exists(include_path):
					with open(include_path) as f:
						html_format = html_format.replace(include_directive, f.read())
					break

	return html_format


def is_markdown(text):
	if "<!-- markdown -->" in text:
		return True
	elif "<!-- html -->" in text:
		return False
	else:
		return not NON_MD_HTML_PATTERN.search(text)


def is_a_property(x) -> bool:
	"""Get properties (@property, @cached_property) in a controller class"""
	return isinstance(x, PropertyType)


def get_sites(sites_path=None):
	if not sites_path:
		sites_path = getattr(frappe.local, "sites_path", None) or "."

	sites = []
	for site in os.listdir(sites_path):
		path = os.path.join(sites_path, site)

		if (
			os.path.isdir(path)
			and not os.path.islink(path)
			and os.path.exists(os.path.join(path, "site_config.json"))
		):
			# is a dir and has site_config.json
			sites.append(site)

	return sorted(sites)


DEFAULT_MAX_REDIRECTS = 5


def get_request_session(max_retries=5, max_redirects=DEFAULT_MAX_REDIRECTS, adapter=None):
	import requests
	from requests.adapters import HTTPAdapter, Retry

	session = requests.Session()
	session.max_redirects = max_redirects
	http_adapter = adapter or HTTPAdapter(max_retries=Retry(total=max_retries, status_forcelist=[500]))

	session.mount("http://", http_adapter)
	session.mount("https://", http_adapter)

	return session


def markdown(text, sanitize=True, linkify=True):
	html = (
		text
		if is_html(text) and ("<!-- markdown -->" not in text or has_html_tags(text))
		else frappe.utils.md_to_html(text)
	)

	if sanitize:
		html = html.replace("<!-- markdown -->", "")
		html = sanitize_html(html, linkify=linkify)

	return html


def sanitize_email(emails):
	sanitized = []
	for e in split_emails(emails):
		if not validate_email_address(e):
			continue

		full_name, email_id = parse_addr(e)
		sanitized.append(formataddr((full_name, email_id)))

	return ", ".join(sanitized)


def parse_addr(email_string):
	"""
	Return email_id and user_name based on email string
	Raise error if email string is not valid
	"""
	name, email = parseaddr(email_string)
	if check_format(email):
		name = get_name_from_email_string(email_string, email, name)
		return (name, email)
	else:
		email_list = EMAIL_STRING_PATTERN.findall(email_string)
		if len(email_list) > 0 and check_format(email_list[0]):
			# take only first email address
			email = email_list[0]
			name = get_name_from_email_string(email_string, email, name)
			return (name, email)
	return (None, email)


def check_format(email_id):
	"""
	Check if email_id is valid. valid email:text@example.com
	String check ensures that email_id contains both '.' and
	'@' and index of '@' is less than '.'
	"""
	is_valid = False
	try:
		pos = email_id.rindex("@")
		is_valid = pos > 0 and (email_id.rindex(".") > pos) and (len(email_id) - pos > 4)
	except Exception:
		# print(e)
		pass
	return is_valid


def get_name_from_email_string(email_string, email_id, name):
	name = email_string.replace(email_id, "")
	name = EMAIL_NAME_PATTERN.sub("", name).strip()
	if not name:
		name = email_id
	return name


def get_installed_apps_info():
	out = []
	from frappe.utils.change_log import get_app_versions

	out.extend(
		{
			"app_name": app,
			"version": version_details.get("branch_version") or version_details.get("version"),
			"branch": version_details.get("branch"),
		}
		for app, version_details in get_app_versions(include_disabled=True).items()
	)
	return out


def get_site_info():
	from frappe.email.queue import get_emails_sent_this_month
	from frappe.utils.user import get_system_managers

	# only get system users
	users = frappe.get_all(
		"User",
		filters={"user_type": "System User", "name": ("not in", frappe.STANDARD_USERS)},
		fields=["name", "email", "enabled", "last_login", "last_active", "language", "time_zone"],
	)
	system_managers = get_system_managers(only_name=True)
	for u in users:
		# tag system managers
		u.is_system_manager = 1 if u.name in system_managers else 0
		u.full_name = get_fullname(u.name)
		del u["name"]

	system_settings = frappe.db.get_singles_dict("System Settings")
	space_usage = frappe._dict((frappe.local.conf.limits or {}).get("space_usage", {}))

	kwargs = {
		"fields": ["user", "creation", "full_name"],
		"filters": {"operation": "Login", "status": "Success"},
		"limit": 10,
	}

	site_info = {
		"installed_apps": get_installed_apps_info(),
		"users": users,
		"country": system_settings.country,
		"language": system_settings.language or "english",
		"time_zone": system_settings.time_zone,
		"setup_complete": frappe.is_setup_complete(),
		"scheduler_enabled": system_settings.enable_scheduler,
		# usage
		"emails_sent": get_emails_sent_this_month(),
		"space_used": flt((space_usage.total or 0) / 1024.0, 2),
		"database_size": space_usage.database_size,
		"backup_size": space_usage.backup_size,
		"files_size": space_usage.files_size,
		"last_logins": frappe.get_all("Activity Log", **kwargs),
	}

	# from other apps
	for method_name in frappe.get_hooks("get_site_info"):
		site_info.update(frappe.get_attr(method_name)(site_info) or {})

	# dumps -> loads to prevent datatype conflicts
	return orjson.loads(frappe.as_json(site_info))


def get_db_count(*args):
	"""
	Pass a doctype or a series of doctypes to get the count of docs in them.

	Parameters:
	        *args: Variable length argument list of doctype names whose doc count you need

	Return:
	        dict: A dict with the count values.

	Example:
	        via terminal:
	                bench --site erpnext.local execute frappe.utils.get_db_count --args "['DocType', 'Communication']"
	"""
	db_count = {}
	for doctype in args:
		db_count[doctype] = frappe.db.count(doctype)

	return orjson.loads(frappe.as_json(db_count))


def call(fn, *args, **kwargs):
	"""
	Pass a doctype or a series of doctypes to get the count of docs in them
	Parameters:
	        fn: frappe function to be called

	Return:
	        based on the function you call: output of the function you call

	Example:
	        via terminal:
	                bench --site erpnext.local execute frappe.utils.call --args '''["frappe.get_all", "Activity Log"]''' --kwargs '''{"fields": ["user", "creation", "full_name"], "filters":{"Operation": "Login", "Status": "Success"}, "limit": "10"}'''
	"""
	return orjson.loads(frappe.as_json(frappe.call(fn, *args, **kwargs)))


def get_safe_filters(filters):
	try:
		parsed = orjson.loads(filters)
	except (TypeError, ValueError):
		# not a string, or not valid json
		return filters
	# numeric JSON is ambiguous: docnames like "3E002" parse as floats and
	# would be corrupted by stringifying back, so keep the original string
	if isinstance(parsed, int | float) and not isinstance(parsed, bool):
		return filters
	return parsed


def create_batch(iterable: Iterable, size: int) -> Generator[Iterable]:
	"""Convert an iterable to multiple batches of constant size of batch_size.

	Args:
	        iterable (Iterable): Iterable object which is subscriptable
	        size (int): Maximum size of batches to be generated

	Yields:
	        Generator[List]: Batched iterable of maximum length `size`
	"""
	total_count = len(iterable)
	for i in range(0, total_count, size):
		batch = iterable[i : min(i + size, total_count)]
		assert len(batch) <= size, "each batch must not exceed the requested size"
		yield batch


def set_request(**kwargs):
	from werkzeug.test import EnvironBuilder
	from werkzeug.wrappers import Request

	builder = EnvironBuilder(**kwargs)
	frappe.local.request = Request(builder.get_environ())


def get_html_for_route(route):
	from frappe.website.serve import get_response

	set_request(method="GET", path=route)
	response = get_response()
	return frappe.safe_decode(response.get_data())


def get_file_size(path, format=False):
	num = os.path.getsize(path)

	if not format:
		return num

	suffix = "B"

	for unit in ["", "Ki", "Mi", "Gi", "Ti", "Pi", "Ei", "Zi"]:
		if abs(num) < 1024:
			return f"{num:3.1f}{unit}{suffix}"
		num /= 1024

	return "{:.1f}{}{}".format(num, "Yi", suffix)


def get_build_version():
	# assets.json can be missing. This is not a major problem, so send a fallback.
	return get_assets_build_version() or frappe.utils.random_string(8)


def get_assets_build_version() -> str | None:
	"""Version of the assets built on this bench, or None when nothing is built."""
	try:
		return str(os.path.getmtime(os.path.join(frappe.local.sites_path, "assets/assets.json")))
	except OSError:
		return None


def get_assets_json():
	def _get_assets():
		# get merged assets.json and assets-rtl.json
		assets = frappe.parse_json(frappe.read_file("assets/assets.json"))

		if assets_rtl := frappe.read_file("assets/assets-rtl.json"):
			assets.update(frappe.parse_json(assets_rtl))

		return assets

	if not frappe.conf.developer_mode:
		return frappe.client_cache.get_value(
			"assets_json",
			shared=True,
			generator=_get_assets,
		)

	else:
		return _get_assets()


def get_bench_relative_path(file_path):
	"""Fix paths relative to the bench root directory if exists and return the absolute path.

	Args:
	        file_path (str, Path): Path of a file that exists on the file system

	Return:
	        str: Absolute path of the file_path
	"""
	if not os.path.exists(file_path):
		base_path = ".."
	elif file_path.startswith(os.sep):
		base_path = os.sep
	else:
		base_path = "."

	full_path = os.path.join(base_path, file_path)

	if not os.path.exists(full_path):
		print(f"Invalid path {file_path}")
		sys.exit(1)

	return os.path.abspath(full_path)


def groupby_metric(iterable: dict[str, list], key: str):
	"""Group records by a metric.

	Usecase: Lets assume we got country wise players list with the ranking given for each player(multiple players in a country can have same ranking aswell).
	We can group the players by ranking(can be any other metric) using this function.

	>>> d = {
	        'india': [{'id':1, 'name': 'iplayer-1', 'ranking': 1}, {'id': 2, 'ranking': 1, 'name': 'iplayer-2'}, {'id': 2, 'ranking': 2, 'name': 'iplayer-3'}],
	        'Aus': [{'id':1, 'name': 'aplayer-1', 'ranking': 1}, {'id': 2, 'ranking': 1, 'name': 'aplayer-2'}, {'id': 2, 'ranking': 2, 'name': 'aplayer-3'}]
	}
	>>> groupby(d, key="ranking")
	{1: {'Aus': [{'id': 1, 'name': 'aplayer-1', 'ranking': 1},
	                        {'id': 2, 'name': 'aplayer-2', 'ranking': 1}],
	        'india': [{'id': 1, 'name': 'iplayer-1', 'ranking': 1},
	                        {'id': 2, 'name': 'iplayer-2', 'ranking': 1}]},
	2: {'Aus': [{'id': 2, 'name': 'aplayer-3', 'ranking': 2}],
	        'india': [{'id': 2, 'name': 'iplayer-3', 'ranking': 2}]}}
	"""
	records = {}
	for category, items in iterable.items():
		if items:
			for item in items:
				records.setdefault(item[key], {}).setdefault(category, []).append(item)
	return records


def get_table_name(table_name: str, wrap_in_backticks: bool = False) -> str:
	name = f"tab{table_name}" if not table_name.startswith("__") else table_name
	assert name.startswith(("tab", "__")), (
		"DB table name must be a 'tab'-prefixed doctype table or a '__' system table"
	)

	if wrap_in_backticks:
		return f"`{name}`"

	return name


def squashify(what):
	if isinstance(what, Sequence) and len(what) == 1:
		return what[0]

	return what


def safe_json_loads(*args):
	results = []

	for arg in args:
		try:
			arg = orjson.loads(arg)
		except Exception:
			pass

		results.append(arg)

	return squashify(results)


def dictify(arg):
	if isinstance(arg, MutableSequence):
		for i, a in enumerate(arg):
			arg[i] = dictify(a)
	elif isinstance(arg, MutableMapping):
		arg = frappe._dict(arg)

	return arg


class _UserInfo(TypedDict):
	fullname: str
	image: str
	name: str
	email: str
	time_zone: str


def add_user_info(user: str | list[str] | set[str], user_info: dict[str, _UserInfo]) -> None:
	if not user:
		return

	if isinstance(user, str):
		user = [user]

	missing_users = {u for u in user if u and u not in user_info}
	if not missing_users:
		return

	missing_info = frappe.get_all(
		"User",
		or_filters={"name": ("in", missing_users), "email": ("in", {u.lower() for u in missing_users})},
		fields=["full_name", "user_image", "name", "email", "time_zone"],
	)

	# callers pass user IDs or emails; a key that is one user's ID and another's email is the ID
	by_name = {info.name: info for info in missing_info}
	by_email = {info.email: info for info in missing_info}
	for key in missing_users:
		if info := by_name.get(key) or by_email.get(key.lower()):
			user_info.setdefault(key, frappe._dict()).update(
				fullname=info.full_name or info.name,
				image=info.user_image,
				name=info.name,
				email=info.email,
				time_zone=info.time_zone,
			)


def is_git_url(url: str) -> bool:
	# modified to allow without the tailing .git from https://github.com/jonschlinkert/is-git-url.git
	pattern = r"(?:git|ssh|https?|\w*@[-\w.]+):(\/\/)?(.*?)(\.git)?(\/?|\#[-\d\w._]+?)$"
	return bool(re.match(pattern, url))


class CallbackManager:
	"""Manage callbacks.

	```
	# Capture callacks
	callbacks = CallbackManager()

	# Put a function call in queue
	callbacks.add(func)

	# Run all pending functions in queue
	callbacks.run()

	# Reset queue
	callbacks.reset()
	```

	Example usage: frappe.db.after_commit
	"""

	__slots__ = ("_functions",)

	def __init__(self) -> None:
		self._functions = deque()

	def add(self, func: Callable) -> None:
		"""Add a function to queue, functions are executed in order of addition."""
		self._functions.append(func)

	def __call__(self, func: Callable) -> None:
		self.add(func)

	def run(self):
		"""Run all functions in queue"""
		while self._functions:
			_func = self._functions.popleft()
			_func()

	def reset(self):
		self._functions.clear()

	def __len__(self) -> int:
		return len(self._functions)

	def __bool__(self) -> bool:
		# stay truthy when empty; callers use `if callbacks:` as a None check
		return True

	def cut(self, count: int) -> list:
		"""Detach and return the functions queued after the first `count`."""
		detached = []
		while len(self._functions) > count:
			detached.append(self._functions.pop())
		detached.reverse()
		return detached

	def truncate(self, count: int) -> None:
		"""Drop functions queued after the first `count`."""
		self.cut(count)


def safe_eval(code, eval_globals=None, eval_locals=None):
	"""A safer `eval`"""

	from frappe.utils.safe_exec import safe_eval

	return safe_eval(code, eval_globals, eval_locals)


def create_folder(path, with_init=False):
	"""Create a folder in the given path and add an `__init__.py` file (optional).

	:param path: Folder path.
	:param with_init: Create `__init__.py` in the new folder."""
	from frappe.utils import touch_file

	if not os.path.exists(path):
		os.makedirs(path)

		if with_init:
			touch_file(os.path.join(path, "__init__.py"))


cached_property = functools.cached_property


def get_frappe_version() -> str:
	return getattr(frappe, "__version__", "unknown")


def get_app_version(app_name: str) -> str:
	try:
		return frappe.get_attr(app_name + ".__version__")
	except Exception:
		return "0.0.1"


def get_module(modulename: str):
	"""Return a module object for given Python module name using `importlib.import_module`."""
	return importlib.import_module(modulename)


def read_file(path, raise_not_found=False, as_base64=False):
	"""Open a file and return its content as Unicode or Base64 string."""
	if isinstance(path, str):
		path = path.encode("utf-8")

	if os.path.exists(path):
		if as_base64:
			import base64

			with open(path, "rb") as f:
				return base64.b64encode(f.read()).decode("utf-8")
		else:
			with open(path) as f:
				return as_unicode(f.read())
	elif raise_not_found:
		raise OSError(f"{path} Not Found")
	else:
		return None


def get_file_json(path):
	"""Read a file and return parsed JSON object."""
	with open(path) as f:
		return json.load(f)


def get_file_items(path, raise_not_found=False, ignore_empty_lines=True):
	"""Return items from text file as a list. Ignore empty lines."""
	content = read_file(path, raise_not_found=raise_not_found)
	if content:
		content = strip(content)
		return [
			p.strip()
			for p in content.splitlines()
			if (not ignore_empty_lines) or (p.strip() and not p.startswith("#"))
		]
	return []


def get_attr(method_string: str):
	"""Get python method object from its name."""
	import frappe

	app_name = method_string.split(".", 1)[0]
	if (
		not frappe.local.flags.in_uninstall
		and not frappe.local.flags.in_install
		and app_name not in frappe.get_installed_apps()
	):
		frappe.throw(frappe._("App {0} is not installed").format(app_name), frappe.AppNotInstalledError)

	modulename = ".".join(method_string.split(".")[:-1])
	methodname = method_string.split(".")[-1]
	return getattr(get_module(modulename), methodname)
