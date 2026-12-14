"""Utils for deprecating functionality in Framework.

WARNING: This file is internal, instead of depending just copy the code or use deprecation
libraries.
"""

import functools
import logging
import warnings

import frappe
from frappe.deprecation_dumpster import PendingFrappeDeprecationWarning
from frappe.deprecation_dumpster import (
	_old_deprecated as deprecated,
)
from frappe.deprecation_dumpster import (
	_old_deprecation_warning as deprecation_warning,
)

logged_replaced_calls: set[tuple[str | None, str]] = set()


def log_replaced_calls(fn, replaced_by: str):
	"""Wrap whitelisted `fn` so that each call logs that `replaced_by` replaces it."""
	from frappe.utils import typing_validations

	path = f"{fn.__module__}.{fn.__qualname__}"
	message = f"{path} is deprecated and will be removed in a future release. Use {replaced_by} instead."
	# The warning names the first frame outside the whitelist wrappers: the real call site.
	skipped_frames = (__file__, typing_validations.__file__)

	@functools.wraps(fn)
	def wrapper(*args, **kwargs):
		# Pending: ignored outside tests by default, like other deprecations due in a later major.
		warnings.warn(message, PendingFrappeDeprecationWarning, skip_file_prefixes=skipped_frames)
		log_replaced_call(path, message)
		return fn(*args, **kwargs)

	wrapper.replaced_by = replaced_by
	return wrapper


def log_replaced_call(path: str, message: str):
	"""Log a call to a replaced method once per site, path and process."""
	key = (getattr(frappe.local, "site", None), path)
	if key in logged_replaced_calls:
		return

	logged_replaced_calls.add(key)
	logger = frappe.logger("deprecation")
	# Outside the dev server, Frappe loggers drop everything below ERROR.
	if logger.getEffectiveLevel() > logging.WARNING:
		logger.setLevel(logging.WARNING)
	logger.warning(message)
