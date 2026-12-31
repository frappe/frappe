# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE
from contextlib import contextmanager

import frappe
from frappe.utils.caching import site_cache


def get_jenv(*, restrict_globals=None):
	import frappe
	from frappe.utils.safe_exec import get_safe_globals, render_safe_globals

	if restrict_globals is None:
		restrict_globals = True

	local_key = "jenv_restricted" if restrict_globals else "jenv_unrestricted"
	if jenv := getattr(frappe.local, local_key, None):
		return jenv

	default_jenv = _get_jenv()
	jenv = default_jenv.overlay()
	# XXX: This is safe to share between requests, the only reason why we are overlaying jenv is to
	# reuse cache but still have request specific jenv object.
	if not frappe._dev_server:
		jenv.cache = default_jenv.cache

	# Note: Overlay by default is "linked", we need to copy everything we are updating.
	jenv.globals = default_jenv.globals.copy()
	jenv.filters = default_jenv.filters.copy()

	if restrict_globals:
		jenv.globals.update(render_safe_globals())
	else:
		jenv.globals.update(get_safe_globals())

	methods, filters = get_jinja_hooks()
	jenv.globals.update(methods or {})
	jenv.filters.update(filters or {})

	setattr(frappe.local, local_key, jenv)

	return jenv


@site_cache(ttl=10 * 60, maxsize=4)
def _get_jenv():
	# XXX: DO NOT use any thread/request specific data in this function!
	# Some functionality like `get_safe_globals` appears safe but internally uses request local
	# data.

	from types import CodeType, FrameType, ModuleType, TracebackType

	from jinja2 import DebugUndefined
	from jinja2.sandbox import SandboxedEnvironment

	from frappe.utils.safe_exec import UNSAFE_ATTRIBUTES

	UNSAFE_ATTRIBUTES = UNSAFE_ATTRIBUTES - {"format", "format_map"}
	UNSAFE_VALUE_TYPES = (ModuleType, CodeType, FrameType, TracebackType)

	class FrappeSandboxedEnvironment(SandboxedEnvironment):
		def is_safe_attribute(self, obj, attr, value, *args, **kwargs):
			if attr in UNSAFE_ATTRIBUTES or isinstance(value, UNSAFE_VALUE_TYPES):
				return False

			return super().is_safe_attribute(obj, attr, value, *args, **kwargs)

	# frappe will be loaded last, so app templates will get precedence
	jenv = FrappeSandboxedEnvironment(loader=get_jloader(), undefined=DebugUndefined, cache_size=32)
	set_filters(jenv)
	# letter heads are also rendered where no copy is printed
	jenv.globals["copy_label"] = ""

	return jenv


def get_template(path, *, restrict_globals=None):
	jenv = get_jenv(restrict_globals=restrict_globals)
	# Note: jenv globals are reapplied here because we don't have true "global"/"local" separation.
	# Ideally globals should never change as per Jinja design.
	return jenv.get_template(path, globals=jenv.globals)


def get_email_from_template(name, args):
	from jinja2 import TemplateNotFound

	args = args or {}
	try:
		message = get_template("templates/emails/" + name + ".html").render(args)
	except TemplateNotFound as e:
		raise e

	try:
		text_content = get_template("templates/emails/" + name + ".txt").render(args)
	except TemplateNotFound:
		text_content = None

	return (message, text_content)


def validate_template(html, restrict_globals=None):
	"""Throws exception if there is a syntax error in the Jinja Template"""
	from jinja2 import TemplateSyntaxError

	import frappe

	if not html:
		return
	jenv = get_jenv(restrict_globals=restrict_globals)
	try:
		jenv.from_string(html)
	except TemplateSyntaxError as e:
		frappe.throw(
			frappe._("Syntax error in template at line {0}: {1}").format(e.lineno, e.message),
			title=frappe._("Invalid Template"),
		)


def render_template(template, context=None, is_path=None, safe_render=True, *, restrict_globals=None):
	"""Render a template using Jinja

	:param template: path or HTML containing the jinja template
	:param context: dict of properties to pass to the template
	:param is_path: (optional) assert that the `template` parameter is a path
	:param safe_render: (optional) prevent server side scripting via jinja templating
	:param restrict_globals: (optional) restrict globals in template rendering to render only globals.
	"""
	if not template:
		return ""

	from jinja2 import TemplateError
	from jinja2.sandbox import SandboxedEnvironment

	from frappe import _, throw

	if context is None:
		context = {}

	try:
		if is_path or guess_is_path(template):
			is_path = True
			compiled_template = get_template(template, restrict_globals=restrict_globals)
		else:
			jenv: SandboxedEnvironment = get_jenv(restrict_globals=restrict_globals)
			if safe_render and ".__" in template:
				throw(_("Illegal template"))
			compiled_template = jenv.from_string(template)
	except TemplateError:
		_throw_render_error(_("Jinja Template Error"), template=template)

	import time

	from frappe.utils.logger import get_logger

	logger = get_logger("render-template")
	try:
		start_time = time.monotonic()
		with safe_render_flags():
			return compiled_template.render(context)
	except Exception as e:
		_throw_render_error(_("Context Error"), exc=e)
	finally:
		if is_path:
			logger.debug(f"Rendering time: {time.monotonic() - start_time:.6f} seconds ({template})")
		else:
			logger.debug(f"Rendering time: {time.monotonic() - start_time:.6f} seconds")


def _throw_render_error(title, template=None, exc=frappe.ValidationError):
	"""Show the traceback only to users allowed to see it; log it for everyone else."""
	import html

	from frappe.utils.logger import get_logger
	from frappe.utils.response import is_traceback_allowed

	traceback = frappe.get_traceback()
	if is_traceback_allowed():
		source = f"<pre>{html.escape(template)}</pre>" if template else ""
		msg = f"{source}<pre>{html.escape(traceback)}</pre>"
	else:
		get_logger("render-template").error(f"{title}\n{traceback}")
		msg = frappe._("There was an error while rendering this template.")

	frappe.throw(msg, title=title, exc=exc)


def guess_is_path(template):
	# template can be passed as a path or content
	# if its single line and ends with a html, then its probably a path
	if "\n" not in template and "." in template:
		extn = template.rsplit(".")[-1]
		if extn in ("html", "css", "scss", "py", "md", "json", "js", "xml", "txt"):
			return True

	return False


def get_jloader():
	jloader = _get_jloader()
	frappe.local.jloader = jloader  # backward compat
	return jloader


@site_cache(ttl=10 * 60, maxsize=8)
def _get_jloader():
	from jinja2 import ChoiceLoader, PackageLoader, PrefixLoader

	import frappe

	apps = frappe.get_hooks("template_apps")
	if not apps:
		apps = list(reversed(frappe.get_active_apps(_ensure_on_bench=True)))

	if "frappe" not in apps:
		apps.append("frappe")

	jloader = ChoiceLoader(
		# search for something like app/templates/...
		[PrefixLoader({app: PackageLoader(app, ".") for app in apps})]
		# search for something like templates/...
		+ [PackageLoader(app, ".") for app in apps]
	)

	return jloader


def set_filters(jenv):
	import frappe
	from frappe.utils import cint, cstr, flt

	jenv.filters.update(
		{
			"json": frappe.as_json,
			"len": len,
			"int": cint,
			"str": cstr,
			"flt": flt,
		}
	)


def get_jinja_hooks():
	"""Return a tuple of (methods, filters) each containing a dict of method name and method definition pair."""
	import frappe

	if not getattr(frappe.local, "site", None):
		return (None, None)

	from inspect import getmembers, isfunction
	from types import FunctionType, ModuleType

	def get_obj_dict_from_paths(object_paths):
		out = {}
		for obj_path in object_paths:
			try:
				obj = frappe.get_module(obj_path)
			except ModuleNotFoundError:
				obj = frappe.get_attr(obj_path)

			if isinstance(obj, ModuleType):
				functions = getmembers(obj, isfunction)
				for function_name, function in functions:
					# skip functions merely imported into this module, not defined here
					if function.__module__ == obj.__name__:
						out[function_name] = function
			elif isinstance(obj, FunctionType):
				function_name = obj.__name__
				out[function_name] = obj
		return out

	values = frappe.get_hooks("jinja")
	methods, filters = values.get("methods", []), values.get("filters", [])

	method_dict = get_obj_dict_from_paths(methods)
	filter_dict = get_obj_dict_from_paths(filters)

	return method_dict, filter_dict


@contextmanager
def safe_render_flags():
	if frappe.flags.in_render_safe_exec is None:
		frappe.flags.in_render_safe_exec = 0

	frappe.flags.in_render_safe_exec += 1

	try:
		yield
	finally:
		# Always ensure that the flag is decremented
		frappe.flags.in_render_safe_exec -= 1
		assert frappe.flags.in_render_safe_exec >= 0, "in_render_safe_exec flag must never go negative"
