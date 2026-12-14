import datetime
import inspect
import json
import logging
import os
import re
import unittest
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import frappe
from frappe.model.document import Document
from frappe.utils import cint

logger = logging.Logger(__file__)

datetime_like_types = (datetime.datetime, datetime.date, datetime.time, datetime.timedelta)


class BaseTestCase:
	@classmethod
	def registerAs(cls, _as):
		def decorator(cm_func):
			setattr(cls, cm_func.__name__, _as(cm_func))
			return cm_func

		return decorator


class UnitTestCase(unittest.TestCase, BaseTestCase):
	"""Unit test class for Frappe tests.

	This class extends unittest.TestCase and provides additional utilities
	specific to Frappe framework. It's designed for testing individual
	components or functions in isolation.

	Key features:
	- Custom assertions for Frappe-specific comparisons
	- Utilities for HTML and SQL normalization
	- Context managers for user switching and time freezing

	Note: If you override `setUpClass`, make sure to call `super().setUpClass()`
	to maintain the functionality of this base class.
	"""

	@classmethod
	def setUpClass(cls) -> None:
		if getattr(cls, "_unit_test_case_class_setup_done", None):
			return
		super().setUpClass()
		cls.doctype = _get_doctype_from_module(cls)
		cls.module = frappe.get_module(cls.__module__)
		# Test Environment
		frappe.set_user("Administrator")
		# Test Environment (cleanup)
		cls.addClassCleanup(frappe.set_user, "Administrator")
		cls._unit_test_case_class_setup_done = True

	def assertQueryEqual(self, first: str, second: str) -> None:
		self.assertEqual(self.normalize_sql(first), self.normalize_sql(second))

	def assertSequenceSubset(self, larger: Sequence, smaller: Sequence, msg: str | None = None) -> None:
		"""Assert that `expected` is a subset of `actual`."""
		self.assertTrue(set(smaller).issubset(set(larger)), msg=msg)

	# --- Frappe Framework specific assertions
	def assertDocumentEqual(self, expected: dict | Document, actual: Document) -> None:
		"""Compare a (partial) expected document with actual Document."""

		if isinstance(expected, Document):
			expected = expected.as_dict()

		for field, value in expected.items():
			if isinstance(value, list):
				actual_child_docs = actual.get(field)
				self.assertEqual(len(value), len(actual_child_docs), msg=f"{field} length should be same")
				for exp_child, actual_child in zip(value, actual_child_docs, strict=False):
					self.assertDocumentEqual(exp_child, actual_child)
			else:
				self._compare_field(value, actual.get(field), actual, field)

	def assertReplacedMethodsValid(self, module) -> None:
		"""Assert that each whitelisted method in `module` with `replaced_by` names a usable replacement.

		A replacement method must exist and be whitelisted. The old path must accept at least its HTTP
		methods, and a replacement of a guest method must allow guests too. A replacement route,
		such as `"GET /api/v2/doctype/{doctype}/count"`, must match a route of the API with that method,
		other than the routes that call a method by its path."""
		replaced = [
			fn
			for fn in vars(module).values()
			if inspect.isfunction(fn)
			and getattr(fn, "replaced_by", None)
			and fn in frappe.whitelisted
			and fn.__module__ == module.__name__
		]
		self.assertTrue(replaced, f"{module.__name__} has no whitelisted method with replaced_by")

		for fn in replaced:
			if " " in fn.replaced_by:
				self._assert_replacement_route_exists(fn.replaced_by)
			else:
				self._assert_replacement_method_valid(fn)

	def _assert_replacement_method_valid(self, fn) -> None:
		try:
			new_fn = frappe.get_attr(fn.replaced_by)
		except (ImportError, AttributeError):
			self.fail(f"{fn.__name__} is replaced by {fn.replaced_by}, which does not exist")
		self.assertIn(new_fn, frappe.whitelisted, f"{fn.replaced_by} is not whitelisted")
		self.assertLessEqual(
			set(frappe.allowed_http_methods_for_whitelisted_func[new_fn]),
			set(frappe.allowed_http_methods_for_whitelisted_func[fn]),
			f"{fn.__name__} must accept every HTTP method of {fn.replaced_by}",
		)
		if fn in frappe.guest_methods:
			self.assertIn(new_fn, frappe.guest_methods, f"{fn.replaced_by} does not allow guests")

	def _assert_replacement_route_exists(self, route: str) -> None:
		from werkzeug.exceptions import HTTPException

		from frappe.api import API_URL_MAP, v1, v2

		method, _, path = route.partition(" ")
		# Fill each `{placeholder}` with a sample value, so the path can match a rule's variable.
		sample_path = re.sub(r"\{\w+\}", "sample", path)
		try:
			endpoint, _arguments = API_URL_MAP.bind("localhost").match(sample_path, method=method)
		except HTTPException:
			self.fail(f"{route} is not a route of the API")
		self.assertNotIn(
			endpoint,
			(v1.handle_rpc_call, v2.handle_rpc_call),
			f"{route} calls a method: pass its dotted path instead",
		)

	def _compare_field(self, expected: Any, actual: Any, doc: Document, field: str) -> None:
		msg = f"{field} should be same."

		if isinstance(expected, float):
			precision = doc.precision(field)
			self.assertAlmostEqual(
				expected, actual, places=precision, msg=f"{field} should be same to {precision} digits"
			)
		elif isinstance(expected, bool | int):
			self.assertEqual(expected, cint(actual), msg=msg)
		elif isinstance(expected, datetime_like_types) or isinstance(actual, datetime_like_types):
			self.assertEqual(str(expected), str(actual), msg=msg)
		else:
			self.assertEqual(expected, actual, msg=msg)

	@staticmethod
	def normalize_html(code: str) -> str:
		"""Formats HTML consistently so simple string comparisons can work on them."""
		from bs4 import BeautifulSoup

		return BeautifulSoup(code, "html.parser").prettify(formatter=None)

	@staticmethod
	def normalize_sql(query: str) -> str:
		"""Formats SQL consistently so simple string comparisons can work on them."""
		import sqlparse

		if frappe.db.db_type in {"postgres", "sqlite"}:
			query = query.replace("`", '"')
		return sqlparse.format(query.strip(), keyword_case="upper", reindent=True, strip_comments=True)


def _get_doctype_from_module(cls):
	namespace = cls.__module__.split(".")
	path = frappe.get_pymodule_path(cls.__module__)
	try:
		doctype_index = namespace.index("doctype")
		doctype_snake_case = namespace[doctype_index + 1]
		# need to check json spec: todo -> ToDo (not Todo); not inferable
		json_file_path = Path(path).joinpath(f"{doctype_snake_case}.json")
		if json_file_path.is_file():
			doctype_data = json.loads(json_file_path.read_text())
			return doctype_data.get("name")
	except (ValueError, IndexError):
		# 'doctype' not found in module_path
		pass
	return None
